"""기본 작업(Task) 추상화.

모든 백그라운드 작업은 Task를 상속하고, run()을 구현한다.
"""

import threading
from abc import ABC, abstractmethod
from typing import Callable, Optional


class Task(ABC):
    """미디어 처리 작업을 나타내는 기본 클래스."""

    def __init__(self, signals: Optional[object] = None) -> None:
        self._cancelled = threading.Event()
        self.signals = signals
        self.error: Optional[str] = None
        self.output_path: Optional[str] = None
        # 실행 중 진행률(0~100)을 전달할 콜백. TaskWorker가 Signal로 연결한다.
        self.on_progress: Optional[Callable[[int], None]] = None

    @property
    def cancelled(self) -> bool:
        """작업 취소 여부를 반환한다."""
        return self._cancelled.is_set()

    def cancel(self) -> None:
        """작업을 취소한다."""
        self._cancelled.set()

    @abstractmethod
    def run(self) -> None:
        """실제 작업을 수행한다. (메인 스레드가 아닌 곳에서 실행)"""
        pass

    def is_cancelled(self) -> bool:
        """현재 취소 요청이 있는지 확인한다."""
        return self.cancelled

    def report_progress(self, percent: int) -> None:
        """진행률(0~100)을 구독자에게 전달한다."""
        if self.on_progress:
            try:
                self.on_progress(max(0, min(100, int(percent))))
            except Exception:
                pass
