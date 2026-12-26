"""MP4 및 동영상 변환 처리 모듈 (Mp4Processor).

FFmpeg를 이용하여 H.264/H.265 코덱 변환, 해상도 변경, CRF/비트레이트 설정,
오디오 포함/제거 및 정확한 구간 추출을 수행한다.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional
import subprocess

from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.processors.ffmpeg_runner import (
    compute_total_duration,
    run_ffmpeg,
    subprocess_text_kwargs,
)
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

    @staticmethod
    def calculate_target_bitrates(
        target_size_mb: float,
        duration_sec: float,
        include_audio: bool = True,
    ) -> tuple[int, int]:
        """목표 용량(MB)과 길이에 맞춰 (비디오 kbps, 오디오 kbps)를 계산한다."""
        dur = max(1.0, float(duration_sec))
        # 컨테이너 오버헤드를 고려해 목표 용량의 92%를 비트 예산으로 잡는다.
        total_kbps = int((float(target_size_mb) * 0.92 * 8.0 * 1024.0) / dur)
        if not include_audio:
            return max(150, total_kbps), 0
        audio_kbps = 128 if total_kbps >= 900 else (96 if total_kbps >= 450 else 64)
        video_kbps = max(150, total_kbps - audio_kbps)
        return video_kbps, audio_kbps

    @staticmethod
    def _hw_encoder_args(encoder: str, is_hevc: bool, crf: int, use_crf: bool) -> list[str]:
        """하드웨어 인코더별 FFmpeg 옵션 및 화질 파라미터를 반환한다."""
        enc = encoder.lower()
        args: list[str] = ["-c:v", encoder]
        if enc.endswith("_qsv"):
            args.extend(["-pix_fmt", "nv12", "-preset", "medium"])
            if use_crf:
                args.extend(["-global_quality", str(crf)])
        elif enc.endswith("_nvenc"):
            args.extend(["-pix_fmt", "yuv420p", "-preset", "p4"])
            if use_crf:
                args.extend(["-rc", "vbr", "-cq", str(crf), "-b:v", "0"])
        elif enc.endswith("_amf"):
            args.extend(["-pix_fmt", "yuv420p", "-quality", "balanced"])
            if use_crf:
                args.extend(["-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf)])
        elif enc.endswith("_videotoolbox"):
            args.extend(["-pix_fmt", "yuv420p"])
            if use_crf:
                # VideoToolbox -q:v: 1(최저)~100(최고). CRF 18 -> ~68, 23 -> ~59, 28 -> ~50
                vt_q = max(1, min(100, int(100 - crf * 1.8)))
                args.extend(["-q:v", str(vt_q)])
        else:
            args.extend(["-pix_fmt", "yuv420p"])
        if is_hevc:
            args.extend(["-tag:v", "hvc1"])
        return args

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
        target_size_mb: Optional[float] = None,
        aspect_ratio: Optional[str] = None,
        duration_hint: Optional[float] = None,
        hw_encoder: Optional[str] = None,
    ) -> list[str]:
        """변환용 FFmpeg 명령어 인자를 구성한다."""
        args = ["-y"]
        if not stream_copy:
            # 전역 스레드 옵션은 -i 앞에 두어야 디코딩·필터·인코딩 모두 멀티코어를 사용하고
            # 모든 FFmpeg 버전에서 오류 없이 동작한다.
            args.extend(["-threads", "0", "-filter_threads", "0"])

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
        is_hevc = "265" in v_codec or "hevc" in v_codec
        use_target_size = bool(target_size_mb and target_size_mb > 0 and duration_hint and duration_hint > 0)
        use_crf = (not is_webm) and (not use_target_size) and (not bitrate)

        if is_webm:
            args.extend([
                "-c:v", "libvpx-vp9", "-pix_fmt", "yuv420p",
                "-row-mt", "1", "-tile-columns", "2",
            ])
        elif hw_encoder:
            args.extend(self._hw_encoder_args(hw_encoder, is_hevc=is_hevc, crf=crf, use_crf=use_crf))
        elif is_hevc:
            args.extend(["-c:v", "libx265", "-tag:v", "hvc1"])
        else:
            args.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p"])

        # Quality / Bitrate (목표 용량이 지정되면 길이에 맞춰 자동 계산)
        audio_bitrate_str = "160k" if is_webm else "192k"
        if use_target_size:
            v_kbps, a_kbps = self.calculate_target_bitrates(target_size_mb, duration_hint, include_audio)
            args.extend([
                "-b:v", f"{v_kbps}k",
                "-maxrate", f"{int(v_kbps * 1.15)}k",
                "-bufsize", f"{int(v_kbps * 2)}k",
            ])
            if a_kbps > 0:
                audio_bitrate_str = f"{a_kbps}k"
        elif bitrate:
            args.extend(["-b:v", bitrate])
        elif is_webm:
            # VP9 CRF는 0~63 범위. -b:v 0과 함께 써야 CRF 모드가 된다.
            vp9_crf = max(0, min(63, int(crf)))
            args.extend(["-crf", str(vp9_crf), "-b:v", "0"])
        elif not hw_encoder:
            args.extend(["-crf", str(crf)])

        # Resolution scaling & Aspect ratio crop
        res_map = {
            "2160p": 2160,
            "1440p": 1440,
            "1080p": 1080,
            "720p": 720,
            "480p": 480,
            "360p": 360,
        }
        vf_filters: list[str] = []
        ratio_clean = (aspect_ratio or "").strip()
        if ratio_clean == "9:16":
            target_w, target_h = (720, 1280) if (resolution and "720p" in resolution) else (1080, 1920)
            vf_filters.append("crop='min(iw,ih*9/16)':'min(ih,iw*16/9)'")
            vf_filters.append(f"scale={target_w}:{target_h}")
        elif ratio_clean == "1:1":
            target_dim = 720 if (resolution and "720p" in resolution) else 1080
            vf_filters.append("crop='min(iw,ih)':'min(iw,ih)'")
            vf_filters.append(f"scale={target_dim}:{target_dim}")
        elif resolution:
            for k, h in res_map.items():
                if k in resolution:
                    vf_filters.append(f"scale=-2:{h}")
                    break

        if vf_filters:
            args.extend(["-vf", ",".join(vf_filters)])

        # Audio
        if include_audio:
            if is_webm:
                args.extend(["-c:a", "libopus", "-b:a", audio_bitrate_str])
            else:
                args.extend(["-c:a", "aac", "-b:a", audio_bitrate_str])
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
        target_size_mb: Optional[float] = None,
        aspect_ratio: Optional[str] = None,
        hardware_acceleration: str = "auto",
    ) -> VideoProcessingResult:
        """동영상을 변환하여 출력 파일로 저장한다.

        hardware_acceleration="auto"이면 GPU 인코더를 자동 감지해 사용하고,
        실패 시 자동으로 CPU 인코더로 폴백한다.
        """
        in_p = Path(input_path)
        if not in_p.exists():
            return VideoProcessingResult(success=False, error=f"입력 파일 없음: {input_path}")

        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)

        # 진행률 및 목표 용량 비트레이트 계산용 총 길이 조회
        total_duration = compute_total_duration(
            str(in_p), start_time=start_time, end_time=end_time,
            ffmpeg_manager=self.ffmpeg_manager,
        )

        is_webm = out_p.suffix.lower() == ".webm"
        hw_mode = str(hardware_acceleration).lower() if hardware_acceleration is not None else "auto"
        use_hw = (not stream_copy) and (not is_webm) and hw_mode not in ("off", "false", "0", "none", "cpu")
        hw_encoder: Optional[str] = None
        if use_hw:
            target_fam = "hevc" if ("265" in video_codec.lower() or "hevc" in video_codec.lower()) else "h264"
            hw_encoder = self.ffmpeg_manager.detect_hw_encoder(target_fam)

        def _run_once(selected_hw: Optional[str]) -> tuple[int, str]:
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
                target_size_mb=target_size_mb,
                aspect_ratio=aspect_ratio,
                duration_hint=total_duration,
                hw_encoder=selected_hw,
            )
            cmd = self.ffmpeg_manager.get_ffmpeg_command(args)
            return run_ffmpeg(
                cmd,
                cancel_event=cancel_event,
                on_progress=progress_callback,
                total_duration=total_duration,
            )

        try:
            returncode, stderr = _run_once(hw_encoder)

            if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
                out_p.unlink(missing_ok=True)
                return VideoProcessingResult(success=False, error="작업이 취소되었습니다.")

            # GPU 인코더 실패 시 자동으로 CPU 인코더로 1회 폴백
            if hw_encoder and (returncode == CANCELLED_RETURN_CODE or returncode not in (0, None)):
                out_p.unlink(missing_ok=True)
                returncode, stderr = _run_once(None)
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
            subprocess.run(cmd, capture_output=True, check=True, **subprocess_text_kwargs())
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
            subprocess.run(cmd, capture_output=True, check=True, **subprocess_text_kwargs())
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
            subprocess.run(cmd, capture_output=True, check=True, **subprocess_text_kwargs())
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
            subprocess.run(cmd, capture_output=True, check=True, **subprocess_text_kwargs())
            if Path(output_path).exists():
                return VideoProcessingResult(success=True, output_path=output_path)
            return VideoProcessingResult(success=False, error="출력 파일 생성 실패")
        except subprocess.CalledProcessError as e:
            return VideoProcessingResult(success=False, error=f"FFmpeg 실패: {e.stderr or e.stdout}")
        except Exception as e:
            return VideoProcessingResult(success=False, error=str(e))
