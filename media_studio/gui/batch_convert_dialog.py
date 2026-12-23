"""다중 파일 일괄 변환 다이얼로그 (BatchConvertDialog).

여러 로컬 미디어 파일을 한 번에 선택해 동일한 출력 형식으로 작업 대기열에 추가한다.
"""

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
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
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from media_studio.gui.layout_utils import make_responsive
from media_studio.utils.path_utils import default_output_directory, unique_path

BATCH_PRESETS: list[tuple[str, str, str, dict]] = [
    ("MP4 동영상 변환 (H.264)", "video", ".mp4", {"video_codec": "libx264", "crf": 23, "include_audio": True}),
    ("MKV 동영상 변환 (H.264)", "video", ".mkv", {"video_codec": "libx264", "crf": 23, "include_audio": True}),
    ("WEBM 동영상 변환 (VP9)", "video", ".webm", {"video_codec": "libvpx-vp9", "crf": 30, "include_audio": True}),
    ("MP3 오디오 추출 (320k)", "audio", ".mp3", {"format": "mp3", "bitrate": "320k"}),
    ("Opus 오디오 추출 (192k)", "audio", ".opus", {"format": "opus", "bitrate": "192k"}),
    ("FLAC 오디오 추출 (무손실)", "audio", ".flac", {"format": "flac"}),
    ("GIF 제작 (640×360 · 15fps)", "gif", ".gif", {"fps": 15, "width": 640, "height": 360, "colors": 256, "dither": "sierra2_4a", "optimize": "balanced"}),
]


class BatchConvertDialog(QDialog):
    """다중 파일 일괄 변환 설정 및 대기열 추가 다이얼로그."""

    queue_requested = Signal(list)  # list[dict]

    def __init__(
        self,
        files: Optional[list[str]] = None,
        output_dir: str = "CutLoop",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.output_dir = output_dir
        self._files: list[str] = []

        self.setWindowTitle("일괄 변환 (Batch Convert)")
        self.setMinimumSize(580, 460)
        self.resize(640, 520)
        self._init_ui()
        make_responsive(self)

        if files:
            self.add_files(files)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        title = QLabel("다중 파일 일괄 변환")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        desc = QLabel("선택한 모든 파일을 지정한 형식으로 작업 대기열에 한 번에 추가합니다.")
        desc.setObjectName("sectionDescription")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        # File list group
        list_group = QGroupBox("변환할 파일 목록")
        list_layout = QVBoxLayout(list_group)
        list_layout.setSpacing(8)

        self.file_list = QListWidget()
        self.file_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        list_layout.addWidget(self.file_list)

        list_btn_row = QHBoxLayout()
        self.add_btn = QPushButton("파일 추가")
        self.add_btn.clicked.connect(self._browse_add_files)
        list_btn_row.addWidget(self.add_btn)

        self.remove_btn = QPushButton("선택 제거")
        self.remove_btn.clicked.connect(self._remove_selected)
        list_btn_row.addWidget(self.remove_btn)

        self.clear_btn = QPushButton("전체 비우기")
        self.clear_btn.clicked.connect(self._clear_files)
        list_btn_row.addWidget(self.clear_btn)

        list_btn_row.addStretch()

        self.count_label = QLabel("0개 파일")
        self.count_label.setObjectName("fieldHint")
        list_btn_row.addWidget(self.count_label)
        list_layout.addLayout(list_btn_row)
        layout.addWidget(list_group, stretch=1)

        # Output options group
        opts_group = QGroupBox("출력 설정")
        opts_form = QFormLayout(opts_group)
        opts_form.setSpacing(10)

        self.preset_combo = QComboBox()
        for label, task_type, ext, extra in BATCH_PRESETS:
            self.preset_combo.addItem(label, userData=(task_type, ext, extra))
        opts_form.addRow("변환 형식:", self.preset_combo)

        dir_row = QHBoxLayout()
        self.output_dir_edit = QLineEdit(str(self.output_dir))
        dir_row.addWidget(self.output_dir_edit)

        self.browse_dir_btn = QPushButton("폴더 선택")
        self.browse_dir_btn.clicked.connect(self._browse_output_dir)
        dir_row.addWidget(self.browse_dir_btn)
        opts_form.addRow("저장 폴더:", dir_row)

        layout.addWidget(opts_group)

        # Action buttons
        btn_row = QHBoxLayout()
        self.cancel_btn = QPushButton("취소")
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.cancel_btn)

        btn_row.addStretch()

        self.enqueue_btn = QPushButton("대기열에 일괄 추가")
        self.enqueue_btn.setProperty("primary", True)
        self.enqueue_btn.clicked.connect(self._enqueue_all)
        btn_row.addWidget(self.enqueue_btn)
        layout.addLayout(btn_row)

        self._update_count()

    def add_files(self, paths: list[str]) -> None:
        """중복 없이 파일 경로를 목록에 추가한다."""
        existing = set(self._files)
        for path in paths:
            clean = str(path).strip()
            if not clean or clean in existing:
                continue
            self._files.append(clean)
            existing.add(clean)
            self.file_list.addItem(clean)
        self._update_count()

    def _browse_add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "일괄 변환할 파일 선택",
            "",
            "미디어 파일 (*.mp4 *.mkv *.webm *.mov *.avi *.mp3 *.opus *.flac *.m4a *.wav);;모든 파일 (*.*)",
        )
        if paths:
            self.add_files(paths)

    def _remove_selected(self) -> None:
        rows = sorted((idx.row() for idx in self.file_list.selectedIndexes()), reverse=True)
        for row in rows:
            item = self.file_list.takeItem(row)
            if item is not None:
                path = item.text()
                if path in self._files:
                    self._files.remove(path)
        self._update_count()

    def _clear_files(self) -> None:
        self._files.clear()
        self.file_list.clear()
        self._update_count()

    def _browse_output_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "저장 폴더 선택", self.output_dir_edit.text())
        if d:
            self.output_dir_edit.setText(d)

    def _update_count(self) -> None:
        count = len(self._files)
        self.count_label.setText(f"{count}개 파일")
        self.enqueue_btn.setEnabled(count > 0)

    def build_queue_items(self) -> list[dict]:
        """현재 설정으로 대기열 작업 payload 목록을 생성한다."""
        task_type, ext, extra = self.preset_combo.currentData()
        out_dir = Path(
            self.output_dir_edit.text().strip()
            or self.output_dir
            or str(default_output_directory())
        )
        out_dir.mkdir(parents=True, exist_ok=True)

        items: list[dict] = []
        used_paths: set[str] = set()
        for src in self._files:
            src_p = Path(src)
            suffix = "_converted" if task_type == "video" else ""
            candidate = unique_path(out_dir / f"{src_p.stem}{suffix}{ext}", source=src_p)
            # 같은 배치 내에서 동일한 파일명(서로 다른 폴더의 같은 stem) 충돌 방지
            counter = 1
            while str(candidate) in used_paths:
                candidate = out_dir / f"{src_p.stem}{suffix}_{counter}{ext}"
                counter += 1
            used_paths.add(str(candidate))

            settings = dict(extra)
            settings["type"] = task_type
            settings["input_path"] = src
            settings["output_path"] = str(candidate)
            items.append({
                "task_type": task_type,
                "settings": settings,
                "name": candidate.name,
                "source": src,
            })
        return items

    def _enqueue_all(self) -> None:
        if not self._files:
            QMessageBox.information(self, "파일 필요", "변환할 파일을 하나 이상 추가해주세요.")
            return
        items = self.build_queue_items()
        self.queue_requested.emit(items)
        self.accept()
