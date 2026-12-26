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
echo [1/1] CutLoop.exe 빌드 중...
"%PYTHON_BIN%" -m PyInstaller ^
  --noconfirm ^
  --clean ^
  --windowed ^
  --onefile ^
  --name "CutLoop" ^
  --add-data "media_studio\assets;media_studio\assets" ^
  --add-binary "%FFMPEG_DIR%\ffmpeg.exe;ffmpeg" ^
  --add-binary "%FFMPEG_DIR%\ffprobe.exe;ffmpeg" ^
  run.py

if errorlevel 1 (
    echo [오류] 빌드에 실패했습니다.
    exit /b 1
)

echo.
echo 완료: dist\CutLoop.exe
endlocal
