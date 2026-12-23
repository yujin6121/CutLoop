"""작업 기록 화면 (History Page).

완료된 미디어 다운로드 및 변환 내역을 조회하고, 결과 파일 열기 및 저장 폴더 확인을 지원한다.
"""

import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


class HistoryPage(QWidget):
    """작업 기록 및 결과 파일 관리 화면."""

    clear_all_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        title_label = QLabel("작업 기록 (History)")
        title_label.setObjectName("sectionTitle")
        layout.addWidget(title_label)

        desc_label = QLabel("완료된 미디어 처리 결과물을 확인하고 재생하거나 저장 위치를 엽니다.")
        desc_label.setObjectName("sectionDescription")
        desc_label.setWordWrap(True)
        layout.addWidget(desc_label)

        self.table = QTableWidget()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels(["일시", "미디어 제목", "작업 유형", "저장 경로", "크기", "동작"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAccessibleName("작업 기록")
        layout.addWidget(self.table)

        self.empty_label = QLabel("아직 완료된 작업 기록이 없습니다.")
        self.empty_label.setObjectName("sectionDescription")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty_label)

        btn_bar = QHBoxLayout()
        self.clear_btn = QPushButton("전체 기록 삭제")
        self.clear_btn.clicked.connect(self._clear_all)
        btn_bar.addWidget(self.clear_btn)

        btn_bar.addStretch()
        layout.addLayout(btn_bar)
        self._update_empty_state()

    def add_history_entry(
        self,
        date_str: str,
        title: str,
        task_type: str,
        output_path: str,
        size_str: str = "-",
    ) -> None:
        """기록 행 추가."""
        sorting_enabled = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        row = self.table.rowCount()
        self.table.insertRow(row)

        self.table.setItem(row, 0, QTableWidgetItem(date_str))
        self.table.setItem(row, 1, QTableWidgetItem(title))
        self.table.setItem(row, 2, QTableWidgetItem(task_type.upper()))
        self.table.setItem(row, 3, QTableWidgetItem(output_path))
        self.table.setItem(row, 4, QTableWidgetItem(size_str))

        action_widget = QWidget()
        action_layout = QHBoxLayout(action_widget)
        action_layout.setContentsMargins(4, 2, 4, 2)
        action_layout.setSpacing(6)

        open_btn = QPushButton("파일 열기")
        open_btn.clicked.connect(lambda checked=False, p=output_path: self._open_file(p))
        action_layout.addWidget(open_btn)

        folder_btn = QPushButton("폴더 열기")
        folder_btn.clicked.connect(lambda checked=False, p=output_path: self._open_folder(p))
        action_layout.addWidget(folder_btn)

        self.table.setCellWidget(row, 5, action_widget)
        self.table.setSortingEnabled(sorting_enabled)
        self._update_empty_state()

    def _open_file(self, path: str) -> None:
        p = Path(path)
        if not p.exists():
            QMessageBox.warning(self, "오류", f"파일이 존재하지 않습니다:\n{path}")
            return
        if sys.platform == "darwin":
            subprocess.run(["open", str(p)])
        elif sys.platform == "win32":
            os.startfile(str(p))
        else:
            subprocess.run(["xdg-open", str(p)])

    def _open_folder(self, path: str) -> None:
        p = Path(path)
        folder = p.parent if p.is_file() or not p.is_dir() else p
        if not folder.exists():
            QMessageBox.warning(self, "오류", f"폴더가 존재하지 않습니다:\n{folder}")
            return
        if sys.platform == "darwin":
            subprocess.run(["open", str(folder)])
        elif sys.platform == "win32":
            os.startfile(str(folder))
        else:
            subprocess.run(["xdg-open", str(folder)])

    def _clear_all(self) -> None:
        if self.table.rowCount() == 0:
            return
        reply = QMessageBox.question(
            self,
            "기록 삭제",
            "모든 작업 기록을 삭제하시겠습니까?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.table.setRowCount(0)
        self._update_empty_state()
        self.clear_all_requested.emit()

    def _update_empty_state(self) -> None:
        self.empty_label.setVisible(self.table.rowCount() == 0)
        self.clear_btn.setEnabled(self.table.rowCount() > 0)
