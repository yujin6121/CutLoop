"""미디어 정보 추출 테스트."""

import json
from unittest.mock import patch, MagicMock
from media_studio.media_info.ffprobe import MediaInfoExtractor, MediaInfo


def test_media_info_extractor_init():
    extractor = MediaInfoExtractor()
    assert extractor is not None


def test_media_info_to_dict():
    info = MediaInfo(
        path="/tmp/test.mp4",
        duration=10.5,
        width=1920,
        height=1080,
        fps=30.0,
        codec_name="h264",
        video_codec="h264",
        audio_codec="aac",
        codec_type="video",
        sample_rate="44100",
        channels=2,
        bit_rate="1000k",
        container="mp4",
    )
    data = info.to_dict()
    assert data["duration"] == 10.5
    assert data["width"] == 1920
    assert data["height"] == 1080
    assert data["fps"] == 30.0
    assert data["codec_name"] == "h264"
    assert data["video_codec"] == "h264"
    assert data["audio_codec"] == "aac"
    assert data["container"] == "mp4"


def test_media_info_from_dict():
    data = {
        "path": "/tmp/test.mp4",
        "duration": 12.3,
        "width": 1280,
        "height": 720,
        "fps": 29.97,
        "codec_name": "h264",
        "video_codec": "h264",
        "audio_codec": "aac",
        "codec_type": "video",
        "sample_rate": "48000",
        "channels": 2,
        "bit_rate": "800k",
        "container": "mp4",
    }
    info = MediaInfo.from_dict(data)
    assert info.duration == 12.3
    assert info.width == 1280
    assert info.height == 720
    assert info.fps == 29.97
    assert info.codec_name == "h264"
    assert info.video_codec == "h264"
    assert info.audio_codec == "aac"
    assert info.channels == 2


def test_get_info_video_codec_not_overwritten_by_audio():
    """비디오+오디오 스트림 파싱 시 codec_name이 오디오 코덱으로 덮어쓰이지 않아야 한다."""
    extractor = MediaInfoExtractor()
    ffprobe_output = {
        "format": {"duration": "120.0", "format_name": "mp4"},
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1920,
                "height": 1080,
                "r_frame_rate": "30/1",
            },
            {
                "codec_type": "audio",
                "codec_name": "aac",
                "sample_rate": "48000",
                "channels": 2,
            },
        ],
    }

    mock_result = MagicMock()
    mock_result.stdout = json.dumps(ffprobe_output)
    mock_result.returncode = 0

    with patch("subprocess.run", return_value=mock_result), \
         patch("media_studio.media_info.ffprobe.Path.exists", return_value=True):
        info = extractor.get_info("/tmp/fake.mp4")

    # 핵심: codec_name은 비디오 코덱(h264)이어야 하고 aac로 덮어쓰이면 안 됨
    assert info.codec_name == "h264", f"codec_name이 h264여야 하는데 {info.codec_name!r}"
    assert info.video_codec == "h264"
    assert info.audio_codec == "aac"
    assert info.width == 1920
    assert info.sample_rate == "48000"

