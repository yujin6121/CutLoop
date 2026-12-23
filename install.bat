@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"

echo ==========================================
echo   CutLoop 설치를 시작합니다 (Windows)
echo ==========================================
echo.

REM 1. Python 확인 (3.10 이상)
set "PYTHON_CMD="
where py >nul 2>&1
if %errorlevel%==0 (
  py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
  if %errorlevel%==0 set "PYTHON_CMD=py -3"
)

if not defined PYTHON_CMD (
  where python >nul 2>&1
  if %errorlevel%==0 (
    python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if %errorlevel%==0 set "PYTHON_CMD=python"
  )
)

if not defined PYTHON_CMD (
  echo [오류] Python 3.10 이상이 필요합니다.
  echo   1. https://www.python.org/downloads/ 에서 Python을 내려받아 설치하세요.
  echo   2. 설치 첫 화면에서 "Add python.exe to PATH" 를 꼭 체크하세요.
  echo.
  pause
  exit /b 1
)

for /f "delims=" %%v in ('%PYTHON_CMD% -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')"') do set "PY_VERSION=%%v"
echo [확인] Python %PY_VERSION% (%PYTHON_CMD%)

REM 2. FFmpeg / FFprobe 확인
set "HAS_FFMPEG=1"
where ffmpeg >nul 2>&1 || set "HAS_FFMPEG=0"
where ffprobe >nul 2>&1 || set "HAS_FFMPEG=0"

if "%HAS_FFMPEG%"=="1" (
  echo [확인] FFmpeg 및 FFprobe가 설치되어 있습니다.
) else (
  echo [안내] FFmpeg / FFprobe가 설치되어 있지 않습니다. (영상/오디오 변환에 필수)
  where winget >nul 2>&1
  if %errorlevel%==0 (
    set /p "INSTALL_FFMPEG=  winget으로 지금 FFmpeg를 설치할까요? [Y/n]: "
    if /i "%INSTALL_FFMPEG%"=="" set "INSTALL_FFMPEG=Y"
    if /i "%INSTALL_FFMPEG%"=="Y" (
      winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
      echo   참고: FFmpeg를 방금 설치했다면 창을 닫고 다시 열어야 인식될 수 있습니다.
    ) else (
      echo   나중에 명령 프롬프트에서 "winget install Gyan.FFmpeg" 를 실행해 주세요.
    )
  ) else (
    echo   https://www.gyan.dev/ffmpeg/builds/ 에서 다운로드 후 PATH에 추가해 주세요.
  )
)

echo.

REM 3. 가상환경 생성
if not exist ".venv\Scripts\python.exe" (
  echo [진행] 가상환경(.venv)을 생성합니다...
  %PYTHON_CMD% -m venv .venv
  if errorlevel 1 (
    echo [오류] 가상환경 생성에 실패했습니다.
    pause
    exit /b 1
  )
) else (
  echo [확인] 기존 가상환경(.venv)을 사용합니다.
)

REM 4. 패키지 설치
echo [진행] 필요한 패키지를 설치합니다...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 (
  echo [오류] pip 업데이트에 실패했습니다.
  pause
  exit /b 1
)

".venv\Scripts\pip.exe" install -r requirements.txt
if errorlevel 1 (
  echo [오류] 패키지 설치에 실패했습니다. 인터넷 연결을 확인한 뒤 다시 시도해 주세요.
  pause
  exit /b 1
)

echo.
echo ==========================================
echo   설치가 완료되었습니다!
echo   다음부터는 start.bat 을 더블클릭하여 실행하세요.
echo ==========================================
echo.
pause
