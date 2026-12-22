"""프리셋 관리 모듈 (해상도, 품질, 비트레이트 등)."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class VideoPreset:
    """영상 프리셋."""

    name: str
    resolution: str
    fps: int
    video_codec: str
    audio_codec: str
    audio_bitrate: str
    quality: int
    preserve_audio: bool = True
    crf: int = 23

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "resolution": self.resolution,
            "fps": self.fps,
            "video_codec": self.video_codec,
            "audio_codec": self.audio_codec,
            "audio_bitrate": self.audio_bitrate,
            "quality": self.quality,
            "preserve_audio": self.preserve_audio,
            "crf": self.crf,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "VideoPreset":
        return cls(
            name=data["name"],
            resolution=data["resolution"],
            fps=data["fps"],
            video_codec=data["video_codec"],
            audio_codec=data["audio_codec"],
            audio_bitrate=data["audio_bitrate"],
            quality=data["quality"],
            preserve_audio=data.get("preserve_audio", True),
            crf=data.get("crf", 23),
        )


DEFAULT_VIDEO_PRESETS: list[VideoPreset] = [
    VideoPreset(
        name="1080p30",
        resolution="1920x1080",
        fps=30,
        video_codec="libx264",
        audio_codec="aac",
        audio_bitrate="192k",
        quality=30,
        preserve_audio=True,
        crf=23,
    ),
    VideoPreset(
        name="1080p60",
        resolution="1920x1080",
        fps=60,
        video_codec="libx264",
        audio_codec="aac",
        audio_bitrate="192k",
        quality=30,
        preserve_audio=True,
        crf=23,
    ),
    VideoPreset(
        name="720p30",
        resolution="1280x720",
        fps=30,
        video_codec="libx264",
        audio_codec="aac",
        audio_bitrate="128k",
        quality=30,
        preserve_audio=True,
        crf=23,
    ),
]
