"""설정 화면 (Settings Page).

일반, 미디어 기본값, 치지직 인증, 외부 도구(FFmpeg) 4개 탭으로 깔끔하게 분리해 관리한다.
"""

from pathlib import Path
import sys
import threading
from typing import Optional

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from media_studio import __version__
from media_studio.config.settings_manager import SettingsManager
from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.utils.path_utils import default_output_directory
from media_studio.utils.updater import (
    RELEASES_PAGE_URL,
    UpdateCheckResult,
    apply_windows_update,
    check_for_updates,
    default_update_download_dir,
    download_update,
    is_frozen_app,
    open_macos_dmg,
    versioned_download_filename,
)


class _UpdateCheckThread(QThread):
    """백그라운드에서 GitHub Releases 최신 버전을 확인하는 스레드."""

    result_ready = Signal(object)

    def run(self) -> None:
        result = check_for_updates(__version__)
        self.result_ready.emit(result)


class _UpdateDownloadThread(QThread):
    """백그라운드에서 업데이트 파일을 스트리밍 다운로드하는 스레드."""

    progress = Signal(int, int)  # (downloaded_bytes, total_bytes)
    finished_download = Signal(bool, str)  # (success, path_or_error)

    def __init__(self, result: UpdateCheckResult, dest_path: Path, parent=None) -> None:
        super().__init__(parent)
        self.result = result
        self.dest_path = dest_path
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            saved = download_update(
                self.result.asset_url,
                self.dest_path,
                checksum_url=self.result.checksum_url,
                asset_name=self.result.asset_name,
                progress_callback=lambda d, t: self.progress.emit(d, t),
                cancel_event=self._cancel_event,
            )
            self.finished_download.emit(True, str(saved))
        except Exception as exc:
            self.finished_download.emit(False, str(exc))


