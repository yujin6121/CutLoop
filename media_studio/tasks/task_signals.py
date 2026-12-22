"""QObject 기반 작업 시그널 정의."""

from PySide6.QtCore import QObject, Signal


class TaskSignals(QObject):
    """작업 진행, 완료, 취소, 오류 시그널."""

    started = Signal()
    progress = Signal(int)  # 0-100
    updated = Signal(dict)  # 상세 진행 정보
    completed = Signal()
    cancelled = Signal()
    failed = Signal(str)  # 오류 메시지
