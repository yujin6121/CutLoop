"""GIF 작업 화면 (Gif Page).

구간 선택, 해상도, FPS, 색상 수, 디더링 설정 및 GIF 변환을 담당한다.
"""

from pathlib import Path
from typing import Optional
import os
import subprocess
import sys

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QHideEvent, QMovie, QShowEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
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
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from media_studio.gui.preview_panel import PreviewPanel
from media_studio.gui.timeline_panel import TimelinePanel
from media_studio.config.settings_manager import SettingsManager
from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.processors.gif_processor import (
    GifProcessor,
    OPTIMIZE_BALANCED,
    OPTIMIZE_MAX,
    OPTIMIZE_NONE,
)
from media_studio.utils.path_utils import open_path, resolve_directory, unique_path
from media_studio.media_info.ffprobe import MediaInfo

# 인라인 미리보기 카드의 미리보기 최대 높이 (px)
GIF_PREVIEW_MAX_HEIGHT = 180

# 용량 프리셋: 실측(6초·움직임 있는 영상 기준) 결과를 근거로 구성.
# 선택 시 아래 해상도/FPS/색상/디더 콤보 값을 자동 설정한다 (이후 개별 조정 가능).
GIF_PRESETS: dict[str, Optional[dict[str, str]]] = {
    "사용자 설정 (직접 조정)": None,
    "고화질 (640×360 · 15fps · 128색)": {
        "resolution": "640×360 (표준)",
        "fps": "15 FPS (기본)",
        "colors": "128 Colors",
        "dither": "sierra2_4a (부드러운 디더링)",
    },
    "표준 (480×270 · 12fps · 64색)": {
        "resolution": "480×270",
        "fps": "12 FPS",
        "colors": "64 Colors",
        "dither": "none (없음)",
    },
    "작은 용량 (320×180 · 10fps · 32색)": {
        "resolution": "320×180 (저용량)",
        "fps": "10 FPS",
        "colors": "32 Colors",
        "dither": "none (없음)",
    },
    "최소 용량 (240×135 · 8fps · 16색)": {
        "resolution": "240×135 (최소)",
        "fps": "8 FPS",
        "colors": "16 Colors",
        "dither": "none (없음)",
    },
}


