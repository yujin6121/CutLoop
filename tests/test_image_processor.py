from pathlib import Path
from types import SimpleNamespace

from media_studio.processors.image_processor import ImageProcessor


class FakeManager:
    def get_ffmpeg_command(self, args):
        return ["ffmpeg", *args]


def test_extract_interval_frames_quality_args(monkeypatch, tmp_path):
    source = tmp_path / "input.mp4"
    source.touch()
    seen = []

    def run(cmd, **kwargs):
        seen.append(cmd)
        Path(cmd[-1].replace("%05d", "00001")).write_bytes(b"frame")
        return 0, ""

    monkeypatch.setattr("media_studio.processors.image_processor.run_ffmpeg", run)
    monkeypatch.setattr("media_studio.processors.image_processor.compute_total_duration", lambda *a, **k: 1)
    proc = ImageProcessor(FakeManager())
    for fmt, flag, value in [("jpg", "-q:v", "6"), ("webp", "-quality", "83")]:
        result = proc.extract_interval_frames(str(source), str(tmp_path / fmt), image_format=fmt, quality=83)
        assert result.success
        assert seen[-1][seen[-1].index(flag) + 1] == value


def test_extract_interval_frames_ignores_untouched_existing(monkeypatch, tmp_path):
    source = tmp_path / "input.mp4"
    source.touch()
    out = tmp_path / "frames"
    out.mkdir()
    old = out / "frame_00001.png"
    old.write_bytes(b"old")
    monkeypatch.setattr("media_studio.processors.image_processor.run_ffmpeg", lambda *a, **k: (0, ""))
    monkeypatch.setattr("media_studio.processors.image_processor.compute_total_duration", lambda *a, **k: 1)
    result = ImageProcessor(FakeManager()).extract_interval_frames(str(source), str(out))
    assert result.success is False
    assert result.output_files == []


def test_capture_frame_seek_order(monkeypatch, tmp_path):
    source = tmp_path / "input.mp4"
    source.touch()
    commands = []

    def run(cmd, **kwargs):
        commands.append(cmd)
        Path(cmd[-1]).write_bytes(b"frame")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr("media_studio.processors.image_processor.subprocess.run", run)
    proc = ImageProcessor(FakeManager())
    for accurate in (False, True):
        target = tmp_path / f"{accurate}.png"
        proc.capture_frame(str(source), str(target), time_seconds=4, accurate_seek=accurate)
        cmd = commands[-1]
        assert cmd.index("-ss") < cmd.index("-i") if not accurate else cmd.index("-ss") > cmd.index("-i")
