from unittest.mock import Mock

import pytest
from PySide6.QtWidgets import QApplication

from media_studio.gui.audio_page import AudioPage
from media_studio.gui.image_page import ImagePage
from media_studio.gui.main_window import MainWindow
from media_studio.gui.video_page import VideoPage
from media_studio.processors.mp4_processor import Mp4Processor
from media_studio.tasks.media_tasks import DownloadTask, VideoConvertTask


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


def test_stream_copy_args_and_trim_order():
    args = Mp4Processor().build_convert_args("in.mp4", "out.mp4", include_audio=True, start_time=2, end_time=5, stream_copy=True)
    assert args[args.index("-c:v") + 1] == "copy"
    assert args[args.index("-c:a") + 1] == "copy"
    assert not any(flag in args for flag in ("-crf", "-b:v", "-vf"))
    assert args.index("-ss") < args.index("-i") < args.index("-t")
    no_audio = Mp4Processor().build_convert_args("in.mp4", "out.mp4", include_audio=False, stream_copy=True)
    assert "-an" in no_audio and "-c:a" not in no_audio
    to_args = Mp4Processor().build_convert_args("in.mp4", "out.mp4", end_time=9, stream_copy=True)
    assert to_args.index("-to") > to_args.index("-i")


def test_tasks_forward_stream_copy_and_template():
    task = VideoConvertTask({"input_path": "in", "output_path": "out", "stream_copy": True})
    task.processor.convert_video = Mock(return_value=Mock(success=True, output_path="out"))
    task.run()
    assert task.processor.convert_video.call_args.kwargs["stream_copy"] is True
    for audio_only in (False, True):
        task = DownloadTask({"url": "https://example.test", "audio_only": audio_only, "output_template": "/tmp/%(title)s.%(ext)s"})
        method = task.downloader.download_audio if audio_only else task.downloader.download_video
        method = Mock(return_value=Mock(success=True, output_path="out"))
        if audio_only: task.downloader.download_audio = method
        else: task.downloader.download_video = method
        task.run()
        assert method.call_args.kwargs["output_template"] == "/tmp/%(title)s.%(ext)s"


def test_video_stream_copy_ui_and_output_actions(app, tmp_path):
    page = VideoPage()
    assert not page.open_file_btn.isEnabled() and not page.open_folder_btn.isEnabled()
    page.stream_copy_check.setChecked(True)
    assert not page.codec_combo.isEnabled() and not page.resolution_combo.isEnabled() and not page.quality_combo.isEnabled()
    page.file_path_edit.setText("in.mp4"); page.output_path_edit.setText(str(tmp_path / "out.mp4"))
    emitted = []; page.convert_requested.connect(emitted.append); page._on_convert_clicked()
    assert emitted[-1]["stream_copy"] is True
    out = tmp_path / "out.mp4"; out.touch(); page.set_completed_output(str(out))
    assert page.open_file_btn.isEnabled() and page.open_folder_btn.isEnabled()


@pytest.mark.parametrize("page_cls", [AudioPage, ImagePage])
def test_other_page_output_actions(app, tmp_path, page_cls):
    page = page_cls()
    assert not page.open_file_btn.isEnabled() and not page.open_folder_btn.isEnabled()
    out = tmp_path / "existing"; out.mkdir()
    page.set_completed_output(str(out))
    assert page.open_file_btn.isEnabled() and page.open_folder_btn.isEnabled()


def test_main_window_completion_and_url_task_preserved(app, monkeypatch):
    window = MainWindow(); page = Mock(); window.queue_page = Mock(); window.history_manager = Mock()
    window.history_manager.add_entry.return_value = Mock(timestamp="now", title="t", task_type="download", output_path="/tmp/file")
    window.history_page = Mock()
    task = Mock(output_path="/tmp/file", result=None)
    monkeypatch.setattr("media_studio.gui.main_window.Path.exists", lambda self: False)
    window._on_task_success("id", "name", "video", task, page)
    page.set_completed_output.assert_called_once_with("/tmp/file")
    executed = []
    window._execute_task = lambda task, *args: executed.append(task) or "id"
    window.navigate_to_page = Mock()
    settings = {"url": "https://example.test", "output_template": "custom", "quality": "720p", "format": "mp3", "audio_only": True}
    window._enqueue_url_download(settings)
    assert isinstance(executed[0], DownloadTask)
    assert executed[0].settings == settings
    window._execute_task(executed[0], "name", "download", settings["url"], window.queue_page)
    assert isinstance(executed[0], DownloadTask)


def test_url_dialog_is_non_modal_and_queues(app, monkeypatch):
    window = MainWindow()
    class DummyDialog:
        def __init__(self, **kwargs): self.queue_requested = Mock(); self.download_completed = Mock(); self.finished = Mock(); self.shown = False
        def show(self): self.shown = True
        def raise_(self): pass
        def activateWindow(self): pass
    monkeypatch.setattr("media_studio.gui.main_window.UrlDownloadDialog", DummyDialog)
    window.open_url_download_dialog("https://example.test")
    dialog = window._open_dialogs[-1]
    dialog.queue_requested.connect.assert_called_once_with(window._enqueue_url_download)
    assert dialog.shown
