# CutLoop

## 프로젝트 루트

### 환경
- 가상환경: `.venv/`
- 의존성: `requirements.txt`, `requirements-dev.txt`

### 디렉토리 구조
```
media_studio/
├── .venv/                  # 가상환경
├── media_studio/           # 패키지 루트
│   ├── __init__.py
│   ├── config/
│   │   ├── __init__.py
│   │   ├── settings_manager.py
│   │   └── presets.py
│   ├── media_info/
│   │   ├── __init__.py
│   │   ├── ffprobe.py
│   │   └── extractors.py
│   ├── downloaders/
│   │   ├── __init__.py
│   │   └── yt_dlp_downloader.py
│   ├── processors/
│   │   ├── __init__.py
│   │   ├── ffmpeg_manager.py
│   │   ├── mp4_processor.py
│   │   ├── audio_processor.py
│   │   ├── gif_processor.py
│   │   └── image_processor.py
│   ├── tasks/
│   │   ├── __init__.py
│   │   ├── task.py
│   │   ├── task_queue.py
│   │   ├── task_worker.py
│   │   └── task_signals.py
│   ├── history/
│   │   ├── __init__.py
│   │   └── history_manager.py
│   ├── temp_files/
│   │   ├── __init__.py
│   │   └── temp_file_manager.py
│   ├── utils/
│   │   ├── __init__.py
│   │   ├── path_utils.py
│   │   └── log_utils.py
│   └── main_window.py
├── tests/
│   ├── __init__.py
│   ├── test_config.py
│   ├── test_temp_files.py
│   └── ...
├── data/                   # 사용자 데이터 저장
│   ├── settings.json
│   ├── history.json
│   └── downloads/
├── output/                 # 변환 결과물
├── tmp/                    # 임시 파일
├── requirements.txt
├── requirements-dev.txt
├── .gitignore
├── README.md
├── plan.md                 # 개발 계획서
└── run.py                  # 실행 진입점
```

### 개발자 문서화
- `docs/API.md`        # 공용 API 명세
- `docs/ARCHITECTURE.md`  # 아키텍처 설명
- `docs/PROCESSING.md`    # FFmpeg/yt-dlp 파이프라인 명세

### CI
- `tests/` 디렉터리 테스트를 CI에서 실행
- `ruff check` 정적 검사
- 테스트 커버리지 기준: 핵심 로직 80% 이상
