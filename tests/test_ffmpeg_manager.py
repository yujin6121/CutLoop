"""FFmpegManager 테스트."""

from media_studio.processors.ffmpeg_manager import FFmpegManager


def test_ffmpeg_manager_creation():
    manager = FFmpegManager()
    info = manager.get_info()
    assert "ffmpeg_path" in info
    assert "ffprobe_path" in info
