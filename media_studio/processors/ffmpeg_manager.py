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


# ---------------------------------------------------------------------------
# 공유 라이브러리(shared) 빌드 지원
#
# 정적(static) 빌드는 ffmpeg/ffprobe가 코덱 라이브러리를 각자 내장하지만,
# 공유 라이브러리 빌드(Windows .dll / macOS .dylib)는 두 실행 파일이
# avcodec/avformat/avutil/swscale/swresample 등의 동적 라이브러리를
# 공유한다. 아래 헬퍼는 그런 레이아웃에서 자식 ffmpeg/ffprobe 프로세스가
# 자기 라이브러리를 찾도록 돕는다.
#
# 중요 원칙:
# - 환경 변수 변경은 **ffmpeg/ffprobe 자식 프로세스에만** 적용한다.
#   os.environ을 절대 수정하지 않으므로 앱 자신이 로드하는 라이브러리
#   (Qt/QtMultimedia가 번들한 자체 FFmpeg 라이브러리 포함)는 영향을 받지
#   않는다.
# - 시스템/PATH에서 발견한 FFmpeg(예: Homebrew)는 자체 rpath로 라이브러리를
#   해결하므로 건드리지 않는다(기존 동작 완전 유지).
# ---------------------------------------------------------------------------

_FF_SHARED_LIB_STEMS = frozenset({
    "avcodec", "avformat", "avutil", "swscale", "swresample",
    "avfilter", "avdevice", "postproc",
})

# 플랫폼별 동적 라이브러리 검색 경로 환경 변수. Windows는 PATH 검색으로
# 해결되므로(실행 파일과 같은 디렉터리의 DLL이 최우선) 별도 변수가 없다.
_LIB_VAR_BY_PLATFORM = {
    "darwin": "DYLD_LIBRARY_PATH",
    "linux": "LD_LIBRARY_PATH",
}


def _is_ffmpeg_shared_lib(filename: str) -> bool:
    """파일 이름이 FFmpeg 공유 라이브러리인지 판별한다.

    예: avcodec-61.dll, libavcodec.61.dylib, avutil-58.dll, libswscale.so
    """
    stem = filename.lower().split(".", 1)[0]
    if stem.startswith("lib"):
        stem = stem[3:]
    stem = stem.split("-", 1)[0].split("_", 1)[0]
    return stem in _FF_SHARED_LIB_STEMS


def _dir_has_ffmpeg_shared_libs(directory: Path) -> bool:
    """디렉터리에 FFmpeg 공유 라이브러리(.dll/.dylib/.so)가 있는지 확인한다."""
    try:
        for entry in directory.iterdir():
            name = entry.name.lower()
            if not (name.endswith((".dll", ".dylib")) or ".so" in name):
                continue
            if _is_ffmpeg_shared_lib(entry.name):
                return True
    except OSError:
        return False
    return False


