"""CLI 및 MCP 서버가 공통으로 사용하는 헤드리스 미디어 처리 서비스.

PySide6 등 GUI 프레임워크를 전혀 import하지 않으며,
SettingsManager / HistoryManager와 설정·작업 기록을 그대로 공유한다.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from media_studio.config.settings_manager import SettingsManager
from media_studio.downloaders.chzzk_downloader import ChzzkDownloader
from media_studio.downloaders.yt_dlp_downloader import YtDlpDownloader
from media_studio.history.history_manager import HistoryManager
from media_studio.media_info.ffprobe import MediaInfoExtractor
from media_studio.processors.audio_processor import AudioProcessor
from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.processors.gif_processor import GifProcessor
from media_studio.processors.image_processor import ImageProcessor
from media_studio.processors.mp4_processor import Mp4Processor
from media_studio.utils.path_utils import ensure_dir, unique_path
from media_studio.utils.validators import is_chzzk_url, is_valid_url


class FeatureDisabledError(PermissionError):
    """CLI 또는 MCP 기능이 설정/환경변수에 의해 비활성화된 경우 발생하는 예외."""


def _env_truthy(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def is_cli_enabled(settings_manager: Optional[SettingsManager] = None) -> bool:
    """CLI 실행 허용 여부를 반환한다."""
    if _env_truthy("CUTLOOP_DISABLE_CLI"):
        return False
    mgr = settings_manager or SettingsManager()
    mgr.load()
    return bool(mgr.get("enable_cli", True))


def is_mcp_enabled(settings_manager: Optional[SettingsManager] = None) -> bool:
    """MCP 서버 실행 허용 여부를 반환한다."""
    if _env_truthy("CUTLOOP_DISABLE_MCP"):
        return False
    mgr = settings_manager or SettingsManager()
    mgr.load()
    return bool(mgr.get("enable_mcp", True))


class AutomationService:
    """헤드리스(GUI 없음) 미디어 다운로드·변환·조회 서비스."""

    def __init__(self, data_dir: Optional[str] = None) -> None:
        self.settings_manager = SettingsManager(data_dir=data_dir)
        self.history_manager = HistoryManager(data_dir=data_dir)
        self.ffmpeg_manager = FFmpegManager()
        self._sync_ffmpeg()

    def _sync_ffmpeg(self) -> None:
        self.settings_manager.load()
        custom_ffmpeg = str(self.settings_manager.get("ffmpeg_path", "")).strip() or None
        custom_ffprobe = str(self.settings_manager.get("ffprobe_path", "")).strip() or None
        self.ffmpeg_manager.detect(custom_ffmpeg, custom_ffprobe)

    def _chzzk_cookies(self) -> Optional[dict[str, str]]:
        self.settings_manager.load()
        cookies: dict[str, str] = {}
        aut = str(self.settings_manager.get("chzzk_nid_aut", "")).strip()
        ses = str(self.settings_manager.get("chzzk_nid_ses", "")).strip()
        if aut:
            cookies["NID_AUT"] = aut
        if ses:
            cookies["NID_SES"] = ses
        return cookies or None

    def _record_history(self, title: str, task_type: str, output_path: Optional[str]) -> None:
        if not output_path:
            return
        p = Path(output_path)
        size = p.stat().st_size if p.exists() and p.is_file() else 0
        self.history_manager.add_entry(
            title=title or p.stem,
            task_type=task_type,
            output_path=str(output_path),
            file_size_bytes=size,
            status="success",
        )

    def get_status(self) -> dict[str, Any]:
        """CLI/MCP 활성화 상태와 FFmpeg 환경을 반환한다."""
        self._sync_ffmpeg()
        return {
            "enable_cli": is_cli_enabled(self.settings_manager),
            "enable_mcp": is_mcp_enabled(self.settings_manager),
            "output_directory": str(self.settings_manager.get_output_directory()),
            "ffmpeg_ready": self.ffmpeg_manager.check_requirements(),
            "ffmpeg_path": self.ffmpeg_manager.ffmpeg_path,
            "ffprobe_path": self.ffmpeg_manager.ffprobe_path,
        }

    def inspect_media(self, target: str, platform: str = "auto") -> dict[str, Any]:
        """로컬 파일 또는 온라인 URL(YouTube/치지직) 메타데이터를 조회한다."""
        clean = (target or "").strip()
        if not clean:
            raise ValueError("조회할 파일 경로 또는 URL이 비어 있습니다.")

        if is_valid_url(clean):
            selected = (platform or "auto").lower()
            if selected == "auto":
                selected = "chzzk" if is_chzzk_url(clean) else "youtube"
            if selected == "chzzk":
                dl = ChzzkDownloader(
                    output_dir=str(self.settings_manager.get_output_directory()),
                    ffmpeg_manager=self.ffmpeg_manager,
                    cookies=self._chzzk_cookies(),
                )
            else:
                dl = YtDlpDownloader(
                    output_dir=str(self.settings_manager.get_output_directory()),
                    ffmpeg_manager=self.ffmpeg_manager,
                )
            info = dl.extract_info(clean)
            return {
                "source_type": "url",
                "platform": selected,
                "url": info.url,
                "title": info.title,
                "uploader": info.uploader,
                "duration": info.duration,
                "thumbnail": info.thumbnail,
                "available_resolutions": info.available_resolutions,
            }

        p = Path(clean)
        if not p.exists():
            raise FileNotFoundError(f"파일을 찾을 수 없습니다: {clean}")
        extractor = MediaInfoExtractor(self.ffmpeg_manager)
        info = extractor.get_info(str(p))
        return {
            "source_type": "file",
            "path": str(p.resolve()),
            "duration": info.duration,
            "width": info.width,
            "height": info.height,
            "fps": info.fps,
            "codec_name": info.codec_name,
            "video_codec": info.video_codec,
            "audio_codec": info.audio_codec,
            "bitrate": info.bit_rate,
            "file_size_bytes": p.stat().st_size if p.is_file() else 0,
        }

    def download_media(
        self,
        url: str,
        platform: str = "auto",
        output_dir: Optional[str] = None,
        quality: str = "best",
        audio_only: bool = False,
        audio_format: str = "mp3",
        bitrate: str = "320",
        output_template: Optional[str] = None,
        download_subtitles: bool = False,
    ) -> dict[str, Any]:
        """YouTube 또는 치지직 URL을 다운로드한다."""
        clean_url = (url or "").strip()
        if not is_valid_url(clean_url):
            raise ValueError("올바른 HTTP/HTTPS URL을 입력해주세요.")

        selected = (platform or "auto").lower()
        if selected == "auto":
            selected = "chzzk" if is_chzzk_url(clean_url) else "youtube"

        out_dir = ensure_dir(output_dir or self.settings_manager.get_output_directory())
        if selected == "chzzk":
            downloader = ChzzkDownloader(
                output_dir=str(out_dir),
                ffmpeg_manager=self.ffmpeg_manager,
                cookies=self._chzzk_cookies(),
            )
        else:
            downloader = YtDlpDownloader(
                output_dir=str(out_dir),
                ffmpeg_manager=self.ffmpeg_manager,
            )

        if audio_only:
            res = downloader.download_audio(
                url=clean_url,
                audio_format=audio_format,
                bitrate=bitrate,
                output_template=output_template,
            )
        else:
            res = downloader.download_video(
                url=clean_url,
                quality=quality,
                output_template=output_template,
                download_subtitles=download_subtitles,
            )

        if res.success and res.output_path:
            self._record_history(res.title or Path(res.output_path).stem, "download", res.output_path)

        return {
            "success": res.success,
            "platform": selected,
            "url": res.url,
            "title": res.title,
            "output_path": res.output_path,
            "duration": res.duration,
            "filesize_bytes": res.filesize_bytes,
            "error": res.error,
        }

    def convert_video(
        self,
        input_path: str,
        output_path: Optional[str] = None,
        video_codec: str = "libx264",
        crf: int = 23,
        bitrate: Optional[str] = None,
        resolution: Optional[str] = None,
        include_audio: bool = True,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        stream_copy: bool = False,
        target_size_mb: Optional[float] = None,
        aspect_ratio: Optional[str] = None,
        hardware_acceleration: Optional[str] = None,
    ) -> dict[str, Any]:
        """동영상을 변환하거나 구간을 자른다."""
        src = Path(input_path)
        if not src.exists():
            raise FileNotFoundError(f"입력 파일을 찾을 수 없습니다: {input_path}")

        if output_path:
            out = Path(output_path)
        else:
            ext = "." + str(self.settings_manager.get("default_video_format", "mp4")).lstrip(".")
            out = unique_path(ensure_dir(self.settings_manager.get_output_directory()) / f"{src.stem}{ext}", source=src)

        hw_mode = (
            hardware_acceleration
            if hardware_acceleration is not None
            else str(self.settings_manager.get("hardware_acceleration", "auto"))
        )
        processor = Mp4Processor(ffmpeg_manager=self.ffmpeg_manager)
        res = processor.convert_video(
            input_path=str(src),
            output_path=str(out),
            video_codec=video_codec,
            crf=crf,
            bitrate=bitrate,
            resolution=resolution,
            include_audio=include_audio,
            start_time=start_time,
            end_time=end_time,
            stream_copy=stream_copy,
            target_size_mb=target_size_mb,
            aspect_ratio=aspect_ratio,
            hardware_acceleration=hw_mode,
        )
        if res.success and res.output_path:
            self._record_history(src.stem, "video", res.output_path)
        return {
            "success": res.success,
            "output_path": res.output_path,
            "error": res.error,
        }

    def extract_audio(
        self,
        input_path: str,
        output_path: Optional[str] = None,
        audio_format: str = "mp3",
        bitrate: str = "320k",
        sample_rate: Optional[int] = None,
        channels: Optional[int] = None,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
    ) -> dict[str, Any]:
        """미디어 파일에서 오디오를 추출/변환한다."""
        src = Path(input_path)
        if not src.exists():
            raise FileNotFoundError(f"입력 파일을 찾을 수 없습니다: {input_path}")

        fmt = audio_format.lower().lstrip(".")
        if output_path:
            out = Path(output_path)
        else:
            ext = ".m4a" if fmt == "copy" else f".{fmt}"
            out = unique_path(ensure_dir(self.settings_manager.get_output_directory()) / f"{src.stem}{ext}", source=src)

        processor = AudioProcessor(ffmpeg_manager=self.ffmpeg_manager)
        res = processor.convert_audio(
            input_path=str(src),
            output_path=str(out),
            audio_format=fmt,
            bitrate=bitrate,
            sample_rate=sample_rate,
            channels=channels,
            start_time=start_time,
            end_time=end_time,
        )
        if res.success and res.output_path:
            self._record_history(src.stem, "audio", res.output_path)
        return {
            "success": res.success,
            "output_path": res.output_path,
            "error": res.error,
        }

    def create_gif(
        self,
        input_path: str,
        output_path: Optional[str] = None,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        fps: int = 15,
        width: int = 640,
        height: int = 360,
        colors: int = 256,
        dither: str = "sierra2_4a",
        loop: int = 0,
        optimize: str = "balanced",
    ) -> dict[str, Any]:
        """동영상에서 GIF를 생성한다."""
        src = Path(input_path)
        if not src.exists():
            raise FileNotFoundError(f"입력 파일을 찾을 수 없습니다: {input_path}")

        out = (
            Path(output_path)
            if output_path
            else unique_path(ensure_dir(self.settings_manager.get_output_directory()) / f"{src.stem}.gif", source=src)
        )

        processor = GifProcessor(ffmpeg_manager=self.ffmpeg_manager)
        res = processor.create_gif(
            input_path=str(src),
            output_path=str(out),
            start_time=start_time,
            end_time=end_time,
            fps=fps,
            width=width,
            height=height,
            colors=colors,
            dither=dither,
            loop=loop,
            optimize=optimize,
        )
        if res.success and res.output_path:
            self._record_history(src.stem, "gif", res.output_path)
        return {
            "success": res.success,
            "output_path": res.output_path,
            "fps": getattr(res, "fps", None),
            "error": res.error,
        }

    def capture_image(
        self,
        input_path: str,
        output_path: Optional[str] = None,
        capture_mode: str = "current",
        time_seconds: float = 0.0,
        interval_seconds: float = 5.0,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        image_format: str = "png",
        quality: int = 95,
        width: Optional[int] = None,
    ) -> dict[str, Any]:
        """동영상에서 단일 프레임 또는 일정 간격 이미지를 캡처한다."""
        src = Path(input_path)
        if not src.exists():
            raise FileNotFoundError(f"입력 파일을 찾을 수 없습니다: {input_path}")

        fmt = image_format.lower().lstrip(".")
        processor = ImageProcessor(ffmpeg_manager=self.ffmpeg_manager)

        if capture_mode == "interval":
            out_dir = (
                Path(output_path)
                if output_path
                else ensure_dir(self.settings_manager.get_output_directory()) / f"{src.stem}_frames"
            )
            res = processor.extract_interval_frames(
                input_path=str(src),
                output_dir=str(out_dir),
                interval_seconds=interval_seconds,
                start_time=start_time,
                end_time=end_time,
                image_format=fmt,
                width=width,
            )
        else:
            out_file = (
                Path(output_path)
                if output_path
                else unique_path(
                    ensure_dir(self.settings_manager.get_output_directory()) / f"{src.stem}_frame.{fmt}",
                    source=src,
                )
            )
            res = processor.capture_frame(
                input_path=str(src),
                output_path=str(out_file),
                time_seconds=time_seconds,
                image_format=fmt,
                quality=quality,
                width=width,
            )

        if res.success and res.output_path:
            self._record_history(src.stem, "image", res.output_path)
        return {
            "success": res.success,
            "output_path": res.output_path,
            "error": res.error,
        }

    def list_history(self, limit: int = 20) -> dict[str, Any]:
        """최근 작업 기록을 조회한다."""
        self.history_manager.load()
        items = self.history_manager.get_all()[: max(0, int(limit))]
        return {
            "count": len(items),
            "items": [item.to_dict() for item in items],
        }
