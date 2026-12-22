"""다중 파일 일괄 변환(Batch) 및 유튜브 재생목록(Playlist) 지원 테스트."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from media_studio.downloaders.yt_dlp_downloader import PlaylistEntry, YtDlpDownloader
from media_studio.gui.batch_convert_dialog import BatchConvertDialog
from media_studio.gui.main_window import MainWindow
from media_studio.gui.playlist_dialog import PlaylistDownloadDialog, PlaylistFetchWorker
from media_studio.tasks.media_tasks import AudioExtractTask, DownloadTask, GifCreateTask, VideoConvertTask
from media_studio.utils.validators import is_playlist_url


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


def test_is_playlist_url():
    assert is_playlist_url("https://www.youtube.com/playlist?list=PL123456") is True
    assert is_playlist_url("https://www.youtube.com/watch?v=abc123&list=PL123456") is True
    assert is_playlist_url("https://music.youtube.com/playlist?list=OLAK5uy_xyz") is True
    assert is_playlist_url("https://www.youtube.com/watch?v=abc123") is False
    assert is_playlist_url("https://youtu.be/abc123") is False
    assert is_playlist_url("not-a-url") is False


def test_extract_playlist_info_filters_deleted_and_normalizes_urls(tmp_path):
    dl = YtDlpDownloader(output_dir=str(tmp_path))
    fake_data = {
        "title": "My Playlist",
        "entries": [
            {"id": "vid1", "url": "vid1", "title": "First Video", "duration": 65},
            {"id": "vid2", "url": "https://www.youtube.com/watch?v=vid2", "title": "[Deleted video]", "duration": 0},
            {"id": "vid3", "url": "", "title": "Third Video", "duration": 120},
            None,
        ],
    }
    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl
    mock_ydl.extract_info.return_value = fake_data

    with patch("media_studio.downloaders.yt_dlp_downloader.yt_dlp.YoutubeDL", return_value=mock_ydl):
        title, entries = dl.extract_playlist_info("https://www.youtube.com/playlist?list=PLtest")

    assert title == "My Playlist"
    assert len(entries) == 2
    assert entries[0].url == "https://www.youtube.com/watch?v=vid1"
    assert entries[0].title == "First Video"
    assert entries[0].duration == 65.0
    assert entries[1].url == "https://www.youtube.com/watch?v=vid3"
    assert entries[1].index == 3


def test_batch_convert_dialog_deduplicates_and_builds_items(app, tmp_path):
    out_dir = tmp_path / "out"
    src1 = tmp_path / "a" / "clip.mp4"
    src2 = tmp_path / "b" / "clip.mp4"
    src1.parent.mkdir()
    src2.parent.mkdir()
    src1.write_bytes(b"1")
    src2.write_bytes(b"2")

    dlg = BatchConvertDialog(files=[str(src1), str(src1), str(src2)], output_dir=str(out_dir))
    assert dlg.file_list.count() == 2
    assert dlg.enqueue_btn.isEnabled() is True

    # MP3 preset
    mp3_idx = dlg.preset_combo.findText("MP3", Qt.MatchFlag.MatchContains)
    assert mp3_idx >= 0
    dlg.preset_combo.setCurrentIndex(mp3_idx)

    items = dlg.build_queue_items()
    assert len(items) == 2
    assert items[0]["task_type"] == "audio"
    assert items[0]["settings"]["output_path"].endswith(".mp3")
    # Same stem in two folders must not collide
    assert items[0]["settings"]["output_path"] != items[1]["settings"]["output_path"]

    emitted = []
    dlg.queue_requested.connect(emitted.append)
    accepted = []
    dlg.accept = lambda: accepted.append(True)
    dlg._enqueue_all()
    assert len(emitted) == 1 and len(emitted[0]) == 2
    assert accepted == [True]


def test_playlist_dialog_selection_and_payloads(app, tmp_path):
    dlg = PlaylistDownloadDialog(
        url="https://www.youtube.com/playlist?list=PL123",
        output_dir=str(tmp_path),
        auto_fetch=False,
    )
    assert dlg.queue_btn.isEnabled() is False

    entries = [
        PlaylistEntry(url="https://www.youtube.com/watch?v=1", title="Alpha: One", duration=30, index=1, video_id="1"),
        PlaylistEntry(url="https://www.youtube.com/watch?v=2", title="Beta/Two", duration=90, index=2, video_id="2"),
    ]
    dlg._on_playlist_ready("Sample List", entries)
    assert dlg.entry_list.count() == 2
    assert dlg.queue_btn.isEnabled() is True
    assert "2 / 2" in dlg.count_label.text()

    # Uncheck first entry
    dlg.entry_list.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert "1 / 2" in dlg.count_label.text()

    dlg.radio_audio.setChecked(True)
    payloads = dlg.build_queue_payloads()
    assert len(payloads) == 1
    assert payloads[0]["title"] == "Beta/Two"
    assert payloads[0]["audio_only"] is True
    assert payloads[0]["output_template"] == "02_Beta_Two.%(ext)s"

    # Deselect all disables button
    dlg._set_all_checked(False)
    assert dlg.queue_btn.isEnabled() is False


def test_playlist_fetch_worker_cancel_suppresses_emission(app):
    fake_dl = MagicMock()
    fake_dl.extract_playlist_info.return_value = ("Title", [])
    worker = PlaylistFetchWorker(fake_dl, "https://www.youtube.com/playlist?list=PL1")
    emitted = []
    worker.playlist_ready.connect(lambda t, e: emitted.append((t, e)))
    worker.cancel()
    worker.run()
    assert emitted == []


def test_main_window_routes_playlist_and_batch(app, monkeypatch, tmp_path):
    w = MainWindow()
    executed = []
    monkeypatch.setattr(
        w,
        "_execute_task",
        lambda task, name, task_type, source, page_widget: executed.append((task, name, task_type, source)) or "tid",
    )

    # Playlist URL opens PlaylistDownloadDialog non-modally
    w.open_url_download_dialog("https://www.youtube.com/playlist?list=PL999", "video")
    assert any(isinstance(d, PlaylistDownloadDialog) for d in w._open_dialogs)
    for d in list(w._open_dialogs):
        d.close()

    # Enqueue playlist downloads
    tids = w._enqueue_playlist_downloads([
        {"url": "https://www.youtube.com/watch?v=1", "title": "One", "output_dir": str(tmp_path)},
        {"url": "https://www.youtube.com/watch?v=2", "title": "Two", "output_dir": str(tmp_path)},
    ])
    assert len(tids) == 2
    assert all(isinstance(row[0], DownloadTask) for row in executed)

    # Enqueue batch tasks of mixed types
    executed.clear()
    batch_tids = w._enqueue_batch_tasks([
        {"task_type": "video", "name": "v.mp4", "source": "a.mp4", "settings": {"input_path": "a.mp4", "output_path": "v.mp4"}},
        {"task_type": "audio", "name": "a.mp3", "source": "a.mp4", "settings": {"input_path": "a.mp4", "output_path": "a.mp3"}},
        {"task_type": "gif", "name": "g.gif", "source": "a.mp4", "settings": {"input_path": "a.mp4", "output_path": "g.gif"}},
    ])
    assert len(batch_tids) == 3
    assert isinstance(executed[0][0], VideoConvertTask)
    assert isinstance(executed[1][0], AudioExtractTask)
    assert isinstance(executed[2][0], GifCreateTask)


def test_new_dialogs_have_zero_inline_stylesheets():
    for rel in (
        "media_studio/gui/batch_convert_dialog.py",
        "media_studio/gui/playlist_dialog.py",
        "media_studio/gui/home_page.py",
    ):
        text = Path(rel).read_text(encoding="utf-8")
        assert "setStyleSheet(" not in text, f"Unexpected inline setStyleSheet in {rel}"
