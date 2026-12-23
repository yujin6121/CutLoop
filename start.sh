#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
  echo "[안내] 아직 설치되지 않았습니다. 먼저 ./install.sh 를 실행합니다."
  if [ -t 0 ]; then
    read -r -p "지금 설치할까요? [Y/n]: " answer
    answer="${answer:-Y}"
    if [[ "$answer" =~ ^[Yy]$ ]]; then
      bash ./install.sh
    else
      exit 1
    fi
  else
    echo "[오류] ./install.sh 를 먼저 실행해 주세요."
    exit 1
  fi
fi

exec .venv/bin/python run.py "$@"
