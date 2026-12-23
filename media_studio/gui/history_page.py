"""작업 기록 화면 (History Page).

완료된 미디어 다운로드 및 변환 내역을 최신순으로 조회하고,
검색·유형 필터·결과 파일 열기·폴더 열기·개별/전체 삭제를 지원한다.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

_TYPE_LABELS: dict[str, str] = {
    "download": "다운로드",
    "video": "동영상",
    "audio": "오디오",
    "gif": "GIF",
    "image": "이미지",
}


def format_task_type(task_type: str) -> str:
    """작업 유형 키를 초보자 친화적인 한국어 라벨로 변환한다."""
    key = (task_type or "").strip().lower()
    return _TYPE_LABELS.get(key, task_type.upper() if task_type else "-")


@dataclass
class _HistoryRow:
    """테이블 렌더링용 내부 기록 데이터."""

    entry_id: str
    date_str: str
    title: str
    task_type: str
    output_path: str
    size_str: str


class HistoryPage(QWidget):
    """작업 기록 및 결과 파일 관리 화면."""

    clear_all_requested = Signal()
    remove_entry_requested = Signal(str)  # entry_id

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._entries: list[_HistoryRow] = []
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 20)
        layout.setSpacing(12)

        title_label = QLabel("작업 기록")
        title_label.setObjectName("sectionTitle")
        layout.addWidget(title_label)

        desc_label = QLabel(
            "완료된 다운로드와 변환 결과물 목록입니다. 항목을 더블클릭하면 파일이 바로 열립니다."
        )
        desc_label.setObjectName("sectionDescription")
        desc_label.setWordWrap(True)
        layout.addWidget(desc_label)

        # 검색 + 유형 필터 바
        filter_bar = QHBoxLayout()
        filter_bar.setSpacing(8)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("제목 또는 파일 이름으로 검색...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._render_table)
        filter_bar.addWidget(self.search_edit, stretch=1)

        self.type_filter_combo = QComboBox()
        self.type_filter_combo.addItem("전체 종류", "all")
        self.type_filter_combo.addItem("다운로드", "download")
        self.type_filter_combo.addItem("동영상", "video")
        self.type_filter_combo.addItem("오디오", "audio")
        self.type_filter_combo.addItem("GIF", "gif")
        self.type_filter_combo.addItem("이미지", "image")
        self.type_filter_combo.setMinimumWidth(120)
        self.type_filter_combo.currentIndexChanged.connect(self._render_table)
        filter_bar.addWidget(self.type_filter_combo)

        layout.addLayout(filter_bar)

        self.table = QTableWidget()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels(["일시", "제목", "종류", "파일 위치", "크기", "동작"])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(5, 206)

        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        # setCellWidget(동작 버튼)이 정렬 시 행과 어긋나는 문제를 막기 위해 최신순으로 직접 관리한다.
        self.table.setSortingEnabled(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAccessibleName("작업 기록")
        self.table.cellDoubleClicked.connect(self._on_row_double_clicked)
        layout.addWidget(self.table, stretch=1)

        self.empty_label = QLabel("아직 완료된 작업 기록이 없습니다.")
        self.empty_label.setObjectName("sectionDescription")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty_label)

        btn_bar = QHBoxLayout()
        self.count_label = QLabel("")
        self.count_label.setObjectName("fieldHint")
        btn_bar.addWidget(self.count_label)

        btn_bar.addStretch()

        self.clear_btn = QPushButton("전체 기록 삭제")
        self.clear_btn.clicked.connect(self._clear_all)
        btn_bar.addWidget(self.clear_btn)

        layout.addLayout(btn_bar)
        self._update_empty_state()

    def add_history_entry(
        self,
        date_str: str,
        title: str,
        task_type: str,
        output_path: str,
        size_str: str = "-",
        entry_id: str = "",
        prepend: bool = True,
    ) -> None:
        """기록 항목을 추가한다. 기본값(prepend=True)으로 최신 항목이 맨 위에 표시된다."""
        entry = _HistoryRow(
            entry_id=entry_id,
            date_str=date_str,
            title=title,
            task_type=task_type,
            output_path=output_path,
            size_str=size_str,
        )
        if prepend:
            self._entries.insert(0, entry)
        else:
            self._entries.append(entry)
        self._render_table()

    def _filtered_entries(self) -> list[_HistoryRow]:
        keyword = self.search_edit.text().strip().lower()
        selected_type = self.type_filter_combo.currentData() or "all"
        result: list[_HistoryRow] = []
        for entry in self._entries:
            if selected_type != "all" and entry.task_type.lower() != selected_type:
                continue
            if keyword:
                haystack = f"{entry.title} {entry.output_path}".lower()
                if keyword not in haystack:
                    continue
            result.append(entry)
        return result

    def _render_table(self) -> None:
        visible = self._filtered_entries()
        self.table.setRowCount(0)

        for row, entry in enumerate(visible):
            self.table.insertRow(row)
            self.table.setRowHeight(row, 44)

            p = Path(entry.output_path) if entry.output_path else None
            file_exists = bool(p and p.exists())

            short_date = entry.date_str[:16] if len(entry.date_str) >= 16 else entry.date_str
            date_item = QTableWidgetItem(short_date)
            date_item.setToolTip(entry.date_str)
            self.table.setItem(row, 0, date_item)

            display_title = entry.title if file_exists or not entry.output_path else f"{entry.title} (파일 없음)"
            title_item = QTableWidgetItem(display_title)
            title_item.setData(Qt.ItemDataRole.UserRole, entry.output_path)
            title_item.setToolTip(entry.title)
            self.table.setItem(row, 1, title_item)

            type_item = QTableWidgetItem(format_task_type(entry.task_type))
            type_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, 2, type_item)

            if p:
                display_loc = f"{p.parent.name}/{p.name}" if p.parent.name else p.name
            else:
                display_loc = "-"
            loc_item = QTableWidgetItem(display_loc)
            loc_item.setToolTip(entry.output_path)
            self.table.setItem(row, 3, loc_item)

            size_item = QTableWidgetItem(entry.size_str)
            size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row, 4, size_item)

            action_widget = QWidget()
            action_layout = QHBoxLayout(action_widget)
            action_layout.setContentsMargins(6, 4, 6, 4)
            action_layout.setSpacing(6)

            open_btn = QPushButton("열기")
            open_btn.setFixedHeight(30)
            open_btn.setEnabled(file_exists)
            open_btn.setToolTip("결과 파일 실행" if file_exists else "파일이 이동되었거나 삭제되었습니다")
            open_btn.clicked.connect(lambda checked=False, path=entry.output_path: self._open_file(path))
            action_layout.addWidget(open_btn)

            folder_btn = QPushButton("폴더")
            folder_btn.setFixedHeight(30)
            folder_btn.setToolTip("저장된 폴더 열기")
            folder_btn.clicked.connect(lambda checked=False, path=entry.output_path: self._open_folder(path))
            action_layout.addWidget(folder_btn)

            del_btn = QPushButton("삭제")
            del_btn.setFixedHeight(30)
            del_btn.setToolTip("이 기록만 목록에서 삭제 (실제 파일은 유지)")
            del_btn.clicked.connect(lambda checked=False, e=entry: self._remove_entry(e))
            action_layout.addWidget(del_btn)

            self.table.setCellWidget(row, 5, action_widget)

        self._update_empty_state()

    def _on_row_double_clicked(self, row: int, _col: int) -> None:
        item = self.table.item(row, 1)
        if item:
            path = item.data(Qt.ItemDataRole.UserRole)
            if path:
                self._open_file(str(path))

    def _open_file(self, path: str) -> None:
        p = Path(path)
        if not p.exists():
            QMessageBox.warning(
                self,
                "파일 없음",
                f"파일이 이동되었거나 삭제되어 열 수 없습니다.\n\n경로: {path}",
            )
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p.resolve())))

    def _open_folder(self, path: str) -> None:
        p = Path(path)
        folder = p if p.is_dir() else p.parent
        if not folder.exists():
            QMessageBox.warning(self, "폴더 없음", f"폴더가 존재하지 않습니다.\n\n경로: {folder}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder.resolve())))

    def _remove_entry(self, entry: _HistoryRow) -> None:
        if entry in self._entries:
            self._entries.remove(entry)
        self._render_table()
        if entry.entry_id:
            self.remove_entry_requested.emit(entry.entry_id)

    def _clear_all(self) -> None:
        if not self._entries:
            return
        reply = QMessageBox.question(
            self,
            "기록 삭제",
            "모든 작업 기록을 삭제하시겠습니까?\n(저장된 실제 파일은 삭제되지 않습니다.)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._entries.clear()
        self._render_table()
        self.clear_all_requested.emit()

    def _update_empty_state(self) -> None:
        total = len(self._entries)
        shown = self.table.rowCount()
        if total == 0:
            self.empty_label.setText("아직 완료된 작업 기록이 없습니다.")
            self.empty_label.setVisible(True)
            self.table.setVisible(False)
            self.count_label.setText("")
        elif shown == 0:
            self.empty_label.setText("검색 조건에 맞는 기록이 없습니다.")
            self.empty_label.setVisible(True)
            self.table.setVisible(False)
            self.count_label.setText(f"전체 {total}건 중 0건 표시")
        else:
            self.empty_label.setVisible(False)
            self.table.setVisible(True)
            if shown == total:
                self.count_label.setText(f"총 {total}건")
            else:
                self.count_label.setText(f"전체 {total}건 중 {shown}건 표시")
        self.clear_btn.setEnabled(total > 0)
