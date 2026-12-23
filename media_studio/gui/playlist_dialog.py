"""유튜브 재생목록 조회 및 선택 다운로드 다이얼로그 (PlaylistDownloadDialog)."""

from pathlib import Path
from typing import Optional
import warnings

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from media_studio.downloaders.yt_dlp_downloader import PlaylistEntry, YtDlpDownloader
from media_studio.gui.layout_utils import make_responsive
from media_studio.gui.preview_panel import format_time
from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.utils.validators import sanitize_filename


class PlaylistFetchWorker(QThread):
    """재생목록 항목 비동기 조회 워커 (협력적 취소 지원)."""

    playlist_ready = Signal(str, list)  # (playlist_title, list[PlaylistEntry])
    error_occurred = Signal(str)

    def __init__(self, downloader: YtDlpDownloader, url: str, parent: Optional[object] = None) -> None:
        super().__init__(parent)
        self.downloader = downloader
        self.url = url
        self._is_cancelled = False

    def cancel(self) -> None:
        self._is_cancelled = True

    def run(self) -> None:
        if self._is_cancelled:
            return
        try:
            title, entries = self.downloader.extract_playlist_info(self.url)
            if not self._is_cancelled:
                self.playlist_ready.emit(title, entries)
        except Exception as e:
            if not self._is_cancelled:
                self.error_occurred.emit(str(e))


