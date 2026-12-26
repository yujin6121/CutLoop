"""미디어 메타데이터 추출 유틸."""

import subprocess
from pathlib import Path
from typing import Optional, Union

MediaPath = Union[str, Path]

from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.processors.ffmpeg_runner import subprocess_text_kwargs


def get_file_size(path: MediaPath) -> Optional[int]:
    """파일 크기를 바이트 단위로 반환한다."""
    p = Path(path)
    if not p.exists():
        return None
    return p.stat().st_size


def get_file_duration(path: MediaPath, ffmpeg_manager: Optional[FFmpegManager] = None) -> Optional[float]:
    """FFprobe로 영상 길이를 초 단위로 반환한다."""
    manager = ffmpeg_manager or FFmpegManager()
    cmd = manager.get_ffprobe_command([
        "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1", str(path)
    ])
    try:
        result = subprocess.run(cmd, capture_output=True, check=True, **subprocess_text_kwargs())
        return float(result.stdout.strip())
    except (subprocess.CalledProcessError, ValueError):
        return None
