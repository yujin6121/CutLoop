"""Task 추상화 테스트."""

from media_studio.tasks.task import Task


class DummyTask(Task):
    def run(self) -> None:
        self.output_path = "/tmp/dummy_output"


def test_task_cancel():
    task = DummyTask()
    assert not task.cancelled
    task.cancel()
    assert task.cancelled


def test_task_run():
    task = DummyTask()
    task.run()
    assert task.output_path == "/tmp/dummy_output"
