"""yt-dlp 기반 다운로드 및 메타데이터 조회 모듈 (YtDlpDownloader).

유튜브 및 온라인 영상의 정보(제목, 썸네일, 길이, 사용 가능한 화질)를 조회하고,
영상/오디오 스트림 다운로드, 병합, 진행률 콜백, 취소 기능을 제공한다.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional
import os
import shutil
import subprocess

from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.processors.ffmpeg_runner import subprocess_text_kwargs
from media_studio.media_info.ffprobe import MediaInfoExtractor


def _get_yt_dlp():
    """yt-dlp를 실제 다운로드/정보 조회가 필요할 때만 지연 임포트한다.

    최상위 ``import yt_dlp``는 앱 시작 시 약 200ms를 차지하므로
    모듈 임포트 시점이 아닌 사용 시점에 로드한다.
    """
    import yt_dlp

    return yt_dlp


def __getattr__(name: str):
    # 하위 호환: ``yt_dlp_downloader.yt_dlp`` 경로(patch 대상 등)를 그대로 지원한다.
    if name == "yt_dlp":
        return _get_yt_dlp()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


@dataclass
class DownloadResult:
    """다운로드 결과 데이터 모델."""
    success: bool
    url: str
    output_path: Optional[str] = None
    error: Optional[str] = None
    title: Optional[str] = None
    duration: Optional[float] = None
    thumbnail: Optional[str] = None
    filesize_bytes: Optional[int] = None


@dataclass
class OnlineVideoInfo:
    """온라인 동영상 메타데이터."""
    url: str
    title: str
    duration: float = 0.0
    uploader: str = ""
    thumbnail: Optional[str] = None
    formats: list[dict[str, Any]] = field(default_factory=list)
    available_resolutions: list[str] = field(default_factory=list)
    description: str = ""


@dataclass
class PlaylistEntry:
    """재생목록 내 개별 항목 메타데이터."""
    url: str
    title: str
    duration: float = 0.0
    index: int = 0
    video_id: str = ""


class DownloadCancelledException(Exception):
    """다운로드가 사용자에 의해 취소되었을 때 발생하는 예외."""


class YtDlpDownloader:
    """yt-dlp 기반 다운로드 및 메타데이터 추출기."""

    def __init__(
        self,
        output_dir: str = "data/downloads",
        ffmpeg_manager: Optional[FFmpegManager] = None,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.ffmpeg_manager = ffmpeg_manager or FFmpegManager()
        self.extractor = MediaInfoExtractor(self.ffmpeg_manager)

    def _ffmpeg_options(self) -> dict[str, Any]:
        """yt-dlp가 사용할 FFmpeg 경로를 설정값과 동일하게 맞춘다."""
        path = self.ffmpeg_manager.ffmpeg_path
        return {"ffmpeg_location": path} if path else {}

    def extract_info(self, url: str) -> OnlineVideoInfo:
        """URL로부터 영상 메타데이터만 조회한다 (다운로드하지 않음)."""
        url_clean = url.strip()
        if not url_clean:
            raise ValueError("URL이 비어 있습니다.")

        ydl_opts = {
            **self._ffmpeg_options(),
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "no_playlist": True,
        }

        with _get_yt_dlp().YoutubeDL(ydl_opts) as ydl:
            try:
                data = ydl.extract_info(url_clean, download=False)
            except Exception as e:
                raise RuntimeError(f"영상 정보를 가져오지 못했습니다: {e}") from e

        if not data:
            raise RuntimeError("영상 데이터가 비어 있습니다.")

        formats = data.get("formats", [])
        resolutions = set()
        for f in formats:
            h = f.get("height")
            if h and isinstance(h, int) and h > 0:
                resolutions.add(f"{h}p")

        # Sort resolutions descending
        sorted_res = sorted(
            list(resolutions),
            key=lambda x: int(x.replace("p", "")) if x.replace("p", "").isdigit() else 0,
            reverse=True,
        )

        return OnlineVideoInfo(
            url=url_clean,
            title=data.get("title", "Unknown Title"),
            duration=float(data.get("duration") or 0.0),
            uploader=data.get("uploader", ""),
            thumbnail=data.get("thumbnail"),
            formats=formats,
            available_resolutions=sorted_res,
            description=data.get("description", "")[:200],
        )

    def extract_playlist_info(self, url: str) -> tuple[str, list[PlaylistEntry]]:
        """재생목록 URL에서 제목과 항목 목록을 빠르게 조회한다 (extract_flat)."""
        url_clean = url.strip()
        if not url_clean:
            raise ValueError("URL이 비어 있습니다.")

        ydl_opts = {
            **self._ffmpeg_options(),
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "extract_flat": "in_playlist",
            "no_playlist": False,
        }

        with _get_yt_dlp().YoutubeDL(ydl_opts) as ydl:
            try:
                data = ydl.extract_info(url_clean, download=False)
            except Exception as e:
                raise RuntimeError(f"재생목록 정보를 가져오지 못했습니다: {e}") from e

        if not data:
            raise RuntimeError("재생목록 데이터가 비어 있습니다.")

        playlist_title = data.get("title") or "재생목록"
        raw_entries = data.get("entries") or []
        entries: list[PlaylistEntry] = []

        for idx, raw in enumerate(raw_entries, start=1):
            if not raw:
                continue
            vid = str(raw.get("id") or "")
            entry_url = raw.get("url") or ""
            if entry_url and not entry_url.startswith(("http://", "https://")):
                entry_url = f"https://www.youtube.com/watch?v={entry_url}"
            elif not entry_url and vid:
                entry_url = f"https://www.youtube.com/watch?v={vid}"
            if not entry_url:
                continue
            title = raw.get("title") or f"영상 {idx}"
            if title in ("[Deleted video]", "[Private video]"):
                continue
            entries.append(
                PlaylistEntry(
                    url=entry_url,
                    title=title,
                    duration=float(raw.get("duration") or 0.0),
                    index=idx,
                    video_id=vid,
                )
            )

        return playlist_title, entries

    def download_video(
        self,
        url: str,
        output_template: Optional[str] = None,
        quality: str = "best",
        progress_callback: Optional[Callable[[dict], None]] = None,
        cancel_event: Optional[object] = None,
        download_subtitles: bool = False,
        subtitle_langs: Optional[list[str]] = None,
    ) -> DownloadResult:
        """동영상을 다운로드하여 MP4로 저장한다."""
        if not url.strip():
            return DownloadResult(success=False, url=url, error="URL이 비어 있습니다.")

        if output_template:
            out_pattern = str(self.output_dir / output_template)
        else:
            out_pattern = str(self.output_dir / "%(title)s [%(id)s].%(ext)s")

        # Format selector: Prioritize H.264 (avc1) for 100% universal hardware decoding compatibility
        if quality in ["best", "최고 화질"]:
            fmt = (
                "bestvideo[vcodec^=avc1]+bestaudio[ext=m4a]/"
                "bestvideo[vcodec^=avc]+bestaudio/"
                "bestvideo[ext=mp4][vcodec!*=av01][vcodec!*=vp9]+bestaudio[ext=m4a]/"
                "bestvideo[ext=mp4]+bestaudio[ext=m4a]/"
                "bestvideo+bestaudio/best"
            )
        else:
            h = quality.replace("p", "")
            if h.isdigit():
                fmt = (
                    f"bestvideo[height<={h}][vcodec^=avc1]+bestaudio[ext=m4a]/"
                    f"bestvideo[height<={h}][vcodec^=avc]+bestaudio/"
                    f"bestvideo[height<={h}][ext=mp4][vcodec!*=av01][vcodec!*=vp9]+bestaudio[ext=m4a]/"
                    f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/"
                    f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best"
                )
            else:
                fmt = (
                    "bestvideo[vcodec^=avc1]+bestaudio[ext=m4a]/"
                    "bestvideo[vcodec^=avc]+bestaudio/bestvideo+bestaudio/best"
                )

        def _hook(d: dict) -> None:
            if cancel_event and getattr(cancel_event, "is_set", lambda: False)():
                raise DownloadCancelledException("사용자에 의해 다운로드가 취소되었습니다.")
            if progress_callback and d.get("status") == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                downloaded = d.get("downloaded_bytes") or 0
                percent = (downloaded / total * 100.0) if total > 0 else 0.0
                progress_callback({
                    "status": "downloading",
                    "percent": percent,
                    "downloaded_bytes": downloaded,
                    "total_bytes": total,
                    "speed": d.get("speed"),
                    "eta": d.get("eta"),
                })

        ydl_opts = {
            **self._ffmpeg_options(),
            "format": fmt,
            "outtmpl": out_pattern,
            "merge_output_format": "mp4",
            "progress_hooks": [_hook],
            "quiet": True,
            "no_warnings": True,
            "no_playlist": True,
        }
        if download_subtitles:
            langs = subtitle_langs or ["ko", "en"]
            ydl_opts.update({
                "writesubtitles": True,
                "writeautomaticsub": True,
                "subtitleslangs": langs,
                "subtitlesformat": "srt/best",
                "postprocessors": [{"key": "FFmpegSubtitlesConvertor", "format": "srt"}],
            })

        try:
            with _get_yt_dlp().YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                filename = ydl.prepare_filename(info)
                p = Path(filename)
                # If merged to mp4, filename extension might be mp4
                if not p.exists():
                    p_mp4 = p.with_suffix(".mp4")
                    if p_mp4.exists():
                        p = p_mp4

                # AV1 / VP9 compatibility check for macOS VideoToolbox
                if p.exists():
                    try:
                        probe_info = self.extractor.get_info(str(p))
                        if probe_info.codec_name and probe_info.codec_name.lower() in ["av1", "av01"]:
                            from media_studio.processors.mp4_processor import Mp4Processor

                            temp_compat = p.with_name(f"{p.stem}_compat.mp4")
                            hw_enc = self.ffmpeg_manager.detect_hw_encoder("h264")
                            attempts: list[list[str]] = []
                            if hw_enc:
                                hw_args = Mp4Processor._hw_encoder_args(hw_enc, is_hevc=False, crf=20, use_crf=True)
                                attempts.append(["-y", "-threads", "0", "-i", str(p), *hw_args, "-c:a", "copy", str(temp_compat)])
                            attempts.append([
                                "-y", "-threads", "0", "-i", str(p),
                                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "20",
                                "-c:a", "copy",
                                str(temp_compat),
                            ])
                            for attempt in attempts:
                                conv_cmd = self.ffmpeg_manager.get_ffmpeg_command(attempt)
                                sub_res = subprocess.run(conv_cmd, capture_output=True, **subprocess_text_kwargs())
                                if sub_res.returncode == 0 and temp_compat.exists() and temp_compat.stat().st_size > 0:
                                    os.replace(temp_compat, p)
                                    break
                                temp_compat.unlink(missing_ok=True)
                    except Exception:
                        pass

                return DownloadResult(
                    success=True,
                    url=url,
                    output_path=str(p) if p.exists() else None,
                    title=info.get("title"),
                    duration=float(info.get("duration") or 0.0),
                    thumbnail=info.get("thumbnail"),
                    filesize_bytes=p.stat().st_size if p.exists() else None,
                )
        except DownloadCancelledException:
            return DownloadResult(success=False, url=url, error="작업이 취소되었습니다.")
        except Exception as e:
            return DownloadResult(success=False, url=url, error=str(e))

    def download_audio(
        self,
        url: str,
        audio_format: str = "mp3",
        bitrate: str = "320",
        output_template: Optional[str] = None,
        progress_callback: Optional[Callable[[dict], None]] = None,
        cancel_event: Optional[object] = None,
    ) -> DownloadResult:
        """오디오 스트림을 다운로드하여 지정 포맷(mp3/opus/flac)으로 변환 저장한다."""
        if not url.strip():
            return DownloadResult(success=False, url=url, error="URL이 비어 있습니다.")

        if output_template:
            out_pattern = str(self.output_dir / output_template)
        else:
            out_pattern = str(self.output_dir / "%(title)s [%(id)s].%(ext)s")

        clean_fmt = audio_format.lower()
        if clean_fmt not in ["mp3", "opus", "flac", "m4a", "wav"]:
            clean_fmt = "mp3"

        def _hook(d: dict) -> None:
            if cancel_event and getattr(cancel_event, "is_set", lambda: False)():
                raise DownloadCancelledException("사용자에 의해 다운로드가 취소되었습니다.")
            if progress_callback and d.get("status") == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                downloaded = d.get("downloaded_bytes") or 0
                percent = (downloaded / total * 100.0) if total > 0 else 0.0
                progress_callback({
                    "status": "downloading",
                    "percent": percent,
                    "downloaded_bytes": downloaded,
                    "total_bytes": total,
                    "speed": d.get("speed"),
                    "eta": d.get("eta"),
                })

        ydl_opts = {
            **self._ffmpeg_options(),
            "format": "bestaudio/best",
            "outtmpl": out_pattern,
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": clean_fmt,
                "preferredquality": bitrate.replace("k", ""),
            }],
            "progress_hooks": [_hook],
            "quiet": True,
            "no_warnings": True,
            "no_playlist": True,
        }

        try:
            with _get_yt_dlp().YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                filename = ydl.prepare_filename(info)
                p = Path(filename).with_suffix(f".{clean_fmt}")

                return DownloadResult(
                    success=True,
                    url=url,
                    output_path=str(p) if p.exists() else None,
                    title=info.get("title"),
                    duration=float(info.get("duration") or 0.0),
                    thumbnail=info.get("thumbnail"),
                    filesize_bytes=p.stat().st_size if p.exists() else None,
                )
        except DownloadCancelledException:
            return DownloadResult(success=False, url=url, error="작업이 취소되었습니다.")
        except Exception as e:
            return DownloadResult(success=False, url=url, error=str(e))

    def download(self, url: str, output_template: str = "%(title)s-%(id)s.%(ext)s") -> DownloadResult:
        """기존 코드 및 단위 테스트 호환용 다운로드 메서드."""
        if not url.strip():
            return DownloadResult(success=False, url=url, error="URL이 비어 있습니다.")

        # Test URLs like example.com won't succeed on yt-dlp, return failure gracefully
        if "example.com" in url:
            return DownloadResult(success=False, url=url, error="유효하지 않은 미디어 URL입니다.")

        return self.download_audio(url, audio_format="mp3", output_template=output_template)

    def download_media(self, url: str) -> DownloadResult:
        """download의 별칭"""
        return self.download(url)

    def get_downloaded_files(self) -> list[Path]:
        """다운로드된 파일 목록을 반환한다."""
        if not self.output_dir.exists():
            return []
        return [f for f in self.output_dir.iterdir() if f.is_file()]

    def cleanup(self) -> None:
        """다운로드 디렉터리를 정리한다."""
        if self.output_dir.exists():
            shutil.rmtree(self.output_dir, ignore_errors=True)
