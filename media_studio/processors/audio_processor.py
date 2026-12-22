"""오디오 추출 및 변환 처리기 (AudioProcessor).

FFmpeg를 이용하여 영상이나 로컬 미디어에서 MP3, Opus, FLAC 오디오를 추출/변환한다.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.processors.ffmpeg_runner import compute_total_duration, run_ffmpeg

CANCELLED_RETURN_CODE = -255


@dataclass
class AudioProcessingResult:
    """오디오 처리 결과."""
    success: bool
    output_path: Optional[str] = None
    error: Optional[str] = None
    format: Optional[str] = None
    bitrate: Optional[str] = None
    duration: Optional[float] = None


class AudioProcessor:
    """FFmpeg 기반 오디오 추출 및 변환기."""

    def __init__(self, ffmpeg_manager: Optional[FFmpegManager] = None) -> None:
        self.ffmpeg_manager = ffmpeg_manager or FFmpegManager()

    def build_ffmpeg_args(
        self,
        input_path: str,
        output_path: str,
        audio_format: str = "mp3",
        bitrate: str = "320k",
        sample_rate: Optional[str] = None,
        channels: Optional[int] = None,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        compression_level: int = 5,
    ) -> list[str]:
        """FFmpeg 명령어 인자 목록을 생성한다."""
        args = ["-y"]

        # 비트레이트가 비어 있으면 (예: 원본 유지 작업) 사용하지 않는다.
        bitrate = str(bitrate) if bitrate else "192k"

        # Trimming
        if start_time is not None and start_time > 0:
            args.extend(["-ss", str(start_time)])
        args.extend(["-i", input_path, "-vn"])
        if start_time is not None and start_time > 0 and end_time is not None and end_time > start_time:
            args.extend(["-t", str(end_time - start_time)])
        elif end_time is not None and end_time > 0:
            args.extend(["-to", str(end_time)])

        fmt = audio_format.lower()
        if fmt == "mp3":
            args.extend(["-c:a", "libmp3lame", "-b:a", bitrate])
        elif fmt == "opus":
            args.extend(["-c:a", "libopus", "-b:a", bitrate])
        elif fmt == "flac":
            args.extend(["-c:a", "flac", "-compression_level", str(compression_level)])
        elif fmt in ["copy", "original"]:
            # 스트림 복사는 -b:a/-ar/-ac 등 재인코딩 옵션을 받지 않는다
            # (FFmpeg가 조용히 무시하거나 동작이 달라질 수 있다).
            args.extend(["-c:a", "copy"])
        else:
            args.extend(["-c:a", "libmp3lame", "-b:a", bitrate])

        is_stream_copy = fmt in ["copy", "original"]
        if sample_rate and sample_rate not in ["original", "원본 유지"] and not is_stream_copy:
            # e.g., '44100' or '48000'
            rate_clean = "".join(filter(str.isdigit, str(sample_rate)))
            if rate_clean:
                args.extend(["-ar", rate_clean])

        if channels is not None and not is_stream_copy:
            if channels in [1, 2]:
                args.extend(["-ac", str(channels)])

        args.append(output_path)
        return args

    def convert_audio(
        self,
        input_path: str,
        output_path: str,
        audio_format: str = "mp3",
        bitrate: str = "320k",
        sample_rate: Optional[str] = None,
        channels: Optional[int] = None,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        cancel_event: Optional[object] = None,
        progress_callback: Optional[Callable[[int], None]] = None,
        compression_level: int = 5,
    ) -> AudioProcessingResult:
        """오디오를 추출 및 변환한다."""
        in_p = Path(input_path)
        if not in_p.exists():
            return AudioProcessingResult(success=False, error=f"입력 파일을 찾을 수 없습니다: {input_path}")

        out_p = Path(output_path)

        # 출력 경로가 입력 파일과 같으면 FFmpeg가
        # "cannot edit existing files in-place" 오류로 실패한다.
        # 같은 이름 바로 옆에 `<이름>_converted.<확장자>`로 저장한다.
        try:
            if out_p.resolve() == in_p.resolve():
                fmt = audio_format.lower()
                if fmt == "opus":
                    ext = ".opus"
                elif fmt == "flac":
                    ext = ".flac"
                elif fmt in ["copy", "original"]:
                    # 컨테이너 복사는 입력 컨테이너를 그대로 유지한다.
                    ext = out_p.suffix
                else:
                    ext = ".mp3"
                out_p = out_p.with_name(f"{out_p.stem}_converted{ext}")
        except OSError:
            pass

        out_p.parent.mkdir(parents=True, exist_ok=True)

        args = self.build_ffmpeg_args(
            input_path=str(in_p),
            output_path=str(out_p),
            audio_format=audio_format,
            bitrate=bitrate,
            sample_rate=sample_rate,
            channels=channels,
            start_time=start_time,
            end_time=end_time,
            compression_level=compression_level,
        )

        cmd = self.ffmpeg_manager.get_ffmpeg_command(args)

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
                return AudioProcessingResult(success=False, error="작업이 취소되었습니다.")

            if returncode == CANCELLED_RETURN_CODE or returncode not in (0, None):
                return AudioProcessingResult(
                    success=False,
                    error=f"FFmpeg 실행 실패 (코드 {returncode}): {stderr.strip()[-300:] if stderr else ''}",
                )

            if out_p.exists() and out_p.stat().st_size > 0:
                return AudioProcessingResult(
                    success=True,
                    output_path=str(out_p),
                    format=audio_format,
                    bitrate=bitrate,
                )
            return AudioProcessingResult(success=False, error="출력 파일이 생성되지 않았거나 크기가 0입니다.")
        except Exception as e:
            return AudioProcessingResult(success=False, error=str(e))
