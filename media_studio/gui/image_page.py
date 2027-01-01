"""이미지 작업 화면 (Image Page).

영상 정지 이미지 캡처, 지정 시간대 스크린샷, 구간별 일괄 프레임 추출을 담당한다.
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
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from media_studio.gui.preview_panel import PreviewPanel, format_time
from media_studio.gui.timeline_panel import TimelinePanel
from media_studio.config.settings_manager import SettingsManager
from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.utils.path_utils import open_path, resolve_directory, unique_path
from media_studio.media_info.ffprobe import MediaInfo


class ImagePage(QWidget):
    """영상 정지 이미지 캡처 화면."""

    capture_requested = Signal(dict)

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
        self._init_ui()
        self.apply_settings(self.settings_manager.get_all())

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(10)

        # 전체 폭 레이아웃 (파일 바 + 미리보기 + 타임라인 + 하단 액션 바)
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(10)

        file_bar = QHBoxLayout()
        self.file_path_edit = QLineEdit()
        self.file_path_edit.setPlaceholderText("동영상 파일 경로")
        self.file_path_edit.returnPressed.connect(self._on_file_path_return)
        file_bar.addWidget(self.file_path_edit, stretch=1)

        self.browse_btn = QPushButton("파일 선택")
        self.browse_btn.clicked.connect(self._browse_file)
        file_bar.addWidget(self.browse_btn)
        left_layout.addLayout(file_bar)

        self.preview_panel = PreviewPanel(ffmpeg_manager=self.ffmpeg_manager)
        self.preview_panel.position_changed.connect(self._on_preview_position_changed)
        self.preview_panel.duration_changed.connect(self._on_preview_duration_changed)
        self.preview_panel.media_loaded.connect(self._on_media_loaded)
        left_layout.addWidget(self.preview_panel, stretch=1)

        self.timeline_panel = TimelinePanel(ffmpeg_manager=self.ffmpeg_manager)
        self.timeline_panel.preview_requested.connect(self._on_timeline_preview_requested)
        self.timeline_panel.seek_requested.connect(self.preview_panel.seek_seconds)
        left_layout.addWidget(self.timeline_panel)

        # Options Popup Dialog (캡처 방식/옵션/형식 + 저장 위치)
        self.options_dialog = QDialog(self)
        self.options_dialog.setWindowTitle("이미지 캡처 옵션")
        self.options_dialog.setMinimumWidth(460)
        options_dialog_layout = QVBoxLayout(self.options_dialog)
        options_dialog_layout.setContentsMargins(20, 20, 20, 18)
        options_dialog_layout.setSpacing(14)

        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(14)

        # Capture Mode Group
        mode_group = QGroupBox("캡처 방식")
        mode_layout = QVBoxLayout(mode_group)
        self.radio_current = QRadioButton("현재 미리보기 위치 캡처")
        self.radio_current.setChecked(True)
        self.radio_current.toggled.connect(self._on_mode_toggled)
        mode_layout.addWidget(self.radio_current)

        self.radio_custom_time = QRadioButton("지정 시간 캡처")
        self.radio_custom_time.toggled.connect(self._on_mode_toggled)
        mode_layout.addWidget(self.radio_custom_time)

        self.radio_interval = QRadioButton("구간별 일정 간격 일괄 캡처")
        self.radio_interval.toggled.connect(self._on_mode_toggled)
        mode_layout.addWidget(self.radio_interval)

        right_layout.addWidget(mode_group)

        # Mode Options Group
        self.options_group = QGroupBox("세부 옵션")
        options_form = QFormLayout(self.options_group)
        options_form.setSpacing(8)
        options_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        options_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)

        self.custom_time_spin = QDoubleSpinBox()
        self.custom_time_spin.setRange(0.0, 999999.0)
        self.custom_time_spin.setSuffix(" 초")
        options_form.addRow("지정 시간:", self.custom_time_spin)

        self.interval_spin = QDoubleSpinBox()
        self.interval_spin.setRange(0.1, 3600.0)
        self.interval_spin.setValue(5.0)
        self.interval_spin.setSuffix(" 초 간격")
        options_form.addRow("추출 간격:", self.interval_spin)

        self.accurate_seek_check = QCheckBox("정확한 프레임 탐색 (느리지만 정밀)")
        options_form.addRow("", self.accurate_seek_check)

        right_layout.addWidget(self.options_group)

        # Format & Resolution Group
        fmt_group = QGroupBox("이미지 형식 및 품질")
        fmt_form = QFormLayout(fmt_group)
        fmt_form.setSpacing(8)
        fmt_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        fmt_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)

        self.format_combo = QComboBox()
        self.format_combo.addItems(["PNG (무손실 고화질)", "JPG / JPEG", "WEBP"])
        self.format_combo.currentTextChanged.connect(self._on_format_changed)
        fmt_form.addRow("이미지 형식:", self.format_combo)
        self.format_hint_label = QLabel("")
        self.format_hint_label.setObjectName("fieldHint")
        self.format_hint_label.setWordWrap(True)
        fmt_form.addRow(self.format_hint_label)

        self.resolution_combo = QComboBox()
        self.resolution_combo.addItems(["원본 해상도 유지", "1920px 너비", "1280px 너비", "640px 너비"])
        fmt_form.addRow("해상도:", self.resolution_combo)

        self.quality_spin = QSpinBox()
        self.quality_spin.setRange(1, 100)
        self.quality_spin.setValue(95)
        self.quality_spin.setSuffix(" %")
        fmt_form.addRow("품질 (JPG/WEBP):", self.quality_spin)

        right_layout.addWidget(fmt_group)

        # Output Path Group
        output_group = QGroupBox("저장 위치")
        output_layout = QVBoxLayout(output_group)
        output_row = QHBoxLayout()
        self.output_path_edit = QLineEdit()
        self.output_path_edit.setMinimumWidth(0)
        self.output_path_edit.setPlaceholderText("저장될 이미지 파일 또는 폴더 경로")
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

        self.progress_bar = QProgressBar()
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        main_layout.addWidget(self.progress_bar)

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

        self.capture_btn = QPushButton("내보내기")
        self.capture_btn.setProperty("primary", True)
        self.capture_btn.setMinimumWidth(116)
        self.capture_btn.setFixedHeight(36)
        self.capture_btn.clicked.connect(self._on_capture_clicked)
        action_bar.addWidget(self.capture_btn)

        main_layout.addLayout(action_bar)
        self._on_mode_toggled()
        self._update_format_hint()
        self._update_options_summary()

    def _update_format_hint(self) -> None:
        text = self.format_combo.currentText()
        if "PNG" in text:
            hint = "화질 깨짐 없이 선명하게 저장됩니다 (권장 · 자막/화면 캡처에 좋음)."
        elif "WEBP" in text:
            hint = "선명하면서도 파일 용량이 작은 최신 웹 이미지 형식입니다."
        else:
            hint = "용량이 작아 공유하기 좋은 일반 사진 형식입니다."
        self.format_hint_label.setText(hint)

    def _open_options_dialog(self) -> None:
        self.options_dialog.exec()
        self._update_options_summary()

    def _update_options_summary(self) -> None:
        fmt = self.format_combo.currentText().split(" (")[0]
        if self.radio_interval.isChecked():
            mode = f"구간 {self.interval_spin.value():.1f}초 간격"
        elif self.radio_custom_time.isChecked():
            mode = f"지정 {self.custom_time_spin.value():.1f}초"
        else:
            mode = "현재 위치"
        self.options_summary_label.setText(f"{fmt} · {mode}")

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

    def apply_settings(self, settings: dict) -> None:
        """프로그램 설정의 기본 이미지 포맷을 반영한다."""
        fmt = str(settings.get("default_image_format", "png")).strip().lower()
        text_map = {
            "png": "PNG (무손실 고화질)",
            "jpg": "JPG / JPEG",
            "jpeg": "JPG / JPEG",
            "webp": "WEBP",
        }
        index = self.format_combo.findText(text_map.get(fmt, "PNG (무손실 고화질)"))
        if index >= 0:
            self.format_combo.setCurrentIndex(index)

    def _selected_extension(self) -> str:
        text = self.format_combo.currentText()
        if "JPG" in text:
            return ".jpg"
        if "WEBP" in text:
            return ".webp"
        return ".png"

    def _format_timestamp_for_filename(self, seconds: float) -> str:
        """캡처 시간을 파일명에 안전하게 사용 가능한 HH-MM-SS 문자열로 변환한다."""
        total = max(0, int(round(seconds)))
        hours, rem = divmod(total, 3600)
        minutes, secs = divmod(rem, 60)
        return f"{hours:02d}-{minutes:02d}-{secs:02d}"

    def _default_output_path(self) -> Optional[Path]:
        if not self.current_media_path:
            return None
        source = Path(self.current_media_path)
        out_dir = resolve_directory(self.settings_manager.get("default_output_directory"))
        if self.radio_interval.isChecked():
            return unique_path(out_dir / f"{source.stem}_frames")
        if self.radio_custom_time.isChecked():
            time_point = self.custom_time_spin.value()
        else:
            time_point = self.preview_panel.get_current_position_seconds()
        timestamp = self._format_timestamp_for_filename(time_point)
        return unique_path(
            out_dir / f"{source.stem}_{timestamp}{self._selected_extension()}",
            source=source,
        )

    def _on_mode_toggled(self) -> None:
        is_custom = self.radio_custom_time.isChecked()
        is_interval = self.radio_interval.isChecked()
        self.custom_time_spin.setEnabled(is_custom)
        self.interval_spin.setEnabled(is_interval)

        default_path = self._default_output_path()
        if default_path is not None:
            self.output_path_edit.setText(str(default_path))

    def _on_format_changed(self, text: str) -> None:
        self.quality_spin.setEnabled("PNG" not in text)
        if hasattr(self, "format_hint_label"):
            self._update_format_hint()
        if self.output_path_edit.text() and not self.radio_interval.isChecked():
            self.output_path_edit.setText(
                str(Path(self.output_path_edit.text()).with_suffix(self._selected_extension()))
            )

    def _on_file_path_return(self) -> None:
        text = self.file_path_edit.text().strip()
        if Path(text).exists():
            self.load_media(text)

    def load_media(self, file_path: str) -> None:
        self._resume_preview_on_show = False
        self.current_media_path = file_path
        self.file_path_edit.setText(file_path)
        self.preview_panel.load_media(file_path)

        default_out = self._default_output_path()
        if default_out is not None:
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
        if self.radio_interval.isChecked():
            dir_path = QFileDialog.getExistingDirectory(self, "저장 폴더 선택")
            if dir_path:
                self.output_path_edit.setText(dir_path)
        else:
            file_path, _ = QFileDialog.getSaveFileName(
                self,
                "저장 파일 지정",
                self.output_path_edit.text() or "frame.png",
                "이미지 파일 (*.png *.jpg *.webp);;모든 파일 (*.*)",
            )
            if file_path:
                self.output_path_edit.setText(file_path)

    def _on_preview_position_changed(self, pos_sec: float) -> None:
        self.timeline_panel.update_current_position(pos_sec)

    def _on_preview_duration_changed(self, dur_sec: float) -> None:
        self.timeline_panel.set_duration(dur_sec)

    def _on_timeline_preview_requested(self, start: float, end: float) -> None:
        self.preview_panel.play_range(start, end, loop=True)

    def _on_media_loaded(self, path: str, info: MediaInfo) -> None:
        if info and info.duration:
            self.timeline_panel.set_media(path, info.duration)

    def _on_capture_clicked(self) -> None:
        if not self.file_path_edit.text().strip():
            QMessageBox.warning(self, "경고", "캡처할 동영상 파일이나 URL을 지정해주세요.")
            return

        out_path = self.output_path_edit.text().strip()
        if not out_path:
            QMessageBox.warning(self, "경고", "저장할 파일 또는 폴더 경로를 지정해주세요.")
            return

        fmt = "png"
        fmt_text = self.format_combo.currentText()
        if "JPG" in fmt_text:
            fmt = "jpg"
        elif "WEBP" in fmt_text:
            fmt = "webp"

        if not self.radio_interval.isChecked():
            expected_ext = self._selected_extension()
            if Path(out_path).suffix.lower() != expected_ext:
                out_path = str(Path(out_path).with_suffix(expected_ext))
                self.output_path_edit.setText(out_path)

        mode = "current"
        time_point = self.preview_panel.get_current_position_seconds()
        start_sec, end_sec = self.timeline_panel.get_range()
        interval = None

        if self.radio_custom_time.isChecked():
            mode = "custom"
            time_point = self.custom_time_spin.value()
        elif self.radio_interval.isChecked():
            mode = "interval"
            interval = self.interval_spin.value()

        resolution_text = self.resolution_combo.currentText()
        width = int(resolution_text.split("px", 1)[0]) if "px" in resolution_text else None
        settings = {
            "type": "image",
            "width": width,
            "input_path": self.file_path_edit.text().strip(),
            "output_path": out_path,
            "capture_mode": mode,
            "format": fmt,
            "quality": self.quality_spin.value(),
            "time_point": time_point,
            "start_time": start_sec,
            "end_time": end_sec,
            "interval": interval,
            "accurate_seek": self.accurate_seek_check.isChecked(),
        }
        self.capture_requested.emit(settings)
