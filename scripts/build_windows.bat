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

if defined FFMPEG_DIR goto :ffmpeg_custom
set "FFMPEG_DIR=build\ffmpeg-static"

rem ---------------------------------------------------------------------------
rem FFmpeg 공유 라이브러리(shared) 빌드 지원
rem CUTLOOP_FFMPEG_VARIANT=shared 로 빌드하면 BtbN win64-gpl-shared 빌드를
rem 내려받아 ffmpeg.exe/ffprobe.exe와 함께 배포되는 avcodec-*.dll 등을
rem 같은 폴더에 나란히(staging) 둔다. 두 실행 파일이 같은 DLL을 공유하므로
rem 정적 빌드처럼 코덱 라이브러리가 이중으로 들어가지 않는다.
rem 기본값 static은 기존 gyan 정적 빌드 동작을 그대로 유지한다.

rem ---------------------------------------------------------------------------
set "FFMPEG_VARIANT=%CUTLOOP_FFMPEG_VARIANT%"
if "%FFMPEG_VARIANT%"=="" set "FFMPEG_VARIANT=static"

if /i not "%FFMPEG_VARIANT%"=="shared" goto :ffmpeg_static_download
set "FFMPEG_DIR=build\ffmpeg-shared"
if exist "%FFMPEG_DIR%\ffmpeg.exe" if exist "%FFMPEG_DIR%\ffprobe.exe" if exist "%FFMPEG_DIR%\avcodec-*.dll" goto :ffmpeg_shared_check
goto :ffmpeg_shared_download

:ffmpeg_static_download
if exist "%FFMPEG_DIR%\ffmpeg.exe" if exist "%FFMPEG_DIR%\ffprobe.exe" goto :ffmpeg_ready
echo [안내] 번들용 ffmpeg/ffprobe를 내려받습니다...
if not exist "%FFMPEG_DIR%" mkdir "%FFMPEG_DIR%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $tmp=Join-Path $env:TEMP ('ffmpeg_' + [guid]::NewGuid().ToString('N')); New-Item -ItemType Directory -Path $tmp -Force | Out-Null; try { $zip=Join-Path $tmp 'ffmpeg.zip'; $ext=Join-Path $tmp 'extract'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip' -OutFile $zip -UseBasicParsing; Expand-Archive -Path $zip -DestinationPath $ext -Force; $ff=Get-ChildItem -Path $ext -Recurse -Filter 'ffmpeg.exe' | Select-Object -First 1; $fp=Get-ChildItem -Path $ext -Recurse -Filter 'ffprobe.exe' | Select-Object -First 1; if (-not $ff -or -not $fp) { throw '압축 파일에서 ffmpeg.exe/ffprobe.exe를 찾지 못했습니다.' }; Copy-Item $ff.FullName (Join-Path $env:FFMPEG_DIR 'ffmpeg.exe') -Force; Copy-Item $fp.FullName (Join-Path $env:FFMPEG_DIR 'ffprobe.exe') -Force } finally { Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue }"
if errorlevel 1 (
    echo [오류] ffmpeg/ffprobe 다운로드에 실패했습니다.
    exit /b 1
)
goto :ffmpeg_ready

