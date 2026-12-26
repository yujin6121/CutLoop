"""미디어 처리 작업 구체 클래스 정의 (Media Tasks).

Video, Audio, GIF, Image, Download 작업을 비동기 Task로 캡슐화한다.
"""

from typing import Any, Optional

from media_studio.tasks.task import Task
from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.processors.mp4_processor import Mp4Processor
from media_studio.processors.audio_processor import AudioProcessor
from media_studio.processors.gif_processor import GifProcessor
from media_studio.processors.image_processor import ImageProcessor
from media_studio.downloaders.chzzk_downloader import ChzzkDownloader
from media_studio.downloaders.yt_dlp_downloader import YtDlpDownloader
from media_studio.utils.validators import is_chzzk_url


class VideoConvertTask(Task):
    """비디오 변환 작업."""

    def __init__(
        self,
        settings: dict[str, Any],
        signals: Optional[object] = None,
        ffmpeg_manager: Optional[FFmpegManager] = None,
    ) -> None:
        super().__init__(signals)
        self.settings = settings
        self.processor = Mp4Processor(ffmpeg_manager=ffmpeg_manager)
        self.result = None

    def run(self) -> None:
        if self.is_cancelled():
            return

        res = self.processor.convert_video(
            input_path=self.settings["input_path"],
            output_path=self.settings["output_path"],
            video_codec=self.settings.get("video_codec", "libx264"),
            crf=self.settings.get("crf", 23),
            bitrate=self.settings.get("bitrate"),
            resolution=self.settings.get("resolution"),
            include_audio=self.settings.get("include_audio", True),
            start_time=self.settings.get("start_time"),
            end_time=self.settings.get("end_time"),
            cancel_event=self._cancelled,
            progress_callback=self.report_progress,
            stream_copy=self.settings.get("stream_copy", False),
            target_size_mb=self.settings.get("target_size_mb"),
            aspect_ratio=self.settings.get("aspect_ratio"),
            hardware_acceleration=self.settings.get("hardware_acceleration", "auto"),
        )
        self.result = res
        if not res.success and not self.is_cancelled():
            self.error = res.error
        else:
            self.output_path = res.output_path


class AudioExtractTask(Task):
    """오디오 추출 작업."""

    def __init__(
        self,
        settings: dict[str, Any],
        signals: Optional[object] = None,
        ffmpeg_manager: Optional[FFmpegManager] = None,
    ) -> None:
        super().__init__(signals)
        self.settings = settings
        self.processor = AudioProcessor(ffmpeg_manager=ffmpeg_manager)
        self.result = None

    def run(self) -> None:
        if self.is_cancelled():
            return

        res = self.processor.convert_audio(
            input_path=self.settings["input_path"],
            output_path=self.settings["output_path"],
            audio_format=self.settings.get("format", "mp3"),
            bitrate=self.settings.get("bitrate", "320k"),
            sample_rate=self.settings.get("sample_rate"),
            channels=self.settings.get("channels"),
            start_time=self.settings.get("start_time"),
            end_time=self.settings.get("end_time"),
            cancel_event=self._cancelled,
            progress_callback=self.report_progress,
            compression_level=self.settings.get("compression_level", 5),
        )
        self.result = res
        if not res.success and not self.is_cancelled():
            self.error = res.error
        else:
            self.output_path = res.output_path


class GifCreateTask(Task):
    """GIF 제작 작업."""

    def __init__(
        self,
        settings: dict[str, Any],
        signals: Optional[object] = None,
        ffmpeg_manager: Optional[FFmpegManager] = None,
    ) -> None:
        super().__init__(signals)
        self.settings = settings
        self.processor = GifProcessor(ffmpeg_manager=ffmpeg_manager)
        self.result = None

    def run(self) -> None:
        if self.is_cancelled():
            return

        res = self.processor.create_gif(
            input_path=self.settings["input_path"],
            output_path=self.settings["output_path"],
            start_time=self.settings.get("start_time"),
            end_time=self.settings.get("end_time"),
            fps=self.settings.get("fps", 15),
            width=self.settings.get("width", 640),
            height=self.settings.get("height", 360),
            colors=self.settings.get("colors", 256),
            dither=self.settings.get("dither", "sierra2_4a"),
            loop=self.settings.get("loop", 0),
            optimize=self.settings.get("optimize", "balanced"),
            cancel_event=self._cancelled,
            progress_callback=self.report_progress,
        )
        self.result = res
        if not res.success and not self.is_cancelled():
            self.error = res.error
        else:
            self.output_path = res.output_path


