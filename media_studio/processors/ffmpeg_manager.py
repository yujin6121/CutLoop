"""FFmpeg/FFprobe 관리 모듈.

FFmpeg와 FFprobe의 경로를 찾고, 설치된 버전을 확인하며,
필수 기능이 지원되는지 검사한다.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

from media_studio.utils.path_utils import find_program


class FFmpegNotFoundError(Exception):
    """FFmpeg를 찾지 못했을 때 발생하는 예외."""


class FFmpegVersionError(Exception):
    """FFmpeg 버전이 요구사항을 만족하지 못할 때 발생하는 예외."""


class FFmpegManager:
    """FFmpeg/FFprobe 자동 탐색 및 버전 확인."""

    REQUIRED_VERSION = (4, 0)

    def __init__(
        self,
        custom_ffmpeg_path: Optional[str] = None,
        custom_ffprobe_path: Optional[str] = None,
    ) -> None:
        self.ffmpeg_path = custom_ffmpeg_path
        self.ffprobe_path = custom_ffprobe_path
        self.ffmpeg_version: tuple[int, ...] = ()
        self.ffprobe_version: tuple[int, ...] = ()
        self.ffmpeg_detected = False
        self.ffprobe_detected = False
        self._hw_encoder_cache: dict[str, Optional[str]] = {}
        self._available_encoders: Optional[set[str]] = None
        self._detect()

    def _detect(self) -> None:
        """FFmpeg와 FFprobe를 탐지한다."""
        self.ffmpeg_detected = False
        self.ffprobe_detected = False
        self.ffmpeg_version = ()
        self.ffprobe_version = ()
        self._hw_encoder_cache = {}
        self._available_encoders = None

        self.ffmpeg_path = self._find_ffmpeg()
        self.ffprobe_path = self._find_ffprobe()

        if self.ffmpeg_path:
            self.ffmpeg_version = self._get_version(self.ffmpeg_path)
            self.ffmpeg_detected = bool(self.ffmpeg_version)

        if self.ffprobe_path:
            self.ffprobe_version = self._get_probe_version(self.ffprobe_path)
            self.ffprobe_detected = bool(self.ffprobe_version)

    def detect(
        self,
        custom_ffmpeg_path: Optional[str] = None,
        custom_ffprobe_path: Optional[str] = None,
    ) -> dict[str, object]:
        """FFmpeg와 FFprobe를 다시 탐지하고 결과를 반환한다."""
        if custom_ffmpeg_path is not None:
            self.ffmpeg_path = custom_ffmpeg_path.strip() or None
        if custom_ffprobe_path is not None:
            self.ffprobe_path = custom_ffprobe_path.strip() or None
        self._detect()
        return self.get_info()

    def _find_ffmpeg(self) -> Optional[str]:
        """사용자 지정 경로가 우선, 그 다음 PATH에서 찾는다."""
        if self.ffmpeg_path:
            return self.ffmpeg_path
        bundled = self._bundled_tool("ffmpeg")
        if bundled:
            return bundled
        return find_program("ffmpeg")

    def _find_ffprobe(self) -> Optional[str]:
        """사용자 지정 경로가 우선, 그 다음 PATH에서 찾는다."""
        if self.ffprobe_path:
            return self.ffprobe_path
        bundled = self._bundled_tool("ffprobe")
        if bundled:
            return bundled
        return find_program("ffprobe")

    @staticmethod
    def _bundled_tool(name: str) -> Optional[str]:
        """PyInstaller 앱에 포함된 외부 도구를 찾는다."""
        root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
        suffix = ".exe" if os.name == "nt" else ""
        candidates = (root / "ffmpeg" / f"{name}{suffix}", root / f"{name}{suffix}")
        return next((str(p) for p in candidates if p.is_file()), None)

    @staticmethod
    def _get_version(ffmpeg_path: str) -> tuple[int, ...]:
        """FFmpeg 버전을 추출한다."""
        try:
            kwargs: dict = {
                "capture_output": True,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "check": True,
            }
            if sys.platform == "win32" and hasattr(subprocess, "CREATE_NO_WINDOW"):
                kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            result = subprocess.run([ffmpeg_path, "-version"], **kwargs)
            first_line = result.stdout.splitlines()[0] if result.stdout else ""
            parts = first_line.split()
            version_str = parts[2] if len(parts) >= 3 else ""
            return tuple(int(x) for x in version_str.split(".")[:2])
        except (subprocess.CalledProcessError, IndexError, ValueError, OSError):
            return ()

    @staticmethod
    def _get_probe_version(ffprobe_path: str) -> tuple[int, ...]:
        """FFprobe 버전을 추출한다."""
        try:
            kwargs: dict = {
                "capture_output": True,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "check": True,
            }
            if sys.platform == "win32" and hasattr(subprocess, "CREATE_NO_WINDOW"):
                kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            result = subprocess.run([ffprobe_path, "-version"], **kwargs)
            first_line = result.stdout.splitlines()[0] if result.stdout else ""
            parts = first_line.split()
            version_str = parts[2] if len(parts) >= 3 else ""
            return tuple(int(x) for x in version_str.split(".")[:2])
        except (subprocess.CalledProcessError, IndexError, ValueError, OSError):
            return ()

    @staticmethod
    def hw_encoder_candidates(codec: str = "h264", platform: Optional[str] = None) -> tuple[str, ...]:
        """플랫폼 및 코덱별 하드웨어 인코더 우선순위를 반환한다."""
        plat = platform or sys.platform
        fam = "hevc" if ("265" in codec.lower() or "hevc" in codec.lower()) else "h264"
        if plat == "win32":
            return (f"{fam}_nvenc", f"{fam}_qsv", f"{fam}_amf")
        if plat == "darwin":
            return (f"{fam}_videotoolbox",)
        return (f"{fam}_nvenc", f"{fam}_vaapi")

    @staticmethod
    def _run_probe(cmd: list[str], timeout: float = 5.0) -> Optional[subprocess.CompletedProcess]:
        kwargs: dict = {
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": timeout,
            "check": False,
        }
        if sys.platform == "win32" and hasattr(subprocess, "CREATE_NO_WINDOW"):
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        try:
            return subprocess.run(cmd, **kwargs)
        except (OSError, subprocess.SubprocessError):
            return None

    def _get_available_encoders(self) -> set[str]:
        if self._available_encoders is not None:
            return self._available_encoders
        if not self.ffmpeg_path:
            self._available_encoders = set()
            return self._available_encoders
        res = self._run_probe([self.ffmpeg_path, "-hide_banner", "-encoders"], timeout=5.0)
        names: set[str] = set()
        if res and res.returncode == 0 and res.stdout:
            for line in res.stdout.splitlines():
                parts = line.strip().split()
                if len(parts) >= 2 and parts[0].startswith(("V", "A")):
                    names.add(parts[1])
        self._available_encoders = names
        return names

    def _probe_hw_encoder(self, encoder: str) -> bool:
        """1프레임 더미 인코딩으로 실제 GPU/드라이버 동작 여부를 확인한다."""
        if not self.ffmpeg_path:
            return False
        cmd = [
            self.ffmpeg_path, "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
            "-frames:v", "1", "-c:v", encoder, "-f", "null", "-",
        ]
        res = self._run_probe(cmd, timeout=5.0)
        return bool(res and res.returncode == 0)

    def detect_hw_encoder(self, codec: str = "h264") -> Optional[str]:
        """현재 시스템에서 실제로 동작하는 하드웨어 인코더를 감지해 캐싱한다."""
        fam = "hevc" if ("265" in codec.lower() or "hevc" in codec.lower()) else "h264"
        if fam in self._hw_encoder_cache:
            return self._hw_encoder_cache[fam]

        if not self.ffmpeg_detected or not self.ffmpeg_path:
            self._hw_encoder_cache[fam] = None
            return None

        available = self._get_available_encoders()
        selected: Optional[str] = None
        for candidate in self.hw_encoder_candidates(fam):
            if candidate not in available:
                continue
            if self._probe_hw_encoder(candidate):
                selected = candidate
                break

        self._hw_encoder_cache[fam] = selected
        return selected

    def check_requirements(self) -> bool:
        """FFmpeg와 FFprobe가 필수 요구사항을 만족하는지 확인한다."""
        return (
            self.ffmpeg_detected
            and self.ffprobe_detected
            and self.ffmpeg_version >= self.REQUIRED_VERSION
        )

    def get_ffmpeg_command(self, extra_args: Optional[list[str]] = None) -> list[str]:
        """FFmpeg 실행 명령어를 생성한다."""
        if not self.ffmpeg_path:
            raise FFmpegNotFoundError("FFmpeg를 찾을 수 없습니다.")
        cmd = [self.ffmpeg_path]
        if extra_args:
            cmd.extend(extra_args)
        return cmd

    def get_ffprobe_command(self, extra_args: Optional[list[str]] = None) -> list[str]:
        """FFprobe 실행 명령어를 생성한다."""
        if not self.ffprobe_path:
            raise FFmpegNotFoundError("FFprobe를 찾을 수 없습니다.")
        cmd = [self.ffprobe_path]
        if extra_args:
            cmd.extend(extra_args)
        return cmd

    def get_info(self) -> dict[str, object]:
        """탐색된 FFmpeg/FFprobe 정보를 반환한다."""
        return {
            "ffmpeg_path": self.ffmpeg_path,
            "ffprobe_path": self.ffprobe_path,
            "ffmpeg_version": self.ffmpeg_version,
            "ffprobe_version": self.ffprobe_version,
            "ffmpeg_detected": self.ffmpeg_detected,
            "ffprobe_detected": self.ffprobe_detected,
        }

    def to_dict(self) -> dict[str, object]:
        """설정 저장용 딕셔너리 변환."""
        return self.get_info()
