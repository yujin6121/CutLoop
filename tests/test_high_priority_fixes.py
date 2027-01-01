from unittest.mock import Mock
from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtGui import QCloseEvent
import pytest

from media_studio.gui.video_page import VideoPage
from media_studio.gui.image_page import ImagePage
from media_studio.gui.history_page import HistoryPage
from media_studio.gui.main_window import MainWindow
from media_studio.tasks.media_tasks import ImageCaptureTask

@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])

def test_video_options_emit(app):
    page = VideoPage()
    got=[]; page.convert_requested.connect(got.append)
    page.file_path_edit.setText("input.mp4"); page.output_path_edit.setText("out.mp4")
    page.quality_combo.setCurrentText("사용자 비트레이트")
    assert page.bitrate_spin.isEnabled() and page.bitrate_spin.isVisible() is False or page.bitrate_spin.isEnabled()
    page._on_convert_clicked(); assert got[-1]["bitrate"] == "4000k"
    page.audio_include_combo.setCurrentText("오디오만 추출")
    assert page.output_path_edit.text().endswith(".mp3")
    page._on_convert_clicked(); assert got[-1]["type"] == "audio" and got[-1]["include_audio"] and got[-1]["format"] == "mp3"

def test_video_audio_routes(app, monkeypatch):
    w=MainWindow(); captured=[]
    monkeypatch.setattr(w, "_execute_task", lambda *args: captured.append(args))
    w._start_video_task({"type":"audio","input_path":"a.mp4","output_path":"a.mp3"})
    assert captured[0][2] == "audio"
    from media_studio.tasks.media_tasks import AudioExtractTask
    assert isinstance(captured[0][0], AudioExtractTask)

def test_image_width_and_preview_and_path(app, monkeypatch, tmp_path):
    page=ImagePage(); page.file_path_edit.setText("movie.mp4"); page.current_media_path="movie.mp4"
    page.radio_interval.setChecked(True); page.load_media("movie.mp4")
    assert page.output_path_edit.text().endswith("movie_frames")
    called=[]; page.preview_panel.play_range=lambda *a,**k: called.append((a,k))
    page.timeline_panel.preview_requested.emit(1.0,2.0)
    assert called and called[0][1]["loop"] is True
    captured=[]; page.capture_requested.connect(captured.append)
    page.resolution_combo.setCurrentText("1280px 너비"); page._on_capture_clicked()
    assert captured[-1]["width"] == 1280
    task=ImageCaptureTask({"input_path":"x","output_path":"y","width":1280})
    task.processor.capture_frame=Mock(return_value=Mock(success=True,output_path="y")); task.run()
    assert task.processor.capture_frame.call_args.kwargs["width"] == 1280
    task=ImageCaptureTask({"input_path":"x","output_path":"y","capture_mode":"interval","width":640})
    task.processor.extract_interval_frames=Mock(return_value=Mock(success=True,output_path="y")); task.run()
    assert task.processor.extract_interval_frames.call_args.kwargs["width"] == 640

def test_history_clear_emits_and_clears_manager(app, monkeypatch):
    page=HistoryPage(); manager=Mock(); page.clear_all_requested.connect(manager.clear)
    page.add_history_entry("d","t","video","/tmp/x","-")
    monkeypatch.setattr(QMessageBox,"question",lambda *a,**k: QMessageBox.StandardButton.Yes)
    page._clear_all(); manager.clear.assert_called_once()

def test_close_and_worker_delete(app):
    w=MainWindow(); worker=Mock(); worker.isRunning.return_value=True
    w.active_workers={"x":worker}; w._pending_tasks={"p":object()}
    event=QCloseEvent(); w.closeEvent(event)
    worker.cancel.assert_called_once(); worker.wait.assert_called_once_with(5000)
    assert not w._pending_tasks
    worker2=Mock(); w.active_workers={"id":worker2}; w._task_meta={}
    w._on_task_cancelled("id","n",w.video_page)
    assert "id" not in w.active_workers
    worker2.wait.assert_called_once()
    worker2.deleteLater.assert_called_once()
