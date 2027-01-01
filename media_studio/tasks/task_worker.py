"""QThread 기반 백그라운드 작업 실행기 (TaskWorker).

GUI가 멈추지 않도록 Task를 백그라운드 스레드에서 비동기 실행하고
진행률, 완료, 실패 시그널을 메인 스레드로 안전하게 전달한다.
"""

from typing import Optional
from PySide6.QtCore import QThread, Signal

from media_studio.tasks.task import Task


class TaskWorker(QThread):
    """단일 Task를 실행하는 QThread 워커."""

    started = Signal()
    progress = Signal(int)
    updated = Signal(dict)
    finished_success = Signal(object)  # Task or result
    finished_failed = Signal(str)  # Error message
    finished_cancelled = Signal()

    def __init__(self, task: Task, parent: Optional[object] = None) -> None:
        super().__init__(parent)
        self.task = task

    def run(self) -> None:
        """백그라운드 스레드 루프."""
        self.started.emit()
        task = self.task
        task.on_progress = lambda pct: self.progress.emit(int(pct))
        try:
            task.run()
            if task.is_cancelled():
                self.finished_cancelled.emit()
            elif task.error:
                self.finished_failed.emit(task.error)
            else:
                self.finished_success.emit(task)
        except Exception as e:
            self.finished_failed.emit(str(e))
        finally:
            task.on_progress = None

    def cancel(self) -> None:
        """작업 취소 요청."""
        self.task.cancel()
