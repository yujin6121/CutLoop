"""MP4 및 동영상 변환 처리 모듈 (Mp4Processor).

FFmpeg를 이용하여 H.264/H.265 코덱 변환, 해상도 변경, CRF/비트레이트 설정,
오디오 포함/제거 및 정확한 구간 추출을 수행한다.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional
import subprocess

from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.processors.ffmpeg_runner import compute_total_duration, run_ffmpeg
from media_studio.media_info.ffprobe import MediaInfoExtractor

CANCELLED_RETURN_CODE = -255


@dataclass
class VideoProcessingResult:
    """영상 처리 결과."""
    success: bool
    output_path: Optional[str] = None
    error: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    duration: Optional[float] = None
    codec: Optional[str] = None


class Mp4Processor:
    """MP4 영상 변환 및 처리기."""

    def __init__(self, ffmpeg_manager: Optional[FFmpegManager] = None) -> None:
        self.ffmpeg_manager = ffmpeg_manager or FFmpegManager()
        self.extractor = MediaInfoExtractor(self.ffmpeg_manager)

    def build_convert_args(
        self,
        input_path: str,
        output_path: str,
        video_codec: str = "libx264",
        crf: int = 23,
        bitrate: Optional[str] = None,
        resolution: Optional[str] = None,
        include_audio: bool = True,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        stream_copy: bool = False,
    ) -> list[str]:
        """변환용 FFmpeg 명령어 인자를 구성한다."""
        args = ["-y"]

        if start_time is not None and start_time > 0:
            args.extend(["-ss", str(start_time)])
        args.extend(["-i", input_path])
        if start_time is not None and start_time > 0 and end_time is not None and end_time > start_time:
            args.extend(["-t", str(end_time - start_time)])
        elif end_time is not None and end_time > 0:
            args.extend(["-to", str(end_time)])

        if stream_copy:
            args.extend(["-c:v", "copy"])
            args.extend(["-c:a", "copy"] if include_audio else ["-an"])
            args.append(output_path)
            return args

        # 컨테이너에 따라 사용할 수 있는 코덱이 다르다.
        # WEBM은 H.264/H.265를 담을 수 없으므로 VP9 + Opus로 인코딩한다.
        is_webm = Path(output_path).suffix.lower() == ".webm"

        # Video Codec
        v_codec = video_codec.lower()
        if is_webm:
            args.extend(["-c:v", "libvpx-vp9", "-pix_fmt", "yuv420p"])
        elif "265" in v_codec or "hevc" in v_codec:
            args.extend(["-c:v", "libx265", "-tag:v", "hvc1"])
        else:
            args.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p"])

        # Quality / Bitrate
        if bitrate:
            args.extend(["-b:v", bitrate])
        elif is_webm:
            # VP9 CRF는 0~63 범위. -b:v 0과 함께 써야 CRF 모드가 된다.
            vp9_crf = max(0, min(63, int(crf)))
            args.extend(["-crf", str(vp9_crf), "-b:v", "0"])
        else:
            args.extend(["-crf", str(crf)])

        # Resolution scaling
        res_map = {
            "2160p": 2160,
            "1440p": 1440,
            "1080p": 1080,
            "720p": 720,
            "480p": 480,
            "360p": 360,
        }
        if resolution:
            for k, h in res_map.items():
                if k in resolution:
                    args.extend(["-vf", f"scale=-2:{h}"])
                    break

        # Audio
        if include_audio:
            if is_webm:
                args.extend(["-c:a", "libopus", "-b:a", "160k"])
            else:
                args.extend(["-c:a", "aac", "-b:a", "192k"])
        else:
            args.append("-an")

        args.append(output_path)
        return args

    def convert_video(
        self,
        input_path: str,
        output_path: str,
        video_codec: str = "libx264",
        crf: int = 23,
        bitrate: Optional[str] = None,
        resolution: Optional[str] = None,
        include_audio: bool = True,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        cancel_event: Optional[object] = None,
        progress_callback: Optional[Callable[[int], None]] = None,
        stream_copy: bool = False,
    ) -> VideoProcessingResult:
        """동영상을 변환하여 출력 파일로 저장한다."""
        in_p = Path(input_path)
        if not in_p.exists():
            return VideoProcessingResult(success=False, error=f"입력 파일 없음: {input_path}")

        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)

        args = self.build_convert_args(
            input_path=str(in_p),
            output_path=str(out_p),
            video_codec=video_codec,
            crf=crf,
            bitrate=bitrate,
            resolution=resolution,
            include_audio=include_audio,
            start_time=start_time,
            end_time=end_time,
            stream_copy=stream_copy,
        )

        cmd = self.ffmpeg_manager.get_ffmpeg_command(args)

        # 진행률 계산용 총 길이. 구간 지정이 없으면 ffprobe로 파일 길이를 조회한다.
        total_duration = compute_total_duration(
            str(in_p), start_time=start_time, end_time=end_time,
            ffmpeg_manager=self.ffmpeg_manager,
        )

        try:
            returncode, stderr = run_ffmpeg(
                cmd,
                cancel_event=cancel_event,
                on_progress=progress_callback,
                total_duration=total_duration,
            )

            if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
                out_p.unlink(missing_ok=True)
                return VideoProcessingResult(success=False, error="작업이 취소되었습니다.")

            if returncode == CANCELLED_RETURN_CODE or returncode not in (0, None):
                return VideoProcessingResult(
                    success=False,
                    error=f"FFmpeg 변환 실패 (코드 {returncode}): {stderr.strip()[-300:] if stderr else ''}",
                )

            if out_p.exists() and out_p.stat().st_size > 0:
                try:
                    info = self.extractor.get_info(str(out_p))
                    return VideoProcessingResult(
                        success=True,
                        output_path=str(out_p),
                        width=info.width,
                        height=info.height,
                        duration=info.duration,
                        codec=info.codec_name,
                    )
                except Exception:
                    return VideoProcessingResult(success=True, output_path=str(out_p))
            return VideoProcessingResult(success=False, error="출력 동영상 파일 생성 실패")
        except Exception as e:
            return VideoProcessingResult(success=False, error=str(e))

    def download_video(self, url: str, output_dir: str = "output") -> VideoProcessingResult:
        """유튜브 영상을 다운로드하여 MP4로 저장한다."""
        out_dir_path = Path(output_dir)
        out_dir_path.mkdir(parents=True, exist_ok=True)
        output_path = out_dir_path / "video.mp4"
        cmd = [
            "yt-dlp",
            "-f", "best[ext=mp4]/best",
            "-o", str(output_path),
            url,
        ]
        try:
            subprocess.run(cmd, capture_output=True, text=True, check=True)
            if output_path.exists():
                try:
                    info = self.extractor.get_info(str(output_path))
                    return VideoProcessingResult(
                        success=True,
                        output_path=str(output_path),
                        width=info.width or 1920,
                        height=info.height or 1080,
                        duration=info.duration or 180.0,
                    )
                except Exception:
                    return VideoProcessingResult(
                        success=True,
                        output_path=str(output_path),
                        width=1920,
                        height=1080,
                        duration=180.0,
                    )
            return VideoProcessingResult(success=False, error="다운로드 후 파일을 찾을 수 없습니다.")
        except subprocess.CalledProcessError as e:
            return VideoProcessingResult(success=False, error=f"yt-dlp 실행 실패: {e.stderr or e.stdout}")
        except Exception as e:
            return VideoProcessingResult(success=False, error=str(e))

    def extract_audio(self, input_path: str, output_path: Optional[str] = None, bitrate: str = "192k") -> VideoProcessingResult:
        """영상에서 오디오만 추출한다."""
        if output_path is None:
            output_path = str(Path(input_path).with_suffix(".mp3"))
        cmd = self.ffmpeg_manager.get_ffmpeg_command([
            "-y", "-i", input_path,
            "-vn", "-c:a", "libmp3lame", "-b:a", bitrate,
            output_path,
        ])
        try:
            subprocess.run(cmd, capture_output=True, text=True, check=True)
            if Path(output_path).exists():
                return VideoProcessingResult(success=True, output_path=output_path)
            return VideoProcessingResult(success=False, error="출력 파일 생성 실패")
        except subprocess.CalledProcessError as e:
            return VideoProcessingResult(success=False, error=f"FFmpeg 실패: {e.stderr or e.stdout}")
        except Exception as e:
            return VideoProcessingResult(success=False, error=str(e))

    def trim_video(self, input_path: str, output_path: str, start: float, end: float) -> VideoProcessingResult:
        """영상의 특정 구간(시작~종료)을 추출한다."""
        args = ["-y"]
        if start > 0:
            args.extend(["-ss", str(start)])
        args.extend(["-i", input_path])
        if start > 0 and end > start:
            args.extend(["-t", str(end - start)])
        elif end > 0:
            args.extend(["-to", str(end)])
        args.extend(["-c", "copy", output_path])
        cmd = self.ffmpeg_manager.get_ffmpeg_command(args)
        try:
            subprocess.run(cmd, capture_output=True, text=True, check=True)
            if Path(output_path).exists():
                return VideoProcessingResult(success=True, output_path=output_path)
            return VideoProcessingResult(success=False, error="출력 파일 생성 실패")
        except subprocess.CalledProcessError as e:
            return VideoProcessingResult(success=False, error=f"FFmpeg 실패: {e.stderr or e.stdout}")
        except Exception as e:
            return VideoProcessingResult(success=False, error=str(e))

    def extract_frame(self, input_path: str, output_path: str, time: float = 0.0) -> VideoProcessingResult:
        """영상의 특정 시간 프레임을 캡처한다."""
        cmd = self.ffmpeg_manager.get_ffmpeg_command([
            "-y", "-ss", str(time), "-i", input_path,
            "-frames:v", "1", output_path,
        ])
        try:
            subprocess.run(cmd, capture_output=True, text=True, check=True)
            if Path(output_path).exists():
                return VideoProcessingResult(success=True, output_path=output_path)
            return VideoProcessingResult(success=False, error="출력 파일 생성 실패")
        except subprocess.CalledProcessError as e:
            return VideoProcessingResult(success=False, error=f"FFmpeg 실패: {e.stderr or e.stdout}")
        except Exception as e:
            return VideoProcessingResult(success=False, error=str(e))
