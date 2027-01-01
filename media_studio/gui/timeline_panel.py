"""구간 선택 타임라인 패널 (TimelinePanel).

프리미어 프로(Premiere Pro) 스타일의 썸네일 필름스트립 트랙(눈금자, 좌/우 트림 핸들,
플레이헤드 스크러빙)과 직관적인 MM:SS 타임코드 입력을 함께 제공한다.
"""

from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from media_studio.gui.preview_panel import format_time
from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.processors.ffmpeg_runner import subprocess_creation_flags

_THUMB_COUNT = 10
_MAX_THUMBNAILS = _THUMB_COUNT


def _nice_tick_step(duration: float, max_ticks: int = 8) -> float:
    """전체 길이에 맞춰 읽기 좋은 눈금 간격(초)을 고른다."""
    if duration <= 0:
        return 1.0
    candidates = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600]
    for step in candidates:
        if duration / step <= max_ticks:
            return float(step)
    return float(candidates[-1])


def format_timecode(seconds: float) -> str:
    """초를 MM:SS 또는 HH:MM:SS 형식으로 표시한다 (소수 첫째 자리 있으면 표시)."""
    sec = max(0.0, float(seconds))
    total_int = int(sec)
    frac = round(sec - total_int, 1)
    if frac >= 1.0:
        total_int += 1
        frac = 0.0
    h = total_int // 3600
    m = (total_int % 3600) // 60
    s = total_int % 60
    base = f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"
    if frac > 0.0:
        return f"{base}.{int(round(frac * 10))}"
    return base


def parse_timecode(text: str) -> Optional[float]:
    """'MM:SS', 'HH:MM:SS', 'MM:SS.s' 또는 초 숫자 문자열을 초(float)로 파싱한다."""
    raw = (text or "").strip().replace("초", "").strip()
    if not raw:
        return None
    parts = raw.split(":")
    try:
        if len(parts) == 1:
            val = float(parts[0])
        elif len(parts) == 2:
            val = int(parts[0]) * 60 + float(parts[1])
        elif len(parts) == 3:
            val = int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        else:
            return None
    except ValueError:
        return None
    return max(0.0, val)


