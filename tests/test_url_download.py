"""YouTube URL 검증 및 다이얼로그 단위 테스트."""

import pytest
from PySide6.QtWidgets import QApplication

from media_studio.utils.validators import is_valid_url, is_youtube_url, sanitize_filename
from media_studio.gui.url_download_dialog import UrlDownloadDialog
from media_studio.downloaders.yt_dlp_downloader import OnlineVideoInfo


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_url_validators():
    assert is_valid_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ") is True
    assert is_valid_url("http://youtu.be/dQw4w9WgXcQ") is True
    assert is_valid_url("invalid-url") is False
    assert is_valid_url("") is False
    assert is_valid_url(None) is False

    assert is_youtube_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ") is True
    assert is_youtube_url("https://youtu.be/dQw4w9WgXcQ") is True
    assert is_youtube_url("https://youtube.com/shorts/12345") is True
    assert is_youtube_url("https://vimeo.com/12345") is False


def test_sanitize_filename():
    assert sanitize_filename("video: title / 1 * ? < > |") == "video_ title _ 1 _ _ _ _ _"
    assert sanitize_filename("normal_title.mp4") == "normal_title.mp4"
    assert sanitize_filename("") == "untitled"


def test_url_download_dialog_ui(qapp, tmp_path):
    dialog = UrlDownloadDialog(
        url="https://example.com/test",
        output_dir=str(tmp_path),
        auto_fetch=False,
    )
    assert dialog.windowTitle() == "YouTube 영상 다운로드"
    assert dialog.start_download_btn.isEnabled() is False

    # Simulate info ready
    mock_info = OnlineVideoInfo(
        url="https://example.com/test",
        title="Test Title 123",
        duration=120.0,
        uploader="Test Channel",
        thumbnail=None,
        available_resolutions=["1080p", "720p"],
    )
    dialog._on_info_ready(mock_info, b"")

    assert dialog.title_label.text() == "Test Title 123"
    assert dialog.uploader_label.text() == "채널: Test Channel"
    assert "02:00" in dialog.duration_label.text()
    assert dialog.start_download_btn.isEnabled() is True
    assert dialog.quality_combo.count() == 3  # Best, 1080p, 720p
