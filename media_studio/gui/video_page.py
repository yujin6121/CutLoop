"""비디오 작업 화면 (Video Page).

MP4 동영상 다운로드, 해상도 및 코덱 변환, 구간 추출을 담당한다.
"""

from pathlib import Path
import os
import subprocess
import sys
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QHideEvent, QShowEvent
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import (
    QComboBox,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from media_studio.gui.preview_panel import PreviewPanel
from media_studio.gui.timeline_panel import TimelinePanel
from media_studio.config.settings_manager import SettingsManager
from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.utils.path_utils import open_path, resolve_directory, unique_path
from media_studio.media_info.ffprobe import MediaInfo


class VideoPage(QWidget):
    """비디오 변환 및 다운로드 화면."""

    convert_requested = Signal(dict)

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        settings_manager: Optional[SettingsManager] = None,
        ffmpeg_manager: Optional[FFmpegManager] = None,
    ) -> None:
        super().__init__(parent)
        self.settings_manager = settings_manager or SettingsManager()
        self.ffmpeg_manager = ffmpeg_manager or FFmpegManager()
        self.current_media_path: Optional[str] = None
        self.last_output_path: Optional[str] = None
        self._resume_preview_on_show = False
        self._target_size_mb: Optional[float] = None
        self._aspect_ratio: Optional[str] = None
        self._init_ui()
        self.apply_settings(self.settings_manager.get_all())

    def _init_ui(self) -> None:
        # 전체 폭 레이아웃 (파일 바 + 미리보기 + 타임라인 + 하단 액션 바)
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(10)

        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(10)

        # File Bar
        file_bar = QHBoxLayout()
        self.file_path_edit = QLineEdit()
        self.file_path_edit.setPlaceholderText("로컬 영상 파일 경로")
        self.file_path_edit.returnPressed.connect(self._on_file_path_return)
        file_bar.addWidget(self.file_path_edit, stretch=1)

        self.browse_btn = QPushButton("파일 선택")
        self.browse_btn.clicked.connect(self._browse_file)
        file_bar.addWidget(self.browse_btn)
        left_layout.addLayout(file_bar)

        # Preview
        self.preview_panel = PreviewPanel(ffmpeg_manager=self.ffmpeg_manager)
        self.preview_panel.position_changed.connect(self._on_preview_position_changed)
        self.preview_panel.duration_changed.connect(self._on_preview_duration_changed)
        self.preview_panel.media_loaded.connect(self._on_media_loaded)
        left_layout.addWidget(self.preview_panel, stretch=1)

        # Timeline Trimming
        self.timeline_panel = TimelinePanel(ffmpeg_manager=self.ffmpeg_manager)
        self.timeline_panel.preview_requested.connect(self._on_timeline_preview_requested)
        self.timeline_panel.seek_requested.connect(self.preview_panel.seek_seconds)
        left_layout.addWidget(self.timeline_panel)

        # Options Popup Dialog (출력 설정 + 저장 위치)
        self.options_dialog = QDialog(self)
        self.options_dialog.setWindowTitle("동영상 출력 옵션")
        self.options_dialog.setMinimumWidth(460)
        options_dialog_layout = QVBoxLayout(self.options_dialog)
        options_dialog_layout.setContentsMargins(20, 20, 20, 18)
        options_dialog_layout.setSpacing(14)

        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(14)

        # Settings Group
        settings_group = QGroupBox("동영상 출력 설정")
        settings_form = QFormLayout(settings_group)
        self.settings_form = settings_form
        settings_form.setSpacing(8)
        settings_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        settings_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)

        # 초보자용 원클릭 간편 프리셋
        self.preset_combo = QComboBox()
        self.preset_combo.addItems([
            "직접 설정",
            "디스코드 10MB 이하",
            "카카오톡 공유용 (25MB)",
            "쇼츠/릴스 세로 (9:16 크롭)",
            "인스타 정사각형 (1:1 크롭)",
        ])
        self.preset_combo.currentTextChanged.connect(self._on_preset_changed)
        settings_form.addRow("간편 프리셋:", self.preset_combo)
        self.preset_hint_label = QLabel("목적에 맞는 프리셋을 고르면 용량·비율·화질이 자동으로 맞춰집니다.")
        self.preset_hint_label.setObjectName("fieldHint")
        self.preset_hint_label.setWordWrap(True)
        settings_form.addRow(self.preset_hint_label)

        self.format_combo = QComboBox()
        self.format_combo.addItems(["MP4", "MKV", "WEBM"])
        self.format_combo.currentTextChanged.connect(self._on_format_changed)
        settings_form.addRow("출력 컨테이너:", self.format_combo)
        self.format_hint_label = QLabel("")
        self.format_hint_label.setObjectName("fieldHint")
        self.format_hint_label.setWordWrap(True)
        settings_form.addRow(self.format_hint_label)

        self.codec_combo = QComboBox()
        self.codec_combo.addItems([
            "H.264 (호환성 최우선)",
            "H.265 / HEVC (고효율)",
            "VP9 (WEBM 전용)",
        ])
        self.codec_combo.currentTextChanged.connect(self._update_option_hints)
        settings_form.addRow("비디오 코덱:", self.codec_combo)
        self.codec_hint_label = QLabel("")
        self.codec_hint_label.setObjectName("fieldHint")
        self.codec_hint_label.setWordWrap(True)
        settings_form.addRow(self.codec_hint_label)

        self.resolution_combo = QComboBox()
        self.resolution_combo.addItems(["원본 유지", "2160p (4K)", "1440p (2K)", "1080p (FHD)", "720p (HD)", "480p (SD)", "360p"])
        settings_form.addRow("출력 해상도:", self.resolution_combo)

        self.quality_combo = QComboBox()
        self.quality_combo.addItems(["고화질 (용량 큼 · 18)", "보통 화질 · 권장 (23)", "작은 용량 (28)", "사용자 비트레이트"])
        self.quality_combo.setCurrentIndex(1)
        settings_form.addRow("화질:", self.quality_combo)
        self.bitrate_spin = QSpinBox()
        self.bitrate_spin.setRange(100, 50000)
        self.bitrate_spin.setValue(4000)
        self.bitrate_spin.setSuffix(" kbps")
        self.bitrate_spin.setEnabled(False)
        self.bitrate_spin.setVisible(False)
        self.quality_combo.currentTextChanged.connect(self._on_quality_changed)
        settings_form.addRow("사용자 비트레이트:", self.bitrate_spin)
        # "사용자 비트레이트" 선택 전에는 스핀박스와 "사용자 비트레이트:" 라벨을
        # 포함한 폼 행 전체를 숨긴다.
        self.settings_form.setRowVisible(self.bitrate_spin, False)

        self.stream_copy_check = QCheckBox("빠르게 자르기 (화질 유지)")
        self.stream_copy_check.setToolTip("재인코딩 없이 선택한 구간만 빠르게 저장합니다 (-c copy)")
        self.stream_copy_check.toggled.connect(self._on_stream_copy_changed)
        settings_form.addRow(self.stream_copy_check)

        self.audio_include_combo = QComboBox()
        self.audio_include_combo.addItems(["영상 + 오디오 포함", "영상만 (음소거)", "오디오만 추출"])
        self.audio_include_combo.currentTextChanged.connect(self._on_audio_include_changed)
        settings_form.addRow("저장할 내용:", self.audio_include_combo)

        right_layout.addWidget(settings_group)

        # Output Path Group
        output_group = QGroupBox("저장 위치")
        output_layout = QVBoxLayout(output_group)
        output_row = QHBoxLayout()
        self.output_path_edit = QLineEdit()
        self.output_path_edit.setMinimumWidth(0)
        self.output_path_edit.setPlaceholderText("저장될 파일 경로")
        output_row.addWidget(self.output_path_edit)

        self.save_as_btn = QPushButton("경로...")
        self.save_as_btn.clicked.connect(self._browse_save_as)
        output_row.addWidget(self.save_as_btn)
        output_layout.addLayout(output_row)
        right_layout.addWidget(output_group)
        options_dialog_layout.addWidget(right_widget)

        close_row = QHBoxLayout()
        close_row.addStretch()
        close_options_btn = QPushButton("확인")
        close_options_btn.setProperty("primary", True)
        close_options_btn.clicked.connect(self.options_dialog.accept)
        close_row.addWidget(close_options_btn)
        options_dialog_layout.addLayout(close_row)

        main_layout.addWidget(left_widget, stretch=1)

        # Progress bar (저장/변환 진행 중일 때만 표시)
        self.progress_bar = QProgressBar()
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setVisible(False)
        main_layout.addWidget(self.progress_bar)

        # Bottom Action Bar
        action_bar = QHBoxLayout()
        action_bar.setContentsMargins(0, 4, 0, 0)
        action_bar.setSpacing(8)

        status_col = QVBoxLayout()
        status_col.setSpacing(2)
        self.options_summary_label = QLabel("")
        self.options_summary_label.setObjectName("sectionDescription")
        self.options_summary_label.setWordWrap(True)
        status_col.addWidget(self.options_summary_label)

        self.status_label = QLabel("대기 중")
        self.status_label.setObjectName("pageStatusLabel")
        self.status_label.setWordWrap(True)
        status_col.addWidget(self.status_label)
        action_bar.addLayout(status_col, stretch=1)

        self.open_file_btn = QPushButton("파일 열기")
        self.open_folder_btn = QPushButton("폴더 열기")
        self.open_file_btn.setEnabled(False)
        self.open_folder_btn.setEnabled(False)
        self.open_file_btn.clicked.connect(self._open_output_file)
        self.open_folder_btn.clicked.connect(self._open_output_folder)
        action_bar.addWidget(self.open_file_btn)
        action_bar.addWidget(self.open_folder_btn)

        self.options_btn = QPushButton("옵션 설정")
        self.options_btn.setMinimumWidth(96)
        self.options_btn.clicked.connect(self._open_options_dialog)
        action_bar.addWidget(self.options_btn)

        self.convert_btn = QPushButton("내보내기")
        self.convert_btn.setProperty("primary", True)
        self.convert_btn.setMinimumWidth(116)
        self.convert_btn.setFixedHeight(36)
        self.convert_btn.clicked.connect(self._on_convert_clicked)
        action_bar.addWidget(self.convert_btn)

        main_layout.addLayout(action_bar)
        self._update_option_hints()
        self._update_options_summary()

    def _update_option_hints(self) -> None:
        fmt_hints = {
            "MP4": "스마트폰·카톡·유튜브 어디서나 재생되는 가장 무난한 형식 (권장)",
            "MKV": "고화질·자막 보관에 좋은 형식 (PC 플레이어 추천)",
            "WEBM": "웹·디스코드 공유에 유리한 저용량 형식",
        }
        codec_text = self.codec_combo.currentText()
        if "H.264" in codec_text:
            codec_hint = "거의 모든 기기에서 문제없이 재생됩니다 (초보자 권장)."
        elif "H.265" in codec_text:
            codec_hint = "화질 대비 용량이 작지만 오래된 기기에서는 안 열릴 수 있습니다."
        else:
            codec_hint = "WEBM 파일용 고효율 코덱입니다."
        self.format_hint_label.setText(fmt_hints.get(self.format_combo.currentText(), ""))
        self.codec_hint_label.setText(codec_hint)

    def _open_options_dialog(self) -> None:
        self.options_dialog.exec()
        self._update_options_summary()

    def _on_preset_changed(self, preset_name: str) -> None:
        """목표 용량·화면 비율 원클릭 프리셋을 옵션에 반영한다."""
        if preset_name == "디스코드 10MB 이하":
            self._target_size_mb = 9.8
            self._aspect_ratio = None
            self.stream_copy_check.setChecked(False)
            self.format_combo.setCurrentText("MP4")
            self.codec_combo.setCurrentIndex(0)
            self.resolution_combo.setCurrentText("720p (HD)")
            self.preset_hint_label.setText(
                "디스코드 무료 업로드 한도(10MB)에 맞춰 영상 길이에 따라 비트레이트를 자동 조절합니다."
            )
        elif preset_name == "카카오톡 공유용 (25MB)":
            self._target_size_mb = 25.0
            self._aspect_ratio = None
            self.stream_copy_check.setChecked(False)
            self.format_combo.setCurrentText("MP4")
            self.codec_combo.setCurrentIndex(0)
            self.resolution_combo.setCurrentText("720p (HD)")
            self.preset_hint_label.setText(
                "메신저 공유에 알맞은 25MB 이하·720p MP4(H.264)로 자동 압축합니다."
            )
        elif preset_name == "쇼츠/릴스 세로 (9:16 크롭)":
            self._target_size_mb = None
            self._aspect_ratio = "9:16"
            self.stream_copy_check.setChecked(False)
            self.format_combo.setCurrentText("MP4")
            self.codec_combo.setCurrentIndex(0)
            self.resolution_combo.setCurrentText("1080p (FHD)")
            self.preset_hint_label.setText(
                "가로 영상의 중앙을 9:16 세로 비율(1080×1920)로 크롭해 쇼츠·릴스에 맞게 저장합니다."
            )
        elif preset_name == "인스타 정사각형 (1:1 크롭)":
            self._target_size_mb = None
            self._aspect_ratio = "1:1"
            self.stream_copy_check.setChecked(False)
            self.format_combo.setCurrentText("MP4")
            self.codec_combo.setCurrentIndex(0)
            self.resolution_combo.setCurrentText("1080p (FHD)")
            self.preset_hint_label.setText(
                "영상 중앙을 1:1 정사각형(1080×1080)으로 크롭해 SNS 피드에 맞게 저장합니다."
            )
        else:
            self._target_size_mb = None
            self._aspect_ratio = None
            self.preset_hint_label.setText(
                "목적에 맞는 프리셋을 고르면 용량·비율·화질이 자동으로 맞춰집니다."
            )
        if hasattr(self, "options_summary_label"):
            self._update_options_summary()

    def _update_options_summary(self) -> None:
        fmt = self.format_combo.currentText()
        res = self.resolution_combo.currentText().split(" ")[0]
        preset = self.preset_combo.currentText() if hasattr(self, "preset_combo") else "직접 설정"
        if self.stream_copy_check.isChecked():
            summary = f"{fmt} · 빠르게 자르기 (화질 유지)"
        elif preset != "직접 설정":
            summary = f"{preset} · {fmt} · {res}"
        else:
            quality = self.quality_combo.currentText().split(" (")[0]
            summary = f"{fmt} · {res} · {quality}"
        self.options_summary_label.setText(summary)

    def _on_file_path_return(self) -> None:
        text = self.file_path_edit.text().strip()
        if Path(text).exists():
            self.load_media(text)

    def apply_settings(self, settings: dict) -> None:
        """프로그램 설정의 기본값을 화면에 반영한다."""
        fmt = str(settings.get("default_video_format", "mp4")).strip().lower()
        index = self.format_combo.findText(fmt.upper())
        if index >= 0:
            self.format_combo.setCurrentIndex(index)

    def _selected_extension(self) -> str:
        if hasattr(self, "audio_include_combo") and self.audio_include_combo.currentText() == "오디오만 추출":
            return "." + str(self.settings_manager.get("default_audio_format", "mp3")).lower().lstrip(".")
        return {
            "MP4": ".mp4",
            "MKV": ".mkv",
            "WEBM": ".webm",
        }.get(self.format_combo.currentText().upper(), ".mp4")

    def _on_audio_include_changed(self, text: str) -> None:
        current = self.output_path_edit.text().strip()
        if current:
            self.output_path_edit.setText(str(Path(current).with_suffix(self._selected_extension())))

    def _on_quality_changed(self, text: str) -> None:
        """품질 선택에 따라 사용자 비트레이트 행(라벨+스핀박스) 표시를 전환한다."""
        show = "사용자 비트레이트" in text
        copy = self.stream_copy_check.isChecked()
        self.bitrate_spin.setVisible(show and not copy)
        self.bitrate_spin.setEnabled(show and not copy)
        self.settings_form.setRowVisible(self.bitrate_spin, show and not copy)

    def _on_stream_copy_changed(self, checked: bool) -> None:
        for control in (self.codec_combo, self.resolution_combo, self.quality_combo):
            control.setEnabled(not checked)
        show_bitrate = not checked and "사용자 비트레이트" in self.quality_combo.currentText()
        self.bitrate_spin.setVisible(show_bitrate)
        self.bitrate_spin.setEnabled(show_bitrate)
        self.settings_form.setRowVisible(self.bitrate_spin, show_bitrate)

    def set_completed_output(self, output_path: str) -> None:
        self.last_output_path = output_path
        exists = Path(output_path).exists()
        self.open_file_btn.setEnabled(exists)
        self.open_folder_btn.setEnabled(exists)

    def _open_path(self, folder: bool = False) -> None:
        open_path(self.last_output_path, folder=folder)

    def _open_output_file(self) -> None:
        self._open_path()

    def _open_output_folder(self) -> None:
        self._open_path(True)

    def _on_format_changed(self, text: str) -> None:
        """컨테이너 변경 시 저장 경로 확장자와 코덱을 맞춘다."""
        is_webm = text.upper() == "WEBM"
        if is_webm:
            self.codec_combo.setCurrentText("VP9 (WEBM 전용)")
        elif self.codec_combo.currentText().startswith("VP9"):
            self.codec_combo.setCurrentText("H.264 (호환성 최우선)")
        if hasattr(self, "format_hint_label"):
            self._update_option_hints()

        current = self.output_path_edit.text().strip()
        if current:
            self.output_path_edit.setText(str(Path(current).with_suffix(self._selected_extension())))

    def load_media(self, file_path: str) -> None:
        """미디어 파일을 불러온다."""
        self._resume_preview_on_show = False
        self.current_media_path = file_path
        self.file_path_edit.setText(file_path)
        self.preview_panel.load_media(file_path)

        p = Path(file_path)
        out_dir = resolve_directory(self.settings_manager.get("default_output_directory"))
        default_out = unique_path(
            out_dir / f"{p.stem}_converted{self._selected_extension()}",
            source=p,
        )
        self.output_path_edit.setText(str(default_out))

    def hideEvent(self, event: QHideEvent) -> None:
        self._resume_preview_on_show = (
            self.preview_panel.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        )
        if self._resume_preview_on_show:
            self.preview_panel.pause()
        super().hideEvent(event)

    def showEvent(self, event: QShowEvent) -> None:
        if self._resume_preview_on_show:
            self.preview_panel.play()
            self._resume_preview_on_show = False
        super().showEvent(event)

    def _browse_file(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "동영상 파일 선택",
            "",
            "동영상 파일 (*.mp4 *.mkv *.webm *.mov *.avi);;모든 파일 (*.*)",
        )
        if file_path:
            self.load_media(file_path)

    def _browse_save_as(self) -> None:
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "저장 파일 지정",
            self.output_path_edit.text() or "output.mp4",
            "동영상 파일 (*.mp4 *.mkv *.webm);;모든 파일 (*.*)",
        )
        if file_path:
            self.output_path_edit.setText(file_path)

    def _on_preview_position_changed(self, pos_sec: float) -> None:
        self.timeline_panel.update_current_position(pos_sec)

    def _on_preview_duration_changed(self, dur_sec: float) -> None:
        self.timeline_panel.set_duration(dur_sec)

    def _on_media_loaded(self, path: str, info: MediaInfo) -> None:
        if info and info.duration:
            self.timeline_panel.set_media(path, info.duration)

    def _on_timeline_preview_requested(self, start: float, end: float) -> None:
        self.preview_panel.play_range(start, end, loop=True)

    def _on_convert_clicked(self) -> None:
        if not self.file_path_edit.text().strip():
            QMessageBox.warning(self, "경고", "변환할 동영상 파일이나 URL을 지정해주세요.")
            return

        out_path = self.output_path_edit.text().strip()
        if not out_path:
            QMessageBox.warning(self, "경고", "저장할 파일 경로를 지정해주세요.")
            return

        expected_ext = self._selected_extension()
        if Path(out_path).suffix.lower() != expected_ext:
            out_path = str(Path(out_path).with_suffix(expected_ext))
            self.output_path_edit.setText(out_path)

        start_sec, end_sec = self.timeline_panel.get_range()
        codec_text = self.codec_combo.currentText()
        if "VP9" in codec_text or self.format_combo.currentText().upper() == "WEBM":
            codec = "libvpx-vp9"
        elif "H.265" in codec_text:
            codec = "libx265"
        else:
            codec = "libx264"
        res = self.resolution_combo.currentText()
        q_text = self.quality_combo.currentText()
        crf = 23
        if "18" in q_text:
            crf = 18
        elif "28" in q_text:
            crf = 28

        inc_audio = "영상만" not in self.audio_include_combo.currentText()

        audio_only = self.audio_include_combo.currentText() == "오디오만 추출"
        settings = {
            "type": "audio" if audio_only else "video",
            "input_path": self.file_path_edit.text().strip(),
            "output_path": out_path,
            "format": self.format_combo.currentText().lower(),
            "video_codec": codec,
            "crf": crf,
            "bitrate": f"{self.bitrate_spin.value()}k" if "사용자 비트레이트" in q_text else None,
            "resolution": res,
            "include_audio": True if audio_only else inc_audio,
            "start_time": start_sec if start_sec > 0 else None,
            "end_time": end_sec if (self.preview_panel.get_duration_seconds() > 0 and end_sec < self.preview_panel.get_duration_seconds()) else None,
            "stream_copy": self.stream_copy_check.isChecked(),
            "target_size_mb": None if self.stream_copy_check.isChecked() else self._target_size_mb,
            "aspect_ratio": None if self.stream_copy_check.isChecked() else self._aspect_ratio,
        }
        if audio_only:
            settings["format"] = str(self.settings_manager.get("default_audio_format", "mp3")).lower()
        self.convert_requested.emit(settings)
