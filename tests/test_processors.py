"""AudioProcessor, GifProcessor, ImageProcessor, HistoryManager 종합 테스트."""

from pathlib import Path
import pytest
import subprocess

from media_studio.processors.audio_processor import AudioProcessor
from media_studio.processors.gif_processor import GifProcessor
from media_studio.processors.image_processor import ImageProcessor
from media_studio.history.history_manager import HistoryManager
from media_studio.processors.mp4_processor import Mp4Processor


@pytest.fixture(scope="session")
def sample_video(tmp_path_factory):
    """테스트용 3초 샘플 MP4 영상 생성."""
    tmp_dir = tmp_path_factory.mktemp("media")
    video_path = tmp_dir / "sample_video.mp4"
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=15",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    assert res.returncode == 0
    return str(video_path)


def test_audio_processor_mp3(sample_video, tmp_path):
    proc = AudioProcessor()
    out_mp3 = tmp_path / "audio.mp3"
    result = proc.convert_audio(
        input_path=sample_video,
        output_path=str(out_mp3),
        audio_format="mp3",
        bitrate="192k",
    )
    assert result.success is True
    assert out_mp3.exists()
    assert out_mp3.stat().st_size > 0


def test_audio_processor_opus(sample_video, tmp_path):
    proc = AudioProcessor()
    out_opus = tmp_path / "audio.opus"
    result = proc.convert_audio(
        input_path=sample_video,
        output_path=str(out_opus),
        audio_format="opus",
        bitrate="128k",
    )
    assert result.success is True
    assert out_opus.exists()
    assert out_opus.stat().st_size > 0


def test_audio_processor_flac(sample_video, tmp_path):
    proc = AudioProcessor()
    out_flac = tmp_path / "audio.flac"
    result = proc.convert_audio(
        input_path=sample_video,
        output_path=str(out_flac),
        audio_format="flac",
    )
    assert result.success is True
    assert out_flac.exists()
    assert out_flac.stat().st_size > 0


def test_audio_processor_same_output_path_as_input(sample_video):
    """출력 경로가 입력과 같아도 실패하지 않고 _converted 파일로 저장한다."""
    proc = AudioProcessor()
    input_path = Path(sample_video)
    result = proc.convert_audio(
        input_path=sample_video,
        output_path=sample_video,
        audio_format="copy",
    )
    assert result.success is True

    converted = input_path.with_name(f"{input_path.stem}_converted{input_path.suffix}")
    assert result.output_path == str(converted)
    assert converted.exists()
    assert converted.stat().st_size > 0
    # 원본 입력 파일은 그대로 유지된다.
    assert input_path.exists()
    assert input_path.stat().st_size > 0


def test_audio_processor_stream_copy_skips_reencode_options():
    """원본 유지(copy) 작업에서 -ar/-ac 재인코딩 옵션이 붙지 않는다."""
    proc = AudioProcessor()
    args = proc.build_ffmpeg_args(
        input_path="input.mp4",
        output_path="output.m4a",
        audio_format="copy",
        sample_rate="48000",
        channels=1,
    )
    assert "-c:a" in args and "copy" in args
    assert "-ar" not in args
    assert "-ac" not in args
    assert "-b:a" not in args


def test_audio_processor_applies_sample_rate_and_channels():
    proc = AudioProcessor()
    args = proc.build_ffmpeg_args(
        input_path="input.mp4",
        output_path="output.mp3",
        audio_format="mp3",
        bitrate="192k",
        sample_rate="48000 Hz",
        channels=1,
    )
    assert args[args.index("-ar") + 1] == "48000"
    assert args[args.index("-ac") + 1] == "1"

    flac_args = proc.build_ffmpeg_args(
        input_path="input.mp4",
        output_path="output.flac",
        audio_format="flac",
        compression_level=8,
    )
    assert flac_args[flac_args.index("-compression_level") + 1] == "8"


def test_audio_processor_trimming(sample_video, tmp_path):
    proc = AudioProcessor()
    out_mp3 = tmp_path / "trimmed.mp3"
    result = proc.convert_audio(
        input_path=sample_video,
        output_path=str(out_mp3),
        start_time=1.0,
        end_time=2.0,
    )
    assert result.success is True
    assert out_mp3.exists()


def test_gif_processor_creation(sample_video, tmp_path):
    proc = GifProcessor()
    out_gif = tmp_path / "output.gif"
    result = proc.create_gif(
        input_path=sample_video,
        output_path=str(out_gif),
        start_time=0.5,
        end_time=2.0,
        fps=10,
        width=160,
        height=120,
        colors=64,
        dither="bayer",
    )
    assert result.success is True
    assert out_gif.exists()
    assert out_gif.stat().st_size > 0
    assert result.fps == 10
    assert result.width == 160
    assert result.height == 120


