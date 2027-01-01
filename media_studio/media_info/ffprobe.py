"""FFprobe 기반 미디어 정보 추출."""

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Union

MediaPath = Union[str, Path]
from media_studio.processors.ffmpeg_manager import FFmpegManager, ffmpeg_env_for_tool
from media_studio.processors.ffmpeg_runner import subprocess_text_kwargs


@dataclass
class MediaInfo:
    """미디어 메타데이터."""
    path: str
    duration: Optional[float] = None
    width: Optional[int] = None
    height: Optional[int] = None
    fps: Optional[float] = None
    codec_name: Optional[str] = None       # 비디오 코덱 이름 (하위 호환용)
    video_codec: Optional[str] = None      # 비디오 스트림 코덱 (예: h264, av1)
    audio_codec: Optional[str] = None      # 오디오 스트림 코덱 (예: aac, opus)
    codec_type: Optional[str] = None
    sample_rate: Optional[str] = None
    channels: Optional[int] = None
    bit_rate: Optional[str] = None
    container: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "duration": self.duration,
            "width": self.width,
            "height": self.height,
            "fps": self.fps,
            "codec_name": self.codec_name,
            "video_codec": self.video_codec,
            "audio_codec": self.audio_codec,
            "codec_type": self.codec_type,
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "bit_rate": self.bit_rate,
            "container": self.container,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "MediaInfo":
        return cls(
            path=data.get("path", ""),
            duration=data.get("duration"),
            width=data.get("width"),
            height=data.get("height"),
            fps=data.get("fps"),
            codec_name=data.get("codec_name"),
            video_codec=data.get("video_codec"),
            audio_codec=data.get("audio_codec"),
            codec_type=data.get("codec_type"),
            sample_rate=data.get("sample_rate"),
            channels=data.get("channels"),
            bit_rate=data.get("bit_rate"),
            container=data.get("container"),
        )


class MediaInfoNotFoundError(Exception):
    """미디어 파일을 찾지 못했을 때."""


class MediaInfoError(Exception):
    """미디어 정보 추출 실패."""


class MediaInfoExtractor:
    """FFprobe 기반 미디어 정보 추출기."""

    def __init__(self, ffmpeg_manager: Optional[FFmpegManager] = None) -> None:
        self.ffmpeg_manager = ffmpeg_manager or FFmpegManager()

    def get_info(self, media_path: Optional[MediaPath] = None) -> MediaInfo:
        """미디어 파일의 정보를 추출한다."""
        path = str(media_path)
        if not Path(path).exists():
            raise MediaInfoNotFoundError(f"미디어 파일을 찾을 수 없습니다: {path}")

        cmd = self.ffmpeg_manager.get_ffprobe_command(
            ["-v", "error", "-show_entries",
             "format=duration:stream=width,height,r_frame_rate,codec_name,codec_type,"
             "sample_rate,channels,bit_rate,duration",
             "-of", "json", path]
        )
        try:
            # env=None이면 기본 환경 상속(정적/시스템 빌드, 기존 동작 유지).
            result = subprocess.run(
                cmd,
                capture_output=True,
                check=True,
                env=ffmpeg_env_for_tool(cmd[0]),
                **subprocess_text_kwargs(),
            )
        except subprocess.CalledProcessError as e:
            raise MediaInfoError(f"FFprobe 실행 실패: {e.stderr}") from e

        try:
            import json
            data = json.loads(result.stdout)
        except ValueError:
            raise MediaInfoError("FFprobe 결과를 파싱하지 못했습니다.") from None

        info = MediaInfo(path=path)
        if "format" in data:
            info.duration = self._to_float(data["format"].get("duration"))
            info.container = data["format"].get("format_name")

        for stream in data.get("streams", []):
            if stream.get("codec_type") == "video":
                video_codec = stream.get("codec_name")
                info.video_codec = video_codec
                # codec_name은 비디오 코덱 우선 (하위 호환)
                info.codec_name = video_codec
                info.width = stream.get("width")
                info.height = stream.get("height")
                info.fps = self._parse_fps(stream.get("r_frame_rate"))
            elif stream.get("codec_type") == "audio":
                info.audio_codec = stream.get("codec_name")
                # codec_name은 비디오 스트림이 없을 때만 오디오로 설정
                if info.codec_name is None:
                    info.codec_name = stream.get("codec_name")
                info.sample_rate = stream.get("sample_rate")
                info.channels = stream.get("channels")

            # 컨테이너(format)에 길이가 없는 파일(webm/mkv 일부)은
            # 스트림 duration을 폴백으로 사용한다.
            if info.duration is None:
                stream_duration = self._to_float(stream.get("duration"))
                if stream_duration and stream_duration > 0:
                    info.duration = stream_duration

        return info

    @staticmethod
    def _to_float(value: Optional[str]) -> Optional[float]:
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _parse_fps(rate: Optional[str]) -> Optional[float]:
        if not rate:
            return None
        try:
            num, den = rate.split("/")
            return float(num) / float(den) if float(den) != 0 else None
        except (ValueError, ZeroDivisionError):
            return None

    def get_info_dict(self, media_path: MediaPath) -> dict:
        """MediaInfo를 dict로 변환한다."""
        return self.get_info(media_path).to_dict()
