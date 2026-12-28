"""GIF 제작 및 변환 처리기 (GifProcessor).

FFmpeg의 palettegen 및 paletteuse 필터를 이용하여 고품질 GIF를 생성한다.
"""

from dataclasses import dataclass
from pathlib import Path
import os
import shutil
import subprocess
from typing import Callable, Optional
import tempfile

from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.processors.ffmpeg_runner import (
    compute_total_duration,
    run_ffmpeg,
    subprocess_text_kwargs,
)
from media_studio.media_info.ffprobe import MediaInfoExtractor

CANCELLED_RETURN_CODE = -255

# 용량 최적화 모드
OPTIMIZE_NONE = "none"          # 최적화 없음
OPTIMIZE_BALANCED = "balanced"  # 프레임 diff 압축 (외부 도구 불필요)
OPTIMIZE_MAX = "max"            # diff 압축 + gifsicle(설치 시) 유무손실 압축


def snap_fps_to_gif(fps: float, max_fps: Optional[float] = None) -> float:
    """GIF가 지연을 10ms(센티초) 단위로만 저장할 수 있기 때문에,
    요청 fps에서 프레임 지연이 일정해지는 가장 가까운 fps로 보정한다.

    max_fps(원본 fps)가 주어지면 그 값을 넘지 않게 한다. 원본보다 높은 fps로
    만들면 프레임이 불규칙하게 복제되어 버벅거림의 원인이 되기 때문이다.

    예: 30fps 원본 + 30 요청 → 33.33fps(지연 3cs, 프레임 10개마다 1개 복제됨)
    대신 25fps(지연 4cs 일정, 중복 프레임 0)를 선택한다.
    60fps 원본 + 30 요청 → 33.33fps 유지 (원본 이하이므로 복제 없음).
    """
    if not fps or fps <= 0:
        return 15.0

    import math

    # 1) 지연이 일정해지는 가장 가까운 fps
    centis = max(2, round(100.0 / fps))
    result = 100.0 / centis

    # 2) 원본 fps를 초과하면(프레임 복제 발생) 원본 이하의 최대 일정 fps로 내림
    if max_fps and max_fps > 0 and result > max_fps + 1e-9:
        centis = max(2, math.ceil(100.0 / max_fps))
        result = 100.0 / centis
    return result


@dataclass
class GifProcessingResult:
    """GIF 처리 결과."""
    success: bool
    output_path: Optional[str] = None
    error: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    fps: Optional[float] = None  # GIF 지연 보정이 반영된 실제 fps
    size_bytes: Optional[int] = None
    original_size_bytes: Optional[int] = None  # 최적화 전 크기 (감소량 표시용)
    gifsicle_used: bool = False