class ImageCaptureTask(Task):
    """이미지 캡처 작업."""

    def __init__(
        self,
        settings: dict[str, Any],
        signals: Optional[object] = None,
        ffmpeg_manager: Optional[FFmpegManager] = None,
    ) -> None:
        super().__init__(signals)
        self.settings = settings
        self.processor = ImageProcessor(ffmpeg_manager=ffmpeg_manager)
        self.result = None

    def run(self) -> None:
        if self.is_cancelled():
            return

        mode = self.settings.get("capture_mode", "current")
        if mode == "interval":
            res = self.processor.extract_interval_frames(
                input_path=self.settings["input_path"],
                output_dir=self.settings["output_path"],
                interval_seconds=self.settings.get("interval", 5.0),
                start_time=self.settings.get("start_time"),
                end_time=self.settings.get("end_time"),
                image_format=self.settings.get("format", "png"),
                width=self.settings.get("width"),
                quality=self.settings.get("quality", 95),
                cancel_event=self._cancelled,
                progress_callback=self.report_progress,
            )
        else:
            res = self.processor.capture_frame(
                input_path=self.settings["input_path"],
                output_path=self.settings["output_path"],
                time_seconds=self.settings.get("time_point", 0.0),
                image_format=self.settings.get("format", "png"),
                quality=self.settings.get("quality", 95),
                width=self.settings.get("width"),
                accurate_seek=self.settings.get("accurate_seek", False),
            )
        self.result = res
        if not res.success and not self.is_cancelled():
            self.error = res.error
        else:
            self.output_path = res.output_path


class DownloadTask(Task):
    """온라인 영상/오디오 다운로드 작업."""

    def __init__(
        self,
        settings: dict[str, Any],
        signals: Optional[object] = None,
        ffmpeg_manager: Optional[FFmpegManager] = None,
    ) -> None:
        super().__init__(signals)
        self.settings = settings
        url = str(self.settings.get("url", ""))
        platform = str(self.settings.get("platform") or ("chzzk" if is_chzzk_url(url) else "youtube")).lower()
        self.platform = platform
        output_dir = self.settings.get("output_dir", "data/downloads")
        if platform == "chzzk":
            self.downloader = ChzzkDownloader(
                output_dir=output_dir,
                ffmpeg_manager=ffmpeg_manager,
                cookies=self.settings.get("chzzk_cookies") or None,
            )
        else:
            self.downloader = YtDlpDownloader(
                output_dir=output_dir,
                ffmpeg_manager=ffmpeg_manager,
            )
        self.result = None

    def run(self) -> None:
        if self.is_cancelled():
            return

        url = self.settings["url"]
        is_audio_only = self.settings.get("audio_only", False)

        if is_audio_only:
            res = self.downloader.download_audio(
                url=url,
                audio_format=self.settings.get("format", "mp3"),
                bitrate=self.settings.get("bitrate", "320"),
                output_template=self.settings.get("output_template"),
                cancel_event=self._cancelled,
                progress_callback=lambda d: self.report_progress(
                    d.get("percent", 0) if isinstance(d, dict) else 0
                ),
            )
        else:
            res = self.downloader.download_video(
                url=url,
                quality=self.settings.get("quality", "best"),
                output_template=self.settings.get("output_template"),
                cancel_event=self._cancelled,
                progress_callback=lambda d: self.report_progress(
                    d.get("percent", 0) if isinstance(d, dict) else 0
                ),
                download_subtitles=bool(self.settings.get("download_subtitles", False)),
            )
        self.result = res
        if not res.success and not self.is_cancelled():
            self.error = res.error
        else:
            self.output_path = res.output_path
