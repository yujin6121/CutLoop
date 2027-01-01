"""작업 기록 화면 (History Page).

완료된 미디어 다운로드 및 변환 내역을 카드 리스트 형태로 최신순 조회하고,
검색·종류별 필터·파일 열기·폴더 열기·개별/전체 삭제를 지원한다.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QMouseEvent, QShowEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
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
_HISTORY_PAGE_SIZE = 100


def format_task_type(task_type: str) -> str:
    """작업 유형 키를 초보자 친화적인 한국어 라벨로 변환한다."""
    key = (task_type or "").strip().lower()
    return _TYPE_LABELS.get(key, task_type.upper() if task_type else "-")


@dataclass
class _HistoryRow:
    """기록 카드 렌더링용 데이터."""

    entry_id: str
    date_str: str
    title: str
    task_type: str
    output_path: str
    size_str: str


class _HistoryCard(QFrame):
    """단일 작업 기록 카드 위젯."""

    open_requested = Signal(str)
    folder_requested = Signal(str)
    remove_requested = Signal(object)

    def __init__(self, entry: _HistoryRow, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.entry = entry
        self.setObjectName("historyCard")

        p = Path(entry.output_path) if entry.output_path else None
        self.file_exists = bool(p and p.exists())
        if entry.output_path:
            self.setToolTip(entry.output_path)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 14, 12)
        layout.setSpacing(14)

        # 왼쪽: 종류 배지
        badge = QLabel(format_task_type(entry.task_type))
        badge.setObjectName("historyTypeBadge")
        badge.setProperty("taskType", (entry.task_type or "").strip().lower())
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedWidth(68)
        badge.setFixedHeight(26)
        layout.addWidget(badge)

        # 가운데: 제목 + 메타 정보
        info_col = QVBoxLayout()
        info_col.setContentsMargins(0, 0, 0, 0)
        info_col.setSpacing(4)

        title_text = entry.title if (self.file_exists or not entry.output_path) else f"{entry.title}  (파일 없음)"
        self.title_label = QLabel(title_text)
        self.title_label.setObjectName("historyCardTitle")
        self.title_label.setWordWrap(True)
        info_col.addWidget(self.title_label)

        meta_parts: list[str] = []
        if entry.date_str:
            meta_parts.append(entry.date_str[:16] if len(entry.date_str) >= 16 else entry.date_str)
        if entry.size_str and entry.size_str != "-":
            meta_parts.append(entry.size_str)
        if p:
            loc = f"{p.parent.name}/{p.name}" if p.parent.name else p.name
            meta_parts.append(loc)

        self.meta_label = QLabel("  ·  ".join(meta_parts))
        self.meta_label.setObjectName("historyCardMeta")
        self.meta_label.setWordWrap(True)
        info_col.addWidget(self.meta_label)

        layout.addLayout(info_col, stretch=1)

        # 오른쪽: 동작 버튼
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self.open_btn = QPushButton("열기")
        self.open_btn.setProperty("primary", self.file_exists)
        self.open_btn.setEnabled(self.file_exists)
        self.open_btn.setFixedHeight(32)
        self.open_btn.setMinimumWidth(56)
        self.open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_btn.setToolTip(
            "결과 파일 바로 열기" if self.file_exists else "파일이 이동되었거나 삭제되었습니다"
        )
        self.open_btn.clicked.connect(lambda: self.open_requested.emit(self.entry.output_path))
        btn_row.addWidget(self.open_btn)

        self.folder_btn = QPushButton("폴더")
        self.folder_btn.setFixedHeight(32)
        self.folder_btn.setMinimumWidth(56)
        self.folder_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.folder_btn.setToolTip("저장된 폴더 열기")
        self.folder_btn.clicked.connect(lambda: self.folder_requested.emit(self.entry.output_path))
        btn_row.addWidget(self.folder_btn)

        self.delete_btn = QPushButton("삭제")
        self.delete_btn.setFixedHeight(32)
        self.delete_btn.setMinimumWidth(56)
        self.delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.delete_btn.setToolTip("목록에서만 삭제 (실제 파일은 유지됩니다)")
        self.delete_btn.clicked.connect(lambda: self.remove_requested.emit(self.entry))
        btn_row.addWidget(self.delete_btn)

        layout.addLayout(btn_row)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if self.file_exists and self.entry.output_path:
            self.open_requested.emit(self.entry.output_path)
        super().mouseDoubleClickEvent(event)


class HistoryPage(QWidget):
    """카드 기반 작업 기록 및 결과 파일 관리 화면."""

    clear_all_requested = Signal()
    remove_entry_requested = Signal(str)  # entry_id

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._entries: list[_HistoryRow] = []
        self._cards: list[_HistoryCard] = []
        self._selected_type: str = "all"
        self._visible_limit = _HISTORY_PAGE_SIZE
        self._matching_count = 0
        self._needs_render = False
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(14)

        # 상단 헤더 (제목 + 건수 + 전체 삭제)
        header_row = QHBoxLayout()
        header_row.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        title_label = QLabel("작업 기록")
        title_label.setObjectName("sectionTitle")
        title_col.addWidget(title_label)

        desc_label = QLabel("완료된 다운로드와 변환 결과물입니다. 카드를 더블클릭하거나 '열기'로 바로 재생할 수 있어요.")
        desc_label.setObjectName("sectionDescription")
        desc_label.setWordWrap(True)
        title_col.addWidget(desc_label)
        header_row.addLayout(title_col, stretch=1)

        self.count_label = QLabel("")
        self.count_label.setObjectName("fieldHint")
        header_row.addWidget(self.count_label)

        self.clear_btn = QPushButton("전체 기록 삭제")
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.clicked.connect(self._clear_all)
        header_row.addWidget(self.clear_btn)

        layout.addLayout(header_row)

        # 검색창
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("제목이나 파일 이름으로 검색...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._on_filter_changed)
        layout.addWidget(self.search_edit)

        # 종류별 필터 필 버튼
        pill_row = QHBoxLayout()
        pill_row.setSpacing(6)
        self.filter_group = QButtonGroup(self)
        self.filter_group.setExclusive(True)
        self.filter_buttons: dict[str, QPushButton] = {}

        filter_items = [
            ("all", "전체"),
            ("download", "다운로드"),
            ("video", "동영상"),
            ("audio", "오디오"),
            ("gif", "GIF"),
            ("image", "이미지"),
        ]
        for key, label in filter_items:
            btn = QPushButton(label)
            btn.setObjectName("historyFilterPill")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            if key == "all":
                btn.setChecked(True)
            btn.clicked.connect(lambda checked=False, k=key: self._set_type_filter(k))
            self.filter_group.addButton(btn)
            self.filter_buttons[key] = btn
            pill_row.addWidget(btn)
        pill_row.addStretch()
        layout.addLayout(pill_row)

        # 카드 리스트 영역 (스크롤)
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.cards_container = QWidget()
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(0, 2, 0, 2)
        self.cards_layout.setSpacing(10)
        self.cards_layout.addStretch()

        self.scroll_area.setWidget(self.cards_container)
        layout.addWidget(self.scroll_area, stretch=1)

        self.load_more_btn = QPushButton("더 보기")
        self.load_more_btn.clicked.connect(self._load_more)
        layout.addWidget(self.load_more_btn)

        # 빈 상태 안내 박스
        self.empty_frame = QFrame()
        self.empty_frame.setObjectName("historyEmptyFrame")
        empty_layout = QVBoxLayout(self.empty_frame)
        empty_layout.setContentsMargins(24, 40, 24, 40)
        empty_layout.setSpacing(6)
        empty_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.empty_label = QLabel("아직 완료된 작업 기록이 없습니다.")
        self.empty_label.setObjectName("historyCardTitle")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.empty_label)

        self.empty_sub_label = QLabel("영상 다운로드나 변환을 완료하면 여기에 자동으로 정리됩니다.")
        self.empty_sub_label.setObjectName("sectionDescription")
        self.empty_sub_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.empty_sub_label)

        layout.addWidget(self.empty_frame, stretch=1)
        self._update_empty_state()

    def _set_type_filter(self, task_type: str) -> None:
        self._selected_type = task_type
        btn = self.filter_buttons.get(task_type)
        if btn and not btn.isChecked():
            btn.setChecked(True)
        self._visible_limit = _HISTORY_PAGE_SIZE
        self._render_cards()

    def _on_filter_changed(self, _text: str) -> None:
        self._visible_limit = _HISTORY_PAGE_SIZE
        self._render_cards()

    def _load_more(self) -> None:
        self._visible_limit += _HISTORY_PAGE_SIZE
        self._render_cards()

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
        self._visible_limit = _HISTORY_PAGE_SIZE
        if not prepend and not self.isVisible():
            self._needs_render = True
            return
        self._render_cards()

    def showEvent(self, event: QShowEvent) -> None:
        if self._needs_render:
            self._needs_render = False
            self._render_cards()
        super().showEvent(event)

    def _filtered_entries(self) -> list[_HistoryRow]:
        keyword = self.search_edit.text().strip().lower()
        result: list[_HistoryRow] = []
        for entry in self._entries:
            if self._selected_type != "all" and entry.task_type.lower() != self._selected_type:
                continue
            if keyword:
                haystack = f"{entry.title} {entry.output_path}".lower()
                if keyword not in haystack:
                    continue
            result.append(entry)
        return result

    def _clear_card_widgets(self) -> None:
        for card in self._cards:
            self.cards_layout.removeWidget(card)
            card.deleteLater()
        self._cards.clear()

    def _render_cards(self) -> None:
        self._clear_card_widgets()
        visible = self._filtered_entries()
        self._matching_count = len(visible)

        # 마지막 stretch 직전에 순서대로 삽입
        for idx, entry in enumerate(visible[: self._visible_limit]):
            card = _HistoryCard(entry, self.cards_container)
            card.open_requested.connect(self._open_file)
            card.folder_requested.connect(self._open_folder)
            card.remove_requested.connect(self._remove_entry)
            self.cards_layout.insertWidget(idx, card)
            self._cards.append(card)

        self._update_empty_state()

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
        self._render_cards()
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
        self._render_cards()
        self.clear_all_requested.emit()

    def _update_empty_state(self) -> None:
        total = len(self._entries)
        shown = len(self._cards)
        self.load_more_btn.setVisible(self._matching_count > shown)
        self.load_more_btn.setText(f"더 보기 ({shown} / {self._matching_count}건)")
        if total == 0:
            self.empty_label.setText("아직 완료된 작업 기록이 없습니다.")
            self.empty_sub_label.setText("영상 다운로드나 변환을 완료하면 여기에 자동으로 정리됩니다.")
            self.empty_frame.setVisible(True)
            self.scroll_area.setVisible(False)
            self.count_label.setText("")
        elif self._matching_count == 0:
            self.empty_label.setText("조건에 맞는 기록이 없습니다.")
            self.empty_sub_label.setText("검색어를 지우거나 다른 종류 탭을 선택해 보세요.")
            self.empty_frame.setVisible(True)
            self.scroll_area.setVisible(False)
            self.count_label.setText(f"전체 {total}건 중 0건")
        else:
            self.empty_frame.setVisible(False)
            self.scroll_area.setVisible(True)
            if shown == self._matching_count:
                self.count_label.setText(f"총 {self._matching_count}건")
            else:
                self.count_label.setText(f"{shown} / {self._matching_count}건")
        self.clear_btn.setEnabled(total > 0)
