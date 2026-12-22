# CutLoop — PLAN.md

## 1. 개요

- **프로젝트명:** CutLoop
- **유형:** 데스크톱 GUI 애플리케이션 (Python 3.11, PySide6)
- **개발 목적:** 유튜브 영상 및 로컬 미디어 파일을 다운로드하고 다양한 형식으로 변환하는 통합 도구

### 핵심 기능
1. GIF 이미지 제작
2. MP3 / Opus / FLAC 오디오 추출
3. MP4 동영상 다운로드 및 저장
4. 영상 특정 구간 추출
5. 영상 프레임 이미지 캡처
6. 사용자 지정 시간대 스크린샷 추출
7. 영상 여러 장면 일괄 추출
8. 해상도, FPS, 비트레이트, 품질 설정

---

## 2. 기술 스택

| 기술 | 용도 |
|---|---|
| Python 3.11 | 메인 언어 |
| PySide6 | GUI |
| yt-dlp | 유튜브 다운로드 |
| FFmpeg / FFprobe | 미디어 변환 |
| Pillow | 이미지/GIF 처리 |
| QtMultimedia | 영상/오디오 미리보기 |
| JSON | 설정/프리셋 |
| QThread | 백그라운드 작업 |
| pytest | 테스트 |
| ruff | 정적 검사 |

---

## 3. 디렉토리 구조

```
media_studio/
├── config/           # 설정 관리, 프리셋
├── media_info/       # 미디어 정보 조회
├── downloaders/      # yt-dlp 기반 다운로드
├── processors/       # FFmpeg 기반 변환
├── tasks/            # 백그라운드 작업, 큐, 시그널
├── history/          # 작업 기록
├── temp_files/       # 임시 파일 관리
├── utils/            # 유틸
├── main_window.py    # 메인 GUI
tests/                # 테스트
docs/                 # 문서화
output/               # 결과물
tmp/                  # 임시
.gitignore
requirements.txt
requirements-dev.txt
run.py
README.md
```

---

## 4. 개발 원칙

- GUI와 핵심 로직 분리
- FFmpeg를 핵심 처리 엔진으로 사용
- yt-dlp로 유튜브 영상/오디오 다운로드
- 다운로드/변환은 메인 스레드에서 실행하지 않음
- 진행률 표시, 취소 기능 제공
- 오류 발생 시 원인을 사용자에게 설명
- 모듈 단위 설계
- 설정 임의 변경 금지

---

## 5. Phase 계획

### Phase 1: 기초 구조 및 공통 모듈
- 가상환경 설정
- 프로젝트 폴더 구조 생성
- 설정 관리 (`SettingsManager`)
- 프리셋 관리 (`VideoPreset`)
- 경로/로깅 유틸
- 임시 파일 관리 (`TempFileManager`)
- 태스크/시그널/큐 추상화
- FFmpeg/FFprobe 관리자 (`FFmpegManager`)
- 메인 윈도우 스켈레톤
- 테스트 작성 및 실행

### Phase 2: 미디어 정보 조회
- FFprobe 기반 미디어 정보 추출
- 영상 길이, 해상도, 포맷, 코덱 조회
- yt-dlp 메타데이터 조회

### Phase 3: 다운로드
- yt-dlp 기반 영상/오디오 다운로드
- 작업 큐 + 진행률 + 취소
- 다운로드 이력 저장

### Phase 4: 변환 (Video)
- MP4 다운로드/저장
- 해상도/코덱/오디오 포함 여부
- 구간 추출

### Phase 5: 오디오 추출 (Audio)
- MP3, Opus, FLAC 추출
- 비트레이트/샘플레이트/채널 설정
- 구간 추출

### Phase 6: GIF 생성
- 구간 선택
- 해상도/FPS/색상 수/디더링
- 미리보기 및 저장

### Phase 7: 이미지 캡처
- 현재 프레임, 지정 시간대, 일정 간격 캡처
- PNG/JPG/WEBP 저장

### Phase 8: 고급 기능
- 영상/오디오 편집
- 일괄 변환
- 작업 대기열 고도화
- 다운로드 큐

### Phase 9: 최종 완성
- 모든 최종 완료 조건 충족
- PyInstaller 패키징
- README 및 문서화

---

## 6. 최종 완료 조건

| 영역 | 요구 기능 |
|---|---|
| Video | 정보 조회, 다운로드, MP4 저장, 해상도/코덱/오디오 포함/구간 추출 |
| Audio | MP3/Opus/FLAC 추출, 비트레이트/샘플레이트/채널/구간 추출 |
| GIF | 구간 선택, 해상도/FPS/색상 수/디더링, 미리보기, 저장 |
| Image | 현재 프레임/지정 시간대/일정 간격 캡처, PNG/JPG/WEBP 저장 |
| 공통 | 진행률 표시, 작업 취소, 오류 처리, 설정 저장, 작업 기록, 임시 파일 정리, Windows 실행 파일 생성 |
