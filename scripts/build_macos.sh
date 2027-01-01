#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

PYTHON_BIN=".venv/bin/python"
if [ ! -x "$PYTHON_BIN" ]; then
  echo "[안내] .venv가 없어 기본 python3을 사용합니다."
  PYTHON_BIN="$(command -v python3)"
fi

if ! "$PYTHON_BIN" -c "import PyInstaller" >/dev/null 2>&1; then
  echo "[안내] PyInstaller를 설치합니다..."
  "$PYTHON_BIN" -m pip install --upgrade pyinstaller
fi

FFMPEG_DIR="${FFMPEG_DIR:-build/ffmpeg}"
FFMPEG_VARIANT="${CUTLOOP_FFMPEG_VARIANT:-static}"

# ---------------------------------------------------------------------------
# FFmpeg 공유 라이브러리(shared) 빌드 staging (선택 사항)
# CUTLOOP_FFMPEG_VARIANT=shared 로 두면 scripts/stage_ffmpeg_shared.py가
# FFMPEG_SHARED_SRC(공유 빌드 디렉터리: ffmpeg/ffprobe + dylib)의 내용을
# FFMPEG_DIR에 평면으로 staging하고 dylib install name을 @loader_path 기준으로
# 고쳐 준다. 두 실행 파일이 같은 dylib을 공유하므로 코덱 라이브러리가
# 이중으로 들어가지 않는다.
# - FFMPEG_SHARED_SRC가 없으면 이미 stage된 FFMPEG_DIR 내용을 재정리한다.
# - 소스가 정적 빌드거나 staging에 실패하면 아래 기존 정적 내려받기로
#   자동 폴백한다(기존 동작 보존).
# ---------------------------------------------------------------------------
if [ "$FFMPEG_VARIANT" = "shared" ]; then
  echo "[안내] 공유 라이브러리 빌드 staging을 시도합니다..."
  if ! "$PYTHON_BIN" scripts/stage_ffmpeg_shared.py \
      --dest "$FFMPEG_DIR" ${FFMPEG_SHARED_SRC:+--src "$FFMPEG_SHARED_SRC"}; then
    echo "[경고] 공유 라이브러리 staging에 실패했습니다. 정적 빌드 내려받기로 대체합니다."
  fi
fi

if [ ! -x "$FFMPEG_DIR/ffmpeg" ] || [ ! -x "$FFMPEG_DIR/ffprobe" ]; then
  echo "[안내] 번들용 ffmpeg/ffprobe를 내려받습니다..."
  case "$(uname -m)" in
    arm64) FFMPEG_ARCH="arm64" ;;
    x86_64) FFMPEG_ARCH="amd64" ;;
    *) FFMPEG_ARCH="arm64" ;;
  esac
  mkdir -p "$FFMPEG_DIR"
  TMP_DIR="$(mktemp -d)"
  trap 'rm -rf "$TMP_DIR"' EXIT
  curl -fL "https://ffmpeg.martin-riedl.de/redirect/latest/macos/${FFMPEG_ARCH}/snapshot/ffmpeg.zip" -o "$TMP_DIR/ffmpeg.zip"
  curl -fL "https://ffmpeg.martin-riedl.de/redirect/latest/macos/${FFMPEG_ARCH}/snapshot/ffprobe.zip" -o "$TMP_DIR/ffprobe.zip"
  unzip -qo "$TMP_DIR/ffmpeg.zip" -d "$FFMPEG_DIR"
  unzip -qo "$TMP_DIR/ffprobe.zip" -d "$FFMPEG_DIR"
  chmod +x "$FFMPEG_DIR/ffmpeg" "$FFMPEG_DIR/ffprobe"
fi

echo "[1/2] CutLoop.app 빌드 중..."
# 공유 라이브러리 빌드면 staging된 dylib도 ffmpeg/ffprobe와 같은 번들 폴더
# (ffmpeg/)에 넣는다. 정적 빌드면 *.dylib가 없어 루프가 건너뛴다.
ADD_BINARY_ARGS=(
  --add-binary "$FFMPEG_DIR/ffmpeg:ffmpeg"
  --add-binary "$FFMPEG_DIR/ffprobe:ffmpeg"
)
for dylib in "$FFMPEG_DIR"/*.dylib; do
  [ -e "$dylib" ] || continue
  ADD_BINARY_ARGS+=( --add-binary "$dylib:ffmpeg" )
done

"$PYTHON_BIN" -m PyInstaller \
  --noconfirm \
  --clean \
  --windowed \
  --name "CutLoop" \
  --add-data "media_studio/assets:media_studio/assets" \
  "${ADD_BINARY_ARGS[@]}" \
  run.py

echo "[2/2] CutLoop-macOS.dmg 생성 중..."
DMG_STAGING="build/dmg_staging"
rm -rf "$DMG_STAGING" "dist/CutLoop-macOS.dmg"
mkdir -p "$DMG_STAGING"
cp -R "dist/CutLoop.app" "$DMG_STAGING/"
ln -s /Applications "$DMG_STAGING/Applications"

hdiutil create \
  -volname "CutLoop" \
  -srcfolder "$DMG_STAGING" \
  -ov \
  -format UDZO \
  "dist/CutLoop-macOS.dmg"

rm -rf "$DMG_STAGING"
echo ""
echo "✔ 빌드 완료: dist/CutLoop-macOS.dmg"
