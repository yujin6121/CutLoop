"""오디오 작업 화면 (Audio Page).

MP3, Opus, FLAC 오디오 추출 및 변환을 담당한다.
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
    QVBoxLayout,
    QWidget,
)

from media_studio.gui.preview_panel import PreviewPanel
from media_studio.gui.timeline_panel import TimelinePanel
from media_studio.config.settings_manager import SettingsManager
from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.utils.path_utils import open_path, resolve_directory, unique_path
from media_studio.media_info.ffprobe import MediaInfo


class AudioPage(QWidget):
    """오디오 추출 및 변환 화면."""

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
        self.file_path_edit.setPlaceholderText("동영상/오디오 파일 경로")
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

        # Options Popup Dialog (오디오 설정 + 저장 위치)
        self.options_dialog = QDialog(self)
        self.options_dialog.setWindowTitle("오디오 출력 옵션")
        self.options_dialog.setMinimumWidth(460)
        options_dialog_layout = QVBoxLayout(self.options_dialog)
        options_dialog_layout.setContentsMargins(20, 20, 20, 18)
        options_dialog_layout.setSpacing(14)

        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(14)

        settings_group = QGroupBox("오디오 추출 설정")
        settings_form = QFormLayout(settings_group)
        settings_form.setSpacing(8)
        settings_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        settings_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)

        self.format_combo = QComboBox()
        self.format_combo.addItems(["MP3", "Opus", "FLAC", "원본 오디오 유지"])
        self.format_combo.currentTextChanged.connect(self._on_format_changed)
        settings_form.addRow("오디오 형식:", self.format_combo)
        self.format_hint_label = QLabel("")
        self.format_hint_label.setObjectName("fieldHint")
        self.format_hint_label.setWordWrap(True)
        settings_form.addRow(self.format_hint_label)

        self.bitrate_combo = QComboBox()
        self.bitrate_combo.addItems(["320 kbps (최고음질)", "256 kbps", "192 kbps (표준)", "128 kbps", "96 kbps", "64 kbps"])
        settings_form.addRow("비트레이트:", self.bitrate_combo)

        self.sample_rate_combo = QComboBox()
        self.sample_rate_combo.addItems(["원본 유지", "48000 Hz", "44100 Hz"])
        settings_form.addRow("샘플레이트:", self.sample_rate_combo)

        self.channels_combo = QComboBox()
        self.channels_combo.addItems(["원본 유지", "Stereo (2채널)", "Mono (1채널)"])
        settings_form.addRow("오디오 채널:", self.channels_combo)

        right_layout.addWidget(settings_group)

        # Output Path Group
        output_group = QGroupBox("저장 위치")
        output_layout = QVBoxLayout(output_group)
        output_row = QHBoxLayout()
        self.output_path_edit = QLineEdit()
        self.output_path_edit.setMinimumWidth(0)
        self.output_path_edit.setPlaceholderText("저장될 오디오 파일 경로")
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

        self.extract_btn = QPushButton("내보내기")
        self.extract_btn.setProperty("primary", True)
        self.extract_btn.setMinimumWidth(116)
        self.extract_btn.setFixedHeight(36)
        self.extract_btn.clicked.connect(self._on_extract_clicked)
        action_bar.addWidget(self.extract_btn)

        main_layout.addLayout(action_bar)
        self._update_format_hint()
        self._update_options_summary()

    def _update_format_hint(self) -> None:
        hints = {
            "MP3": "모든 기기에서 재생되는 가장 범용적인 음악 형식 (권장)",
            "Opus": "용량이 작으면서 음질이 좋은 최신 형식 (웹·디스코드 추천)",
            "FLAC": "음질 손실 없는 무손실 원본 형식 (용량 큼)",
            "원본 오디오 유지": "다시 변환하지 않고 영상 속 소리만 빠르게 그대로 꺼냅니다",
        }
        self.format_hint_label.setText(hints.get(self.format_combo.currentText(), ""))

    def _open_options_dialog(self) -> None:
        self.options_dialog.exec()
        self._update_options_summary()

    def _update_options_summary(self) -> None:
        fmt = self.format_combo.currentText()
        bitrate = self.bitrate_combo.currentText().split(" (")[0]
        if fmt == "FLAC" or fmt == "원본 오디오 유지":
            self.options_summary_label.setText(fmt)
        else:
            self.options_summary_label.setText(f"{fmt} · {bitrate}")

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
        """프로그램 설정의 기본 오디오 포맷을 반영한다."""
        fmt = str(settings.get("default_audio_format", "mp3")).strip().lower()
        text_map = {"mp3": "MP3", "opus": "Opus", "flac": "FLAC"}
        index = self.format_combo.findText(text_map.get(fmt, "MP3"))
        if index >= 0:
            self.format_combo.setCurrentIndex(index)

    def _selected_extension(self, source: Optional[str] = None) -> str:
        fmt = self.format_combo.currentText().upper()
        if "OPUS" in fmt:
            return ".opus"
        if "FLAC" in fmt:
            return ".flac"
        if "원본" in fmt:
            src = str(source or self.current_media_path or "")
            suffix = Path(src).suffix.lower() if src else ""
            if suffix in {".mp3", ".opus", ".flac", ".m4a", ".wav", ".ogg", ".webm", ".mka"}:
                return suffix
            if suffix in {".mp4", ".mov", ".m4v"}:
                return ".m4a"
            if suffix == ".mkv":
                return ".mka"
            return ".m4a"
        return ".mp3"

    def _on_format_changed(self, fmt_text: str) -> None:
        fmt = fmt_text.upper()
        is_stream_copy = "원본" in fmt
        # 스트림 복사(원본 유지)는 비트레이트/샘플레이트/채널 재인코딩 옵션을
        # 적용할 수 없으므로, 조용히 무시되지 않도록 UI에서 비활성화한다.
        self.bitrate_combo.setEnabled(not is_stream_copy and "FLAC" not in fmt)
        self.sample_rate_combo.setEnabled(not is_stream_copy)
        self.channels_combo.setEnabled(not is_stream_copy)
        if hasattr(self, "format_hint_label"):
            self._update_format_hint()

        current = self.output_path_edit.text().strip()
        if current:
            target = Path(current).with_suffix(self._selected_extension())
            if self.current_media_path and target.resolve() == Path(self.current_media_path).resolve():
                target = target.with_name(f"{target.stem}_converted{target.suffix}")
            self.output_path_edit.setText(str(target))

    def _on_file_path_return(self) -> None:
        text = self.file_path_edit.text().strip()
        if Path(text).exists():
            self.load_media(text)

    def load_media(self, file_path: str) -> None:
        self._resume_preview_on_show = False
        self.current_media_path = file_path
        self.file_path_edit.setText(file_path)
        self.preview_panel.load_media(file_path)

        p = Path(file_path)
        out_dir = resolve_directory(self.settings_manager.get("default_output_directory"))
        default_out = unique_path(
            out_dir / f"{p.stem}{self._selected_extension()}",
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
            "미디어 파일 선택",
            "",
            "미디어 파일 (*.mp4 *.mkv *.webm *.mov *.mp3 *.opus *.flac *.m4a *.wav);;모든 파일 (*.*)",
        )
        if file_path:
            self.load_media(file_path)

    def _browse_save_as(self) -> None:
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "저장 파일 지정",
            self.output_path_edit.text() or "output.mp3",
            "오디오 파일 (*.mp3 *.opus *.flac);;모든 파일 (*.*)",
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

    def _on_extract_clicked(self) -> None:
        if not self.file_path_edit.text().strip():
            QMessageBox.warning(self, "경고", "오디오를 추출할 파일 또는 URL을 지정해주세요.")
            return

        out_path = self.output_path_edit.text().strip()
        if not out_path:
            QMessageBox.warning(self, "경고", "저장할 파일 경로를 지정해주세요.")
            return

        input_path = self.file_path_edit.text().strip()
        expected_ext = self._selected_extension(source=input_path)
        target = Path(out_path)
        if target.suffix.lower() != expected_ext:
            target = target.with_suffix(expected_ext)
        if Path(input_path).exists() and target.resolve() == Path(input_path).resolve():
            target = target.with_name(f"{target.stem}_converted{target.suffix}")
        out_path = str(target)
        if out_path != self.output_path_edit.text().strip():
            self.output_path_edit.setText(out_path)

        start_sec, end_sec = self.timeline_panel.get_range()
        fmt_text = self.format_combo.currentText().upper()
        fmt = "mp3"
        if "OPUS" in fmt_text:
            fmt = "opus"
        elif "FLAC" in fmt_text:
            fmt = "flac"
        elif "원본" in fmt_text:
            fmt = "copy"

        bitrate = "320k"
        br_text = self.bitrate_combo.currentText()
        if "kbps" in br_text:
            bitrate = br_text.split()[0] + "k"

        sample_rate = None
        sr_text = self.sample_rate_combo.currentText()
        if "Hz" in sr_text:
            sample_rate = sr_text.split()[0]

        channels = None
        ch_text = self.channels_combo.currentText()
        if "Stereo" in ch_text:
            channels = 2
        elif "Mono" in ch_text:
            channels = 1

        # 스트림 복사에는 재인코딩 옵션이 적용되지 않는다(애초에 의미 없음).
        if fmt == "copy":
            bitrate = None
            sample_rate = None
            channels = None

        settings = {
            "type": "audio",
            "input_path": input_path,
            "output_path": out_path,
            "format": fmt,
            "bitrate": bitrate,
            "sample_rate": sample_rate,
            "channels": channels,
            "start_time": start_sec if start_sec > 0 else None,
            "end_time": end_sec if (self.preview_panel.get_duration_seconds() > 0 and end_sec < self.preview_panel.get_duration_seconds()) else None,
        }
        self.convert_requested.emit(settings)
