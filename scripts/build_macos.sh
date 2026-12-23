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
"$PYTHON_BIN" -m PyInstaller \
  --noconfirm \
  --clean \
  --windowed \
  --name "CutLoop" \
  --add-data "media_studio/assets:media_studio/assets" \
  --add-binary "$FFMPEG_DIR/ffmpeg:ffmpeg" \
  --add-binary "$FFMPEG_DIR/ffprobe:ffmpeg" \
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
