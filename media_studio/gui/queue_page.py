"""작업 대기열 화면 (Queue Page).

실행 중이거나 대기 중인 다운로드 및 변환 작업 목록, 진행률, 취소를 관리한다.
"""

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


class QueuePage(QWidget):
    """작업 대기열 및 진행 상황 관리 화면."""

    cancel_task_requested = Signal(str)  # task_id
    cancel_all_requested = Signal()
    retry_task_requested = Signal(str)  # task_id
    retry_all_failed_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        # Header
        title_label = QLabel("작업 대기열 (Task Queue)")
        title_label.setObjectName("sectionTitle")
        layout.addWidget(title_label)

        desc_label = QLabel("실행 중이거나 대기 중인 미디어 다운로드 및 변환 작업을 관리합니다.")
        desc_label.setObjectName("sectionDescription")
        desc_label.setWordWrap(True)
        layout.addWidget(desc_label)

        # Table
        self.table = QTableWidget()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels(["작업 이름", "유형", "원본 소스", "상태", "진행률", "관리"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setColumnWidth(4, 150)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAccessibleName("작업 대기열")
        layout.addWidget(self.table)

        self.empty_label = QLabel("진행 중인 작업이 없습니다.")
        self.empty_label.setObjectName("sectionDescription")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty_label)

        # Action bar
        btn_bar = QHBoxLayout()
        self.clear_completed_btn = QPushButton("완료된 항목 정리")
        self.clear_completed_btn.clicked.connect(self.clear_completed)
        btn_bar.addWidget(self.clear_completed_btn)

        self.retry_failed_btn = QPushButton("실패 항목 재시도")
        self.retry_failed_btn.clicked.connect(self.retry_all_failed_requested.emit)
        btn_bar.addWidget(self.retry_failed_btn)

        btn_bar.addStretch()

        self.cancel_all_btn = QPushButton("전체 작업 취소")
        self.cancel_all_btn.setProperty("danger", True)
        self.cancel_all_btn.clicked.connect(self.cancel_all_requested.emit)
        btn_bar.addWidget(self.cancel_all_btn)

        layout.addLayout(btn_bar)
        self._update_empty_state()

    def add_or_update_task(
        self,
        task_id: str,
        name: str,
        task_type: str,
        source: str,
        status: str,
        progress: int = 0,
    ) -> None:
        """작업 행을 추가하거나 기존 행을 갱신한다."""
        row_count = self.table.rowCount()
        target_row = -1

        for r in range(row_count):
            item = self.table.item(r, 0)
            if item and item.data(Qt.ItemDataRole.UserRole) == task_id:
                target_row = r
                break

        if target_row == -1:
            sorting_enabled = self.table.isSortingEnabled()
            self.table.setSortingEnabled(False)
            target_row = row_count
            self.table.insertRow(target_row)

            # Task Name item with task_id in UserRole
            name_item = QTableWidgetItem(name)
            name_item.setData(Qt.ItemDataRole.UserRole, task_id)
            self.table.setItem(target_row, 0, name_item)

            type_item = QTableWidgetItem(task_type.upper())
            self.table.setItem(target_row, 1, type_item)

            source_item = QTableWidgetItem(source)
            self.table.setItem(target_row, 2, source_item)

            status_item = QTableWidgetItem(status)
            self.table.setItem(target_row, 3, status_item)

            # Progress Bar widget
            p_bar = QProgressBar()
            p_bar.setRange(0, 100)
            p_bar.setValue(progress)
            self.table.setCellWidget(target_row, 4, p_bar)

            # Cancel button widget
            cancel_btn = QPushButton("취소")
            cancel_btn.setProperty("danger", True)
            cancel_btn.clicked.connect(lambda checked=False, tid=task_id: self.cancel_task_requested.emit(tid))
            self.table.setCellWidget(target_row, 5, cancel_btn)
            self.table.setSortingEnabled(sorting_enabled)
        else:
            # Update
            self.table.item(target_row, 0).setText(name)
            self.table.item(target_row, 3).setText(status)
            p_bar = self.table.cellWidget(target_row, 4)
            if isinstance(p_bar, QProgressBar):
                p_bar.setValue(progress)

            # If completed/failed/cancelled, update action button
            if status in ["COMPLETED", "완료"]:
                btn = self.table.cellWidget(target_row, 5)
                if isinstance(btn, QPushButton):
                    btn.setText("완료")
                    btn.setEnabled(False)
            elif status in ["FAILED", "CANCELLED", "실패", "취소됨"]:
                retry_btn = QPushButton("재시도")
                retry_btn.clicked.connect(
                    lambda checked=False, tid=task_id: self.retry_task_requested.emit(tid)
                )
                self.table.setCellWidget(target_row, 5, retry_btn)
            else:
                cancel_btn = QPushButton("취소")
                cancel_btn.setProperty("danger", True)
                cancel_btn.clicked.connect(
                    lambda checked=False, tid=task_id: self.cancel_task_requested.emit(tid)
                )
                self.table.setCellWidget(target_row, 5, cancel_btn)
        self._update_empty_state()

    def clear_completed(self) -> None:
        """완료되었거나 취소된 작업을 목록에서 제거한다."""
        r = self.table.rowCount() - 1
        while r >= 0:
            status_item = self.table.item(r, 3)
            if status_item and status_item.text() in ["COMPLETED", "FAILED", "CANCELLED", "완료", "실패", "취소됨"]:
                self.table.removeRow(r)
            r -= 1
        self._update_empty_state()

    def _update_empty_state(self) -> None:
        self.empty_label.setVisible(self.table.rowCount() == 0)
        self.clear_completed_btn.setEnabled(self.table.rowCount() > 0)
        has_active = any(
            self.table.item(row, 3)
            and self.table.item(row, 3).text() not in ["COMPLETED", "FAILED", "CANCELLED", "완료", "실패", "취소됨"]
            for row in range(self.table.rowCount())
        )
        has_failed = any(
            self.table.item(row, 3)
            and self.table.item(row, 3).text() in ["FAILED", "CANCELLED", "실패", "취소됨"]
            for row in range(self.table.rowCount())
        )
        self.cancel_all_btn.setEnabled(has_active)
        self.retry_failed_btn.setEnabled(has_failed)