class _PremiereTrackWidget(QWidget):
    """프리미어 프로 스타일 썸네일 필름스트립 인터랙티브 트랙 위젯."""

    range_dragged = Signal(float, float)  # (start_sec, end_sec)
    seek_requested = Signal(float)  # playhead_sec

    _PAD_X = 8.0
    _RULER_H = 20.0
    _HANDLE_W = 10.0

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("premiereTrack")
        self.setMinimumHeight(78)
        self.setMaximumHeight(86)
        self.setMouseTracking(True)

        self._duration: float = 0.0
        self._start: float = 0.0
        self._end: float = 0.0
        self._playhead: float = 0.0
        self._thumbnails: list[QPixmap] = []

        self._drag_mode: Optional[str] = None  # "start", "end", "window", "playhead"
        self._drag_offset_sec: float = 0.0
        self._drag_window_len: float = 0.0

    def set_thumbnails(self, pixmaps: list[QPixmap]) -> None:
        self._thumbnails = pixmaps[-_MAX_THUMBNAILS:]
        self.update()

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
        h = max(24.0, self.height() - self._RULER_H - 6.0)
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

    def _is_light_theme(self) -> bool:
        """앱 스타일시트 기준으로 라이트/다크 테마를 판별한다 (macOS QPalette 오판 방지)."""
        win = self.window()
        sheet = win.styleSheet() if win is not None else ""
        if "CutLoop Light Theme" in sheet:
            return True
        if "CutLoop Dark Theme" in sheet:
            return False
        return False

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        is_light = self._is_light_theme()

        ruler_text_color = QColor("#6e6e73") if is_light else QColor("#8e8e93")
        tick_color = QColor("#d2d2d7") if is_light else QColor("#3a3a3c")
        track_bg = QColor(0, 0, 0, 14) if is_light else QColor(255, 255, 255, 14)
        track_border = QColor("#d2d2d7") if is_light else QColor("#3a3a3c")
        dim_overlay = QColor(0, 0, 0, 75) if is_light else QColor(0, 0, 0, 140)
        clip_tint = QColor(10, 132, 255, 36 if self._thumbnails else 85)
        clip_border = QColor("#0071e3") if is_light else QColor("#2997ff")
        handle_fill = QColor("#0071e3") if is_light else QColor("#2997ff")
        playhead_color = QColor("#ff3b30") if is_light else QColor("#ff453a")

        rect = self._track_rect()

        # 1. 상단 타임코드 눈금자
        font = QFont(self.font())
        font.setPointSize(9)
        painter.setFont(font)

        if self._duration > 0:
            step = _nice_tick_step(self._duration, max(4, int(rect.width() // 85)))
            t = 0.0
            while t <= self._duration + 1e-6:
                tx = self._sec_to_x(t)
                painter.setPen(QPen(tick_color, 1))
                painter.drawLine(QPointF(tx, self._RULER_H - 5), QPointF(tx, self._RULER_H))
                painter.setPen(ruler_text_color)
                painter.drawText(
                    QRectF(tx - 24, 0, 48, self._RULER_H - 5),
                    Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                    format_time(t),
                )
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

        # 2. 트랙 베이스 + 썸네일 필름스트립
        base_path = QPainterPath()
        base_path.addRoundedRect(rect, 6, 6)
        painter.fillPath(base_path, track_bg)

        if self._duration > 0:
            painter.save()
            painter.setClipPath(base_path)

            if self._thumbnails:
                count = len(self._thumbnails)
                tile_w = rect.width() / count
                for idx, pix in enumerate(self._thumbnails):
                    target = QRectF(rect.left() + idx * tile_w, rect.top(), tile_w + 0.5, rect.height())
                    # 중앙 크롭으로 비율 유지하며 채우기
                    pw, ph = pix.width(), pix.height()
                    if pw > 0 and ph > 0:
                        target_ratio = target.width() / max(1.0, target.height())
                        src_ratio = pw / ph
                        if src_ratio > target_ratio:
                            crop_w = ph * target_ratio
                            src_rect = QRectF((pw - crop_w) / 2.0, 0, crop_w, ph)
                        else:
                            crop_h = pw / target_ratio
                            src_rect = QRectF(0, (ph - crop_h) / 2.0, pw, crop_h)
                        painter.drawPixmap(target, pix, src_rect)

            sx = self._sec_to_x(self._start)
            ex = self._sec_to_x(self._end)
            clip_w = max(2.0, ex - sx)
            clip_rect = QRectF(sx, rect.top(), clip_w, rect.height())

            # 선택 바깥쪽 어둡게 마스킹
            if sx > rect.left():
                painter.fillRect(QRectF(rect.left(), rect.top(), sx - rect.left(), rect.height()), dim_overlay)
            if ex < rect.right():
                painter.fillRect(QRectF(ex, rect.top(), rect.right() - ex, rect.height()), dim_overlay)

            # 선택 구간 틴트 + 상하 파란 테두리 (프리미어 프로 클립 느낌)
            painter.fillRect(clip_rect, clip_tint)
            painter.fillRect(QRectF(clip_rect.left(), clip_rect.top(), clip_rect.width(), 3.0), clip_border)
            painter.fillRect(QRectF(clip_rect.left(), clip_rect.bottom() - 2.0, clip_rect.width(), 2.0), clip_border)

            painter.restore()

        painter.setPen(QPen(track_border, 1))
        painter.drawPath(base_path)

        if self._duration <= 0:
            return

        # 3. 좌/우 트림 핸들
        sx = self._sec_to_x(self._start)
        ex = self._sec_to_x(self._end)
        hw = self._HANDLE_W
        left_handle = QRectF(sx - hw / 2.0, rect.top(), hw, rect.height())
        right_handle = QRectF(ex - hw / 2.0, rect.top(), hw, rect.height())

        for hrect in (left_handle, right_handle):
            hp = QPainterPath()
            hp.addRoundedRect(hrect, 3, 3)
            painter.fillPath(hp, handle_fill)
            gx = hrect.center().x()
            painter.setPen(QPen(QColor("#ffffff"), 1.2))
            painter.drawLine(QPointF(gx - 1.5, hrect.center().y() - 6), QPointF(gx - 1.5, hrect.center().y() + 6))
            painter.drawLine(QPointF(gx + 1.5, hrect.center().y() - 6), QPointF(gx + 1.5, hrect.center().y() + 6))

        # 4. 플레이헤드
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
    """영상/오디오 구간 선택 패널 (프리미어 프로 스타일 썸네일 트랙 + MM:SS 타임코드 입력)."""

    range_changed = Signal(float, float)  # (start_seconds, end_seconds)
    preview_requested = Signal(float, float)  # (start_seconds, end_seconds)
    seek_requested = Signal(float)  # playhead_seconds
    _thumbnails_ready = Signal(int, list)  # (generation_id, list[bytes])

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        ffmpeg_manager: Optional[FFmpegManager] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("timelinePanel")
        self.ffmpeg_manager = ffmpeg_manager or FFmpegManager()
        self.total_duration: float = 0.0
        self.current_position: float = 0.0
        self._media_path: str = ""
        self._thumb_gen: int = 0

        self._thumbnails_ready.connect(self._on_thumbnails_ready)
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 2)
        layout.setSpacing(6)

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

        # Premiere Pro 스타일 썸네일 트랙
        self.track_widget = _PremiereTrackWidget()
        self.track_widget.range_dragged.connect(self._on_track_dragged)
        self.track_widget.seek_requested.connect(self._on_track_seek)
        layout.addWidget(self.track_widget)

        # 기존 코드/테스트 호환용 숨김 스핀박스 (타임코드 입력창과 양방향 동기화)
        self.start_spin = QDoubleSpinBox(self)
        self.start_spin.setRange(0.0, 999999.0)
        self.start_spin.setDecimals(2)
        self.start_spin.setVisible(False)
        self.start_spin.valueChanged.connect(self._on_values_changed)

        self.end_spin = QDoubleSpinBox(self)
        self.end_spin.setRange(0.0, 999999.0)
        self.end_spin.setDecimals(2)
        self.end_spin.setVisible(False)
        self.end_spin.valueChanged.connect(self._on_values_changed)

        # 깔끔한 MM:SS 타임코드 입력 + 시작/종료 지정 버튼
        controls_row = QHBoxLayout()
        controls_row.setSpacing(6)

        self.set_start_btn = QPushButton("시작 지정")
        self.set_start_btn.setObjectName("timelineCompactBtn")
        self.set_start_btn.setToolTip("현재 재생 위치를 시작점으로 지정")
        self.set_start_btn.clicked.connect(self._set_start_current)
        controls_row.addWidget(self.set_start_btn)

        self.start_time_edit = QLineEdit("00:00")
        self.start_time_edit.setObjectName("timecodeInput")
        self.start_time_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.start_time_edit.setFixedWidth(84)
        self.start_time_edit.setToolTip("시작 시간 입력 (예: 01:30 또는 90)")
        self.start_time_edit.editingFinished.connect(self._on_start_text_committed)
        controls_row.addWidget(self.start_time_edit)

        tilde = QLabel("~")
        tilde.setObjectName("sectionDescription")
        controls_row.addWidget(tilde)

        self.end_time_edit = QLineEdit("00:00")
        self.end_time_edit.setObjectName("timecodeInput")
        self.end_time_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.end_time_edit.setFixedWidth(84)
        self.end_time_edit.setToolTip("종료 시간 입력 (예: 02:45 또는 165)")
        self.end_time_edit.editingFinished.connect(self._on_end_text_committed)
        controls_row.addWidget(self.end_time_edit)

        self.set_end_btn = QPushButton("종료 지정")
        self.set_end_btn.setObjectName("timelineCompactBtn")
        self.set_end_btn.setToolTip("현재 재생 위치를 종료점으로 지정")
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

    def set_media(self, file_path: str, duration: float = 0.0) -> None:
        """미디어 파일을 연결해 트랙 썸네일 필름스트립을 비동기 추출한다."""
        if duration > 0:
            self.set_duration(duration)
        if not file_path:
            self.clear_media()
            return
        if file_path == self._media_path:
            return
        self._media_path = file_path
        self._thumb_gen += 1
        gen_id = self._thumb_gen
        self.track_widget.set_thumbnails([])

        p = Path(file_path)
        if not p.exists() or not self.ffmpeg_manager.ffmpeg_path:
            return
        if p.suffix.lower() in {".mp3", ".opus", ".flac", ".wav", ".m4a", ".aac", ".ogg"}:
            return

        dur = max(duration, self.total_duration)
        if dur <= 0:
            return

        threading.Thread(
            target=self._extract_filmstrip_worker,
            args=(gen_id, str(p), dur),
            daemon=True,
        ).start()

    def clear_media(self) -> None:
        """현재 미디어와 연결된 썸네일을 해제하고 진행 중인 결과를 무효화한다."""
        self._thumb_gen += 1
        self._media_path = None
        self.track_widget.set_thumbnails([])
        self.total_duration = 0.0
        self.current_position = 0.0
        self.set_duration(0.0)

    def _extract_filmstrip_worker(self, gen_id: int, file_path: str, duration: float) -> None:
        tmp_dir = Path(tempfile.mkdtemp(prefix="cutloop_thumbs_"))
        try:
            fps = max(0.01, _THUMB_COUNT / max(0.5, duration))
            out_pattern = str(tmp_dir / "thumb_%02d.jpg")
            cmd = self.ffmpeg_manager.get_ffmpeg_command([
                "-y",
                "-i", file_path,
                "-vf", f"fps={fps:.4f},scale=120:-1",
                "-frames:v", str(_THUMB_COUNT),
                "-q:v", "6",
                out_pattern,
            ])
            run_kwargs: dict = {
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
                "timeout": 15,
            }
            flags = subprocess_creation_flags()
            if flags:
                run_kwargs["creationflags"] = flags
            subprocess.run(cmd, **run_kwargs)
            images: list[bytes] = []
            for img_path in sorted(tmp_dir.glob("thumb_*.jpg")):
                try:
                    images.append(img_path.read_bytes())
                except OSError:
                    pass
            if images and gen_id == self._thumb_gen:
                self._thumbnails_ready.emit(gen_id, images)
        except Exception:
            pass
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def _on_thumbnails_ready(self, gen_id: int, raw_images: list) -> None:
        if gen_id != self._thumb_gen:
            return
        pixmaps: list[QPixmap] = []
        for data in raw_images:
            pix = QPixmap()
            if pix.loadFromData(data):
                pixmaps.append(pix)
        self.track_widget.set_thumbnails(pixmaps)

    def set_duration(self, duration: float) -> None:
        """전체 미디어 길이를 설정하고 스핀박스·타임코드·트랙 범위를 조정한다."""
        self.total_duration = max(0.0, duration)
        self.start_spin.blockSignals(True)
        self.end_spin.blockSignals(True)

        self.start_spin.setRange(0.0, self.total_duration)
        self.end_spin.setRange(0.0, self.total_duration)

        if self.end_spin.value() <= 0.0 or self.end_spin.value() > self.total_duration:
            self.end_spin.setValue(self.total_duration)

        self.start_spin.blockSignals(False)
        self.end_spin.blockSignals(False)

        self._sync_timecode_edits()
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

    def _sync_timecode_edits(self) -> None:
        if not self.start_time_edit.hasFocus():
            self.start_time_edit.setText(format_timecode(self.start_spin.value()))
        if not self.end_time_edit.hasFocus():
            self.end_time_edit.setText(format_timecode(self.end_spin.value()))

    def _on_start_text_committed(self) -> None:
        parsed = parse_timecode(self.start_time_edit.text())
        if parsed is None:
            self.start_time_edit.setText(format_timecode(self.start_spin.value()))
            return
        clamped = max(0.0, min(parsed, self.total_duration if self.total_duration > 0 else parsed))
        self.start_spin.setValue(clamped)
        self.start_time_edit.setText(format_timecode(self.start_spin.value()))

    def _on_end_text_committed(self) -> None:
        parsed = parse_timecode(self.end_time_edit.text())
        if parsed is None:
            self.end_time_edit.setText(format_timecode(self.end_spin.value()))
            return
        clamped = max(self.start_spin.value(), min(parsed, self.total_duration if self.total_duration > 0 else parsed))
        self.end_spin.setValue(clamped)
        self.end_time_edit.setText(format_timecode(self.end_spin.value()))

    def _on_track_dragged(self, start: float, end: float) -> None:
        self.start_spin.blockSignals(True)
        self.end_spin.blockSignals(True)
        self.start_spin.setValue(round(start, 2))
        self.end_spin.setValue(round(end, 2))
        self.start_spin.blockSignals(False)
        self.end_spin.blockSignals(False)
        self.start_time_edit.setText(format_timecode(self.start_spin.value()))
        self.end_time_edit.setText(format_timecode(self.end_spin.value()))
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

        self._sync_timecode_edits()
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
        self.start_time_edit.setText(format_timecode(0.0))
        self.end_time_edit.setText(format_timecode(self.total_duration))

    def get_range(self) -> tuple[float, float]:
        """(시작시간, 종료시간) 반환."""
        return self.start_spin.value(), self.end_spin.value()
