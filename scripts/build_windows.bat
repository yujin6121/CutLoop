@echo off
chcp 65001 >nul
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

set "FFMPEG_DIR=build\ffmpeg"
if exist "%FFMPEG_DIR%\ffmpeg.exe" if exist "%FFMPEG_DIR%\ffprobe.exe" goto :ffmpeg_ready

echo [안내] 번들용 ffmpeg/ffprobe를 내려받습니다...
if not exist "%FFMPEG_DIR%" mkdir "%FFMPEG_DIR%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $tmp=Join-Path $env:TEMP ('ffmpeg_' + [guid]::NewGuid().ToString('N')); New-Item -ItemType Directory -Path $tmp -Force | Out-Null; try { $zip=Join-Path $tmp 'ffmpeg.zip'; $ext=Join-Path $tmp 'extract'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip' -OutFile $zip -UseBasicParsing; Expand-Archive -Path $zip -DestinationPath $ext -Force; $ff=Get-ChildItem -Path $ext -Recurse -Filter 'ffmpeg.exe' | Select-Object -First 1; $fp=Get-ChildItem -Path $ext -Recurse -Filter 'ffprobe.exe' | Select-Object -First 1; if (-not $ff -or -not $fp) { throw '압축 파일에서 ffmpeg.exe/ffprobe.exe를 찾지 못했습니다.' }; Copy-Item $ff.FullName '%FFMPEG_DIR%\ffmpeg.exe' -Force; Copy-Item $fp.FullName '%FFMPEG_DIR%\ffprobe.exe' -Force } finally { Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue }"
if errorlevel 1 (
    echo [오류] ffmpeg/ffprobe 다운로드에 실패했습니다.
    exit /b 1
)

:ffmpeg_ready
set "BUILD_MODE=%~1"
if "%BUILD_MODE%"=="" set "BUILD_MODE=all"

for /f "usebackq delims=" %%v in (`"%PYTHON_BIN%" -c "import media_studio; print(media_studio.__version__)"`) do set "APP_VERSION=%%v"
if "%APP_VERSION%"=="" set "APP_VERSION=0.1.0"

if /i "%BUILD_MODE%"=="installer" goto :build_installer

echo [1/3] CutLoop-Windows-Portable.exe (--onefile) 빌드 중...
if exist "dist\CutLoop-Windows-Portable.exe" del /f /q "dist\CutLoop-Windows-Portable.exe"
"%PYTHON_BIN%" -m PyInstaller ^
  --noconfirm ^
  --workpath "build\portable" ^
  --windowed ^
  --onefile ^
  --name "CutLoop" ^
  --add-data "media_studio\assets;media_studio\assets" ^
  --add-binary "%FFMPEG_DIR%\ffmpeg.exe;ffmpeg" ^
  --add-binary "%FFMPEG_DIR%\ffprobe.exe;ffmpeg" ^
  run.py

if errorlevel 1 (
    echo [오류] 포터블 빌드에 실패했습니다.
    exit /b 1
)

move /y "dist\CutLoop.exe" "dist\CutLoop-Windows-Portable.exe" >nul
if errorlevel 1 (
    echo [오류] 포터블 파일 이름 변경에 실패했습니다.
    exit /b 1
)

if /i "%BUILD_MODE%"=="portable" goto :done

:build_installer
echo [2/3] CutLoop 설치형 폴더(--onedir) 빌드 중...
if exist "dist\CutLoop" rmdir /s /q "dist\CutLoop"
"%PYTHON_BIN%" -m PyInstaller ^
  --noconfirm ^
  --workpath "build\installer" ^
  --windowed ^
  --onedir ^
  --name "CutLoop" ^
  --add-data "media_studio\assets;media_studio\assets" ^
  --add-binary "%FFMPEG_DIR%\ffmpeg.exe;ffmpeg" ^
  --add-binary "%FFMPEG_DIR%\ffprobe.exe;ffmpeg" ^
  run.py

if errorlevel 1 (
    echo [오류] 설치형(--onedir) 빌드에 실패했습니다.
    exit /b 1
)

echo [3/3] CutLoop-Windows-Setup.exe (Inno Setup) 생성 중...
set "ISCC_BIN="
where iscc >nul 2>&1 && set "ISCC_BIN=iscc"
if not defined ISCC_BIN if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC_BIN=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if not defined ISCC_BIN if exist "C:\Program Files\Inno Setup 6\ISCC.exe" set "ISCC_BIN=C:\Program Files\Inno Setup 6\ISCC.exe"

if not defined ISCC_BIN (
    echo [오류] Inno Setup 6 (ISCC.exe)를 찾을 수 없습니다.
    exit /b 1
)

"%ISCC_BIN%" /DMyAppVersion=%APP_VERSION% "scripts\cutloop_installer.iss"
if errorlevel 1 (
    echo [오류] 설치 프로그램 빌드에 실패했습니다.
    exit /b 1
)

:done
echo.
if exist "dist\CutLoop-Windows-Portable.exe" echo 완료 (포터블): dist\CutLoop-Windows-Portable.exe
if exist "dist\CutLoop-Windows-Setup.exe" echo 완료 (설치형): dist\CutLoop-Windows-Setup.exe
endlocal