def test_gif_processor_uses_input_side_seek_and_duration():
    args = GifProcessor().build_ffmpeg_args(
        input_path="input.mp4",
        output_path="output.gif",
        start_time=2.0,
        end_time=5.0,
    )
    assert args[:7] == [
        "-y",
        "-fflags",
        "+discardcorrupt",
        "-err_detect",
        "ignore_err",
        "-ss",
        "2.0",
    ]
    # -i 다음에 구간 길이(-t)가 붙는다 (입력 시크 후 상대 길이)
    i_index = args.index("-i")
    assert args[i_index + 1] == "input.mp4"
    assert args[i_index + 2:i_index + 4] == ["-t", "3.0"]


def test_gif_optimize_modes_in_filter():
    """용량 최적화 옵션이 필터에 반영되는지 확인."""
    def filter_of(**kwargs):
        args = GifProcessor().build_ffmpeg_args("in.mp4", "out.gif", **kwargs)
        return args[args.index("-filter_complex") + 1]

    balanced = filter_of(optimize="balanced", dither="bayer")
    assert "stats_mode=diff" in balanced

    none = filter_of(optimize="none", dither="bayer")
    assert "stats_mode=diff" not in none

    # bayer 디더는 패턴 크기 지정이 포함된다
    assert "bayer_scale=4" in balanced


def test_gif_processor_max_optimize_without_gifsicle(sample_video, tmp_path):
    """gifsicle이 없어도 max 최적화 옵션으로 정상 생성되어야 한다."""
    proc = GifProcessor()
    out = tmp_path / "opt.gif"
    result = proc.create_gif(
        input_path=sample_video, output_path=str(out),
        fps=10, width=160, height=120, optimize="max",
    )
    assert result.success is True
    assert out.exists()
    if not proc.gifsicle_available():
        assert result.gifsicle_used is False


def test_gif_processor_full_range_uses_to():
    args = GifProcessor().build_ffmpeg_args(
        input_path="input.mp4",
        output_path="output.gif",
        end_time=5.0,
    )
    assert "-ss" not in args
    assert args[args.index("-to") + 1] == "5.0"


def test_image_processor_single_frame(sample_video, tmp_path):
    proc = ImageProcessor()
    out_png = tmp_path / "frame.png"
    result = proc.capture_frame(
        input_path=sample_video,
        output_path=str(out_png),
        time_seconds=1.0,
        image_format="png",
    )
    assert result.success is True
    assert out_png.exists()
    assert out_png.stat().st_size > 0


def test_image_processor_interval(sample_video, tmp_path):
    proc = ImageProcessor()
    out_dir = tmp_path / "frames"
    result = proc.extract_interval_frames(
        input_path=sample_video,
        output_dir=str(out_dir),
        interval_seconds=1.0,
        start_time=0.0,
        end_time=3.0,
        image_format="jpg",
    )
    assert result.success is True
    assert result.count >= 2
    assert len(result.output_files) >= 2


def test_history_manager(tmp_path):
    mgr = HistoryManager(data_dir=str(tmp_path))
    assert len(mgr.get_all()) == 0

    item1 = mgr.add_entry(
        title="Test Video 1",
        task_type="video",
        output_path="/tmp/v1.mp4",
        file_size_bytes=1024,
    )
    assert len(mgr.get_all()) == 1

    item2 = mgr.add_entry(
        title="Test Audio 1",
        task_type="audio",
        output_path="/tmp/a1.mp3",
        file_size_bytes=512,
    )
    assert len(mgr.get_all()) == 2
    assert mgr.get_all()[0].id == item2.id

    # Persistence check
    mgr2 = HistoryManager(data_dir=str(tmp_path))
    assert len(mgr2.get_all()) == 2

    # Remove check
    removed = mgr2.remove(item1.id)
    assert removed is True
    assert len(mgr2.get_all()) == 1

    # Clear check
    mgr2.clear()
    assert len(mgr2.get_all()) == 0


def test_mp4_processor_convert_video(sample_video, tmp_path):
    proc = Mp4Processor()
    out_mp4 = tmp_path / "converted.mp4"
    result = proc.convert_video(
        input_path=sample_video,
        output_path=str(out_mp4),
        video_codec="libx264",
        crf=28,
        resolution="480p",
        include_audio=True,
        start_time=0.5,
        end_time=2.0,
    )
    assert result.success is True
    assert out_mp4.exists()
    assert out_mp4.stat().st_size > 0