class SettingsPage(QWidget):
    """설정 관리 및 FFmpeg 환경 확인 페이지."""

    settings_updated = Signal(dict)

    def __init__(
        self,
        settings_manager: Optional[SettingsManager] = None,
        ffmpeg_manager: Optional[FFmpegManager] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.settings_manager = settings_manager or SettingsManager()
        self.ffmpeg_manager = ffmpeg_manager or FFmpegManager()
        self._update_thread: Optional[_UpdateCheckThread] = None
        self._update_download_thread: Optional[_UpdateDownloadThread] = None
        self._latest_update_result: Optional[UpdateCheckResult] = None
        self._latest_release_url: str = RELEASES_PAGE_URL
        self._init_ui()
        self.load_settings_to_ui()

    def _wrap_tab_scroll(self, content: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(content)
        return scroll

    @staticmethod
    def _configure_form(form: QFormLayout) -> None:
        """macOS 기본 중앙 정렬 여백을 없애고 왼쪽 정렬 + 확장 폭으로 맞춘다."""
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)

    @staticmethod
    def _field_with_hint(control: QWidget | QHBoxLayout, hint_text: str = "") -> tuple[QWidget, QLabel]:
        """입력 위젯 바로 아래에 설명 라벨을 붙여 겹침 없이 정돈한다."""
        box = QWidget()
        box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        box_layout = QVBoxLayout(box)
        box_layout.setContentsMargins(0, 0, 0, 2)
        box_layout.setSpacing(6)
        if isinstance(control, QHBoxLayout):
            box_layout.addLayout(control)
        else:
            box_layout.addWidget(control)
        hint = QLabel(hint_text)
        hint.setObjectName("fieldHint")
        hint.setWordWrap(True)
        hint.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        hint.setMinimumHeight(hint.fontMetrics().height() + 4)
        box_layout.addWidget(hint)
        return box, hint

    def _build_general_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        appearance_group = QGroupBox("화면 및 작업")
        appearance_form = QFormLayout(appearance_group)
        self._configure_form(appearance_form)

        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["Dark", "Light"])
        theme_box, _ = self._field_with_hint(
            self.theme_combo, "Dark는 어두운 배경으로 눈이 편하고, Light는 밝은 배경입니다."
        )
        appearance_form.addRow("테마", theme_box)

        self.max_tasks_spin = QSpinBox()
        self.max_tasks_spin.setRange(1, 4)
        self.max_tasks_spin.setMinimumHeight(34)
        self.max_tasks_spin.setFixedWidth(84)
        tasks_row = QHBoxLayout()
        tasks_row.setContentsMargins(0, 0, 0, 0)
        tasks_row.setSpacing(6)
        tasks_row.addWidget(self.max_tasks_spin)
        tasks_row.addWidget(QLabel("개"))
        tasks_row.addStretch()
        tasks_box, _ = self._field_with_hint(
            tasks_row, "한 번에 동시에 변환·다운로드할 개수입니다. 보통 1~2개가 안정적입니다."
        )
        appearance_form.addRow("최대 동시 작업", tasks_box)

        self.enable_notifications_check = QCheckBox("작업 완료 시 OS 데스크톱 알림 표시")
        notif_box, _ = self._field_with_hint(
            self.enable_notifications_check,
            "긴 다운로드나 변환이 백그라운드에서 끝나면 시스템 알림으로 알려줍니다.",
        )
        appearance_form.addRow("완료 알림", notif_box)

        layout.addWidget(appearance_group)

        storage_group = QGroupBox("저장 위치")
        storage_form = QFormLayout(storage_group)
        self._configure_form(storage_form)

        output_dir_layout = QHBoxLayout()
        output_dir_layout.setSpacing(8)
        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setPlaceholderText("기본 저장 폴더 경로")
        self.output_dir_btn = QPushButton("폴더 선택")
        self.output_dir_btn.clicked.connect(self._browse_output_dir)
        output_dir_layout.addWidget(self.output_dir_edit, stretch=1)
        output_dir_layout.addWidget(self.output_dir_btn)

        storage_box, _ = self._field_with_hint(
            output_dir_layout, "다운로드 및 변환 결과 파일이 기본적으로 저장되는 폴더입니다."
        )
        storage_form.addRow("기본 저장 폴더", storage_box)

        layout.addWidget(storage_group)

        update_group = QGroupBox("앱 정보 및 업데이트")
        update_form = QFormLayout(update_group)
        self._configure_form(update_form)

        self.app_version_label = QLabel(f"CutLoop v{__version__}")
        update_form.addRow("현재 버전", self.app_version_label)

        update_btn_row = QHBoxLayout()
        update_btn_row.setSpacing(8)
        self.check_update_btn = QPushButton("업데이트 확인")
        self.check_update_btn.clicked.connect(self.check_for_app_updates)
        self.download_update_btn = QPushButton("다운로드 및 업데이트")
        self.download_update_btn.setProperty("primary", True)
        self.download_update_btn.clicked.connect(self.start_update_download)
        self.download_update_btn.setVisible(False)
        self.cancel_update_btn = QPushButton("다운로드 취소")
        self.cancel_update_btn.clicked.connect(self.cancel_update_download)
        self.cancel_update_btn.setVisible(False)
        self.open_release_btn = QPushButton("릴리스 페이지 열기")
        self.open_release_btn.clicked.connect(self._open_release_page)
        self.open_release_btn.setVisible(False)
        self.release_notes_btn = QPushButton("변경 사항 보기")
        self.release_notes_btn.clicked.connect(self._show_release_notes)
        self.release_notes_btn.setVisible(False)
        update_btn_row.addWidget(self.check_update_btn)
        update_btn_row.addWidget(self.download_update_btn)
        update_btn_row.addWidget(self.cancel_update_btn)
        update_btn_row.addWidget(self.release_notes_btn)
        update_btn_row.addWidget(self.open_release_btn)
        update_btn_row.addStretch()

        update_box, self.update_status_label = self._field_with_hint(
            update_btn_row,
            "GitHub Releases에서 새 버전이 있는지 확인합니다.",
        )
        self.update_progress_bar = QProgressBar()
        self.update_progress_bar.setRange(0, 100)
        self.update_progress_bar.setVisible(False)
        if update_box.layout() is not None:
            update_box.layout().addWidget(self.update_progress_bar)
        update_form.addRow("업데이트", update_box)

        self.auto_check_updates_check = QCheckBox("시작 시 업데이트 자동 확인 (24시간 주기)")
        update_form.addRow("자동 확인", self.auto_check_updates_check)

        self.block_updates_check = QCheckBox("업데이트 차단 (자동·수동 확인 및 다운로드 비활성화)")
        self.block_updates_check.toggled.connect(self._apply_update_block_state)
        update_form.addRow("업데이트 차단", self.block_updates_check)

        layout.addWidget(update_group)
        layout.addStretch()
        return self._wrap_tab_scroll(tab)

    def _build_media_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        format_group = QGroupBox("출력 및 다운로드 기본값")
        format_form = QFormLayout(format_group)
        self._configure_form(format_form)

        self.video_format_combo = QComboBox()
        self.video_format_combo.addItems(["mp4", "mkv", "webm"])
        self.video_format_combo.currentTextChanged.connect(self._update_media_hints)
        video_box, self.video_format_hint = self._field_with_hint(self.video_format_combo)
        format_form.addRow("동영상 포맷", video_box)

        self.audio_format_combo = QComboBox()
        self.audio_format_combo.addItems(["mp3", "opus", "flac"])
        self.audio_format_combo.currentTextChanged.connect(self._update_media_hints)
        audio_box, self.audio_format_hint = self._field_with_hint(self.audio_format_combo)
        format_form.addRow("오디오 포맷", audio_box)

        self.download_quality_combo = QComboBox()
        self.download_quality_combo.addItems(["best", "2160p", "1440p", "1080p", "720p", "480p", "360p"])
        self.download_quality_combo.currentTextChanged.connect(self._update_media_hints)
        quality_box, self.download_quality_hint = self._field_with_hint(self.download_quality_combo)
        format_form.addRow("다운로드 화질", quality_box)

        self.image_format_combo = QComboBox()
        self.image_format_combo.addItems(["png", "jpg", "webp"])
        self.image_format_combo.currentTextChanged.connect(self._update_media_hints)
        image_box, self.image_format_hint = self._field_with_hint(self.image_format_combo)
        format_form.addRow("이미지 포맷", image_box)

        self.hw_accel_combo = QComboBox()
        self.hw_accel_combo.addItem("자동 (GPU 권장 · 실패 시 CPU)", "auto")
        self.hw_accel_combo.addItem("끄기 (CPU만 사용)", "off")
        hw_box, self.hw_accel_hint = self._field_with_hint(
            self.hw_accel_combo,
            "MP4 H.264/H.265 변환 시 NVENC / QSV / AMF / VideoToolbox를 자동 감지해 사용합니다.",
        )
        format_form.addRow("하드웨어 가속", hw_box)

        layout.addWidget(format_group)

        gif_group = QGroupBox("GIF 기본값")
        gif_form = QFormLayout(gif_group)
        self._configure_form(gif_form)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        gif_presets = [
            ("고화질", 15, 1280, 720, "256"),
            ("표준 (권장)", 15, 640, 360, "256"),
            ("저용량 공유", 10, 480, 270, "128"),
            ("최소 용량", 8, 320, 180, "64"),
        ]
        for label, fps, w, h, colors in gif_presets:
            btn = QPushButton(label)
            btn.setToolTip(f"{w}×{h}, {fps} FPS, {colors}색으로 자동 설정")
            btn.clicked.connect(
                lambda checked=False, f=fps, width=w, height=h, c=colors: self._apply_gif_preset(
                    f, width, height, c
                )
            )
            preset_row.addWidget(btn)
        preset_row.addStretch()
        preset_box, _ = self._field_with_hint(
            preset_row, "버튼을 누르면 아래 GIF 수치가 한 번에 채워집니다. 직접 미세 조정도 가능합니다."
        )
        gif_form.addRow("간편 프리셋", preset_box)

        gif_top_row = QHBoxLayout()
        gif_top_row.setSpacing(6)
        self.gif_fps_spin = QSpinBox()
        self.gif_fps_spin.setRange(1, 60)
        self.gif_fps_spin.setMinimumHeight(34)
        self.gif_fps_spin.setFixedWidth(78)
        self.gif_width_spin = QSpinBox()
        self.gif_width_spin.setRange(160, 3840)
        self.gif_width_spin.setSingleStep(10)
        self.gif_width_spin.setMinimumHeight(34)
        self.gif_width_spin.setFixedWidth(90)
        self.gif_height_spin = QSpinBox()
        self.gif_height_spin.setRange(120, 2160)
        self.gif_height_spin.setSingleStep(10)
        self.gif_height_spin.setMinimumHeight(34)
        self.gif_height_spin.setFixedWidth(90)
        gif_top_row.addWidget(self.gif_fps_spin)
        gif_top_row.addWidget(QLabel("FPS"))
        gif_top_row.addSpacing(12)
        gif_top_row.addWidget(self.gif_width_spin)
        gif_top_row.addWidget(QLabel("×"))
        gif_top_row.addWidget(self.gif_height_spin)
        gif_top_row.addWidget(QLabel("px"))
        gif_top_row.addStretch()

        gif_size_box, _ = self._field_with_hint(
            gif_top_row, "FPS가 높거나 크기가 클수록 부드럽고 선명하지만 파일 용량이 커집니다."
        )
        gif_form.addRow("FPS / 크기", gif_size_box)

        self.gif_colors_combo = QComboBox()
        self.gif_colors_combo.addItems(["256", "128", "64", "32", "16"])
        gif_colors_box, _ = self._field_with_hint(
            self.gif_colors_combo, "256은 가장 선명하고, 64~128은 화질을 유지하면서 용량을 줄입니다."
        )
        gif_form.addRow("색상 수", gif_colors_box)

        self._update_media_hints()
        layout.addWidget(gif_group)
        layout.addStretch()
        return self._wrap_tab_scroll(tab)

    def _build_chzzk_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        chzzk_group = QGroupBox("치지직 (CHZZK) 쿠키 인증")
        chzzk_layout = QVBoxLayout(chzzk_group)
        chzzk_layout.setSpacing(10)

        chzzk_desc = QLabel(
            "연령 제한 또는 멤버십 전용 치지직 다시보기(VOD)를 받을 때만 입력하세요. "
            "일반 다시보기와 클립은 쿠키 없이 다운로드할 수 있습니다."
        )
        chzzk_desc.setObjectName("sectionDescription")
        chzzk_desc.setWordWrap(True)
        chzzk_layout.addWidget(chzzk_desc)

        chzzk_form = QFormLayout()
        self._configure_form(chzzk_form)

        self.chzzk_nid_aut_edit = QLineEdit()
        self.chzzk_nid_aut_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.chzzk_nid_aut_edit.setPlaceholderText("선택 사항 (NID_AUT 쿠키 값)")
        chzzk_form.addRow("NID_AUT", self.chzzk_nid_aut_edit)

        self.chzzk_nid_ses_edit = QLineEdit()
        self.chzzk_nid_ses_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.chzzk_nid_ses_edit.setPlaceholderText("선택 사항 (NID_SES 쿠키 값)")
        chzzk_form.addRow("NID_SES", self.chzzk_nid_ses_edit)

        chzzk_layout.addLayout(chzzk_form)

        guide_label = QLabel(
            "• 쿠키는 로컬 설정 파일(~/.cutloop/settings.json)에만 저장되며, "
            "HTTPS 검증을 통과한 치지직 API 요청에만 전송됩니다.\n"
            "• 브라우저 개발자 도구(F12) → Application → Cookies → chzzk.naver.com 에서 "
            "NID_AUT / NID_SES 값을 확인할 수 있습니다."
        )
        guide_label.setObjectName("fieldHint")
        guide_label.setWordWrap(True)
        chzzk_layout.addWidget(guide_label)

        clear_row = QHBoxLayout()
        clear_row.addStretch()
        self.clear_chzzk_btn = QPushButton("쿠키 비우기")
        self.clear_chzzk_btn.clicked.connect(self._clear_chzzk_cookies)
        clear_row.addWidget(self.clear_chzzk_btn)
        chzzk_layout.addLayout(clear_row)

        layout.addWidget(chzzk_group)
        layout.addStretch()
        return self._wrap_tab_scroll(tab)

    def _build_ffmpeg_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        ffmpeg_group = QGroupBox("FFmpeg / FFprobe 경로")
        ffmpeg_layout = QVBoxLayout(ffmpeg_group)
        ffmpeg_layout.setSpacing(10)

        ffmpeg_intro = QLabel(
            "영상·오디오·GIF 변환을 처리하는 엔진입니다. 아래에 초록색 ✔ 표시가 보이면 "
            "별도로 설정하지 않아도 바로 사용할 수 있습니다."
        )
        ffmpeg_intro.setObjectName("sectionDescription")
        ffmpeg_intro.setWordWrap(True)
        ffmpeg_layout.addWidget(ffmpeg_intro)

        ffmpeg_form = QFormLayout()
        self._configure_form(ffmpeg_form)

        self.ffmpeg_path_edit = QLineEdit()
        self.ffmpeg_path_edit.setPlaceholderText("비워 두면 자동 탐색")
        self.ffmpeg_browse_btn = QPushButton("찾아보기")
        self.ffmpeg_browse_btn.clicked.connect(self._browse_ffmpeg)
        ffmpeg_row = QHBoxLayout()
        ffmpeg_row.setSpacing(8)
        ffmpeg_row.addWidget(self.ffmpeg_path_edit, stretch=1)
        ffmpeg_row.addWidget(self.ffmpeg_browse_btn)
        ffmpeg_form.addRow("FFmpeg", ffmpeg_row)

        self.ffprobe_path_edit = QLineEdit()
        self.ffprobe_path_edit.setPlaceholderText("비워 두면 자동 탐색")
        self.ffprobe_browse_btn = QPushButton("찾아보기")
        self.ffprobe_browse_btn.clicked.connect(self._browse_ffprobe)
        ffprobe_row = QHBoxLayout()
        ffprobe_row.setSpacing(8)
        ffprobe_row.addWidget(self.ffprobe_path_edit, stretch=1)
        ffprobe_row.addWidget(self.ffprobe_browse_btn)
        ffmpeg_form.addRow("FFprobe", ffprobe_row)

        ffmpeg_layout.addLayout(ffmpeg_form)

        status_frame = QFrame()
        status_frame.setObjectName("previewInfoFrame")
        status_layout = QVBoxLayout(status_frame)
        status_layout.setContentsMargins(12, 10, 12, 10)
        self.ffmpeg_status_label = QLabel()
        self.ffmpeg_status_label.setWordWrap(True)
        status_layout.addWidget(self.ffmpeg_status_label)
        ffmpeg_layout.addWidget(status_frame)

        btn_detect_layout = QHBoxLayout()
        self.detect_btn = QPushButton("자동 탐색 및 검사")
        self.detect_btn.clicked.connect(self.detect_ffmpeg)
        btn_detect_layout.addWidget(self.detect_btn)
        btn_detect_layout.addStretch()
        ffmpeg_layout.addLayout(btn_detect_layout)

        layout.addWidget(ffmpeg_group)

        automation_group = QGroupBox("AI / 자동화 연동 (CLI · MCP)")
        automation_layout = QVBoxLayout(automation_group)
        automation_layout.setSpacing(8)

        automation_desc = QLabel(
            "터미널 명령(CLI)이나 AI 에이전트(MCP 서버)에서 CutLoop 기능을 호출할지 선택합니다. "
            "체크를 해제하고 저장하면 외부 호출이 즉시 차단됩니다."
        )
        automation_desc.setObjectName("sectionDescription")
        automation_desc.setWordWrap(True)
        automation_layout.addWidget(automation_desc)

        self.enable_cli_check = QCheckBox("CLI 실행 허용 (python -m media_studio.cli)")
        automation_layout.addWidget(self.enable_cli_check)

        self.enable_mcp_check = QCheckBox("MCP 서버 실행 허용 (python -m media_studio.mcp_server)")
        automation_layout.addWidget(self.enable_mcp_check)

        layout.addWidget(automation_group)
        layout.addStretch()
        return self._wrap_tab_scroll(tab)

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 18, 20, 16)
        main_layout.setSpacing(10)

        header_row = QHBoxLayout()
        title_label = QLabel("프로그램 설정")
        title_label.setObjectName("sectionTitle")
        header_row.addWidget(title_label)
        header_row.addStretch()
        main_layout.addLayout(header_row)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_general_tab(), "일반")
        self.tabs.addTab(self._build_media_tab(), "미디어 기본값")
        self.tabs.addTab(self._build_chzzk_tab(), "치지직 인증")
        self.tabs.addTab(self._build_ffmpeg_tab(), "외부 도구")
        main_layout.addWidget(self.tabs, stretch=1)

        actions_layout = QHBoxLayout()
        actions_layout.setContentsMargins(0, 4, 0, 0)
        self.reset_btn = QPushButton("기본값으로 복원")
        self.reset_btn.clicked.connect(self._reset_defaults)
        actions_layout.addWidget(self.reset_btn)

        actions_layout.addStretch()

        self.save_btn = QPushButton("설정 저장")
        self.save_btn.setProperty("primary", True)
        self.save_btn.setMinimumWidth(120)
        self.save_btn.setFixedHeight(36)
        self.save_btn.clicked.connect(self.save_settings)
        actions_layout.addWidget(self.save_btn)

        main_layout.addLayout(actions_layout)
        self.update_ffmpeg_status_ui()

    def _update_media_hints(self) -> None:
        video_hints = {
            "mp4": "어디서나 재생되는 가장 무난한 형식 (권장 · 카카오톡/유튜브/스마트폰 호환)",
            "mkv": "자막·고화질 영상 보관에 좋은 형식 (PC 플레이어 추천)",
            "webm": "웹·디스코드 공유에 유리한 저용량 형식",
        }
        audio_hints = {
            "mp3": "모든 기기에서 재생되는 가장 범용적인 음악 형식 (권장)",
            "opus": "용량이 작고 음질이 좋은 최신 형식 (웹·디스코드 추천)",
            "flac": "음질 손실이 없는 무손실 원본 형식 (파일 용량이 큼)",
        }
        quality_hints = {
            "best": "영상에서 제공하는 가장 높은 화질로 자동 저장 (권장)",
            "2160p": "4K 초고화질 — 매우 선명하지만 파일 용량이 큽니다",
            "1440p": "QHD 고화질 — 큰 모니터에서 보기 좋습니다",
            "1080p": "Full HD 표준 고화질 — 화질과 용량의 균형이 가장 좋습니다",
            "720p": "HD 일반 화질 — 용량을 아끼면서 무난하게 감상할 수 있습니다",
            "480p": "SD 저용량 화질 — 빠른 저장·공유용",
            "360p": "최소 용량 화질 — 데이터/저장공간 절약용",
        }
        image_hints = {
            "png": "깨짐 없이 선명한 무손실 이미지 (권장 · 글자/캡처에 좋음)",
            "jpg": "파일 용량이 작아 공유하기 좋은 사진 형식",
            "webp": "선명하면서도 용량이 작은 최신 웹 이미지 형식",
        }
        self.video_format_hint.setText(video_hints.get(self.video_format_combo.currentText(), ""))
        self.audio_format_hint.setText(audio_hints.get(self.audio_format_combo.currentText(), ""))
        self.download_quality_hint.setText(quality_hints.get(self.download_quality_combo.currentText(), ""))
        self.image_format_hint.setText(image_hints.get(self.image_format_combo.currentText(), ""))

    def _apply_gif_preset(self, fps: int, width: int, height: int, colors: str) -> None:
        self.gif_fps_spin.setValue(fps)
        self.gif_width_spin.setValue(width)
        self.gif_height_spin.setValue(height)
        idx = self.gif_colors_combo.findText(colors)
        if idx >= 0:
            self.gif_colors_combo.setCurrentIndex(idx)

    def _clear_chzzk_cookies(self) -> None:
        self.chzzk_nid_aut_edit.clear()
        self.chzzk_nid_ses_edit.clear()

    def _apply_update_block_state(self, blocked: bool) -> None:
        self.check_update_btn.setEnabled(not blocked)
        self.auto_check_updates_check.setEnabled(not blocked)
        if blocked:
            self.cancel_update_download()
            self.download_update_btn.setVisible(False)
            self.open_release_btn.setVisible(False)
            self.release_notes_btn.setVisible(False)
            self.update_status_label.setText("업데이트가 차단되어 있습니다.")
        elif not (self._update_thread is not None and self._update_thread.isRunning()):
            if self.update_status_label.text() == "업데이트가 차단되어 있습니다.":
                self.update_status_label.setText("GitHub Releases에서 새 버전이 있는지 확인합니다.")

    def check_for_app_updates(self) -> None:
        """GitHub Releases에서 최신 버전을 비동기로 확인한다."""
        if self.block_updates_check.isChecked():
            self.update_status_label.setText("업데이트가 차단되어 있습니다.")
            return
        if self._update_thread is not None and self._update_thread.isRunning():
            return
        if self._update_download_thread is not None and self._update_download_thread.isRunning():
            return
        self.check_update_btn.setEnabled(False)
        self.check_update_btn.setText("확인 중...")
        self.download_update_btn.setVisible(False)
        self.open_release_btn.setVisible(False)
        self.update_status_label.setText("최신 버전을 확인하고 있습니다...")

        self._update_thread = _UpdateCheckThread(self)
        self._update_thread.result_ready.connect(self._on_update_check_finished)
        self._update_thread.start()

    def _on_update_check_finished(self, result: UpdateCheckResult) -> None:
        self.check_update_btn.setEnabled(True)
        self.check_update_btn.setText("업데이트 확인")
        self._latest_update_result = result
        self._latest_release_url = result.release_url or RELEASES_PAGE_URL
        self.update_status_label.setText(result.message)
        has_update = result.status == "update_available"
        self.open_release_btn.setVisible(has_update)
        self.release_notes_btn.setVisible(bool(result.release_notes))
        self.download_update_btn.setVisible(has_update and bool(result.asset_url))

    def _show_release_notes(self) -> None:
        result = self._latest_update_result
        if not result or not result.release_notes:
            return
        version_label = f"v{result.latest_version}" if result.latest_version else "최신 버전"
        QMessageBox.information(
            self,
            f"변경 사항 ({version_label})",
            result.release_notes,
        )

    def start_update_download(self) -> None:
        """감지된 최신 버전 설치 파일을 앱 내에서 다운로드한다."""
        if self.block_updates_check.isChecked():
            self.update_status_label.setText("업데이트가 차단되어 있습니다.")
            return
        result = self._latest_update_result
        if not result or not result.asset_url:
            return
        if self._update_download_thread is not None and self._update_download_thread.isRunning():
            return

        download_dir = default_update_download_dir()
        filename = versioned_download_filename(result.asset_name, result.latest_version)
        dest_path = download_dir / filename

        self.check_update_btn.setEnabled(False)
        self.download_update_btn.setVisible(False)
        self.cancel_update_btn.setVisible(True)
        self.update_progress_bar.setRange(0, 100)
        self.update_progress_bar.setValue(0)
        self.update_progress_bar.setVisible(True)
        self.update_status_label.setText(f"{filename} 다운로드 중...")

        self._update_download_thread = _UpdateDownloadThread(result, dest_path, self)
        self._update_download_thread.progress.connect(self._on_update_download_progress)
        self._update_download_thread.finished_download.connect(self._on_update_download_finished)
        self._update_download_thread.start()

    def cancel_update_download(self) -> None:
        if self._update_download_thread is not None and self._update_download_thread.isRunning():
            self._update_download_thread.cancel()
            self.cancel_update_btn.setEnabled(False)
            self.update_status_label.setText("다운로드 취소 중...")

    def shutdown_update_threads(self, wait_ms: int = 2000) -> None:
        """앱 종료 시 실행 중인 업데이트 확인·다운로드 스레드를 안전하게 정리한다."""
        if self._update_download_thread is not None and self._update_download_thread.isRunning():
            self._update_download_thread.cancel()
            self._update_download_thread.wait(wait_ms)
        if self._update_thread is not None and self._update_thread.isRunning():
            self._update_thread.wait(wait_ms)

    def closeEvent(self, event) -> None:
        self.shutdown_update_threads()
        super().closeEvent(event)

    def _on_update_download_progress(self, downloaded: int, total: int) -> None:
        if total > 0:
            self.update_progress_bar.setRange(0, 100)
            pct = min(100, int(downloaded * 100 / total))
            self.update_progress_bar.setValue(pct)
            self.update_status_label.setText(
                f"다운로드 중... {downloaded / (1024 * 1024):.1f}MB / {total / (1024 * 1024):.1f}MB ({pct}%)"
            )
        else:
            self.update_progress_bar.setRange(0, 0)
            self.update_status_label.setText(
                f"다운로드 중... {downloaded / (1024 * 1024):.1f}MB"
            )

    def _on_update_download_finished(self, success: bool, path_or_error: str) -> None:
        self.check_update_btn.setEnabled(True)
        self.cancel_update_btn.setVisible(False)
        self.cancel_update_btn.setEnabled(True)
        self.update_progress_bar.setVisible(False)

        if not success:
            self.update_status_label.setText(f"업데이트 실패: {path_or_error}")
            has_asset = bool(self._latest_update_result and self._latest_update_result.asset_url)
            self.download_update_btn.setVisible(has_asset)
            return

        downloaded_path = Path(path_or_error)
        self.update_status_label.setText(f"다운로드 완료: {downloaded_path.name}")

        if sys.platform == "win32" and is_frozen_app():
            reply = QMessageBox.question(
                self,
                "업데이트 설치",
                f"{downloaded_path.name} 다운로드가 완료되었습니다.\n"
                "지금 앱을 종료하고 새 버전으로 자동 업데이트할까요?",
            )
            if reply == QMessageBox.StandardButton.Yes:
                try:
                    apply_windows_update(downloaded_path)
                    app = QApplication.instance()
                    if app is not None:
                        app.quit()
                except Exception as exc:
                    QMessageBox.warning(self, "업데이트 오류", f"자동 업데이트 실행 실패: {exc}")
        elif sys.platform == "darwin" and downloaded_path.suffix.lower() == ".dmg":
            open_macos_dmg(downloaded_path)
            QMessageBox.information(
                self,
                "업데이트 준비 완료",
                "새 버전 DMG 파일을 열었습니다.\n"
                "앱을 종료한 뒤 CutLoop 아이콘을 Applications 폴더로 드래그해 교체하세요.",
            )
        else:
            QMessageBox.information(
                self,
                "업데이트 다운로드 완료",
                f"파일이 저장되었습니다:\n{downloaded_path}",
            )

    def _open_release_page(self) -> None:
        QDesktopServices.openUrl(QUrl(self._latest_release_url))

    def _browse_output_dir(self) -> None:
        dir_path = QFileDialog.getExistingDirectory(
            self, "기본 저장 폴더 선택", self.output_dir_edit.text() or str(Path.home())
        )
        if dir_path:
            self.output_dir_edit.setText(dir_path)

    def _browse_ffmpeg(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(self, "FFmpeg 실행 파일 선택")
        if file_path:
            self.ffmpeg_path_edit.setText(file_path)
            self.detect_ffmpeg()

    def _browse_ffprobe(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(self, "FFprobe 실행 파일 선택")
        if file_path:
            self.ffprobe_path_edit.setText(file_path)
            self.detect_ffmpeg()

    def detect_ffmpeg(self) -> None:
        custom_ffmpeg = self.ffmpeg_path_edit.text().strip() or None
        custom_ffprobe = self.ffprobe_path_edit.text().strip() or None
        self.ffmpeg_manager.detect(custom_ffmpeg, custom_ffprobe)
        self.update_ffmpeg_status_ui()

    def update_ffmpeg_status_ui(self) -> None:
        info = self.ffmpeg_manager.get_info()
        ffmpeg_path = info.get("ffmpeg_path") or "찾을 수 없음"
        ffmpeg_ver = info.get("ffmpeg_version") or ()
        ffprobe_path = info.get("ffprobe_path") or "찾을 수 없음"
        ffprobe_ver = info.get("ffprobe_version") or ()

        ver_str = ".".join(str(x) for x in ffmpeg_ver) if ffmpeg_ver else "알 수 없음"
        probe_ver_str = ".".join(str(x) for x in ffprobe_ver) if ffprobe_ver else "알 수 없음"

        ready = self.ffmpeg_manager.check_requirements()
        if ready:
            status_text = (
                f"<span style='color: #34d399; font-weight: bold;'>✔ FFmpeg 및 FFprobe 사용 가능</span><br>"
                f"• FFmpeg: {ffmpeg_path} (버전 {ver_str})<br>"
                f"• FFprobe: {ffprobe_path} (버전 {probe_ver_str})"
            )
        else:
            status_text = (
                f"<span style='color: #f87171; font-weight: bold;'>✖ FFmpeg 또는 FFprobe를 찾을 수 없습니다.</span><br>"
                f"미디어 변환 및 정보 조회를 위해 FFmpeg를 설치하거나 직접 경로를 지정해주세요.<br>"
                f"• FFmpeg: {ffmpeg_path}<br>"
                f"• FFprobe: {ffprobe_path}"
            )
        self.ffmpeg_status_label.setText(status_text)

    def load_settings_to_ui(self) -> None:
        settings = self.settings_manager.get_all()

        theme = str(settings.get("theme", "dark")).capitalize()
        idx = self.theme_combo.findText(theme)
        if idx >= 0:
            self.theme_combo.setCurrentIndex(idx)

        self.output_dir_edit.setText(
            str(settings.get("default_output_directory", str(default_output_directory())))
        )
        self.max_tasks_spin.setValue(int(settings.get("max_concurrent_tasks", 1)))

        v_fmt = str(settings.get("default_video_format", "mp4"))
        idx = self.video_format_combo.findText(v_fmt)
        if idx >= 0:
            self.video_format_combo.setCurrentIndex(idx)

        a_fmt = str(settings.get("default_audio_format", "mp3"))
        idx = self.audio_format_combo.findText(a_fmt)
        if idx >= 0:
            self.audio_format_combo.setCurrentIndex(idx)

        d_q = str(settings.get("download_quality", "best"))
        idx = self.download_quality_combo.findText(d_q)
        if idx >= 0:
            self.download_quality_combo.setCurrentIndex(idx)

        i_fmt = str(settings.get("default_image_format", "png"))
        idx = self.image_format_combo.findText(i_fmt)
        if idx >= 0:
            self.image_format_combo.setCurrentIndex(idx)

        self.gif_fps_spin.setValue(int(settings.get("default_gif_fps", 15)))
        self.gif_width_spin.setValue(int(settings.get("default_gif_width", 640)))
        self.gif_height_spin.setValue(int(settings.get("default_gif_height", 360)))

        g_colors = str(settings.get("default_gif_colors", 256))
        idx = self.gif_colors_combo.findText(g_colors)
        if idx >= 0:
            self.gif_colors_combo.setCurrentIndex(idx)

        self.ffmpeg_path_edit.setText(str(settings.get("ffmpeg_path", "")))
        self.ffprobe_path_edit.setText(str(settings.get("ffprobe_path", "")))
        self.chzzk_nid_aut_edit.setText(str(settings.get("chzzk_nid_aut", "")))
        self.chzzk_nid_ses_edit.setText(str(settings.get("chzzk_nid_ses", "")))
        self.enable_notifications_check.setChecked(bool(settings.get("enable_notifications", True)))
        self.auto_check_updates_check.setChecked(bool(settings.get("auto_check_updates", True)))
        self.block_updates_check.setChecked(bool(settings.get("block_updates", False)))
        self._apply_update_block_state(self.block_updates_check.isChecked())
        hw_mode = str(settings.get("hardware_acceleration", "auto")).lower()
        hw_idx = self.hw_accel_combo.findData("off" if hw_mode in ("off", "false", "0", "none", "cpu") else "auto")
        if hw_idx >= 0:
            self.hw_accel_combo.setCurrentIndex(hw_idx)
        self.enable_cli_check.setChecked(bool(settings.get("enable_cli", True)))
        self.enable_mcp_check.setChecked(bool(settings.get("enable_mcp", True)))
        self._update_media_hints()

    def save_settings(self, show_dialog: bool = True) -> None:
        updates = {
            "theme": self.theme_combo.currentText().lower(),
            "default_output_directory": self.output_dir_edit.text().strip(),
            "max_concurrent_tasks": self.max_tasks_spin.value(),
            "default_video_format": self.video_format_combo.currentText(),
            "default_audio_format": self.audio_format_combo.currentText(),
            "download_quality": self.download_quality_combo.currentText(),
            "default_image_format": self.image_format_combo.currentText(),
            "default_gif_fps": self.gif_fps_spin.value(),
            "default_gif_width": self.gif_width_spin.value(),
            "default_gif_height": self.gif_height_spin.value(),
            "default_gif_colors": int(self.gif_colors_combo.currentText()),
            "ffmpeg_path": self.ffmpeg_path_edit.text().strip(),
            "ffprobe_path": self.ffprobe_path_edit.text().strip(),
            "chzzk_nid_aut": self.chzzk_nid_aut_edit.text().strip(),
            "chzzk_nid_ses": self.chzzk_nid_ses_edit.text().strip(),
            "enable_notifications": self.enable_notifications_check.isChecked(),
            "auto_check_updates": self.auto_check_updates_check.isChecked(),
            "block_updates": self.block_updates_check.isChecked(),
            "hardware_acceleration": self.hw_accel_combo.currentData() or "auto",
            "enable_cli": self.enable_cli_check.isChecked(),
            "enable_mcp": self.enable_mcp_check.isChecked(),
        }
        self.settings_manager.update(updates)

        self.ffmpeg_manager.detect(
            updates["ffmpeg_path"] or None,
            updates["ffprobe_path"] or None,
        )
        self.update_ffmpeg_status_ui()
        self.settings_updated.emit(updates)

        if show_dialog:
            QMessageBox.information(self, "설정 저장", "설정이 성공적으로 저장되었습니다.")

    def _reset_defaults(self) -> None:
        reply = QMessageBox.question(
            self,
            "설정 초기화",
            "모든 설정을 기본값으로 되돌리시겠습니까?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.settings_manager.reset_to_defaults()
            self.load_settings_to_ui()
            self.detect_ffmpeg()
            self.settings_updated.emit(self.settings_manager.get_all())
