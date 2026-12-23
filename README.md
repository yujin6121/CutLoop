# CutLoop

YouTube 영상/재생목록, **치지직(CHZZK) 다시보기(VOD)·클립**, 그리고 로컬 미디어 파일을 다운로드하고 MP4, 오디오(MP3/Opus/FLAC), GIF, 이미지로 변환할 수 있는 데스크톱 앱입니다.

> 자세한 사용법(치지직 쿠키 등록, 옵션 안내, 문제 해결 등)은 **[사용 설명서 (docs/USER_GUIDE.md)](docs/USER_GUIDE.md)**,  
> AI 에이전트/자동화 연동은 **[CLI 및 MCP 가이드 (docs/CLI_AND_MCP.md)](docs/CLI_AND_MCP.md)** 를 참고하세요.

## 빠른 시작 (초보자용)

처음 한 번만 설치 스크립트를 실행하면 가상환경(`.venv`) 생성과 필요한 패키지 설치가 자동으로 끝납니다.

### macOS / Linux

1. 터미널에서 이 폴더로 이동합니다.
2. 설치 스크립트를 실행합니다 (최초 1회).
   ```bash
   chmod +x install.sh start.sh
   ./install.sh
   ```
3. 다음부터는 아래 명령으로 실행합니다.
   ```bash
   ./start.sh
   ```

### Windows

1. `install.bat` 을 더블클릭하여 설치합니다 (최초 1회).
2. 다음부터는 `start.bat` 을 더블클릭하여 실행합니다.

## 사전 요구사항

- **Python 3.10 이상** (Windows 설치 시 `"Add python.exe to PATH"` 체크 권장)
- **FFmpeg / FFprobe** (설치 스크립트가 미설치 시 Homebrew/winget을 통한 설치를 안내합니다)

## 문제 해결

- **유튜브 다운로드가 갑자기 안 될 때**: 아래 명령으로 `yt-dlp`를 최신 버전으로 업데이트하세요.
  - macOS / Linux: `.venv/bin/pip install -U yt-dlp`
  - Windows: `.venv\Scripts\pip.exe install -U yt-dlp`
- **FFmpeg를 찾지 못할 때**: FFmpeg 설치 후 터미널(또는 앱)을 완전히 닫았다가 다시 실행하거나, 앱의 설정 페이지에서 `ffmpeg`/`ffprobe` 경로를 직접 지정하세요.
