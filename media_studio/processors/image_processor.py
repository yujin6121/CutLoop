"""이미지 캡처 및 프레임 추출 처리기 (ImageProcessor).

FFmpeg를 이용하여 영상의 정지 프레임, 지정 시간대 스크린샷, 일정 간격 일괄 프레임을 추출한다.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional
import subprocess

from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.processors.ffmpeg_runner import (
    compute_total_duration,
    run_ffmpeg,
    subprocess_text_kwargs,
)

CANCELLED_RETURN_CODE = -255


@dataclass
class ImageProcessingResult:
    """이미지 처리 결과."""
    success: bool
    output_path: Optional[str] = None
    output_files: list[str] = field(default_factory=list)
    error: Optional[str] = None
    format: Optional[str] = None
    count: int = 0


class ImageProcessor:
    """FFmpeg 기반 이미지 캡처기."""

    def __init__(self, ffmpeg_manager: Optional[FFmpegManager] = None) -> None:
        self.ffmpeg_manager = ffmpeg_manager or FFmpegManager()

    def capture_frame(
        self,
        input_path: str,
        output_path: str,
        time_seconds: float = 0.0,
        image_format: str = "png",
        width: Optional[int] = None,
        quality: int = 95,
        accurate_seek: bool = False,
    ) -> ImageProcessingResult:
        """지정한 시점의 단일 프레임을 캡처한다."""
        in_p = Path(input_path)
        if not in_p.exists():
            return ImageProcessingResult(success=False, error=f"입력 파일 없음: {input_path}")

        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)

        args = ["-y"]
        if not accurate_seek:
            args.extend(["-ss", str(time_seconds)])
        args.extend(["-i", str(in_p)])
        if accurate_seek:
            args.extend(["-ss", str(time_seconds)])

        vf_filters = []
        if width and width > 0:
            vf_filters.append(f"scale={width}:-1")

        if vf_filters:
            args.extend(["-vf", ",".join(vf_filters)])

        args.extend(["-frames:v", "1"])

        fmt = image_format.lower()
        if fmt in ["jpg", "jpeg"]:
            # FFmpeg qscale for jpeg: 1 (best) - 31 (worst). 95% -> q:v 2
            q_val = max(1, min(31, int(31 - (quality * 30 / 100))))
            args.extend(["-q:v", str(q_val)])
        elif fmt == "webp":
            args.extend(["-quality", str(quality)])

        args.append(str(out_p))
        cmd = self.ffmpeg_manager.get_ffmpeg_command(args)

        try:
            res = subprocess.run(cmd, capture_output=True, check=False, **subprocess_text_kwargs())
            if res.returncode != 0:
                return ImageProcessingResult(
                    success=False,
                    error=f"FFmpeg 캡처 실패: {res.stderr.strip()[-300:] if res.stderr else ''}",
                )

            if out_p.exists() and out_p.stat().st_size > 0:
                return ImageProcessingResult(
                    success=True,
                    output_path=str(out_p),
                    output_files=[str(out_p)],
                    format=fmt,
                    count=1,
                )
            return ImageProcessingResult(success=False, error="출력 이미지 파일 생성 실패")
        except Exception as e:
            return ImageProcessingResult(success=False, error=str(e))

    def extract_interval_frames(
        self,
        input_path: str,
        output_dir: str,
        interval_seconds: float = 5.0,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        image_format: str = "png",
        width: Optional[int] = None,
        quality: int = 95,
        cancel_event: Optional[object] = None,
        progress_callback: Optional[Callable[[int], None]] = None,
    ) -> ImageProcessingResult:
        """일정한 간격(초)으로 프레임을 일괄 추출한다."""
        in_p = Path(input_path)
        if not in_p.exists():
            return ImageProcessingResult(success=False, error=f"입력 파일 없음: {input_path}")

        out_dir_p = Path(output_dir)
        out_dir_p.mkdir(parents=True, exist_ok=True)

        fmt = image_format.lower()
        ext = "png" if fmt == "png" else ("jpg" if fmt in ["jpg", "jpeg"] else "webp")
        output_pattern = str(out_dir_p / f"frame_%05d.{ext}")
        existing_files = {
            f: (f.stat().st_mtime_ns, f.stat().st_size)
            for f in out_dir_p.glob(f"frame_*.{ext}")
            if f.is_file()
        }

        args = ["-y"]
        if start_time is not None and start_time > 0:
            args.extend(["-ss", str(start_time)])
        args.extend(["-i", str(in_p)])
        if start_time is not None and start_time > 0 and end_time is not None and end_time > start_time:
            args.extend(["-t", str(end_time - start_time)])
        elif end_time is not None and end_time > 0:
            args.extend(["-to", str(end_time)])

        fps_val = 1.0 / max(0.01, interval_seconds)
        filter_str = f"fps={fps_val:.4f}"
        if width and width > 0:
            filter_str += f",scale={width}:-1"

        args.extend(["-vf", filter_str])
        if fmt in ["jpg", "jpeg"]:
            q_val = max(1, min(31, int(31 - (quality * 30 / 100))))
            args.extend(["-q:v", str(q_val)])
        elif fmt == "webp":
            args.extend(["-quality", str(quality)])
        args.append(output_pattern)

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
                return ImageProcessingResult(success=False, error="작업이 취소되었습니다.")

            if returncode == CANCELLED_RETURN_CODE or returncode not in (0, None):
                return ImageProcessingResult(
                    success=False,
                    error=f"FFmpeg 일괄 추출 실패 (코드 {returncode}): {stderr.strip()[-300:] if stderr else ''}",
                )

            # 취소되지 않은 정상 종료인데 returncode가 0이 아닌 마지막 프레임 상황 등은
            # 생성된 파일로 판단한다.
            extracted_files = sorted(
                str(f) for f in out_dir_p.glob(f"frame_*.{ext}")
                if f.is_file() and (f not in existing_files or
                    (f.stat().st_mtime_ns, f.stat().st_size) != existing_files[f])
            )
            if not extracted_files:
                return ImageProcessingResult(
                    success=False,
                    error=f"FFmpeg 일괄 추출 실패 (코드 {returncode}): {stderr.strip()[-300:] if stderr else ''}",
                )
            return ImageProcessingResult(
                success=True,
                output_path=str(out_dir_p),
                output_files=extracted_files,
                format=ext,
                count=len(extracted_files),
            )
        except Exception as e:
            return ImageProcessingResult(success=False, error=str(e))
