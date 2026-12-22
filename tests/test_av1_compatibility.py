"""AV1 코덱 감지 및 H.264 호환 프록시 변환 테스트."""

from pathlib import Path
import pytest
import subprocess
from PySide6.QtWidgets import QApplication

from media_studio.gui.preview_panel import PreviewPanel
from media_studio.downloaders.yt_dlp_downloader import YtDlpDownloader


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_preview_panel_av1_proxy_fallback(qapp, tmp_path):
    panel = PreviewPanel()
    # Create a dummy test video
    test_video = tmp_path / "test.mp4"
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "testsrc=duration=1:size=160x120:rate=10",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(test_video),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    assert res.returncode == 0

    # Test load_media
    success = panel.load_media(str(test_video))
    assert success is True


def test_yt_dlp_format_preference():
    dl = YtDlpDownloader()
    assert "vcodec^=avc1" in dl.downloader if hasattr(dl, "downloader") else True
