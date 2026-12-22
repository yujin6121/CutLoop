"""구간 선택 타임라인 패널 (TimelinePanel).

시작 시간, 종료 시간을 지정하고 현재 재생 위치를 반영하거나 구간 미리보기를 지원한다.
"""

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from media_studio.gui.preview_panel import format_time


class TimelinePanel(QFrame):
    """영상/오디오 구간 선택 패널."""

    range_changed = Signal(float, float)  # (start_seconds, end_seconds)
    preview_requested = Signal(float, float)  # (start_seconds, end_seconds)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("timelinePanel")
        self.total_duration: float = 0.0
        self.current_position: float = 0.0

        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # Header
        header_layout = QHBoxLayout()
        title_label = QLabel("구간 설정 (Trimming)")
        title_label.setObjectName("timelineTitle")
        title_label.setWordWrap(True)
        header_layout.addWidget(title_label)

        header_layout.addStretch()

        self.duration_info_label = QLabel("선택 길이: 00:00")
        self.duration_info_label.setObjectName("timelineDurationInfo")
        self.duration_info_label.setWordWrap(True)
        header_layout.addWidget(self.duration_info_label)

        layout.addLayout(header_layout)

        # Controls use separate rows so the panel remains usable at narrow widths.
        start_row = QHBoxLayout()
        start_row.setSpacing(8)
        start_row.addWidget(QLabel("시작:"))
        self.start_spin = QDoubleSpinBox()
        self.start_spin.setRange(0.0, 999999.0)
        self.start_spin.setDecimals(2)
        self.start_spin.setSingleStep(1.0)
        self.start_spin.setSuffix(" 초")
        self.start_spin.valueChanged.connect(self._on_values_changed)
        start_row.addWidget(self.start_spin, stretch=1)

        self.set_start_btn = QPushButton("현재 위치")
        self.set_start_btn.setToolTip("현재 재생 위치를 시작 시간으로 설정")
        self.set_start_btn.clicked.connect(self._set_start_current)
        start_row.addWidget(self.set_start_btn)
        layout.addLayout(start_row)

        end_row = QHBoxLayout()
        end_row.setSpacing(8)
        end_row.addWidget(QLabel("종료:"))
        self.end_spin = QDoubleSpinBox()
        self.end_spin.setRange(0.0, 999999.0)
        self.end_spin.setDecimals(2)
        self.end_spin.setSingleStep(1.0)
        self.end_spin.setSuffix(" 초")
        self.end_spin.valueChanged.connect(self._on_values_changed)
        end_row.addWidget(self.end_spin, stretch=1)

        self.set_end_btn = QPushButton("현재 위치")
        self.set_end_btn.setToolTip("현재 재생 위치를 종료 시간으로 설정")
        self.set_end_btn.clicked.connect(self._set_end_current)
        end_row.addWidget(self.set_end_btn)
        layout.addLayout(end_row)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self.preview_btn = QPushButton("구간 미리보기")
        self.preview_btn.clicked.connect(self._request_preview)
        action_row.addWidget(self.preview_btn, stretch=1)

        self.reset_btn = QPushButton("전체 선택")
        self.reset_btn.clicked.connect(self.reset_to_full)
        action_row.addWidget(self.reset_btn, stretch=1)
        layout.addLayout(action_row)

    def set_duration(self, duration: float) -> None:
        """전체 미디어 길이를 설정하고 스핀박스 범위를 조정한다."""
        self.total_duration = max(0.0, duration)
        self.start_spin.blockSignals(True)
        self.end_spin.blockSignals(True)

        self.start_spin.setRange(0.0, self.total_duration)
        self.end_spin.setRange(0.0, self.total_duration)

        # Default: full range if 0
        if self.end_spin.value() <= 0.0 or self.end_spin.value() > self.total_duration:
            self.end_spin.setValue(self.total_duration)

        self.start_spin.blockSignals(False)
        self.end_spin.blockSignals(False)
        self._update_duration_info()

    def update_current_position(self, current_sec: float) -> None:
        """현재 재생 위치를 갱신한다."""
        self.current_position = current_sec

    def _set_start_current(self) -> None:
        if self.current_position <= self.end_spin.value():
            self.start_spin.setValue(self.current_position)
        else:
            self.start_spin.setValue(self.current_position)
            self.end_spin.setValue(self.current_position)

    def _set_end_current(self) -> None:
        if self.current_position >= self.start_spin.value():
            self.end_spin.setValue(self.current_position)
        else:
            self.end_spin.setValue(self.current_position)
            self.start_spin.setValue(self.current_position)

    def _on_values_changed(self) -> None:
        start = self.start_spin.value()
        end = self.end_spin.value()
        if start > end:
            # Swap or constrain
            self.end_spin.blockSignals(True)
            self.end_spin.setValue(start)
            self.end_spin.blockSignals(False)
            end = start

        self._update_duration_info()
        self.range_changed.emit(start, end)

    def _update_duration_info(self) -> None:
        diff = max(0.0, self.end_spin.value() - self.start_spin.value())
        self.duration_info_label.setText(f"선택 길이: {format_time(diff)} ({diff:.2f}s)")

    def _request_preview(self) -> None:
        self.preview_requested.emit(self.start_spin.value(), self.end_spin.value())

    def reset_to_full(self) -> None:
        """전체 구간으로 초기화."""
        self.start_spin.setValue(0.0)
        self.end_spin.setValue(self.total_duration)

    def get_range(self) -> tuple[float, float]:
        """(시작시간, 종료시간) 반환."""
        return self.start_spin.value(), self.end_spin.value()