rem 공유 라이브러리 빌드: ffmpeg.exe/ffprobe.exe와 bin/ 안의 *.dll을 함께
rem 복사해 평면 레이아웃으로 staging 한다. Windows는 실행 파일과 같은
rem 디렉터리의 DLL을 최우선으로 찾으므로 별도 환경 변수가 필요 없다.
:ffmpeg_shared_download
echo [안내] 공유 라이브러리 빌드용 ffmpeg/ffprobe와 DLL을 내려받습니다...
if not exist "%FFMPEG_DIR%" mkdir "%FFMPEG_DIR%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $tmp=Join-Path $env:TEMP ('ffmpeg_' + [guid]::NewGuid().ToString('N')); New-Item -ItemType Directory -Path $tmp -Force | Out-Null; try { $zip=Join-Path $tmp 'ffmpeg.zip'; $ext=Join-Path $tmp 'extract'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri 'https://github.com/BtbN/FFmpeg-Builds/releases/latest/download/ffmpeg-master-latest-win64-gpl-shared.zip' -OutFile $zip -UseBasicParsing; Expand-Archive -Path $zip -DestinationPath $ext -Force; $bin=Get-ChildItem -Path $ext -Recurse -Directory -Filter 'bin' | Select-Object -First 1; $ff=Get-ChildItem -Path $bin.FullName -Filter 'ffmpeg.exe'; $fp=Get-ChildItem -Path $bin.FullName -Filter 'ffprobe.exe'; if (-not $ff -or -not $fp) { throw '압축 파일의 bin 폴더에서 ffmpeg.exe/ffprobe.exe를 찾지 못했습니다.' }; Copy-Item $ff.FullName (Join-Path $env:FFMPEG_DIR 'ffmpeg.exe') -Force; Copy-Item $fp.FullName (Join-Path $env:FFMPEG_DIR 'ffprobe.exe') -Force; Copy-Item (Join-Path $bin.FullName '*.dll') $env:FFMPEG_DIR -Force } finally { Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue }"
if errorlevel 1 goto :ffmpeg_shared_fallback
:ffmpeg_shared_check
"%FFMPEG_DIR%\ffmpeg.exe" -version >nul
if errorlevel 1 goto :ffmpeg_shared_fallback
"%FFMPEG_DIR%\ffprobe.exe" -version >nul
if errorlevel 1 goto :ffmpeg_shared_fallback
goto :ffmpeg_ready

rem 공유 빌드 내려받기 실패 시 기존 정적 빌드로 대체한다(기존 동작 보존).
:ffmpeg_shared_fallback
set "FFMPEG_DIR=build\ffmpeg-static"
echo [경고] 공유 라이브러리 빌드 내려받기에 실패했습니다. 정적 빌드로 대체합니다.
goto :ffmpeg_static_download

:ffmpeg_custom
rem Never overwrite an explicitly supplied tool directory.
if not exist "%FFMPEG_DIR%\ffmpeg.exe" exit /b 1
if not exist "%FFMPEG_DIR%\ffprobe.exe" exit /b 1
"%FFMPEG_DIR%\ffmpeg.exe" -version >nul
if errorlevel 1 exit /b 1
"%FFMPEG_DIR%\ffprobe.exe" -version >nul
if errorlevel 1 exit /b 1

:ffmpeg_ready
rem cutloop.spec collects ffmpeg/ffprobe and any staged shared DLLs from FFMPEG_DIR.
set "BUILD_MODE=%~1"
if "%BUILD_MODE%"=="" set "BUILD_MODE=all"

for /f "usebackq delims=" %%v in (`"%PYTHON_BIN%" -c "import media_studio; print(media_studio.__version__)"`) do set "APP_VERSION=%%v"
if "%APP_VERSION%"=="" set "APP_VERSION=0.1.0"

if /i "%BUILD_MODE%"=="installer" goto :build_installer

echo [1/3] CutLoop-Windows-Portable.exe (--onefile) 빌드 중...
if exist "dist\CutLoop-Windows-Portable.exe" del /f /q "dist\CutLoop-Windows-Portable.exe"
set "CUTLOOP_BUILD_MODE=portable"
"%PYTHON_BIN%" -m PyInstaller ^
  --noconfirm ^
  --workpath "build\portable" ^
  cutloop.spec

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
set "CUTLOOP_BUILD_MODE=installer"
"%PYTHON_BIN%" -m PyInstaller ^
  --noconfirm ^
  --workpath "build\installer" ^
  cutloop.spec

if errorlevel 1 (
    echo [오류] 설치형 onedir 빌드에 실패했습니다.
    exit /b 1
)

echo [3/3] CutLoop-Windows-Setup.exe (Inno Setup) 생성 중...
set "ISCC_BIN="
where iscc >nul 2>&1 && set "ISCC_BIN=iscc"
if not defined ISCC_BIN if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC_BIN=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if not defined ISCC_BIN if exist "C:\Program Files\Inno Setup 6\ISCC.exe" set "ISCC_BIN=C:\Program Files\Inno Setup 6\ISCC.exe"

if not defined ISCC_BIN (
    echo [오류] Inno Setup 6 ISCC.exe를 찾을 수 없습니다.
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
