@echo off
setlocal
cd /d "%~dp0.."

set "PYTHON_BIN=.venv\Scripts\python.exe"
if not exist "%PYTHON_BIN%" (
    echo [안내] .venv가 없어 시스템 python을 사용합니다.
    set "PYTHON_BIN=python"
)

"%PYTHON_BIN%" -c "import PyInstaller" >nul 2>&1
if errorlevel 1 (
    echo [안내] PyInstaller를 설치합니다...
    "%PYTHON_BIN%" -m pip install --upgrade pyinstaller
)

echo [1/1] CutLoop.exe 빌드 중...
"%PYTHON_BIN%" -m PyInstaller ^
  --noconfirm ^
  --clean ^
  --windowed ^
  --onefile ^
  --name "CutLoop" ^
  --add-data "media_studio\assets;media_studio\assets" ^
  run.py

if errorlevel 1 (
    echo [오류] 빌드에 실패했습니다.
    exit /b 1
)

echo.
echo 완료: dist\CutLoop.exe
endlocal
