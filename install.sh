#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

echo "=========================================="
echo "  CutLoop 설치를 시작합니다"
echo "=========================================="
echo

# 1. Python 확인 (3.10 이상 권장)
PYTHON_BIN=""
for candidate in python3 python3.13 python3.12 python3.11 python3.10; do
  if command -v "$candidate" >/dev/null 2>&1; then
    if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
      PYTHON_BIN="$candidate"
      break
    fi
  fi
done

if [ -z "$PYTHON_BIN" ]; then
  echo "[오류] Python 3.10 이상이 필요합니다."
  if [ "$(uname -s)" = "Darwin" ]; then
    echo "  macOS 설치 방법:"
    echo "    - https://www.python.org/downloads/ 에서 설치"
    echo "    - 또는 Homebrew: brew install python"
  else
    echo "  Linux 설치 방법:"
    echo "    - Ubuntu/Debian: sudo apt update && sudo apt install -y python3 python3-venv python3-pip"
    echo "    - Fedora: sudo dnf install -y python3 python3-pip"
  fi
  exit 1
fi

PY_VERSION="$("$PYTHON_BIN" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")')"
echo "[확인] Python $PY_VERSION ($PYTHON_BIN)"

# 2. FFmpeg / FFprobe 확인
if command -v ffmpeg >/dev/null 2>&1 && command -v ffprobe >/dev/null 2>&1; then
  echo "[확인] FFmpeg 및 FFprobe가 설치되어 있습니다."
else
  echo "[안내] FFmpeg / FFprobe가 설치되어 있지 않습니다. (영상/오디오 변환에 필수)"
  if [ "$(uname -s)" = "Darwin" ] && command -v brew >/dev/null 2>&1; then
    read -r -p "  Homebrew로 지금 FFmpeg를 설치할까요? [Y/n]: " answer
    answer="${answer:-Y}"
    if [[ "$answer" =~ ^[Yy]$ ]]; then
      brew install ffmpeg
    else
      echo "  나중에 터미널에서 'brew install ffmpeg'를 실행해 주세요."
    fi
  elif [ "$(uname -s)" = "Darwin" ]; then
    echo "  macOS 설치 방법: Homebrew(https://brew.sh) 설치 후 'brew install ffmpeg' 실행"
  else
    echo "  Linux 설치 방법:"
    echo "    - Ubuntu/Debian: sudo apt update && sudo apt install -y ffmpeg"
    echo "    - Fedora: sudo dnf install -y ffmpeg"
    echo "    - Arch: sudo pacman -S ffmpeg"
  fi
fi

echo

# 3. 가상환경 생성
if [ ! -d ".venv" ]; then
  echo "[진행] 가상환경(.venv)을 생성합니다..."
  "$PYTHON_BIN" -m venv .venv
else
  echo "[확인] 기존 가상환경(.venv)을 사용합니다."
fi

# 4. 패키지 설치
echo "[진행] 필요한 패키지를 설치합니다..."
.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

# 5. 실행 스크립트 권한 부여
if [ -f "start.sh" ]; then
  chmod +x start.sh
fi
chmod +x run.py 2>/dev/null || true

echo
echo "=========================================="
echo "  설치가 완료되었습니다!"
echo "  다음부터는 아래 명령으로 실행하세요:"
echo "    ./start.sh"
echo "=========================================="
echo

if [ -t 0 ]; then
  read -r -p "지금 바로 CutLoop을 실행할까요? [y/N]: " run_now
  if [[ "${run_now:-N}" =~ ^[Yy]$ ]]; then
    exec ./start.sh
  fi
fi
