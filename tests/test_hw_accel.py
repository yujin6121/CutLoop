"""GPU 하드웨어 가속 자동 감지·인자 매핑·CPU 폴백 테스트."""

from pathlib import Path
from unittest.mock import MagicMock

from media_studio.processors import mp4_processor as mp4_mod
from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.processors.mp4_processor import Mp4Processor


def test_hw_encoder_candidates_by_platform():
    assert FFmpegManager.hw_encoder_candidates("h264", "win32") == (
        "h264_nvenc", "h264_qsv", "h264_amf"
    )
    assert FFmpegManager.hw_encoder_candidates("hevc", "win32") == (
        "hevc_nvenc", "hevc_qsv", "hevc_amf"
    )
    assert FFmpegManager.hw_encoder_candidates("h264", "darwin") == (
        "h264_videotoolbox",
    )
    assert FFmpegManager.hw_encoder_candidates("libx265", "darwin") == (
        "hevc_videotoolbox",
    )
    assert FFmpegManager.hw_encoder_candidates("h264", "linux") == (
        "h264_nvenc", "h264_vaapi"
    )


def test_detect_hw_encoder_caches_and_resets(monkeypatch):
    manager = FFmpegManager.__new__(FFmpegManager)
    manager.ffmpeg_path = "ffmpeg"
    manager.ffprobe_path = "ffprobe"
    manager.ffmpeg_detected = True
    manager.ffprobe_detected = True
    manager._hw_encoder_cache = {}
    manager._available_encoders = None

    monkeypatch.setattr(
        manager,
        "_get_available_encoders",
        lambda: {"h264_nvenc", "h264_qsv"},
    )
    monkeypatch.setattr(
        FFmpegManager,
        "hw_encoder_candidates",
        staticmethod(lambda codec="h264", platform=None: ("h264_nvenc", "h264_qsv")),
    )

    probes = []

    def fake_probe(enc):
        probes.append(enc)
        return enc == "h264_qsv"

    monkeypatch.setattr(manager, "_probe_hw_encoder", fake_probe)

    assert manager.detect_hw_encoder("h264") == "h264_qsv"
    assert manager.detect_hw_encoder("h264") == "h264_qsv"
    # 두 번째 호출은 캐시에서 즉시 반환
    assert probes == ["h264_nvenc", "h264_qsv"]


def test_build_convert_args_hw_encoder_mappings():
    proc = Mp4Processor()

    nvenc = proc.build_convert_args("in.mp4", "out.mp4", crf=20, hw_encoder="h264_nvenc")
    assert "h264_nvenc" in nvenc
    assert "-cq" in nvenc and nvenc[nvenc.index("-cq") + 1] == "20"
    assert "-crf" not in nvenc

    qsv = proc.build_convert_args("in.mp4", "out.mp4", crf=23, hw_encoder="h264_qsv")
    assert "h264_qsv" in qsv
    assert "-global_quality" in qsv and qsv[qsv.index("-global_quality") + 1] == "23"
    assert "nv12" in qsv

    amf = proc.build_convert_args("in.mp4", "out.mp4", crf=24, hw_encoder="h264_amf")
    assert "h264_amf" in amf
    assert "-qp_i" in amf and "-qp_p" in amf

    vt = proc.build_convert_args("in.mp4", "out.mp4", crf=23, hw_encoder="h264_videotoolbox")
    assert "h264_videotoolbox" in vt
    assert "-q:v" in vt and "-crf" not in vt

    hevc_nvenc = proc.build_convert_args(
        "in.mp4", "out.mp4", video_codec="libx265", crf=22, hw_encoder="hevc_nvenc"
    )
    assert "hevc_nvenc" in hevc_nvenc
    assert "-tag:v" in hevc_nvenc and hevc_nvenc[hevc_nvenc.index("-tag:v") + 1] == "hvc1"


def test_build_convert_args_bitrate_skips_hw_cq():
    proc = Mp4Processor()
    args = proc.build_convert_args(
        "in.mp4", "out.mp4", bitrate="3000k", hw_encoder="h264_nvenc"
    )
    assert "h264_nvenc" in args
    assert "-b:v" in args and args[args.index("-b:v") + 1] == "3000k"
    assert "-cq" not in args


def test_convert_video_falls_back_to_cpu_on_hw_failure(monkeypatch, tmp_path):
    src = tmp_path / "in.mp4"
    dst = tmp_path / "out.mp4"
    src.write_bytes(b"fake")

    manager = MagicMock()
    manager.detect_hw_encoder.return_value = "h264_nvenc"
    manager.get_ffmpeg_command.side_effect = lambda args: ["ffmpeg", *args]

    calls = []

    def fake_run_ffmpeg(cmd, **_kwargs):
        calls.append(cmd)
        if "h264_nvenc" in cmd:
            return 1, "nvenc driver error"
        dst.write_bytes(b"ok")
        return 0, ""

    monkeypatch.setattr(mp4_mod, "run_ffmpeg", fake_run_ffmpeg)
    monkeypatch.setattr(mp4_mod, "compute_total_duration", lambda *_a, **_k: 5.0)

    proc = Mp4Processor(ffmpeg_manager=manager)
    proc.extractor = MagicMock()
    proc.extractor.get_info.side_effect = RuntimeError("skip probe")

    res = proc.convert_video(str(src), str(dst), hardware_acceleration="auto")
    assert res.success is True
    assert len(calls) == 2
    assert "h264_nvenc" in calls[0]
    assert "libx264" in calls[1]
