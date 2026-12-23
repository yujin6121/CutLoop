"""설정 화면 (Settings Page).

일반, 미디어 기본값, 치지직 인증, 외부 도구(FFmpeg) 4개 탭으로 깔끔하게 분리해 관리한다.
"""

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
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

    def _wrap_tab_scroll(self, content: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(content)
        return scroll

    def _build_general_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)

        appearance_group = QGroupBox("화면 및 작업")
        appearance_form = QFormLayout(appearance_group)
        appearance_form.setSpacing(12)

        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["Dark", "Light"])
        appearance_form.addRow("테마:", self.theme_combo)
        theme_hint = QLabel("Dark는 어두운 배경으로 눈이 편하고, Light는 밝은 배경입니다.")
        theme_hint.setObjectName("fieldHint")
        theme_hint.setWordWrap(True)
        appearance_form.addRow("", theme_hint)

        self.max_tasks_spin = QSpinBox()
        self.max_tasks_spin.setRange(1, 4)
        appearance_form.addRow("최대 동시 작업 수:", self.max_tasks_spin)
        tasks_hint = QLabel("한 번에 동시에 변환·다운로드할 개수입니다. 보통 1~2개가 안정적입니다.")
        tasks_hint.setObjectName("fieldHint")
        tasks_hint.setWordWrap(True)
        appearance_form.addRow("", tasks_hint)

        layout.addWidget(appearance_group)

        storage_group = QGroupBox("저장 위치")
        storage_form = QFormLayout(storage_group)
        storage_form.setSpacing(12)

        output_dir_layout = QHBoxLayout()
        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setPlaceholderText("기본 저장 폴더 경로")
        self.output_dir_btn = QPushButton("폴더 선택")
        self.output_dir_btn.clicked.connect(self._browse_output_dir)
        output_dir_layout.addWidget(self.output_dir_edit, stretch=1)
        output_dir_layout.addWidget(self.output_dir_btn)
        storage_form.addRow("기본 저장 폴더:", output_dir_layout)

        storage_hint = QLabel("다운로드 및 변환 결과 파일이 기본적으로 저장되는 폴더입니다.")
        storage_hint.setObjectName("fieldHint")
        storage_hint.setWordWrap(True)
        storage_form.addRow("", storage_hint)

        layout.addWidget(storage_group)
        layout.addStretch()
        return self._wrap_tab_scroll(tab)

    def _build_media_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)

        format_group = QGroupBox("출력 및 다운로드 기본값")
        format_form = QFormLayout(format_group)
        format_form.setSpacing(12)

        self.video_format_combo = QComboBox()
        self.video_format_combo.addItems(["mp4", "mkv", "webm"])
        self.video_format_combo.currentTextChanged.connect(self._update_media_hints)
        format_form.addRow("기본 동영상 포맷:", self.video_format_combo)
        self.video_format_hint = QLabel("")
        self.video_format_hint.setObjectName("fieldHint")
        self.video_format_hint.setWordWrap(True)
        format_form.addRow("", self.video_format_hint)

        self.audio_format_combo = QComboBox()
        self.audio_format_combo.addItems(["mp3", "opus", "flac"])
        self.audio_format_combo.currentTextChanged.connect(self._update_media_hints)
        format_form.addRow("기본 오디오 포맷:", self.audio_format_combo)
        self.audio_format_hint = QLabel("")
        self.audio_format_hint.setObjectName("fieldHint")
        self.audio_format_hint.setWordWrap(True)
        format_form.addRow("", self.audio_format_hint)

        self.download_quality_combo = QComboBox()
        self.download_quality_combo.addItems(["best", "2160p", "1440p", "1080p", "720p", "480p", "360p"])
        self.download_quality_combo.currentTextChanged.connect(self._update_media_hints)
        format_form.addRow("기본 다운로드 화질:", self.download_quality_combo)
        self.download_quality_hint = QLabel("")
        self.download_quality_hint.setObjectName("fieldHint")
        self.download_quality_hint.setWordWrap(True)
        format_form.addRow("", self.download_quality_hint)

        self.image_format_combo = QComboBox()
        self.image_format_combo.addItems(["png", "jpg", "webp"])
        self.image_format_combo.currentTextChanged.connect(self._update_media_hints)
        format_form.addRow("기본 이미지 포맷:", self.image_format_combo)
        self.image_format_hint = QLabel("")
        self.image_format_hint.setObjectName("fieldHint")
        self.image_format_hint.setWordWrap(True)
        format_form.addRow("", self.image_format_hint)

        layout.addWidget(format_group)

        gif_group = QGroupBox("GIF 기본값")
        gif_form = QFormLayout(gif_group)
        gif_form.setSpacing(12)

        self.gif_fps_spin = QSpinBox()
        self.gif_fps_spin.setRange(1, 60)
        self.gif_fps_spin.setSuffix(" FPS")
        gif_form.addRow("기본 FPS:", self.gif_fps_spin)
        gif_fps_hint = QLabel("초당 장면 수입니다. 높을수록 부드럽지만 용량이 커집니다 (보통 12~15 추천).")
        gif_fps_hint.setObjectName("fieldHint")
        gif_fps_hint.setWordWrap(True)
        gif_form.addRow("", gif_fps_hint)

        size_row = QHBoxLayout()
        size_row.setSpacing(8)
        self.gif_width_spin = QSpinBox()
        self.gif_width_spin.setRange(160, 3840)
        self.gif_width_spin.setSingleStep(10)
        self.gif_width_spin.setSuffix(" px")
        self.gif_height_spin = QSpinBox()
        self.gif_height_spin.setRange(120, 2160)
        self.gif_height_spin.setSingleStep(10)
        self.gif_height_spin.setSuffix(" px")
        size_row.addWidget(self.gif_width_spin)
        size_row.addWidget(QLabel("×"))
        size_row.addWidget(self.gif_height_spin)
        size_row.addStretch()
        gif_form.addRow("기본 크기 (가로 × 세로):", size_row)
        gif_size_hint = QLabel("크기가 작을수록 파일 용량이 크게 줄어듭니다 (기본 640×360 권장).")
        gif_size_hint.setObjectName("fieldHint")
        gif_size_hint.setWordWrap(True)
        gif_form.addRow("", gif_size_hint)

        self.gif_colors_combo = QComboBox()
        self.gif_colors_combo.addItems(["256", "128", "64", "32", "16"])
        gif_form.addRow("기본 색상 수:", self.gif_colors_combo)
        gif_colors_hint = QLabel("256은 가장 선명하고, 64~128은 화질을 적당히 유지하면서 용량을 줄입니다.")
        gif_colors_hint.setObjectName("fieldHint")
        gif_colors_hint.setWordWrap(True)
        gif_form.addRow("", gif_colors_hint)

        self._update_media_hints()

        layout.addWidget(gif_group)
        layout.addStretch()
        return self._wrap_tab_scroll(tab)

    def _build_chzzk_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)

        chzzk_group = QGroupBox("치지직 (CHZZK) 쿠키 인증")
        chzzk_layout = QVBoxLayout(chzzk_group)
        chzzk_layout.setSpacing(12)

        chzzk_desc = QLabel(
            "연령 제한 또는 멤버십 전용 치지직 다시보기(VOD)를 받을 때만 입력하세요. "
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
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)

        ffmpeg_group = QGroupBox("FFmpeg / FFprobe 경로")
        ffmpeg_layout = QVBoxLayout(ffmpeg_group)
        ffmpeg_layout.setSpacing(12)

        ffmpeg_intro = QLabel(
            "영상·오디오·GIF 변환을 처리하는 엔진입니다. 아래에 초록색 ✔ 표시가 보이면 "
            "별도로 설정하지 않아도 바로 사용할 수 있습니다."
        )
        ffmpeg_intro.setObjectName("sectionDescription")
        ffmpeg_intro.setWordWrap(True)
        ffmpeg_layout.addWidget(ffmpeg_intro)

        ffmpeg_form = QFormLayout()
        ffmpeg_form.setSpacing(10)

        self.ffmpeg_path_edit = QLineEdit()
        self.ffmpeg_path_edit.setPlaceholderText("비워 두면 자동 탐색")
        self.ffmpeg_browse_btn = QPushButton("찾아보기")
        self.ffmpeg_browse_btn.clicked.connect(self._browse_ffmpeg)
        ffmpeg_row = QHBoxLayout()
        ffmpeg_row.addWidget(self.ffmpeg_path_edit, stretch=1)
        ffmpeg_row.addWidget(self.ffmpeg_browse_btn)
        ffmpeg_form.addRow("FFmpeg 실행 파일:", ffmpeg_row)

        self.ffprobe_path_edit = QLineEdit()
        self.ffprobe_path_edit.setPlaceholderText("비워 두면 자동 탐색")
        self.ffprobe_browse_btn = QPushButton("찾아보기")
        self.ffprobe_browse_btn.clicked.connect(self._browse_ffprobe)
        ffprobe_row = QHBoxLayout()
        ffprobe_row.addWidget(self.ffprobe_path_edit, stretch=1)
        ffprobe_row.addWidget(self.ffprobe_browse_btn)
        ffmpeg_form.addRow("FFprobe 실행 파일:", ffprobe_row)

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
        layout.addStretch()
        return self._wrap_tab_scroll(tab)

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(24, 24, 24, 20)
        main_layout.setSpacing(14)

        title_label = QLabel("프로그램 설정")
        title_label.setObjectName("sectionTitle")
        main_layout.addWidget(title_label)

        desc_label = QLabel("테마, 저장 경로, 기본 포맷, 치지직 인증, FFmpeg 환경을 탭별로 설정합니다.")
        desc_label.setObjectName("sectionDescription")
        desc_label.setWordWrap(True)
        main_layout.addWidget(desc_label)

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

    def _clear_chzzk_cookies(self) -> None:
        self.chzzk_nid_aut_edit.clear()
        self.chzzk_nid_ses_edit.clear()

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