class PlaylistDownloadDialog(QDialog):
    """유튜브 재생목록에서 항목을 선택해 작업 대기열에 추가하는 다이얼로그."""

    queue_requested = Signal(list)  # list[dict]

    _active_workers: list = []

    def __init__(
        self,
        url: str,
        output_dir: str = "output",
        auto_fetch: bool = True,
        parent: Optional[QWidget] = None,
        ffmpeg_manager: Optional[FFmpegManager] = None,
        default_quality: str = "best",
        audio_format: str = "mp3",
    ) -> None:
        super().__init__(parent)
        self.url = url.strip()
        self.output_dir = output_dir
        self.ffmpeg_manager = ffmpeg_manager
        self.default_quality = default_quality
        self.audio_format = audio_format.lower()
        self.downloader = YtDlpDownloader(output_dir=output_dir, ffmpeg_manager=ffmpeg_manager)
        self.entries: list[PlaylistEntry] = []
        self.fetch_worker: Optional[PlaylistFetchWorker] = None

        self.setWindowTitle("YouTube 재생목록 다운로드")
        self.setMinimumSize(600, 520)
        self.resize(680, 600)
        self._init_ui()
        make_responsive(self)

        if auto_fetch and self.url:
            self._start_fetch()

    def closeEvent(self, event) -> None:
        worker = self.fetch_worker
        if worker is not None and worker.isRunning():
            worker.cancel()
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                for sig_name in ("playlist_ready", "error_occurred"):
                    try:
                        getattr(worker, sig_name).disconnect()
                    except (TypeError, RuntimeError):
                        pass
            worker.wait(500)
            if worker.isRunning():
                if worker not in self._active_workers:
                    self._active_workers.append(worker)
                try:
                    worker.finished.connect(worker.deleteLater)
                    worker.finished.connect(
                        lambda w=worker: PlaylistDownloadDialog._discard_worker(w)
                    )
                except (TypeError, RuntimeError):
                    pass
        super().closeEvent(event)

    @classmethod
    def _discard_worker(cls, worker) -> None:
        try:
            cls._active_workers.remove(worker)
        except ValueError:
            pass

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        url_header = QLabel(f"URL: {self.url}")
        url_header.setObjectName("urlDialogHeader")
        url_header.setWordWrap(True)
        layout.addWidget(url_header)

        self.title_label = QLabel("재생목록 정보를 가져오는 중입니다...")
        self.title_label.setObjectName("sectionTitle")
        self.title_label.setWordWrap(True)
        layout.addWidget(self.title_label)

        # Checklist group
        list_group = QGroupBox("다운로드할 항목 선택")
        list_layout = QVBoxLayout(list_group)
        list_layout.setSpacing(8)

        select_row = QHBoxLayout()
        self.select_all_btn = QPushButton("전체 선택")
        self.select_all_btn.clicked.connect(lambda: self._set_all_checked(True))
        select_row.addWidget(self.select_all_btn)

        self.deselect_all_btn = QPushButton("전체 해제")
        self.deselect_all_btn.clicked.connect(lambda: self._set_all_checked(False))
        select_row.addWidget(self.deselect_all_btn)

        select_row.addStretch()

        self.count_label = QLabel("0 / 0 선택됨")
        self.count_label.setObjectName("fieldHint")
        select_row.addWidget(self.count_label)
        list_layout.addLayout(select_row)

        self.entry_list = QListWidget()
        self.entry_list.itemChanged.connect(lambda _item: self._update_selected_count())
        list_layout.addWidget(self.entry_list)
        layout.addWidget(list_group, stretch=1)

        # Options group
        self.opts_group = QGroupBox("다운로드 옵션")
        opts_form = QFormLayout(self.opts_group)
        opts_form.setSpacing(10)

        type_row = QHBoxLayout()
        self.radio_video = QRadioButton("동영상 다운로드 (MP4)")
        self.radio_video.setChecked(True)
        self.radio_video.toggled.connect(self._on_type_toggled)
        type_row.addWidget(self.radio_video)

        self.radio_audio = QRadioButton(f"오디오만 추출 ({self.audio_format.upper()})")
        self.radio_audio.toggled.connect(self._on_type_toggled)
        type_row.addWidget(self.radio_audio)
        type_row.addStretch()
        opts_form.addRow("다운로드 형식:", type_row)

        self.quality_combo = QComboBox()
        self.quality_combo.addItems(["최고 화질 (Best)", "2160p", "1440p", "1080p", "720p", "480p", "360p"])
        if self.default_quality and self.default_quality.lower() != "best":
            idx = self.quality_combo.findText(self.default_quality)
            if idx >= 0:
                self.quality_combo.setCurrentIndex(idx)
        opts_form.addRow("영상 화질:", self.quality_combo)

        dir_row = QHBoxLayout()
        self.save_dir_edit = QLineEdit(str(self.output_dir))
        dir_row.addWidget(self.save_dir_edit)

        self.browse_btn = QPushButton("폴더 선택")
        self.browse_btn.clicked.connect(self._browse_dir)
        dir_row.addWidget(self.browse_btn)
        opts_form.addRow("저장 폴더:", dir_row)

        layout.addWidget(self.opts_group)
        self.opts_group.setEnabled(False)

        self.status_label = QLabel("유튜브 서버에서 재생목록을 불러오는 중...")
        self.status_label.setObjectName("urlDialogStatus")
        self.status_label.setWordWrap(True)
        self._set_status_state("loading")
        layout.addWidget(self.status_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)
        layout.addWidget(self.progress_bar)

        btn_row = QHBoxLayout()
        self.cancel_btn = QPushButton("취소")
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.cancel_btn)

        btn_row.addStretch()

        self.queue_btn = QPushButton("선택 항목 대기열에 추가")
        self.queue_btn.setProperty("primary", True)
        self.queue_btn.setEnabled(False)
        self.queue_btn.clicked.connect(self._queue_selected)
        btn_row.addWidget(self.queue_btn)
        layout.addLayout(btn_row)

    def _set_status_state(self, state: str) -> None:
        self.status_label.setProperty("state", state)
        style = self.status_label.style()
        style.unpolish(self.status_label)
        style.polish(self.status_label)

    def _start_fetch(self) -> None:
        self.fetch_worker = PlaylistFetchWorker(self.downloader, self.url)
        self.fetch_worker.playlist_ready.connect(self._on_playlist_ready)
        self.fetch_worker.error_occurred.connect(self._on_playlist_error)
        self.fetch_worker.start()

    def _on_playlist_ready(self, title: str, entries: list[PlaylistEntry]) -> None:
        self.entries = entries
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100 if entries else 0)
        self.title_label.setText(f"{title} ({len(entries)}개 영상)")

        self.entry_list.blockSignals(True)
        self.entry_list.clear()
        for entry in entries:
            dur = f" [{format_time(entry.duration)}]" if entry.duration > 0 else ""
            item = QListWidgetItem(f"{entry.index}. {entry.title}{dur}")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self.entry_list.addItem(item)
        self.entry_list.blockSignals(False)

        self._update_selected_count()
        self.opts_group.setEnabled(bool(entries))
        self.queue_btn.setEnabled(bool(entries))
        if entries:
            self.status_label.setText("원하는 항목을 선택하고 대기열에 추가하세요.")
            self._set_status_state("success")
        else:
            self.status_label.setText("재생목록에서 다운로드 가능한 영상을 찾지 못했습니다.")
            self._set_status_state("error")

    def _on_playlist_error(self, err_msg: str) -> None:
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setText(f"재생목록 조회 실패: {err_msg[:120]}")
        self._set_status_state("error")
        QMessageBox.warning(self, "조회 오류", f"재생목록 정보를 불러올 수 없습니다.\n\n원인: {err_msg}")

    def _set_all_checked(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self.entry_list.blockSignals(True)
        for i in range(self.entry_list.count()):
            self.entry_list.item(i).setCheckState(state)
        self.entry_list.blockSignals(False)
        self._update_selected_count()

    def _update_selected_count(self) -> None:
        total = self.entry_list.count()
        selected = sum(
            1
            for i in range(total)
            if self.entry_list.item(i).checkState() == Qt.CheckState.Checked
        )
        self.count_label.setText(f"{selected} / {total} 선택됨")
        self.queue_btn.setEnabled(selected > 0)

    def _on_type_toggled(self) -> None:
        self.quality_combo.setEnabled(self.radio_video.isChecked())

    def _browse_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "저장 폴더 선택", self.save_dir_edit.text())
        if d:
            self.save_dir_edit.setText(d)

    def build_queue_payloads(self) -> list[dict]:
        """체크된 항목들로 DownloadTask 설정 목록을 만든다."""
        out_dir = Path(self.save_dir_edit.text().strip() or self.output_dir or "output")
        out_dir.mkdir(parents=True, exist_ok=True)
        is_audio = self.radio_audio.isChecked()
        quality_str = self.quality_combo.currentText()
        quality = quality_str.split()[0] if "p" in quality_str else "best"

        payloads: list[dict] = []
        for i in range(self.entry_list.count()):
            item = self.entry_list.item(i)
            if item.checkState() != Qt.CheckState.Checked:
                continue
            entry: PlaylistEntry = item.data(Qt.ItemDataRole.UserRole)
            safe_title = sanitize_filename(entry.title)
            payloads.append({
                "url": entry.url,
                "output_dir": str(out_dir),
                "audio_only": is_audio,
                "quality": quality,
                "format": self.audio_format,
                "output_template": f"{entry.index:02d}_{safe_title}.%(ext)s",
                "title": entry.title,
            })
        return payloads

    def _queue_selected(self) -> None:
        payloads = self.build_queue_payloads()
        if not payloads:
            QMessageBox.information(self, "선택 필요", "다운로드할 항목을 하나 이상 선택해주세요.")
            return
        self.queue_requested.emit(payloads)
        self.accept()
