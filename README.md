# CutLoop

YouTube 영상/재생목록, **치지직(CHZZK) 다시보기(VOD)·클립**, 그리고 로컬 미디어 파일을 다운로드하고 MP4, 오디오(MP3/Opus/FLAC), GIF, 이미지로 변환할 수 있는 데스크톱 앱입니다.

> - 자세한 사용법(치지직 쿠키 등록, 옵션 안내 등): **[사용 설명서 (docs/USER_GUIDE.md)](docs/USER_GUIDE.md)**
> - 직접 빌드(.dmg / .exe) 및 배포: **[빌드 가이드 (docs/BUILD.md)](docs/BUILD.md)**
> - AI 에이전트/자동화 연동: **[CLI 및 MCP 가이드 (docs/CLI_AND_MCP.md)](docs/CLI_AND_MCP.md)**

## 주요 기능

- **URL 다운로드**: YouTube 영상·재생목록, 치지직(CHZZK) 다시보기(VOD)·클립 지원
- **일괄 대기열 & 재시도**: 여러 링크를 한 번에 붙여넣어 대기열에 추가하고, 실패/취소된 항목을 즉시 재시도
- **클립보드 빠른 다운로드**: YouTube/치지직 링크를 복사하면 상단 배너에서 바로 다운로드 창 열기
- **미디어 변환·편집**: MP4, 오디오 추출(MP3/Opus/FLAC), GIF, 이미지 변환 및 구간 편집
- **업데이트 확인**: `설정 → 일반 → 앱 정보 및 업데이트`에서 GitHub Releases 최신 버전 확인

## 설치 및 실행 (권장)

Python 설치 없이 **[GitHub Releases](https://github.com/yujin6121/CutLoop/releases/latest)**에서 운영체제에 맞는 최신 설치 파일을 내려받아 사용하세요.

### macOS

1. Releases 페이지에서 `CutLoop-macOS.dmg`를 다운로드합니다.
2. `.dmg`를 열고 `CutLoop.app`을 `Applications` 폴더로 드래그합니다.
3. 앱을 처음 실행할 때 보안(서명되지 않은 앱) 경고가 뜨면 터미널에서 아래 명령을 한 번 실행합니다.
   ```bash
   xattr -dr com.apple.quarantine /Applications/CutLoop.app
   ```

### Windows

1. Releases 페이지에서 `CutLoop-Windows.exe`를 다운로드합니다.
2. 다운로드한 파일을 실행합니다. (SmartScreen 경고가 뜨면 `추가 정보 → 실행`을 선택하세요.)

## 필수 도구 (FFmpeg)

미디어 변환 및 영상/오디오 병합을 위해 **FFmpeg / FFprobe**가 필요합니다.

- **macOS**: `brew install ffmpeg`
- **Windows**: `winget install Gyan.FFmpeg`
- 설치 후에도 앱에서 찾지 못하면 앱을 완전히 재시작하거나, **설정** 페이지에서 `ffmpeg` / `ffprobe` 경로를 직접 지정하세요.

## 업데이트

앱 안의 **설정 → 일반 → 앱 정보 및 업데이트**에서 **`업데이트 확인`**을 누르면 최신 릴리스를 확인할 수 있습니다. 새 버전이 있으면 **`릴리스 페이지 열기`** 버튼으로 이동해 새 설치 파일을 내려받으세요.

## 개발 / 소스 코드로 직접 실행

Python 3.10 이상 환경에서 스크립트로 직접 실행하거나 개발할 수 있습니다.

- **macOS / Linux**:
  ```bash
  chmod +x install.sh start.sh
  ./install.sh   # 최초 1회
  ./start.sh     # 실행
  ```
- **Windows**: `install.bat` 실행(최초 1회) 후 `start.bat`으로 실행
- **직접 빌드(.dmg / .exe)**: [docs/BUILD.md](docs/BUILD.md) 참고

## 문제 해결

- **유튜브/치지직 다운로드가 갑자기 안 될 때**: 최신 버전의 CutLoop 릴리스로 업데이트하세요. (소스 실행 환경에서는 `.venv/bin/pip install -U yt-dlp` 또는 `.venv\Scripts\pip.exe install -U yt-dlp`)
- **FFmpeg를 찾지 못할 때**: FFmpeg 설치 후 앱을 완전히 닫았다가 다시 실행하거나, 설정 페이지에서 경로를 직접 지정하세요.
