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


def test_tool_version_is_cached_by_path_and_mtime(monkeypatch, tmp_path):
    fake_bin = tmp_path / "ffmpeg"
    fake_bin.write_text("", encoding="utf-8")
    calls = []

    class _Res:
        stdout = "ffmpeg version 7.1.0 Copyright\n"

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        return _Res()

    monkeypatch.setattr(FFmpegManager, "_version_cache", {})
    monkeypatch.setattr("media_studio.processors.ffmpeg_manager.subprocess.run", fake_run)

    assert FFmpegManager._get_version(str(fake_bin)) == (7, 1)
    assert FFmpegManager._get_probe_version(str(fake_bin)) == (7, 1)
    assert len(calls) == 1


def test_compute_total_duration_skips_ffprobe_when_end_or_hint(monkeypatch):
    from media_studio.processors.ffmpeg_runner import compute_total_duration

    def fail_get_info(*_args, **_kwargs):
        raise AssertionError("ffprobe should not be called")

    monkeypatch.setattr(
        "media_studio.media_info.ffprobe.MediaInfoExtractor.get_info",
        fail_get_info,
    )

    assert compute_total_duration("in.mp4", start_time=2.0, end_time=7.0) == 5.0
    assert compute_total_duration("in.mp4", start_time=3.0, duration_hint=10.0) == 7.0
    assert compute_total_duration("in.mp4", duration_hint=12.5) == 12.5
