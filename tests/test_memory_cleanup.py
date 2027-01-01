"""Focused tests for resource bounds and cleanup behavior."""

import os
import time

import pytest
from PySide6.QtGui import QHideEvent, QPixmap, QShowEvent
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QApplication

from media_studio.config.settings_manager import SettingsManager
from media_studio.gui.history_page import HistoryPage
from media_studio.gui.timeline_panel import _PremiereTrackWidget
from media_studio.gui.video_page import VideoPage
from media_studio.tasks.task import Task
from media_studio.tasks.task_queue import TaskQueue
from media_studio.tasks.task_worker import TaskWorker
from media_studio.temp_files.temp_file_manager import TempFileManager


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_timeline_thumbnail_list_is_bounded(qapp):
    track = _PremiereTrackWidget()
    pixmaps = [QPixmap(2, 2) for _ in range(25)]

    track.set_thumbnails(pixmaps)

    assert len(track._thumbnails) == 10
    assert track._thumbnails == pixmaps[-10:]
    track.set_thumbnails([])
    assert track._thumbnails == []


def test_history_cards_are_created_in_bounded_batches(qapp, tmp_path):
    page = HistoryPage()
    for index in range(105):
        page.add_history_entry(
            date_str="2027-01-01",
            title=f"Entry {index}",
            task_type="video",
            output_path=str(tmp_path / f"{index}.mp4"),
            prepend=False,
        )

    assert page._entries and len(page._cards) == 0
    page.show()
    qapp.processEvents()
    assert len(page._cards) == 100
    assert page.load_more_btn.isVisible()

    page.load_more_btn.click()
    assert len(page._cards) == 105
    assert not page.load_more_btn.isVisible()


def test_hidden_media_page_pauses_and_resumes_preview(qapp, tmp_path):
    page = VideoPage(settings_manager=SettingsManager(data_dir=str(tmp_path)))

    class FakePlayer:
        def __init__(self):
            self.state = QMediaPlayer.PlaybackState.PlayingState

        def playbackState(self):
            return self.state

    class FakePreview:
        def __init__(self):
            self.player = FakePlayer()
            self.paused = 0
            self.played = 0

        def is_playing(self):
            return self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState

        def pause(self):
            self.paused += 1
            self.player.state = QMediaPlayer.PlaybackState.PausedState

        def play(self):
            self.played += 1
            self.player.state = QMediaPlayer.PlaybackState.PlayingState

    preview = FakePreview()
    page.preview_panel = preview
    page.hideEvent(QHideEvent())
    assert preview.paused == 1
    assert page._resume_preview_on_show

    page.showEvent(QShowEvent())
    assert preview.played == 1
    assert not page._resume_preview_on_show


class _DummyTask(Task):
    def run(self) -> None:
        self.report_progress(50)


def test_task_worker_releases_progress_callback_and_queue_task(qapp):
    task = _DummyTask()
    worker = TaskWorker(task)
    progress = []
    worker.progress.connect(progress.append)

    worker.run()

    assert progress == [50]
    assert task.on_progress is None

    queue = TaskQueue()
    queue.add_task(task)
    queue.start()
    assert queue._current is None
    assert not queue.is_running


def test_temp_manager_prunes_only_stale_items_from_its_directory(tmp_path):
    manager = TempFileManager(prefix=f"{tmp_path.name}_temp_")
    stale = manager.temp_dir / "proxies" / "stale.mp4"
    recent = manager.temp_dir / "proxies" / "recent.mp4"
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_bytes(b"stale")
    recent.write_bytes(b"recent")
    old_time = time.time() - 60
    os.utime(stale, (old_time, old_time))

    assert manager.prune_stale_files(max_age_seconds=30) == 1
    assert not stale.exists()
    assert recent.exists()
    manager.cleanup_all()


@pytest.mark.parametrize("prefix", ["", ".", "..", "../outside", "/"])
def test_stale_pruning_rejects_unsafe_directory_names(prefix):
    with pytest.raises(ValueError):
        TempFileManager(prefix=prefix)