class GifPage(QWidget):
    """GIF 제작 및 변환 화면."""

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
        self._gif_movie: Optional[QMovie] = None
        self._resume_preview_on_show = False
        self._resume_gif_on_show = False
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

        # Options Popup Dialog (GIF 설정 + 저장 위치)
        self.options_dialog = QDialog(self)
        self.options_dialog.setWindowTitle("GIF 출력 옵션")
        self.options_dialog.setMinimumWidth(460)
        options_dialog_layout = QVBoxLayout(self.options_dialog)
        options_dialog_layout.setContentsMargins(20, 20, 20, 18)
        options_dialog_layout.setSpacing(14)

        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(14)

        settings_group = QGroupBox("GIF 설정")
        settings_form = QFormLayout(settings_group)
        settings_form.setSpacing(8)
        settings_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        settings_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)

        # 용량 프리셋: 아래 해상도/FPS/색상/디더 값을 한 번에 설정 (이후 개별 조정 가능)
        self.preset_combo = QComboBox()
        self.preset_combo.addItems(list(GIF_PRESETS.keys()))
        self.preset_combo.currentTextChanged.connect(self._apply_preset)
        settings_form.addRow("용량 프리셋:", self.preset_combo)

        self.resolution_combo = QComboBox()
        self.resolution_combo.addItems(["640×360 (표준)", "480×270", "320×180 (저용량)", "240×135 (최소)", "800×450", "1280×720 (고화질)", "원본 유지"])
        settings_form.addRow("해상도:", self.resolution_combo)

        self.fps_combo = QComboBox()
        # 실제 적용 fps는 GIF 지연 단위(10ms)와 원본 fps에 따라 자동 보정되며,
        # 변환 완료 후 하단 상태에 표시된다.
        self.fps_combo.addItems(["15 FPS (기본)", "12 FPS", "10 FPS", "8 FPS", "5 FPS", "24 FPS", "30 FPS"])
        settings_form.addRow("프레임 레이트:", self.fps_combo)

        fps_hint = QLabel(
            "GIF 특성상 30fps 요청 시 부드러운 25fps로 자동 보정될 수 있습니다."
        )
        fps_hint.setObjectName("fieldHint")
        fps_hint.setWordWrap(True)
        settings_form.addRow(fps_hint)

        self.colors_combo = QComboBox()
        self.colors_combo.addItems(["256 Colors (기본)", "128 Colors", "64 Colors", "32 Colors", "16 Colors"])
        settings_form.addRow("색상 수:", self.colors_combo)

        self.dither_combo = QComboBox()
        self.dither_combo.addItems([
            "sierra2_4a (부드러운 디더링)",
            "bayer (움직임에 안정적)",
            "floyd_steinberg",
            "none (없음)",
        ])
        settings_form.addRow("디더링:", self.dither_combo)

        # 용량 최적화 모드: diff 팔레트(기본) / gifsicle 최대 압축 / 최적화 없음
        self.optimize_combo = QComboBox()
        gifsicle_label = (
            "최대 압축 (gifsicle 설치됨)"
            if GifProcessor.gifsicle_available()
            else "최대 압축 (gifsicle 미설치 · diff만 적용)"
        )
        self.optimize_combo.addItem("표준 최적화 (권장)", OPTIMIZE_BALANCED)
        self.optimize_combo.addItem(gifsicle_label, OPTIMIZE_MAX)
        self.optimize_combo.addItem("최적화 없음", OPTIMIZE_NONE)
        self.optimize_combo.setCurrentIndex(0)
        settings_form.addRow("용량 최적화:", self.optimize_combo)

        self.loop_spin = QSpinBox()
        self.loop_spin.setRange(0, 100)
        self.loop_spin.setValue(0)
        self.loop_spin.setSpecialValueText("0 (무한 반복)")
        settings_form.addRow("반복 횟수:", self.loop_spin)

        size_hint = QLabel(
            "용량을 줄이려면 해상도와 색상 수를 먼저 낮추면 가장 효과적입니다."
        )
        size_hint.setObjectName("fieldHint")
        size_hint.setWordWrap(True)
        settings_form.addRow(size_hint)

        right_layout.addWidget(settings_group)

        # Output Path Group
        output_group = QGroupBox("저장 위치")
        output_layout = QVBoxLayout(output_group)
        output_row = QHBoxLayout()
        self.output_path_edit = QLineEdit()
        self.output_path_edit.setMinimumWidth(0)
        self.output_path_edit.setPlaceholderText("저장될 GIF 파일 경로")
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

        # 인라인 결과 미리보기 카드: GIF 완료 시 표시 (QMovie 애니메이션)
        self.result_frame = QFrame()
        self.result_frame.setObjectName("gifResultFrame")
        result_layout = QVBoxLayout(self.result_frame)
        result_layout.setContentsMargins(12, 12, 12, 12)
        result_layout.setSpacing(6)

        self.gif_preview_label = QLabel()
        self.gif_preview_label.setObjectName("gifResultPreview")
        self.gif_preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.gif_preview_label.setMaximumHeight(GIF_PREVIEW_MAX_HEIGHT)
        result_layout.addWidget(self.gif_preview_label)

        self.gif_result_info_label = QLabel("")
        self.gif_result_info_label.setObjectName("fieldHint")
        self.gif_result_info_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.gif_result_info_label.setWordWrap(True)
        result_layout.addWidget(self.gif_result_info_label)

        self.result_frame.hide()
        main_layout.addWidget(self.result_frame)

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

        # 결과 빠른 열기 버튼: 변환 완료 후 활성화된다
        self.open_file_btn = QPushButton("파일 열기")
        self.open_file_btn.setEnabled(False)
        self.open_file_btn.clicked.connect(self._open_output_file)
        action_bar.addWidget(self.open_file_btn)

        self.open_folder_btn = QPushButton("폴더 열기")
        self.open_folder_btn.setEnabled(False)
        self.open_folder_btn.clicked.connect(self._open_output_folder)
        action_bar.addWidget(self.open_folder_btn)

        self.options_btn = QPushButton("옵션 설정")
        self.options_btn.setMinimumWidth(96)
        self.options_btn.clicked.connect(self._open_options_dialog)
        action_bar.addWidget(self.options_btn)

        self.generate_btn = QPushButton("내보내기")
        self.generate_btn.setProperty("primary", True)
        self.generate_btn.setMinimumWidth(116)
        self.generate_btn.setFixedHeight(36)
        self.generate_btn.clicked.connect(self._on_generate_clicked)
        action_bar.addWidget(self.generate_btn)

        main_layout.addLayout(action_bar)
        self._update_options_summary()

    def _open_options_dialog(self) -> None:
        self.options_dialog.exec()
        self._update_options_summary()

    def _update_options_summary(self) -> None:
        res = self.resolution_combo.currentText().split(" (")[0]
        fps = self.fps_combo.currentText().split(" (")[0]
        colors = self.colors_combo.currentText().split(" (")[0]
        self.options_summary_label.setText(f"GIF · {res} · {fps} · {colors}")

    def apply_settings(self, settings: dict) -> None:
        """프로그램 설정의 기본 GIF 값을 화면에 반영한다."""
        width = int(settings.get("default_gif_width", 640) or 640)
        height = int(settings.get("default_gif_height", 360) or 360)
        fps = int(settings.get("default_gif_fps", 15) or 15)
        colors = int(settings.get("default_gif_colors", 256) or 256)

        resolution_prefix = f"{width}×{height}"
        resolution_index = next(
            (
                i
                for i in range(self.resolution_combo.count())
                if self.resolution_combo.itemText(i).startswith(resolution_prefix)
            ),
            -1,
        )
        if resolution_index < 0:
            self.resolution_combo.addItem(f"{resolution_prefix} (설정 기본값)")
            resolution_index = self.resolution_combo.count() - 1
        self.resolution_combo.setCurrentIndex(resolution_index)

        fps_prefix = f"{fps} FPS"
        fps_index = next(
            (
                i
                for i in range(self.fps_combo.count())
                if self.fps_combo.itemText(i).startswith(fps_prefix)
            ),
            -1,
        )
        if fps_index < 0:
            self.fps_combo.addItem(fps_prefix)
            fps_index = self.fps_combo.count() - 1
        self.fps_combo.setCurrentIndex(fps_index)

        colors_prefix = f"{colors} Colors"
        colors_index = next(
            (
                i
                for i in range(self.colors_combo.count())
                if self.colors_combo.itemText(i).startswith(colors_prefix)
            ),
            -1,
        )
        if colors_index < 0:
            self.colors_combo.addItem(colors_prefix)
            colors_index = self.colors_combo.count() - 1
        self.colors_combo.setCurrentIndex(colors_index)

    def _apply_preset(self, preset_name: str) -> None:
        """선택한 용량 프리셋 값을 해상도/FPS/색상/디더 콤보에 반영한다."""
        preset = GIF_PRESETS.get(preset_name)
        if not preset:
            return
        for combo, key in (
            (self.resolution_combo, "resolution"),
            (self.fps_combo, "fps"),
            (self.colors_combo, "colors"),
            (self.dither_combo, "dither"),
        ):
            value = preset.get(key)
            if value is not None:
                idx = combo.findText(value)
                if idx >= 0:
                    combo.setCurrentIndex(idx)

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
        default_out = unique_path(out_dir / f"{p.stem}.gif", source=p)
        self.output_path_edit.setText(str(default_out))

    def hideEvent(self, event: QHideEvent) -> None:
        self._resume_preview_on_show = self.preview_panel.is_playing()
        if self._resume_preview_on_show:
            self.preview_panel.pause()
        self._resume_gif_on_show = bool(
            self._gif_movie and self._gif_movie.state() == QMovie.MovieState.Running
        )
        if self._resume_gif_on_show:
            self._gif_movie.setPaused(True)
        super().hideEvent(event)

    def showEvent(self, event: QShowEvent) -> None:
        if self._resume_preview_on_show:
            self.preview_panel.play()
            self._resume_preview_on_show = False
        if self._resume_gif_on_show and self._gif_movie:
            self._gif_movie.setPaused(False)
            self._resume_gif_on_show = False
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
            self.output_path_edit.text() or "output.gif",
            "GIF 파일 (*.gif);;모든 파일 (*.*)",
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

    def _on_generate_clicked(self) -> None:
        if not self.file_path_edit.text().strip():
            QMessageBox.warning(self, "경고", "GIF로 제작할 동영상 파일이나 URL을 지정해주세요.")
            return

        out_path = self.output_path_edit.text().strip()
        if not out_path:
            QMessageBox.warning(self, "경고", "저장할 파일 경로를 지정해주세요.")
            return
        if Path(out_path).suffix.lower() != ".gif":
            out_path = str(Path(out_path).with_suffix(".gif"))
            self.output_path_edit.setText(out_path)

        start_sec, end_sec = self.timeline_panel.get_range()
        fps_text = self.fps_combo.currentText()
        fps = int(fps_text.split()[0])

        res_text = self.resolution_combo.currentText()
        width = 640
        height = 360
        if "×" in res_text:
            dims = res_text.split()[0].split("×")
            width, height = int(dims[0]), int(dims[1])
        elif "원본" in res_text:
            width, height = -1, -1

        colors_text = self.colors_combo.currentText()
        colors = int(colors_text.split()[0])

        dither = self.dither_combo.currentText().split()[0]

        settings = {
            "type": "gif",
            "input_path": self.file_path_edit.text().strip(),
            "output_path": out_path,
            "start_time": start_sec,
            "end_time": end_sec,
            "fps": fps,
            "width": width,
            "height": height,
            "colors": colors,
            "dither": dither,
            "loop": self.loop_spin.value(),
            "optimize": self.optimize_combo.currentData() or OPTIMIZE_BALANCED,
        }
        self.convert_requested.emit(settings)

    # ------------------------------------------------------------------
    # 결과 표시 / 빠른 열기
    # ------------------------------------------------------------------

    def set_completed_output(self, output_path: str) -> None:
        """작업 완료 출력물을 표시한다: 빠른 열기 버튼 활성화 + 인라인 미리보기."""
        self.last_output_path = output_path
        self._clear_gif_movie()

        p = Path(output_path)
        if p.exists() and p.is_file():
            self.open_file_btn.setEnabled(True)
            self.open_folder_btn.setEnabled(True)

            # 파일 크기 표시 (MB)
            size_bytes = p.stat().st_size
            self.gif_result_info_label.setText(f"{p.name} · {size_bytes / (1024 * 1024):.2f} MB")

            # 애니메이션 미리보기 (비율 유지, 높이 상한 적용)
            movie = QMovie(str(p))
            if movie.isValid():
                natural = self._natural_movie_size(movie, str(p))
                scaled = self._scaled_preview_size(natural)
                if scaled.isValid() and not scaled.isEmpty():
                    movie.setScaledSize(scaled)
                movie.setCacheMode(QMovie.CacheMode.CacheNone)
                self.gif_preview_label.setMovie(movie)
                self._gif_movie = movie
                movie.start()
                if not self.isVisible() and movie.state() == QMovie.MovieState.Running:
                    movie.setPaused(True)
                    self._resume_gif_on_show = True
            else:
                self.gif_preview_label.setMovie(None)
                self.gif_preview_label.setText("미리보기를 표시할 수 없습니다")

            self.result_frame.show()
        else:
            self.open_file_btn.setEnabled(False)
            self.open_folder_btn.setEnabled(False)
            self.gif_result_info_label.setText("")
            self.gif_preview_label.setMovie(None)
            self.gif_preview_label.setText("")
            self.result_frame.hide()

    @staticmethod
    def _natural_movie_size(movie: QMovie, path: str) -> QSize:
        """QMovie의 원본 프레임 크기를 구한다 (아직 로드 전이면 첫 프레임을 점프해 확인)."""
        size = movie.currentPixmap().size()
        if size.isValid() and not size.isEmpty():
            return size
        if movie.jumpToFrame(0):
            size = movie.currentPixmap().size()
        return size

    @staticmethod
    def _scaled_preview_size(natural: QSize, max_height: int = GIF_PREVIEW_MAX_HEIGHT) -> QSize:
        """원본 크기를 비율을 유지한 채 max_height 이하로 축소한다 (확대는 하지 않음)."""
        if not natural.isValid() or natural.isEmpty() or natural.height() <= 0:
            return QSize()
        if natural.height() <= max_height:
            return natural
        scale = max_height / natural.height()
        return QSize(
            max(1, round(natural.width() * scale)),
            max(1, round(natural.height() * scale)),
        )

    def _clear_gif_movie(self) -> None:
        """이전 미리보기 무비를 안전하게 정지/해제한다."""
        if self._gif_movie is None:
            return
        movie, self._gif_movie = self._gif_movie, None
        self._resume_gif_on_show = False
        try:
            if movie.state() != QMovie.MovieState.NotRunning:
                movie.stop()
        except RuntimeError:
            pass
        try:
            self.gif_preview_label.setMovie(None)
        except RuntimeError:
            pass

    def _open_path(self, folder: bool = False) -> None:
        """완료된 출력물(또는 그 폴더)을 OS 기본 앱으로 연다."""
        open_path(self.last_output_path, folder=folder)

    def _open_output_file(self) -> None:
        self._open_path()

    def _open_output_folder(self) -> None:
        self._open_path(folder=True)
