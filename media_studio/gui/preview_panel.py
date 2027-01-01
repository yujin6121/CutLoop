"""미디어 재생 및 미리보기 패널 (PreviewPanel).

QtMultimedia (QMediaPlayer, QAudioOutput, QVideoWidget) 기반으로
로컬 미디어 파일 재생, 일시정지, 위치 탐색, 볼륨 조절 및 미디어 정보를 표시한다.
"""

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QThread, QTime, QUrl, Qt, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from media_studio.processors.ffmpeg_manager import FFmpegManager, ffmpeg_env_for_tool
from media_studio.processors.ffmpeg_runner import subprocess_text_kwargs
from media_studio.temp_files.temp_file_manager import TempFileManager
from media_studio.media_info.ffprobe import MediaInfo, MediaInfoExtractor


def format_time(seconds: float) -> str:
    """초 단위를 HH:MM:SS 또는 MM:SS 형식 문자열로 변환한다."""
    if seconds is None or seconds < 0:
        return "00:00"
    total_sec = int(seconds)
    hours = total_sec // 3600
    minutes = (total_sec % 3600) // 60
    secs = total_sec % 60
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def _run_proxy_conversion(
    input_path: str,
    output_path: str,
    ffmpeg_path: str,
    hw_encoder: Optional[str] = None,
) -> bool:
    """AV1 영상을 H.264 프록시로 변환한다 (워커 스레드 전용, GPU 우선·CPU 폴백)."""
    import subprocess
    from media_studio.processors.mp4_processor import Mp4Processor

    attempts: list[list[str]] = []
    if hw_encoder:
        hw_args = Mp4Processor._hw_encoder_args(hw_encoder, is_hevc=False, crf=22, use_crf=True)
        attempts.append([ffmpeg_path, "-y", "-threads", "0", "-i", input_path, *hw_args, "-c:a", "copy", output_path])
    attempts.append([
        ffmpeg_path, "-y", "-threads", "0", "-i", input_path,
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "22",
        "-c:a", "copy",
        output_path,
    ])
    for cmd in attempts:
        try:
            res = subprocess.run(cmd, capture_output=True, timeout=600, env=ffmpeg_env_for_tool(ffmpeg_path), **subprocess_text_kwargs())
            if res.returncode == 0:
                return True
        except Exception:
            continue
    return False


