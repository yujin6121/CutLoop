"""구간 선택 타임라인 패널 (TimelinePanel).

프리미어 프로(Premiere Pro) 스타일의 인터랙티브 타임라인 트랙(눈금자, 클립 바,
좌/우 트림 핸들, 플레이헤드 스크러빙)과 숫자 기반 정밀 구간 입력을 함께 제공한다.
"""

from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPainterPath, QPen, QPolygonF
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


def _nice_tick_step(duration: float, max_ticks: int = 8) -> float:
    """전체 길이에 맞춰 읽기 좋은 눈금 간격(초)을 고른다."""
    if duration <= 0:
        return 1.0
    candidates = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600]
    for step in candidates:
        if duration / step <= max_ticks:
            return float(step)
    return float(candidates[-1])


class _PremiereTrackWidget(QWidget):
    """프리미어 프로 스타일 인터랙티브 구간 트랙 위젯."""

    range_dragged = Signal(float, float)  # (start_sec, end_sec)
    seek_requested = Signal(float)  # playhead_sec

    _PAD_X = 10.0
    _RULER_H = 22.0
    _HANDLE_W = 10.0

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("premiereTrack")
        self.setMinimumHeight(74)
        self.setMaximumHeight(82)
        self.setMouseTracking(True)

        self._duration: float = 0.0
        self._start: float = 0.0
        self._end: float = 0.0
        self._playhead: float = 0.0

        self._drag_mode: Optional[str] = None  # "start", "end", "window", "playhead"
        self._drag_offset_sec: float = 0.0
        self._drag_window_len: float = 0.0

    def set_state(
        self,
        duration: Optional[float] = None,
        start: Optional[float] = None,
        end: Optional[float] = None,
        playhead: Optional[float] = None,
    ) -> None:
        if duration is not None:
            self._duration = max(0.0, duration)
        if start is not None:
            self._start = max(0.0, min(start, self._duration if self._duration > 0 else start))
        if end is not None:
            self._end = max(self._start, min(end, self._duration if self._duration > 0 else end))
        if playhead is not None:
            self._playhead = max(0.0, min(playhead, self._duration if self._duration > 0 else playhead))
        self.update()

    def _track_rect(self) -> QRectF:
        w = max(1.0, self.width() - self._PAD_X * 2)
        h = max(18.0, self.height() - self._RULER_H - 8.0)
        return QRectF(self._PAD_X, self._RULER_H + 2.0, w, h)

    def _sec_to_x(self, sec: float) -> float:
        rect = self._track_rect()
        if self._duration <= 0:
            return rect.left()
        ratio = max(0.0, min(1.0, sec / self._duration))
        return rect.left() + ratio * rect.width()

    def _x_to_sec(self, x: float) -> float:
        rect = self._track_rect()
        if self._duration <= 0 or rect.width() <= 0:
            return 0.0
        ratio = max(0.0, min(1.0, (x - rect.left()) / rect.width()))
        return ratio * self._duration

    def _hit_test(self, pos: QPointF) -> Optional[str]:
        if self._duration <= 0:
            return None
        rect = self._track_rect()
        if pos.y() <= self._RULER_H + 2.0:
            return "playhead"

        sx = self._sec_to_x(self._start)
        ex = self._sec_to_x(self._end)
        tol = max(10.0, self._HANDLE_W)

        if abs(pos.x() - sx) <= tol and abs(pos.x() - sx) <= abs(pos.x() - ex):
            return "start"
        if abs(pos.x() - ex) <= tol:
            return "end"
        if rect.contains(pos) and sx < pos.x() < ex:
            return "window"
        return "playhead"

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._duration <= 0:
            super().mousePressEvent(event)
            return

        pos = event.position()
        mode = self._hit_test(pos)
        self._drag_mode = mode
        if mode == "window":
            self._drag_offset_sec = self._x_to_sec(pos.x()) - self._start
            self._drag_window_len = self._end - self._start
        elif mode == "playhead":
            sec = self._x_to_sec(pos.x())
            self._playhead = sec
            self.seek_requested.emit(sec)
            self.update()
        elif mode in ("start", "end"):
            self._update_drag(pos.x())
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        if self._drag_mode is not None:
            self._update_drag(pos.x())
            event.accept()
            return

        mode = self._hit_test(pos)
        if mode in ("start", "end"):
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif mode == "window":
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif mode == "playhead":
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag_mode is not None:
            self._drag_mode = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _update_drag(self, x: float) -> None:
        sec = self._x_to_sec(x)
        if self._drag_mode == "start":
            new_start = max(0.0, min(sec, self._end))
            self._start = new_start
            self.range_dragged.emit(self._start, self._end)
        elif self._drag_mode == "end":
            new_end = min(self._duration, max(sec, self._start))
            self._end = new_end
            self.range_dragged.emit(self._start, self._end)
        elif self._drag_mode == "window":
            new_start = sec - self._drag_offset_sec
            new_start = max(0.0, min(new_start, self._duration - self._drag_window_len))
            self._start = new_start
            self._end = new_start + self._drag_window_len
            self.range_dragged.emit(self._start, self._end)
        elif self._drag_mode == "playhead":
            self._playhead = sec
            self.seek_requested.emit(sec)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 테마 감지 (배경 밝기로 라이트/다크 자동 대응)
        bg_luma = self.palette().window().color().lightness()
        is_light = bg_luma > 128

        ruler_text_color = QColor("#6e6e73") if is_light else QColor("#8e8e93")
        tick_color = QColor("#d2d2d7") if is_light else QColor("#3a3a3c")
        track_bg = QColor("#e5e5ea") if is_light else QColor("#18181b")
        track_border = QColor("#c7c7cc") if is_light else QColor("#2c2c2e")
        dim_overlay = QColor(0, 0, 0, 35) if is_light else QColor(0, 0, 0, 115)
        clip_fill = QColor(0, 113, 227, 65) if is_light else QColor(10, 132, 255, 85)
        clip_top_bar = QColor("#0071e3") if is_light else QColor("#0a84ff")
        handle_fill = QColor("#0071e3") if is_light else QColor("#2997ff")
        playhead_color = QColor("#ff3b30") if is_light else QColor("#ff453a")

        rect = self._track_rect()

        # 1. 상단 타임코드 눈금자 (Ruler)
        font = QFont(self.font())
        font.setPointSize(9)
        painter.setFont(font)

        if self._duration > 0:
            step = _nice_tick_step(self._duration, max(4, int(rect.width() // 85)))
            t = 0.0
            while t <= self._duration + 1e-6:
                tx = self._sec_to_x(t)
                painter.setPen(QPen(tick_color, 1))
                painter.drawLine(QPointF(tx, self._RULER_H - 6), QPointF(tx, self._RULER_H))
                painter.setPen(ruler_text_color)
                label = format_time(t)
                painter.drawText(
                    QRectF(tx - 24, 0, 48, self._RULER_H - 6),
                    Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                    label,
                )
                # 중간 보조 눈금
                mid = t + step / 2.0
                if mid < self._duration:
                    mx = self._sec_to_x(mid)
                    painter.setPen(QPen(tick_color, 1))
                    painter.drawLine(QPointF(mx, self._RULER_H - 3), QPointF(mx, self._RULER_H))
                t += step
        else:
            painter.setPen(ruler_text_color)
            painter.drawText(
                QRectF(rect.left(), 0, rect.width(), self._RULER_H),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "미디어를 불러오면 트랙에서 드래그로 구간을 자를 수 있습니다",
            )

        # 2. 트랙 베이스 배경
        base_path = QPainterPath()
        base_path.addRoundedRect(rect, 6, 6)
        painter.fillPath(base_path, track_bg)
        painter.setPen(QPen(track_border, 1))
        painter.drawPath(base_path)

        if self._duration <= 0:
            return

        # 3. 선택된 클립 구간 + 바깥쪽 음영
        sx = self._sec_to_x(self._start)
        ex = self._sec_to_x(self._end)
        clip_w = max(2.0, ex - sx)
        clip_rect = QRectF(sx, rect.top() + 1, clip_w, rect.height() - 2)

        painter.save()
        painter.setClipPath(base_path)

        if sx > rect.left():
            painter.fillRect(QRectF(rect.left(), rect.top(), sx - rect.left(), rect.height()), dim_overlay)
        if ex < rect.right():
            painter.fillRect(QRectF(ex, rect.top(), rect.right() - ex, rect.height()), dim_overlay)

        # 프리미어 프로 스타일 클립 블록 + 상단 컬러 바
        painter.fillRect(clip_rect, clip_fill)
        painter.fillRect(QRectF(clip_rect.left(), clip_rect.top(), clip_rect.width(), 4.0), clip_top_bar)

        # 클립 내부에 미세한 파형/트랙 가이드 라인
        mid_y = rect.center().y() + 2
        painter.setPen(QPen(QColor(255, 255, 255, 30 if not is_light else 70), 1))
        painter.drawLine(QPointF(clip_rect.left() + 6, mid_y), QPointF(clip_rect.right() - 6, mid_y))

        painter.restore()

        # 4. 좌/우 트림 핸들
        hw = self._HANDLE_W
        left_handle = QRectF(sx - hw / 2.0, rect.top(), hw, rect.height())
        right_handle = QRectF(ex - hw / 2.0, rect.top(), hw, rect.height())

        for hrect in (left_handle, right_handle):
            hp = QPainterPath()
            hp.addRoundedRect(hrect, 3, 3)
            painter.fillPath(hp, handle_fill)
            # 핸들 중앙 그립선
            gx = hrect.center().x()
            painter.setPen(QPen(QColor("#ffffff"), 1.2))
            painter.drawLine(QPointF(gx - 1.5, hrect.center().y() - 6), QPointF(gx - 1.5, hrect.center().y() + 6))
            painter.drawLine(QPointF(gx + 1.5, hrect.center().y() - 6), QPointF(gx + 1.5, hrect.center().y() + 6))

        # 5. 플레이헤드 (현재 재생 위치)
        px = self._sec_to_x(self._playhead)
        painter.setPen(QPen(playhead_color, 1.8))
        painter.drawLine(QPointF(px, self._RULER_H - 2), QPointF(px, rect.bottom() + 2))

        head = QPolygonF([
            QPointF(px - 5.5, self._RULER_H - 10),
            QPointF(px + 5.5, self._RULER_H - 10),
            QPointF(px + 5.5, self._RULER_H - 5),
            QPointF(px, self._RULER_H),
            QPointF(px - 5.5, self._RULER_H - 5),
        ])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(playhead_color)
        painter.drawPolygon(head)


class TimelinePanel(QFrame):
    """영상/오디오 구간 선택 패널 (프리미어 프로 스타일 트랙 + 숫자 입력)."""

    range_changed = Signal(float, float)  # (start_seconds, end_seconds)
    preview_requested = Signal(float, float)  # (start_seconds, end_seconds)
    seek_requested = Signal(float)  # playhead_seconds

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("timelinePanel")
        self.total_duration: float = 0.0
        self.current_position: float = 0.0

        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)

        # Header
        header_layout = QHBoxLayout()
        header_layout.setSpacing(8)
        title_label = QLabel("구간 자르기")
        title_label.setObjectName("timelineTitle")
        title_label.setWordWrap(True)
        header_layout.addWidget(title_label)

        header_layout.addStretch()

        self.duration_info_label = QLabel("선택된 구간: 00:00 (0.0초)")
        self.duration_info_label.setObjectName("timelineDurationInfo")
        self.duration_info_label.setWordWrap(True)
        header_layout.addWidget(self.duration_info_label)

        layout.addLayout(header_layout)

        # Premiere Pro 스타일 인터랙티브 트랙
        self.track_widget = _PremiereTrackWidget()
        self.track_widget.range_dragged.connect(self._on_track_dragged)
        self.track_widget.seek_requested.connect(self._on_track_seek)
        layout.addWidget(self.track_widget)

        # 숫자 정밀 입력 + 빠른 버튼 (한 줄 컴팩트 배치)
        controls_row = QHBoxLayout()
        controls_row.setSpacing(6)

        controls_row.addWidget(QLabel("시작"))
        self.start_spin = QDoubleSpinBox()
        self.start_spin.setRange(0.0, 999999.0)
        self.start_spin.setDecimals(2)
        self.start_spin.setSingleStep(0.5)
        self.start_spin.setFixedWidth(86)
        self.start_spin.valueChanged.connect(self._on_values_changed)
        controls_row.addWidget(self.start_spin)
        controls_row.addWidget(QLabel("초"))

        self.set_start_btn = QPushButton("현재 위치")
        self.set_start_btn.setToolTip("현재 재생 위치를 시작 시간으로 설정")
        self.set_start_btn.clicked.connect(self._set_start_current)
        controls_row.addWidget(self.set_start_btn)

        controls_row.addSpacing(8)

        controls_row.addWidget(QLabel("종료"))
        self.end_spin = QDoubleSpinBox()
        self.end_spin.setRange(0.0, 999999.0)
        self.end_spin.setDecimals(2)
        self.end_spin.setSingleStep(0.5)
        self.end_spin.setFixedWidth(86)
        self.end_spin.valueChanged.connect(self._on_values_changed)
        controls_row.addWidget(self.end_spin)
        controls_row.addWidget(QLabel("초"))

        self.set_end_btn = QPushButton("현재 위치")
        self.set_end_btn.setToolTip("현재 재생 위치를 종료 시간으로 설정")
        self.set_end_btn.clicked.connect(self._set_end_current)
        controls_row.addWidget(self.set_end_btn)

        controls_row.addStretch()

        self.preview_btn = QPushButton("구간 미리보기")
        self.preview_btn.clicked.connect(self._request_preview)
        controls_row.addWidget(self.preview_btn)

        self.reset_btn = QPushButton("전체 선택")
        self.reset_btn.clicked.connect(self.reset_to_full)
        controls_row.addWidget(self.reset_btn)

        layout.addLayout(controls_row)

    def set_duration(self, duration: float) -> None:
        """전체 미디어 길이를 설정하고 스핀박스 및 트랙 범위를 조정한다."""
        self.total_duration = max(0.0, duration)
        self.start_spin.blockSignals(True)
        self.end_spin.blockSignals(True)

        self.start_spin.setRange(0.0, self.total_duration)
        self.end_spin.setRange(0.0, self.total_duration)

        if self.end_spin.value() <= 0.0 or self.end_spin.value() > self.total_duration:
            self.end_spin.setValue(self.total_duration)

        self.start_spin.blockSignals(False)
        self.end_spin.blockSignals(False)

        self.track_widget.set_state(
            duration=self.total_duration,
            start=self.start_spin.value(),
            end=self.end_spin.value(),
            playhead=self.current_position,
        )
        self._update_duration_info()

    def update_current_position(self, current_sec: float) -> None:
        """현재 재생 위치를 갱신한다."""
        self.current_position = current_sec
        self.track_widget.set_state(playhead=current_sec)

    def _on_track_dragged(self, start: float, end: float) -> None:
        self.start_spin.blockSignals(True)
        self.end_spin.blockSignals(True)
        self.start_spin.setValue(round(start, 2))
        self.end_spin.setValue(round(end, 2))
        self.start_spin.blockSignals(False)
        self.end_spin.blockSignals(False)
        self._update_duration_info()
        self.range_changed.emit(self.start_spin.value(), self.end_spin.value())

    def _on_track_seek(self, sec: float) -> None:
        self.current_position = sec
        self.seek_requested.emit(sec)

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
            self.end_spin.blockSignals(True)
            self.end_spin.setValue(start)
            self.end_spin.blockSignals(False)
            end = start

        self.track_widget.set_state(start=start, end=end)
        self._update_duration_info()
        self.range_changed.emit(start, end)

    def _update_duration_info(self) -> None:
        diff = max(0.0, self.end_spin.value() - self.start_spin.value())
        self.duration_info_label.setText(f"선택된 구간: {format_time(diff)} ({diff:.1f}초)")

    def _request_preview(self) -> None:
        self.preview_requested.emit(self.start_spin.value(), self.end_spin.value())

    def reset_to_full(self) -> None:
        """전체 구간으로 초기화."""
        self.start_spin.setValue(0.0)
        self.end_spin.setValue(self.total_duration)

    def get_range(self) -> tuple[float, float]:
        """(시작시간, 종료시간) 반환."""
        return self.start_spin.value(), self.end_spin.value()
