# CutLoop CLI 및 MCP 서버 사용 설명서

CutLoop은 GUI 창을 띄우지 않고도 **터미널(CLI)**이나 **AI 에이전트(MCP 서버)**에서 직접 다운로드·변환·캡처 기능을 호출할 수 있습니다.  
또한 보안이나 운영 목적에 따라 **CLI와 MCP 기능을 각각 활성화하거나 비활성화**할 수 있습니다.

---

## 1. CLI / MCP 활성화 및 비활성화 방법

### 방법 A: 앱 설정 화면 (가장 쉬움)
1. CutLoop 앱을 실행하고 왼쪽 메뉴에서 **설정 → 외부 도구** 탭으로 이동합니다.
2. **AI / 자동화 연동 (CLI · MCP)** 영역에서 원하는 항목을 체크 또는 해제합니다.
   - `CLI 실행 허용 (python -m media_studio.cli)`
   - `MCP 서버 실행 허용 (python -m media_studio.mcp_server)`
3. 오른쪽 아래 **`설정 저장`**을 누르면 즉시 반영됩니다.

### 방법 B: 설정 파일(`~/.cutloop/settings.json`) 직접 수정
```json
{
  "enable_cli": false,
  "enable_mcp": false
}
```

### 방법 C: 환경변수로 임시 차단 (설정값보다 우선)
```bash
export CUTLOOP_DISABLE_CLI=1
export CUTLOOP_DISABLE_MCP=1
```

> 비활성화 상태에서 호출하면 CLI는 종료 코드 `2`와 오류 메시지를 반환하며, MCP 서버는 JSON-RPC 오류(`-32001`)로 모든 도구 실행을 차단합니다.  
> 단, `python -m media_studio.cli status --json`은 현재 활성화 상태 확인을 위해 항상 동작합니다.

---

## 2. CLI 사용법

가상환경(`.venv`)의 파이썬으로 `media_studio.cli` 모듈을 실행합니다.  
`--json` 옵션을 붙이면 AI나 스크립트가 바로 파싱할 수 있는 JSON 형식으로 출력됩니다.

### 상태 확인
```bash
.venv/bin/python -m media_studio.cli --json status
```

### 로컬 파일 또는 온라인 URL 정보 조회 (`inspect`)
```bash
# 로컬 파일
.venv/bin/python -m media_studio.cli --json inspect /path/to/video.mp4

# YouTube / 치지직 URL (플랫폼 자동 감지)
.venv/bin/python -m media_studio.cli --json inspect "https://www.youtube.com/watch?v=..."
.venv/bin/python -m media_studio.cli --json inspect "https://chzzk.naver.com/video/123456"
```

### YouTube · 치지직 다운로드 (`download`)
```bash
# YouTube 1080p 동영상 다운로드
.venv/bin/python -m media_studio.cli --json download "https://www.youtube.com/watch?v=..." --quality 1080p

# 치지직 다시보기(VOD) 또는 클립 다운로드 (설정된 쿠키 자동 사용)
.venv/bin/python -m media_studio.cli --json download "https://chzzk.naver.com/video/123456" --platform chzzk --quality best

# 오디오만 MP3로 추출
.venv/bin/python -m media_studio.cli --json download "https://youtu.be/..." --audio-only --audio-format mp3 --bitrate 320
```

### 동영상 변환 및 구간 자르기 (`convert-video`)
```bash
# 10초~30초 구간을 재인코딩 없이 빠르게 자르기
.venv/bin/python -m media_studio.cli --json convert-video input.mp4 -o clip.mp4 --start 10 --end 30 --stream-copy

# 720p H.264로 변환
.venv/bin/python -m media_studio.cli --json convert-video input.mkv -o out.mp4 --codec libx264 --resolution 1280x720 --crf 23
```

### 오디오 추출 (`extract-audio`)
```bash
.venv/bin/python -m media_studio.cli --json extract-audio input.mp4 -o audio.mp3 --format mp3 --bitrate 320k
```

### GIF 제작 (`create-gif`)
```bash
.venv/bin/python -m media_studio.cli --json create-gif input.mp4 -o out.gif --start 5 --end 10 --fps 15 --width 640 --height 360 --colors 128
```

### 이미지 캡처 (`capture-image`)
```bash
# 특정 시점(12.5초) 1장 캡처
.venv/bin/python -m media_studio.cli --json capture-image input.mp4 -o frame.png --time 12.5 --format png

# 0~30초 구간을 5초 간격으로 일괄 캡처
.venv/bin/python -m media_studio.cli --json capture-image input.mp4 -o ./frames --mode interval --start 0 --end 30 --interval 5
```

### 최근 작업 기록 조회 (`history`)
```bash
.venv/bin/python -m media_studio.cli --json history --limit 10
```

---

## 3. MCP 서버 사용법 (AI 에이전트 연동)

CutLoop MCP 서버는 별도 SDK 설치 없이 표준 **stdio JSON-RPC 2.0** 방식으로 동작합니다.

### 실행 명령
```bash
/프로젝트경로/.venv/bin/python -m media_studio.mcp_server
```

### MCP 클라이언트 설정 예시 (Claude Desktop · Cursor · Antigravity 등)

```json
{
  "mcpServers": {
    "cutloop": {
      "command": "/Users/사용자명/Documents/dev/youtube-download/.venv/bin/python",
      "args": ["-m", "media_studio.mcp_server"],
      "cwd": "/Users/사용자명/Documents/dev/youtube-download"
    }
  }
}
```
> Windows에서는 `command`를 `C:\\경로\\.venv\\Scripts\\python.exe`로 지정하세요.

### 제공되는 MCP 도구 목록

| 도구 이름 | 설명 | 주요 파라미터 |
|---|---|---|
| `inspect_media` | 로컬 파일 또는 YouTube/치지직 URL 메타데이터 조회 | `target`, `platform` (`auto`/`youtube`/`chzzk`) |
| `download_media` | YouTube 영상 또는 치지직 VOD/클립 다운로드 | `url`, `platform`, `output_dir`, `quality`, `audio_only`, `audio_format` |
| `convert_video` | 동영상 변환 및 구간 자르기 | `input_path`, `output_path`, `start_time`, `end_time`, `stream_copy`, `resolution`, `crf` |
| `extract_audio` | 오디오 추출 및 포맷 변환 | `input_path`, `output_path`, `audio_format`, `bitrate`, `start_time`, `end_time` |
| `create_gif` | 동영상 구간을 GIF로 변환 | `input_path`, `output_path`, `start_time`, `end_time`, `fps`, `width`, `height`, `colors`, `optimize` |
| `capture_image` | 단일 프레임 또는 일정 간격 이미지 캡처 | `input_path`, `output_path`, `capture_mode`, `time_seconds`, `interval_seconds`, `image_format` |
| `list_history` | 최근 작업 기록 조회 | `limit` |

### 앱과의 공유 사항
* CLI와 MCP 서버는 GUI 앱과 동일한 `~/.cutloop/settings.json` 및 `~/.cutloop/history.json`을 공유합니다.
* 설정에서 등록한 치지직 쿠키(`NID_AUT`, `NID_SES`), 기본 저장 폴더, FFmpeg 경로가 자동으로 적용되며, CLI/MCP로 완료한 작업도 앱의 **작업 기록** 화면에 그대로 표시됩니다.
