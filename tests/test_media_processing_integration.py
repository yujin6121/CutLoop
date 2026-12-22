"""통합 테스트: 실제 파일 처리.

FFmpeg/FFprobe 기반으로 실제 미디어 정보를 추출하고, 임시 파일은 정리한다.
"""

import os
import subprocess
from pathlib import Path
from media_studio.media_info.ffprobe import MediaInfoExtractor


def test_get_file_duration():
    """영상 길이를 실제로 추출할 수 있다."""
    extractor = MediaInfoExtractor()
    # 로컬 테스트 영상 사용
    path = Path("_test_video.mp4")
    if not path.exists():
        subprocess.run([
            "ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=5:size=320x240:rate=10",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "_test_video.mp4"
        ], capture_output=True, text=True)
    duration = extractor.get_info_dict("_test_video.mp4").get("duration")
    assert duration is not None
    assert duration > 0


def test_get_file_size():
    """파일 크기를 올바르게 조회한다."""
    from media_studio.media_info.extractors import get_file_size
    size = get_file_size("_test_video.mp4")
    assert size is not None
    assert size > 0
