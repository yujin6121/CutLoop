"""작업 큐.

작업을 순서대로 실행하고, 진행률/취소/오류를 관리한다.
"""

import threading
from dataclasses import dataclass
from typing import Optional

from media_studio.tasks.task import Task


@dataclass
class QueueItem:
    """대기열에 있는 작업 항목."""
    task: Task
    index: int
    total: int


class TaskQueue:
    """백그라운드 작업 큐.

    작업을 추가하고 메인 스레드에서 진행 상황을 폴링할 수 있다.
    """

    def __init__(self, signals: Optional[object] = None) -> None:
        self.signals = signals
        self._queue: list[Task] = []
        self._running = False
        self._lock = threading.Lock()
        self._current: Task | None = None

    def add_task(self, task: Task) -> int:
        """작업을 추가하고 인덱스를 반환한다."""
        with self._lock:
            self._queue.append(task)
            return len(self._queue) - 1

    def add_tasks(self, tasks: list[Task]) -> list[int]:
        """여러 작업을 추가하고 각각 인덱스를 반환한다."""
        indices = []
        for task in tasks:
            indices.append(self.add_task(task))
        return indices

    def start(self) -> None:
        """큐를 순차적으로 실행한다."""
        with self._lock:
            if self._running:
                return
            self._running = True
        try:
            while True:
                with self._lock:
                    if not self._queue:
                        self._running = False
                        return
                    self._current = self._queue.pop(0)
                self._run_current()
        except BaseException:
            with self._lock:
                self._current = None
                self._running = False
            raise

    def _run_current(self) -> None:
        """현재 실행 중인 작업을 실행한다."""
        with self._lock:
            current = self._current
        if current is None:
            return

        try:
            current.run()
        except Exception as e:
            self._handle_error(current, e)
        finally:
            with self._lock:
                if self._current is current:
                    self._current = None

    def _handle_error(self, task: Task, error: Exception) -> None:
        """오류를 처리한다."""
        task.error = str(error)
        signals = self.signals if getattr(self.signals, "failed", None) is not None else getattr(task, "signals", None)
        failed = getattr(signals, "failed", None)
        if failed is not None:
            failed.emit(str(error))

    def cancel(self) -> None:
        """현재 실행 중인 작업을 취소하고 대기열을 비운다."""
        with self._lock:
            current = self._current
            self._queue.clear()
        if current is not None:
            current.cancel()

    @property
    def is_running(self) -> bool:
        """실행 중인지 확인한다."""
        return self._running

    def __len__(self) -> int:
        """대기열에 남은 작업 수를 반환한다."""
        return len(self._queue)
