@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [안내] 아직 설치되지 않았습니다. 먼저 install.bat 을 실행해 주세요.
  pause
  exit /b 1
)

".venv\Scripts\python.exe" run.py %*
if errorlevel 1 (
  echo.
  echo [오류] CutLoop 실행 중 문제가 발생했습니다. 위 메시지를 확인해 주세요.
  pause
)