def _bundle_root() -> Path:
    """번들(앱) 루트: PyInstaller 환경이면 _MEIPASS, 개발 중이면 저장소 루트."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))


def _is_bundled_tool(tool_path: str) -> bool:
    """도구가 번들(앱 내부)에 포함된 것인지 판별한다."""
    try:
        resolved = Path(tool_path).resolve()
        resolved.relative_to(_bundle_root().resolve())
        return True
    except (OSError, ValueError):
        return False


def _shared_lib_dirs_for_tool(tool_path: Optional[str]) -> tuple[str, ...]:
    """도구 바이너리 주변에서 FFmpeg 공유 라이브러리가 놓인 디렉터리를 찾는다.

    - 바이너리와 같은 디렉터리에 라이브러리가 있으면(권장 평면 레이아웃,
      Windows side-by-side) 그 디렉터리 하나만 사용한다. 번들 루트까지
      올라가 다른 앱(예: Qt가 번들한 라이브러리)을 검색 경로에 섞지 않는다.
    - 없으면 bin/의 형제 lib/ 디렉터리를 검사한다(공유 빌드의 bin+lib 레이아웃).
    - 번들 밖의 시스템/사용자 지정 FFmpeg 중 라이브러리가 바이너리 옆에
      있지 않은 경우는 빈 값을 반환한다. 시스템 빌드는 자체 해상도를 믿는다.
    """
    if not tool_path or not Path(tool_path).is_absolute():
        return ()
    try:
        bin_dir = Path(tool_path).resolve().parent
    except OSError:
        return ()

    if _dir_has_ffmpeg_shared_libs(bin_dir):
        return (str(bin_dir),)

    candidates = (bin_dir / "lib", bin_dir.parent / "lib")
    dirs = [str(d) for d in candidates if _dir_has_ffmpeg_shared_libs(d)]
    if dirs and _is_bundled_tool(tool_path):
        return tuple(dirs)
    return ()


def ffmpeg_env_for_tool(
    tool_path: Optional[str],
    platform: Optional[str] = None,
) -> Optional[dict[str, str]]:
    """도구 하나를 실행할 때 필요한 환경 변수 변경분을 계산한다.

    공유 라이브러리 빌드가 아니거나 시스템 FFmpeg면 None을 반환하므로
    호출자는 기본 환경을 그대로 상속한다(기존 동작 완전 유지).

    반환된 dict는 ffmpeg/ffprobe 자식 프로세스에만 전달해야 하며,
    os.environ은 절대 수정하지 않는다.
    """
    lib_dirs = _shared_lib_dirs_for_tool(tool_path)
    if not lib_dirs:
        return None

    plat = platform or sys.platform
    env = dict(os.environ)
    joined = os.pathsep.join(lib_dirs)
    if plat == "win32":
        # Windows: 실행 파일 옆 DLL이 최우선이지만, 라이브러리가 별도
        # 디렉터리인 경우를 대비해 자식 프로세스의 PATH에만 추가한다.
        env["PATH"] = joined + os.pathsep + env.get("PATH", "")
    else:
        lib_var = _LIB_VAR_BY_PLATFORM.get(plat)
        if lib_var:
            existing = env.get(lib_var, "")
            env[lib_var] = joined + (os.pathsep + existing if existing else "")
    return env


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
        """PyInstaller 앱에 포함된 외부 도구를 찾는다.

        지원 레이아웃(공유 라이브러리 빌드 포함):
        - <root>/ffmpeg/<name>          : 평면 레이아웃(기존 정적 빌드 및 권장 공유 빌드)
        - <root>/ffmpeg/bin/<name>      : 공유 빌드 원본 레이아웃(bin/ 하위)
        - <root>/<name>                 : 루트 바로 아래
        """
        root = _bundle_root()
        suffix = ".exe" if os.name == "nt" else ""
        candidates = (
            root / "ffmpeg" / f"{name}{suffix}",
            root / "ffmpeg" / "bin" / f"{name}{suffix}",
            root / f"{name}{suffix}",
        )
        return next((str(p) for p in candidates if p.is_file()), None)

    _version_cache: dict[tuple[str, int], tuple[int, ...]] = {}

    @classmethod
    def _get_tool_version(cls, tool_path: str) -> tuple[int, ...]:
        """FFmpeg/FFprobe 버전을 추출하고 (경로, mtime) 기준으로 캐싱한다."""
        cache_key: Optional[tuple[str, int]] = None
        try:
            st = os.stat(tool_path)
            cache_key = (os.path.abspath(tool_path), st.st_mtime_ns)
            if cache_key in cls._version_cache:
                return cls._version_cache[cache_key]
        except OSError:
            pass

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
            tool_env = ffmpeg_env_for_tool(tool_path)
            if tool_env is not None:
                kwargs["env"] = tool_env
            result = subprocess.run([tool_path, "-version"], **kwargs)
            first_line = result.stdout.splitlines()[0] if result.stdout else ""
            parts = first_line.split()
            version_str = parts[2] if len(parts) >= 3 else ""
            parsed = tuple(int(x) for x in version_str.split(".")[:2])
        except (subprocess.CalledProcessError, IndexError, ValueError, OSError):
            parsed = ()

        if cache_key is not None and parsed:
            cls._version_cache[cache_key] = parsed
        return parsed

    @staticmethod
    def _get_version(ffmpeg_path: str) -> tuple[int, ...]:
        """FFmpeg 버전을 추출한다."""
        return FFmpegManager._get_tool_version(ffmpeg_path)

    @staticmethod
    def _get_probe_version(ffprobe_path: str) -> tuple[int, ...]:
        """FFprobe 버전을 추출한다."""
        return FFmpegManager._get_tool_version(ffprobe_path)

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
        tool_env = ffmpeg_env_for_tool(cmd[0]) if cmd else None
        if tool_env is not None:
            kwargs["env"] = tool_env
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

    @property
    def shared_lib_dirs(self) -> tuple[str, ...]:
        """탐지된 ffmpeg/ffprobe 옆에 있는 FFmpeg 공유 라이브러리 디렉터리.

        정적 빌드나 시스템 FFmpeg면 빈 튜플이다.
        """
        for tool in (self.ffmpeg_path, self.ffprobe_path):
            dirs = _shared_lib_dirs_for_tool(tool)
            if dirs:
                return dirs
        return ()

    def get_ffmpeg_env(self) -> dict[str, str]:
        """ffmpeg/ffprobe 하위 프로세스에 전달할 환경 변수 사본을 반환한다.

        공유 라이브러리(shared) 빌드를 번들한 경우에만 라이브러리 디렉터리를
        DYLD_LIBRARY_PATH(macOS) / LD_LIBRARY_PATH(Linux) / PATH(Windows)
        앞에 추가한 os.environ 사본을 반환하고, 그 외에는 os.environ 사본을
        그대로 반환한다(기존 동작 완전 유지).

        반환값은 자식 프로세스에만 전달해야 한다. os.environ은 수정하지
        않으므로 앱 자신의 라이브러리 로딩(Qt/QtMultimedia 포함)은
        영향을 받지 않는다.
        """
        for tool in (self.ffmpeg_path, self.ffprobe_path):
            tool_env = ffmpeg_env_for_tool(tool)
            if tool_env is not None:
                return tool_env
        return dict(os.environ)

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