class GifProcessor:
    """FFmpeg 기반 고품질 GIF 제작기."""

    def __init__(self, ffmpeg_manager: Optional[FFmpegManager] = None) -> None:
        self.ffmpeg_manager = ffmpeg_manager or FFmpegManager()
        self.extractor = MediaInfoExtractor(self.ffmpeg_manager)

    def build_ffmpeg_args(
        self,
        input_path: str,
        output_path: str,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        fps: int = 15,
        width: int = 640,
        height: int = 360,
        colors: int = 256,
        dither: str = "sierra2_4a",
        loop: int = 0,
        optimize: str = OPTIMIZE_BALANCED,
    ) -> list[str]:
        """고품질 팔레트 기반 GIF 생성을 위한 FFmpeg 인자 목록을 생성한다."""
        # GIF 사양(10ms 지연 단위)에 맞게 fps를 보정해 일정한 프레임 간격 유지.
        fps = snap_fps_to_gif(fps)

        # Input-side seeking (-ss before -i) keeps accurate_seek behavior in
        # modern FFmpeg while skipping decode of unwanted leading frames, which
        # is dramatically faster on long videos.
        args = ["-y", "-fflags", "+discardcorrupt", "-err_detect", "ignore_err"]

        is_trimmed = start_time is not None and start_time > 0
        if is_trimmed:
            args.extend(["-ss", str(start_time)])
        args.extend(["-i", input_path])

        if end_time is not None and end_time > 0:
            if is_trimmed:
                # Output duration relative to the seeked start point.
                duration = end_time - start_time
                if duration > 0:
                    args.extend(["-t", str(duration)])
            else:
                args.extend(["-to", str(end_time)])

        # Filter construction
        scale_filter = ""
        if width > 0 and height > 0:
            # Fit inside the requested box without distorting the aspect ratio.
            scale_filter = (
                f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,"
            )
        elif width > 0:
            scale_filter = f"scale={width}:-2:flags=lanczos,"
        elif height > 0:
            scale_filter = f"scale=-2:{height}:flags=lanczos,"

        dither_clean = dither.lower()
        if dither_clean not in ["sierra2_4a", "floyd_steinberg", "bayer", "none", "sierra2"]:
            dither_clean = "sierra2_4a"

        paletteuse_opts = f"dither={dither_clean}"
        if dither_clean == "bayer":
            # bayer 패턴 크기: 높을수록 패턴이 덜 티 나며 프레임 간 지글거림이 적다
            paletteuse_opts += ":bayer_scale=4"

        # 용량 최적화: 팔레트를 "변화가 있는 픽셀" 기준으로 생성(stats_mode=diff).
        # (프레임 변경 영역 압축은 ffmpeg gif muxer의 offsetting이 기본 적용되므로
        #  별도 diff_mode는 실측 효과가 없어 사용하지 않는다.)
        palettegen_opts = f"max_colors={colors}"
        if optimize != OPTIMIZE_NONE:
            palettegen_opts += ":stats_mode=diff"

        filter_graph = (
            f"[0:v] fps={fps:.3f},{scale_filter}split [a][b]; "
            f"[a] palettegen={palettegen_opts} [p]; "
            f"[b][p] paletteuse={paletteuse_opts}"
        )

        args.extend([
            "-threads", "0",
            "-filter_complex_threads", "0",
            "-filter_complex", filter_graph,
            "-loop", str(loop),
            output_path,
        ])
        return args

    def _build_common_input_args(
        self,
        input_path: str,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        extra_inputs: Optional[list[str]] = None,
        filter_threads: bool = False,
        filter_complex_threads: bool = False,
    ) -> list[str]:
        # 전역 옵션(-threads, -filter_threads, -filter_complex_threads)은 반드시 -i 앞에 배치한다.
        args = ["-y", "-threads", "0"]
        if filter_threads:
            args.extend(["-filter_threads", "0"])
        if filter_complex_threads:
            args.extend(["-filter_complex_threads", "0"])
        args.extend(["-fflags", "+discardcorrupt", "-err_detect", "ignore_err"])

        is_trimmed = start_time is not None and start_time > 0
        if is_trimmed:
            args.extend(["-ss", str(start_time)])
        args.extend(["-i", input_path])

        # 추가 입력(-i palette_path 등)은 반드시 -t/-to 출력 옵션 앞에 배치한다.
        # 그렇지 않으면 -t/-to가 뒤따르는 -i의 입력 옵션으로 해석된다.
        if extra_inputs:
            args.extend(extra_inputs)

        if end_time is not None and end_time > 0:
            if is_trimmed:
                duration = end_time - start_time
                if duration > 0:
                    args.extend(["-t", str(duration)])
            else:
                args.extend(["-to", str(end_time)])
        return args

    @staticmethod
    def _build_scale_filter(width: int, height: int) -> str:
        if width > 0 and height > 0:
            return f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,"
        if width > 0:
            return f"scale={width}:-2:flags=lanczos,"
        if height > 0:
            return f"scale=-2:{height}:flags=lanczos,"
        return ""

    @staticmethod
    def _build_palette_opts(colors: int, optimize: str) -> str:
        palettegen_opts = f"max_colors={colors}"
        if optimize != OPTIMIZE_NONE:
            palettegen_opts += ":stats_mode=diff"
        return palettegen_opts

    @staticmethod
    def _build_dither_opts(dither: str) -> str:
        dither_clean = dither.lower()
        if dither_clean not in ["sierra2_4a", "floyd_steinberg", "bayer", "none", "sierra2"]:
            dither_clean = "sierra2_4a"
        paletteuse_opts = f"dither={dither_clean}"
        if dither_clean == "bayer":
            paletteuse_opts += ":bayer_scale=4"
        return paletteuse_opts

    def build_palette_args(
        self,
        input_path: str,
        palette_path: str,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        fps: float = 15,
        width: int = 640,
        height: int = 360,
        colors: int = 256,
        optimize: str = OPTIMIZE_BALANCED,
    ) -> list[str]:
        """2패스 GIF 생성용 1패스(팔레트 생성) 인자."""
        args = self._build_common_input_args(
            input_path, start_time, end_time, filter_threads=True
        )
        scale_filter = self._build_scale_filter(width, height)
        palettegen_opts = self._build_palette_opts(colors, optimize)
        vf = f"fps={fps:.3f},{scale_filter}palettegen={palettegen_opts}"
        args.extend(["-vf", vf, "-frames:v", "1", "-update", "1", palette_path])
        return args

    def build_gif_with_palette_args(
        self,
        input_path: str,
        palette_path: str,
        output_path: str,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        fps: float = 15,
        width: int = 640,
        height: int = 360,
        dither: str = "sierra2_4a",
        loop: int = 0,
    ) -> list[str]:
        """2패스 GIF 생성용 2패스(팔레트 적용 GIF 출력) 인자."""
        args = self._build_common_input_args(
            input_path,
            start_time,
            end_time,
            extra_inputs=["-i", palette_path],
            filter_complex_threads=True,
        )
        scale_filter = self._build_scale_filter(width, height)
        paletteuse_opts = self._build_dither_opts(dither)
        filter_graph = (
            f"[0:v] fps={fps:.3f},{scale_filter}format=rgba [v]; "
            f"[v][1:v] paletteuse={paletteuse_opts}"
        )
        args.extend([
            "-filter_complex", filter_graph,
            "-loop", str(loop),
            output_path,
        ])
        return args

    def create_gif(
        self,
        input_path: str,
        output_path: str,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        fps: int = 15,
        width: int = 640,
        height: int = 360,
        colors: int = 256,
        dither: str = "sierra2_4a",
        loop: int = 0,
        optimize: str = OPTIMIZE_BALANCED,
        cancel_event: Optional[object] = None,
        progress_callback: Optional[Callable[[int], None]] = None,
    ) -> GifProcessingResult:
        """2패스(팔레트 생성 → 적용)로 고품질 GIF를 안정적으로 생성한다."""
        in_p = Path(input_path)
        if not in_p.exists():
            return GifProcessingResult(success=False, error=f"입력 파일을 찾을 수 없습니다: {input_path}")

        # 원본 fps와 길이를 한 번만 조회해 fps 보정 및 진행률 계산에 함께 재사용한다.
        source_fps: Optional[float] = None
        source_duration: Optional[float] = None
        try:
            info = self.extractor.get_info(str(in_p))
            source_fps = info.fps if info.fps and info.fps > 0 else None
            source_duration = float(info.duration) if info.duration and info.duration > 0 else None
        except Exception:
            source_fps = None
            source_duration = None

        final_fps = snap_fps_to_gif(fps, max_fps=source_fps)

        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        actual_fps = final_fps

        total_duration = compute_total_duration(
            str(in_p),
            start_time=start_time,
            end_time=end_time,
            ffmpeg_manager=self.ffmpeg_manager,
            duration_hint=source_duration,
        )

        # 임시 팔레트 파일은 출력 폴더와 같은 위치에 만들고 finally에서 삭제한다.
        # -i 인자로 직접 전달하므로 Windows 경로 이스케이프 문제가 발생하지 않는다.
        pal_fd, palette_path = tempfile.mkstemp(suffix="_palette.png", dir=str(out_p.parent))
        os.close(pal_fd)
        try:
            def _pal_progress(pct: int) -> None:
                if progress_callback:
                    progress_callback(min(45, int(pct * 0.45)))

            def _gif_progress(pct: int) -> None:
                if progress_callback:
                    progress_callback(45 + int(pct * 0.54))

            # 1패스: 팔레트 생성
            pal_args = self.build_palette_args(
                input_path=str(in_p),
                palette_path=palette_path,
                start_time=start_time,
                end_time=end_time,
                fps=final_fps,
                width=width,
                height=height,
                colors=colors,
                optimize=optimize,
            )
            pal_cmd = self.ffmpeg_manager.get_ffmpeg_command(pal_args)
            returncode, stderr = run_ffmpeg(
                pal_cmd,
                cancel_event=cancel_event,
                on_progress=_pal_progress,
                total_duration=total_duration,
            )
            if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
                out_p.unlink(missing_ok=True)
                return GifProcessingResult(success=False, error="작업이 취소되었습니다.")
            if returncode == CANCELLED_RETURN_CODE or returncode not in (0, None):
                return GifProcessingResult(
                    success=False,
                    error=f"FFmpeg 팔레트 생성 실패 (코드 {returncode}): {stderr.strip()[-300:] if stderr else ''}",
                )

            # 2패스: 팔레트 적용 GIF 생성
            gif_args = self.build_gif_with_palette_args(
                input_path=str(in_p),
                palette_path=palette_path,
                output_path=str(out_p),
                start_time=start_time,
                end_time=end_time,
                fps=final_fps,
                width=width,
                height=height,
                dither=dither,
                loop=loop,
            )
            gif_cmd = self.ffmpeg_manager.get_ffmpeg_command(gif_args)
            returncode, stderr = run_ffmpeg(
                gif_cmd,
                cancel_event=cancel_event,
                on_progress=_gif_progress,
                total_duration=total_duration,
            )

            if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
                out_p.unlink(missing_ok=True)
                return GifProcessingResult(success=False, error="작업이 취소되었습니다.")

            if returncode == CANCELLED_RETURN_CODE or returncode not in (0, None):
                return GifProcessingResult(
                    success=False,
                    error=f"FFmpeg GIF 생성 실패 (코드 {returncode}): {stderr.strip()[-300:] if stderr else ''}",
                )

            if out_p.exists() and out_p.stat().st_size > 0:
                original_size = out_p.stat().st_size
                gifsicle_used = False
                if optimize == OPTIMIZE_MAX:
                    gifsicle_used = self._run_gifsicle(str(out_p), colors)
                return GifProcessingResult(
                    success=True,
                    output_path=str(out_p),
                    width=width if width > 0 else None,
                    height=height if height > 0 else None,
                    fps=actual_fps,
                    size_bytes=out_p.stat().st_size,
                    original_size_bytes=original_size,
                    gifsicle_used=gifsicle_used,
                )
            return GifProcessingResult(success=False, error="출력 GIF 파일 생성 실패")
        except Exception as e:
            return GifProcessingResult(success=False, error=str(e))
        finally:
            Path(palette_path).unlink(missing_ok=True)

    @staticmethod
    def gifsicle_available() -> bool:
        """gifsicle 실행 파일이 설치되어 있는지 확인한다."""
        return shutil.which("gifsicle") is not None

    def _run_gifsicle(self, gif_path: str, colors: int) -> bool:
        """gifsicle로 GIF를 추가 압축한다 (유무손실 LZW 최적화).

        -O3: 프레임/팔레트 최적화, --lossy: 허용 오차 내 손실 압축(용량 대폭 감소).
        결과가 더 작을 때만 원본을 교체한다. 실패/미설치 시 조용히 건너뛴다.
        """
        gifsicle = shutil.which("gifsicle")
        if not gifsicle:
            return False

        src = Path(gif_path)
        tmp_fd, tmp_name = tempfile.mkstemp(suffix=".gif", dir=str(src.parent))
        os.close(tmp_fd)
        try:
            cmd = [
                gifsicle, "-O3",
                f"--lossy=80",
                f"--colors={max(2, min(256, colors))}",
                str(src), "-o", tmp_name,
            ]
            res = subprocess.run(cmd, capture_output=True, timeout=300, **subprocess_text_kwargs())
            tmp_p = Path(tmp_name)
            if res.returncode == 0 and tmp_p.exists() and 0 < tmp_p.stat().st_size < src.stat().st_size:
                os.replace(tmp_name, str(src))
                return True
            return False
        except Exception:
            return False
        finally:
            Path(tmp_name).unlink(missing_ok=True)
