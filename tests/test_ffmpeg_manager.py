"""FFmpegManager 테스트."""

import sys

from media_studio.processors.ffmpeg_manager import FFmpegManager


def test_ffmpeg_manager_creation():
    manager = FFmpegManager()
    info = manager.get_info()
    assert "ffmpeg_path" in info
    assert "ffprobe_path" in info


def test_ffmpeg_manager_prefers_bundled_binaries(monkeypatch, tmp_path):
    bundle_dir = tmp_path / "ffmpeg"
    bundle_dir.mkdir()
    ffmpeg = bundle_dir / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
    ffprobe = bundle_dir / ("ffprobe.exe" if sys.platform == "win32" else "ffprobe")
    ffmpeg.write_text("", encoding="utf-8")
    ffprobe.write_text("", encoding="utf-8")

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setattr(FFmpegManager, "_get_version", staticmethod(lambda _path: (7, 0, 0)))

    manager = FFmpegManager()
    assert manager.ffmpeg_path == str(ffmpeg)
    assert manager.ffprobe_path == str(ffprobe)
