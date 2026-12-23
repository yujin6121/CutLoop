"""설정 화면 (Settings Page)."""

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from media_studio.config.settings_manager import SettingsManager
from media_studio.processors.ffmpeg_manager import FFmpegManager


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
        self._init_ui()
        self.load_settings_to_ui()

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(24, 24, 24, 24)
        main_layout.setSpacing(16)

        # Title
        title_label = QLabel("프로그램 설정")
        title_label.setObjectName("sectionTitle")
        main_layout.addWidget(title_label)

        desc_label = QLabel("미디어 저장 경로, 기본 포맷, FFmpeg 환경을 설정합니다.")
        desc_label.setObjectName("sectionDescription")
        main_layout.addWidget(desc_label)

        # Scroll Area for settings
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)

        scroll_widget = QWidget()
        scroll_layout = QVBoxLayout(scroll_widget)
        scroll_layout.setSpacing(16)

        # 1. 일반 설정 (테마, 저장 경로)
        general_group = QGroupBox("기본 설정")
        general_form = QFormLayout(general_group)
        general_form.setSpacing(12)

        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["Dark", "Light"])
        general_form.addRow("테마:", self.theme_combo)

        self.output_dir_edit = QLineEdit()
        self.output_dir_btn = QPushButton("폴더 선택")
        self.output_dir_btn.clicked.connect(self._browse_output_dir)
        output_dir_layout = QHBoxLayout()
        output_dir_layout.addWidget(self.output_dir_edit)
        output_dir_layout.addWidget(self.output_dir_btn)
        general_form.addRow("기본 저장 폴더:", output_dir_layout)

        self.max_tasks_spin = QSpinBox()
        self.max_tasks_spin.setRange(1, 4)
        general_form.addRow("최대 동시 작업 수:", self.max_tasks_spin)

        scroll_layout.addWidget(general_group)

        # 2. 미디어 기본값
        media_group = QGroupBox("미디어 기본 포맷 및 품질")
        media_form = QFormLayout(media_group)
        media_form.setSpacing(12)

        self.video_format_combo = QComboBox()
        self.video_format_combo.addItems(["mp4", "mkv", "webm"])
        media_form.addRow("기본 동영상 포맷:", self.video_format_combo)

        self.audio_format_combo = QComboBox()
        self.audio_format_combo.addItems(["mp3", "opus", "flac"])
        media_form.addRow("기본 오디오 포맷:", self.audio_format_combo)

        self.download_quality_combo = QComboBox()
        self.download_quality_combo.addItems(["best", "2160p", "1440p", "1080p", "720p", "480p", "360p"])
        media_form.addRow("기본 다운로드 화질:", self.download_quality_combo)

        self.image_format_combo = QComboBox()
        self.image_format_combo.addItems(["png", "jpg", "webp"])
        media_form.addRow("기본 이미지 포맷:", self.image_format_combo)

        # GIF Defaults
        self.gif_fps_spin = QSpinBox()
        self.gif_fps_spin.setRange(1, 60)
        media_form.addRow("기본 GIF FPS:", self.gif_fps_spin)

        self.gif_width_spin = QSpinBox()
        self.gif_width_spin.setRange(160, 3840)
        self.gif_width_spin.setSingleStep(10)
        media_form.addRow("기본 GIF 너비(px):", self.gif_width_spin)

        self.gif_height_spin = QSpinBox()
        self.gif_height_spin.setRange(120, 2160)
        self.gif_height_spin.setSingleStep(10)
        media_form.addRow("기본 GIF 높이(px):", self.gif_height_spin)

        self.gif_colors_combo = QComboBox()
        self.gif_colors_combo.addItems(["256", "128", "64", "32", "16"])
        media_form.addRow("기본 GIF 색상 수:", self.gif_colors_combo)

        scroll_layout.addWidget(media_group)

        # 3. 외부 도구 (FFmpeg & FFprobe)
        ffmpeg_group = QGroupBox("외부 도구 (FFmpeg / FFprobe)")
        ffmpeg_layout = QVBoxLayout(ffmpeg_group)
        ffmpeg_layout.setSpacing(12)

        ffmpeg_form = QFormLayout()
        ffmpeg_form.setSpacing(10)

        self.ffmpeg_path_edit = QLineEdit()
        self.ffmpeg_browse_btn = QPushButton("찾아보기")
        self.ffmpeg_browse_btn.clicked.connect(self._browse_ffmpeg)
        ffmpeg_row = QHBoxLayout()
        ffmpeg_row.addWidget(self.ffmpeg_path_edit)
        ffmpeg_row.addWidget(self.ffmpeg_browse_btn)
        ffmpeg_form.addRow("FFmpeg 실행 파일:", ffmpeg_row)

        self.ffprobe_path_edit = QLineEdit()
        self.ffprobe_browse_btn = QPushButton("찾아보기")
        self.ffprobe_browse_btn.clicked.connect(self._browse_ffprobe)
        ffprobe_row = QHBoxLayout()
        ffprobe_row.addWidget(self.ffprobe_path_edit)
        ffprobe_row.addWidget(self.ffprobe_browse_btn)
        ffmpeg_form.addRow("FFprobe 실행 파일:", ffprobe_row)

        ffmpeg_layout.addLayout(ffmpeg_form)

        # FFmpeg 탐색 상태 카드
        self.ffmpeg_status_label = QLabel()
        self.ffmpeg_status_label.setWordWrap(True)
        ffmpeg_layout.addWidget(self.ffmpeg_status_label)

        btn_detect_layout = QHBoxLayout()
        self.detect_btn = QPushButton("FFmpeg 자동 탐색 및 검사")
        self.detect_btn.clicked.connect(self.detect_ffmpeg)
        btn_detect_layout.addWidget(self.detect_btn)
        btn_detect_layout.addStretch()
        ffmpeg_layout.addLayout(btn_detect_layout)

        scroll_layout.addWidget(ffmpeg_group)

        # 4. 치지직 (CHZZK) 인증 쿠키
        chzzk_group = QGroupBox("치지직 (CHZZK) 인증")
        chzzk_layout = QVBoxLayout(chzzk_group)
        chzzk_layout.setSpacing(10)

        chzzk_desc = QLabel(
            "연령 제한 또는 멤버십 전용 치지직 VOD를 받을 때만 입력하세요. "
            "일반 다시보기와 클립은 쿠키 없이 다운로드할 수 있습니다."
        )
        chzzk_desc.setObjectName("sectionDescription")
        chzzk_desc.setWordWrap(True)
        chzzk_layout.addWidget(chzzk_desc)

        chzzk_form = QFormLayout()
        chzzk_form.setSpacing(10)

        self.chzzk_nid_aut_edit = QLineEdit()
        self.chzzk_nid_aut_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.chzzk_nid_aut_edit.setPlaceholderText("선택 사항 (NID_AUT 쿠키 값)")
        chzzk_form.addRow("NID_AUT:", self.chzzk_nid_aut_edit)

        self.chzzk_nid_ses_edit = QLineEdit()
        self.chzzk_nid_ses_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.chzzk_nid_ses_edit.setPlaceholderText("선택 사항 (NID_SES 쿠키 값)")
        chzzk_form.addRow("NID_SES:", self.chzzk_nid_ses_edit)

        chzzk_layout.addLayout(chzzk_form)
        scroll_layout.addWidget(chzzk_group)

        scroll_layout.addStretch()
        scroll_area.setWidget(scroll_widget)
        main_layout.addWidget(scroll_area)

        # Actions Row
        actions_layout = QHBoxLayout()
        self.reset_btn = QPushButton("기본값으로 복원")
        self.reset_btn.clicked.connect(self._reset_defaults)
        actions_layout.addWidget(self.reset_btn)

        actions_layout.addStretch()

        self.save_btn = QPushButton("설정 저장")
        self.save_btn.setProperty("primary", True)
        self.save_btn.clicked.connect(self.save_settings)
        actions_layout.addWidget(self.save_btn)

        main_layout.addLayout(actions_layout)

        # Initial detection info
        self.update_ffmpeg_status_ui()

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

        self.output_dir_edit.setText(str(settings.get("default_output_directory", "CutLoop")))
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
        }
        self.settings_manager.update(updates)

        # Update FFmpegManager paths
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