class _ProxyConvertWorker(QThread):
    """AV1 → H.264 프록시 변환 워커 (GUI 스레드 프리즈 방지)."""

    finished_conversion = Signal(str, bool)  # (proxy_path, success)

    def __init__(
        self,
        input_path: str,
        proxy_path: str,
        ffmpeg_path: str,
        hw_encoder: Optional[str] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.input_path = input_path
        self.proxy_path = proxy_path
        self.ffmpeg_path = ffmpeg_path
        self.hw_encoder = hw_encoder

    def run(self) -> None:
        ok = _run_proxy_conversion(
            self.input_path, self.proxy_path, self.ffmpeg_path, self.hw_encoder
        )
        self.finished_conversion.emit(self.proxy_path, ok)


class PreviewPanel(QWidget):
    """동영상 및 오디오 재생/미리보기 위젯."""

    position_changed = Signal(float)  # 현재 위치 (초 단위)
    duration_changed = Signal(float)  # 전체 길이 (초 단위)
    media_loaded = Signal(str, object)  # (file_path, MediaInfo)
    proxy_ready = Signal(str)  # AV1→H.264 변환 프록시 완료 경로

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        ffmpeg_manager: Optional[FFmpegManager] = None,
        temp_file_manager: Optional[TempFileManager] = None,
    ) -> None:
        super().__init__(parent)
        self.current_file_path: Optional[str] = None
        self.current_media_info: Optional[MediaInfo] = None
        self.ffmpeg_manager = ffmpeg_manager or FFmpegManager()
        self.info_extractor = MediaInfoExtractor(self.ffmpeg_manager)
        # AV1 프록시 등 파생 파일은 TempFileManager 가 관리하는 임시 디렉터리에
        # 생성하고 종료 시 자동 정리되도록 한다.
        self.temp_file_manager = temp_file_manager or TempFileManager()
        self._proxy_worker: Optional["_ProxyConvertWorker"] = None

        self._is_slider_down = False
        self._loop_start: Optional[float] = None
        self._loop_end: Optional[float] = None
        self._is_loop_preview = False

        # QMediaPlayer/QAudioOutput는 무거운 멀티미디어 리소스이므로
        # 첫 미디어 로드(또는 명시적 player/audio_output 접근)까지 지연 생성한다.
        self._player: Optional[QMediaPlayer] = None
        self._audio_output: Optional[QAudioOutput] = None
        self._player_ready = False

        self._init_ui()
        self.proxy_ready.connect(self._on_proxy_ready)

    @property
    def player(self) -> QMediaPlayer:
        """QMediaPlayer (첫 접근/미디어 로드 시 지연 생성)."""
        self._ensure_player()
        return self._player  # type: ignore[return-value]

    @property
    def audio_output(self) -> QAudioOutput:
        """QAudioOutput (첫 접근/미디어 로드 시 지연 생성)."""
        self._ensure_player()
        return self._audio_output  # type: ignore[return-value]

    def _ensure_player(self) -> None:
        """QMediaPlayer/QAudioOutput를 최초 1회만 생성하고 시그널을 연결한다."""
        if self._player_ready:
            return

        self._player = QMediaPlayer(self)
        self._audio_output = QAudioOutput(self)
        self._player.setAudioOutput(self._audio_output)

        # 슬라이더/음소거 상태가 먼저 변경됐을 수 있으므로 현재 UI 상태를 반영한다.
        volume_slider = getattr(self, "volume_slider", None)
        volume = volume_slider.value() if volume_slider is not None else 80
        self._audio_output.setVolume(volume / 100.0)
        mute_btn = getattr(self, "mute_btn", None)
        if mute_btn is not None and mute_btn.isChecked():
            self._audio_output.setMuted(True)

        self._player.positionChanged.connect(self._on_player_position_changed)
        self._player.durationChanged.connect(self._on_player_duration_changed)
        self._player.playbackStateChanged.connect(self._on_playback_state_changed)

        video_widget = getattr(self, "video_widget", None)
        if video_widget is not None:
            self._player.setVideoOutput(video_widget)
        self._player_ready = True

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # 1. 비디오 위젯 프레임
        self.video_container = QFrame()
        self.video_container.setObjectName("previewVideoContainer")
        video_layout = QVBoxLayout(self.video_container)
        video_layout.setContentsMargins(0, 0, 0, 0)

        self.video_widget = QVideoWidget()
        video_layout.addWidget(self.video_widget)

        # 비디오 플레이 전 안내 라벨
        self.placeholder_label = QLabel("미디어 파일을 불러오거나 여기로 드래그하세요.")
        self.placeholder_label.setObjectName("previewPlaceholder")
        self.placeholder_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        video_layout.addWidget(self.placeholder_label)

        self.video_widget.hide()
        layout.addWidget(self.video_container, stretch=1)

        # 2. 재생 슬라이더 및 시간 표시
        slider_layout = QHBoxLayout()
        slider_layout.setContentsMargins(4, 0, 4, 0)
        slider_layout.setSpacing(10)

        self.time_label_current = QLabel("00:00")
        self.time_label_current.setObjectName("previewTimeLabel")

        self.seek_slider = QSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setRange(0, 1000)
        self.seek_slider.setValue(0)
        self.seek_slider.sliderPressed.connect(self._on_slider_pressed)
        self.seek_slider.sliderMoved.connect(self._on_slider_moved)
        self.seek_slider.sliderReleased.connect(self._on_slider_released)

        self.time_label_total = QLabel("00:00")
        self.time_label_total.setObjectName("previewTimeLabel")

        slider_layout.addWidget(self.time_label_current)
        slider_layout.addWidget(self.seek_slider, stretch=1)
        slider_layout.addWidget(self.time_label_total)
        layout.addLayout(slider_layout)

        # 3. 컨트롤 버튼 (재생/일시정지, 정지, 볼륨, 음소거)
        ctrl_layout = QHBoxLayout()
        ctrl_layout.setContentsMargins(4, 0, 4, 0)
        ctrl_layout.setSpacing(6)

        self.play_btn = QPushButton("재생")
        self.play_btn.setAccessibleName("미디어 재생 또는 일시정지")
        self.play_btn.setToolTip("재생/일시정지 (Space)")
        self.play_btn.setMinimumWidth(56)
        self.play_btn.clicked.connect(self.toggle_play)
        ctrl_layout.addWidget(self.play_btn)

        self.stop_btn = QPushButton("정지")
        self.stop_btn.setToolTip("재생을 멈추고 처음으로 이동")
        self.stop_btn.setMinimumWidth(56)
        self.stop_btn.clicked.connect(self.stop)
        ctrl_layout.addWidget(self.stop_btn)

        ctrl_layout.addStretch()

        # 볼륨 조절
        vol_label = QLabel("음량")
        vol_label.setObjectName("previewVolumeLabel")
        ctrl_layout.addWidget(vol_label)

        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setAccessibleName("볼륨")
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(80)
        self.volume_slider.setMinimumWidth(56)
        self.volume_slider.setMaximumWidth(120)
        self.volume_slider.valueChanged.connect(self._on_volume_changed)
        ctrl_layout.addWidget(self.volume_slider)

        self.mute_btn = QPushButton("음소거")
        self.mute_btn.setToolTip("음소거 전환")
        self.mute_btn.setCheckable(True)
        self.mute_btn.clicked.connect(self._toggle_mute)
        ctrl_layout.addWidget(self.mute_btn)

        layout.addLayout(ctrl_layout)

        # 4. 미디어 정보 표시 바
        self.info_frame = QFrame()
        self.info_frame.setObjectName("previewInfoFrame")
        info_layout = QHBoxLayout(self.info_frame)
        info_layout.setContentsMargins(8, 4, 8, 4)

        self.info_title_label = QLabel("")
        self.info_title_label.setObjectName("previewInfoTitle")
        self.info_title_label.setVisible(False)
        info_layout.addWidget(self.info_title_label)

        self.info_meta_label = QLabel("")
        self.info_meta_label.setObjectName("previewInfoMeta")
        self.info_meta_label.setWordWrap(True)
        self.info_meta_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        info_layout.addWidget(self.info_meta_label, stretch=1)

        self.info_frame.setVisible(False)
        layout.addWidget(self.info_frame)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip("Space: 재생/일시정지, ←/→: 1초 이동, </>: 1프레임 이동")

    def _frame_duration_seconds(self) -> float:
        """현재 미디어의 1프레임 길이(초). 알 수 없으면 1/30초로 가정."""
        fps = self.current_media_info.fps if self.current_media_info else None
        if not fps or fps <= 0:
            fps = 30.0
        return 1.0 / fps

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_Space:
            self.toggle_play()
            event.accept()
            return
        if key == Qt.Key.Key_Left:
            self.seek_seconds(max(0.0, self.get_current_position_seconds() - 1.0))
            event.accept()
            return
        if key == Qt.Key.Key_Right:
            duration = self.get_duration_seconds()
            target = self.get_current_position_seconds() + 1.0
            self.seek_seconds(min(duration, target) if duration > 0 else target)
            event.accept()
            return
        # < / > (쉼표/마침표): 1프레임 단위 이동
        if key in (Qt.Key.Key_Comma, Qt.Key.Key_Less):
            target = self.get_current_position_seconds() - self._frame_duration_seconds()
            self.seek_seconds(max(0.0, target))
            event.accept()
            return
        if key in (Qt.Key.Key_Period, Qt.Key.Key_Greater):
            frame = self._frame_duration_seconds()
            duration = self.get_duration_seconds()
            target = self.get_current_position_seconds() + frame
            self.seek_seconds(min(duration, target) if duration > 0 else target)
            event.accept()
            return
        super().keyPressEvent(event)

    def load_media(self, file_path: str, media_info: Optional[MediaInfo] = None) -> bool:
        """미디어 파일을 불러와 재생 준비를 마친다."""
        p = Path(file_path)
        if not p.exists():
            return False

        self.current_file_path = str(p.resolve())

        # FFprobe로 미디어 정보 조회
        if media_info is None:
            try:
                self.current_media_info = self.info_extractor.get_info(self.current_file_path)
            except Exception:
                self.current_media_info = MediaInfo(path=self.current_file_path)
        else:
            self.current_media_info = media_info

        # AV1 코덱 호환성 처리 (Apple Silicon M1/M2 등 hardware AV1 decode 미지원 대응)
        source_path = self._ensure_playback_compatible(self.current_file_path)

        # QtMediaPlayer 설정
        self.player.setSource(QUrl.fromLocalFile(source_path))

        # UI 업데이트
        self.placeholder_label.hide()
        self.video_widget.show()
        self._update_info_ui()

        self.media_loaded.emit(self.current_file_path, self.current_media_info)
        return True

    def _proxy_file_path(self, file_path: str) -> Path:
        """AV1 원본에 대응하는 H.264 프록시 파일 경로를 반환한다.

        프록시는 저장소(REPO)가 아닌 TempFileManager 임시 디렉터리의
        ``proxies`` 하위에 생성되어 종료 시 자동 정리된다.
        """
        return self.temp_file_manager.temp_dir / "proxies" / f"{Path(file_path).stem}_h264_proxy.mp4"

    def _ensure_playback_compatible(self, file_path: str) -> str:
        """AV1 코덱 영상은 H.264 프록시로 백그라운드 변환 후 전환한다.

        GUI 스레드에서 절대 블로킹하지 않는다. 변환 전에는 원본을 그대로
        재생 시도하고, 변환이 완료되면 자동으로 프록시로 전환한다.
        """
        if not self.current_media_info:
            return file_path

        info = self.current_media_info
        video_codec = (info.video_codec or info.codec_name or "").lower()
        if not video_codec or video_codec not in ["av1", "av01"]:
            return file_path

        p = Path(file_path)
        proxy_file = self._proxy_file_path(file_path)
        proxy_dir = proxy_file.parent
        proxy_dir.mkdir(parents=True, exist_ok=True)
        # 프록시 파일을 TempFileManager 에 등록해 종료 시 자동 삭제되게 한다.
        self.temp_file_manager.register_file(proxy_file)

        # 이미 준비된 프록시가 있으면 즉시 사용
        if proxy_file.exists() and proxy_file.stat().st_size > 0:
            return str(proxy_file)

        # 백그라운드 변환 시작 (GUI 프리즈 없음, GPU 가속 자동 감지·CPU 폴백)
        ffmpeg_path = self.ffmpeg_manager.ffmpeg_path or "ffmpeg"
        hw_encoder = self.ffmpeg_manager.detect_hw_encoder("h264")
        self._proxy_worker = _ProxyConvertWorker(str(p), str(proxy_file), ffmpeg_path, hw_encoder, self)
        self._proxy_worker.finished.connect(self._proxy_worker.deleteLater)
        self._proxy_worker.finished_conversion.connect(self._on_proxy_converted)
        self._proxy_worker.start()

        return file_path

    def _on_proxy_converted(self, proxy_path: str, success: bool) -> None:
        worker = self.sender()
        if self._proxy_worker is worker:
            self._proxy_worker = None
        if not success:
            return
        if not Path(proxy_path).exists() or Path(proxy_path).stat().st_size == 0:
            return
        self.proxy_ready.emit(proxy_path)

    def _on_proxy_ready(self, proxy_path: str) -> None:
        """프록시 변환이 끝나면 프록시 파일로 재생 소스를 교체한다."""
        if not self.current_file_path:
            return
        expected = self._proxy_file_path(self.current_file_path)
        if Path(proxy_path).resolve() == expected.resolve():
            self.player.setSource(QUrl.fromLocalFile(proxy_path))

    def _update_info_ui(self) -> None:
        if not self.current_file_path:
            self.info_title_label.setText("")
            self.info_meta_label.setText("")
            self.info_frame.setVisible(False)
            return

        self.info_title_label.setText("")
        meta_parts = []
        if self.current_media_info:
            info = self.current_media_info
            if info.width and info.height:
                meta_parts.append(f"{info.width}×{info.height}")
            if info.fps:
                meta_parts.append(f"{info.fps:.1f}fps")
            if info.codec_name:
                # video_codec 우선 표시 (하위 호환)
                display_codec = info.video_codec or info.codec_name
                meta_parts.append(f"{display_codec.upper()}")
            if info.duration:
                meta_parts.append(format_time(info.duration))

        self.info_meta_label.setText(" | ".join(meta_parts))
        self.info_frame.setVisible(bool(meta_parts))

    def toggle_play(self) -> None:
        """재생 / 일시정지 토글."""
        if not self.current_file_path:
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def play(self) -> None:
        """재생."""
        if self.current_file_path:
            self.player.play()

    def is_playing(self) -> bool:
        return (
            self._player is not None
            and self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        )

    def pause(self) -> None:
        """일시정지."""
        if self._player is not None:
            self._player.pause()

    def stop(self) -> None:
        """정지 후 처음으로 이동."""
        if self._player is not None:
            self._player.stop()
        self._is_loop_preview = False
        self.play_btn.setText("재생")

    def seek_seconds(self, seconds: float) -> None:
        """초 단위로 재생 위치를 이동한다."""
        if self._player is None:
            return
        ms = int(seconds * 1000)
        self._player.setPosition(ms)

    def get_current_position_seconds(self) -> float:
        """현재 재생 위치를 초 단위로 반환한다."""
        if self._player is None:
            return 0.0
        return self._player.position() / 1000.0

    def get_duration_seconds(self) -> float:
        """전체 미디어 길이를 초 단위로 반환한다."""
        if self.current_media_info and self.current_media_info.duration:
            return self.current_media_info.duration
        if self._player is None:
            return 0.0
        return self._player.duration() / 1000.0

    def play_range(self, start_sec: float, end_sec: float, loop: bool = False) -> None:
        """특정 구간을 재생한다."""
        if not self.current_file_path or end_sec <= start_sec:
            return
        self._loop_start = start_sec
        self._loop_end = end_sec
        self._is_loop_preview = loop
        self.seek_seconds(start_sec)
        self.player.play()

    def _on_player_position_changed(self, position_ms: int) -> None:
        current_sec = position_ms / 1000.0

        # Loop preview check
        if self._is_loop_preview and self._loop_end is not None:
            if current_sec >= self._loop_end:
                if self._loop_start is not None:
                    self.seek_seconds(self._loop_start)
                else:
                    self.pause()
                return

        if not self._is_slider_down:
            duration_ms = self.player.duration()
            if duration_ms > 0:
                slider_val = int((position_ms / duration_ms) * 1000)
                self.seek_slider.setValue(slider_val)
            self.time_label_current.setText(format_time(current_sec))

        self.position_changed.emit(current_sec)

    def _on_player_duration_changed(self, duration_ms: int) -> None:
        duration_sec = duration_ms / 1000.0
        self.time_label_total.setText(format_time(duration_sec))
        self.duration_changed.emit(duration_sec)

    def _on_playback_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self.play_btn.setText("일시정지")
        else:
            self.play_btn.setText("재생")

    def _on_slider_pressed(self) -> None:
        self._is_slider_down = True

    def _on_slider_moved(self, value: int) -> None:
        duration_ms = self._player.duration() if self._player is not None else 0
        if duration_ms > 0:
            target_ms = int((value / 1000.0) * duration_ms)
            self.time_label_current.setText(format_time(target_ms / 1000.0))

    def _on_slider_released(self) -> None:
        self._is_slider_down = False
        if self._player is None:
            return
        duration_ms = self._player.duration()
        if duration_ms > 0:
            target_ms = int((self.seek_slider.value() / 1000.0) * duration_ms)
            self._player.setPosition(target_ms)

    def _on_volume_changed(self, value: int) -> None:
        if self._audio_output is None:
            # 플레이어 생성 전 변경은 _ensure_player()에서 슬라이더 값으로 반영된다.
            return
        self._audio_output.setVolume(value / 100.0)
        if value > 0 and self.mute_btn.isChecked():
            self.mute_btn.setChecked(False)
            self._audio_output.setMuted(False)

    def _toggle_mute(self, checked: bool) -> None:
        if self._audio_output is not None:
            self._audio_output.setMuted(checked)
        self.mute_btn.setText("음소거 해제" if checked else "음소거")
