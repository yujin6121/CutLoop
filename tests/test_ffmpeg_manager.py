"""FFmpegManager 테스트."""

import io
import os
import sys

from media_studio.processors.ffmpeg_manager import FFmpegManager, ffmpeg_env_for_tool


def _exe_name(name: str) -> str:
    return f"{name}.exe" if sys.platform == "win32" else name


def _lib_var(platform_name: str) -> str:
    return {
        "darwin": "DYLD_LIBRARY_PATH",
        "linux": "LD_LIBRARY_PATH",
        "win32": "PATH",
    }[platform_name]


def test_ffmpeg_manager_creation():
    manager = FFmpegManager()
    info = manager.get_info()
    assert "ffmpeg_path" in info
    assert "ffprobe_path" in info


def test_ffmpeg_manager_prefers_bundled_binaries(monkeypatch, tmp_path):
    bundle_dir = tmp_path / "ffmpeg"
    bundle_dir.mkdir()
    ffmpeg = bundle_dir / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
    ffprobe = bundle_dir / ("ffprobe.exe" if sys.platform == "win32" else "ffprobe")
    ffmpeg.write_text("", encoding="utf-8")
    ffprobe.write_text("", encoding="utf-8")

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setattr(FFmpegManager, "_get_version", staticmethod(lambda _path: (7, 0, 0)))

    manager = FFmpegManager()
    assert manager.ffmpeg_path == str(ffmpeg)
    assert manager.ffprobe_path == str(ffprobe)


def test_tool_version_is_cached_by_path_and_mtime(monkeypatch, tmp_path):
    fake_bin = tmp_path / "ffmpeg"
    fake_bin.write_text("", encoding="utf-8")
    calls = []

    class _Res:
        stdout = "ffmpeg version 7.1.0 Copyright\n"

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        return _Res()

    monkeypatch.setattr(FFmpegManager, "_version_cache", {})
    monkeypatch.setattr("media_studio.processors.ffmpeg_manager.subprocess.run", fake_run)

    assert FFmpegManager._get_version(str(fake_bin)) == (7, 1)
    assert FFmpegManager._get_probe_version(str(fake_bin)) == (7, 1)
    assert len(calls) == 1


def test_compute_total_duration_skips_ffprobe_when_end_or_hint(monkeypatch):
    from media_studio.processors.ffmpeg_runner import compute_total_duration

    def fail_get_info(*_args, **_kwargs):
        raise AssertionError("ffprobe should not be called")

    monkeypatch.setattr(
        "media_studio.media_info.ffprobe.MediaInfoExtractor.get_info",
        fail_get_info,
    )

    assert compute_total_duration("in.mp4", start_time=2.0, end_time=7.0) == 5.0
    assert compute_total_duration("in.mp4", start_time=3.0, duration_hint=10.0) == 7.0
    assert compute_total_duration("in.mp4", duration_hint=12.5) == 12.5


# ---------------------------------------------------------------------------
# 공유 라이브러리(shared) 빌드 지원 테스트
# ---------------------------------------------------------------------------

def test_is_ffmpeg_shared_lib_name():
    from media_studio.processors.ffmpeg_manager import _is_ffmpeg_shared_lib

    assert _is_ffmpeg_shared_lib("avcodec-61.dll")
    assert _is_ffmpeg_shared_lib("libavcodec.61.dylib")
    assert _is_ffmpeg_shared_lib("avutil-58.dll")
    assert _is_ffmpeg_shared_lib("libswscale.so")
    assert _is_ffmpeg_shared_lib("libswresample.4.dylib")
    # FFmpeg와 무관한 DLL/dylib은 오탐하지 않는다.
    assert not _is_ffmpeg_shared_lib("python311.dll")
    assert not _is_ffmpeg_shared_lib("QtCore.dll")
    assert not _is_ffmpeg_shared_lib("libavif.16.dylib")


def test_bundled_tool_finds_bin_subdir(monkeypatch, tmp_path):
    """공유 빌드의 bin/ 레이아웃(ffmpeg/bin/{ffmpeg,ffprobe})도 탐색한다."""
    bin_dir = tmp_path / "ffmpeg" / "bin"
    bin_dir.mkdir(parents=True)
    ffmpeg = bin_dir / _exe_name("ffmpeg")
    ffprobe = bin_dir / _exe_name("ffprobe")
    ffmpeg.write_text("", encoding="utf-8")
    ffprobe.write_text("", encoding="utf-8")

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setattr(FFmpegManager, "_get_version", staticmethod(lambda _path: (7, 0, 0)))

    manager = FFmpegManager()
    assert manager.ffmpeg_path == str(ffmpeg)
    assert manager.ffprobe_path == str(ffprobe)


def test_shared_lib_dirs_flat_layout(monkeypatch, tmp_path):
    """평면 레이아웃: 실행 파일과 같은 디렉터리의 DLL/dylib을 인식한다."""
    ffmpeg_dir = tmp_path / "ffmpeg"
    ffmpeg_dir.mkdir()
    (ffmpeg_dir / _exe_name("ffmpeg")).write_text("", encoding="utf-8")
    (ffmpeg_dir / _exe_name("ffprobe")).write_text("", encoding="utf-8")
    (ffmpeg_dir / "avcodec-61.dll").write_text("", encoding="utf-8")

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    manager = FFmpegManager(custom_ffmpeg_path=str(ffmpeg_dir / _exe_name("ffmpeg")))
    assert manager.shared_lib_dirs == (str(ffmpeg_dir),)


def test_shared_lib_dirs_lib_sibling_layout(monkeypatch, tmp_path):
    """bin/ + lib/ 레이아웃: 형제 lib/ 디렉터리의 dylib을 인식한다."""
    bin_dir = tmp_path / "ffmpeg" / "bin"
    lib_dir = tmp_path / "ffmpeg" / "lib"
    bin_dir.mkdir(parents=True)
    lib_dir.mkdir()
    (bin_dir / _exe_name("ffmpeg")).write_text("", encoding="utf-8")
    (bin_dir / _exe_name("ffprobe")).write_text("", encoding="utf-8")
    (lib_dir / "libavcodec.61.dylib").write_text("", encoding="utf-8")

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    manager = FFmpegManager(custom_ffmpeg_path=str(bin_dir / _exe_name("ffmpeg")))
    assert manager.shared_lib_dirs == (str(lib_dir),)


def test_shared_lib_dirs_empty_for_static_build(monkeypatch, tmp_path):
    """공유 라이브러리가 없는 정적 빌드면 빈 튜플이다."""
    ffmpeg_dir = tmp_path / "ffmpeg"
    ffmpeg_dir.mkdir()
    (ffmpeg_dir / _exe_name("ffmpeg")).write_text("", encoding="utf-8")
    (ffmpeg_dir / _exe_name("ffprobe")).write_text("", encoding="utf-8")

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    manager = FFmpegManager(custom_ffmpeg_path=str(ffmpeg_dir / _exe_name("ffmpeg")))
    assert manager.shared_lib_dirs == ()


def test_env_for_tool_returns_none_without_shared_libs(monkeypatch, tmp_path):
    """정적 빌드/시스템 FFmpeg는 환경 변경이 필요 없으므로 None이다."""
    ffmpeg_dir = tmp_path / "ffmpeg"
    ffmpeg_dir.mkdir()
    tool = ffmpeg_dir / _exe_name("ffmpeg")
    tool.write_text("", encoding="utf-8")

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert ffmpeg_env_for_tool(str(tool)) is None


def test_env_for_tool_prepends_lib_var(monkeypatch, tmp_path):
    """공유 빌드는 플랫폼별 라이브러리 경로 변수를 앞에 붙인다."""
    ffmpeg_dir = tmp_path / "ffmpeg"
    ffmpeg_dir.mkdir()
    tool = ffmpeg_dir / _exe_name("ffmpeg")
    tool.write_text("", encoding="utf-8")
    (ffmpeg_dir / "avcodec-61.dll").write_text("", encoding="utf-8")

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)

    darwin_env = ffmpeg_env_for_tool(str(tool), platform="darwin")
    assert darwin_env is not None
    assert darwin_env["DYLD_LIBRARY_PATH"].startswith(str(ffmpeg_dir))
    # macOS에서 PATH는 건드리지 않는다(앱 자신의 환경과 무관하게 유지).
    assert darwin_env["PATH"] == os.environ.get("PATH", "")

    windows_env = ffmpeg_env_for_tool(str(tool), platform="win32")
    assert windows_env is not None
    assert windows_env["PATH"].startswith(str(ffmpeg_dir))
    assert "DYLD_LIBRARY_PATH" not in windows_env

    linux_env = ffmpeg_env_for_tool(str(tool), platform="linux")
    assert linux_env is not None
    assert linux_env["LD_LIBRARY_PATH"].startswith(str(ffmpeg_dir))


def test_env_for_tool_keeps_existing_lib_path(monkeypatch, tmp_path):
    """기존 라이브러리 경로 변수 값은 사라지지 않고 뒤에 붙는다."""
    ffmpeg_dir = tmp_path / "ffmpeg"
    ffmpeg_dir.mkdir()
    tool = ffmpeg_dir / _exe_name("ffmpeg")
    tool.write_text("", encoding="utf-8")
    (ffmpeg_dir / "libavcodec.61.dylib").write_text("", encoding="utf-8")

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setenv("DYLD_LIBRARY_PATH", "/opt/legacy")

    env = ffmpeg_env_for_tool(str(tool), platform="darwin")
    assert env is not None
    assert env["DYLD_LIBRARY_PATH"] == f"{ffmpeg_dir}{os.pathsep}/opt/legacy"


def test_env_for_tool_never_mutates_os_environ(monkeypatch, tmp_path):
    """환경 헬퍼는 os.environ을 절대 수정하지 않는다(QtMultimedia 보호)."""
    ffmpeg_dir = tmp_path / "ffmpeg"
    ffmpeg_dir.mkdir()
    tool = ffmpeg_dir / _exe_name("ffmpeg")
    tool.write_text("", encoding="utf-8")
    (ffmpeg_dir / "avcodec-61.dll").write_text("", encoding="utf-8")

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.delenv("DYLD_LIBRARY_PATH", raising=False)

    ffmpeg_env_for_tool(str(tool), platform="darwin")
    assert "DYLD_LIBRARY_PATH" not in os.environ


def test_env_for_tool_skips_homebrew_style_system_ffmpeg(tmp_path):
    """시스템(비번들) FFmpeg 중 라이브러리가 떨어져 있는 경우는 건드리지 않는다.

    Homebrew 등 시스템 빌드는 자체 rpath로 해결되므로 환경 변수를 넣으면
    오히려 잘못된 버전의 라이브러리를 로드할 수 있다.
    pytest의 tmp_path는 저장소 밖이므로 _MEIPASS 설정이 없으면
    번들 밖(시스템) 경로로 판정된다.
    """
    bin_dir = tmp_path / "opt" / "ffmpeg" / "bin"
    lib_dir = tmp_path / "opt" / "ffmpeg" / "lib"
    bin_dir.mkdir(parents=True)
    lib_dir.mkdir()
    tool = bin_dir / _exe_name("ffmpeg")
    tool.write_text("", encoding="utf-8")
    (lib_dir / "libavcodec.61.dylib").write_text("", encoding="utf-8")

    assert ffmpeg_env_for_tool(str(tool)) is None


def test_get_ffmpeg_env_static_returns_environ_copy(monkeypatch, tmp_path):
    """정적 빌드에서 get_ffmpeg_env는 os.environ 사본 그대로다(기존 동작 유지)."""
    ffmpeg_dir = tmp_path / "ffmpeg"
    ffmpeg_dir.mkdir()
    (ffmpeg_dir / _exe_name("ffmpeg")).write_text("", encoding="utf-8")
    (ffmpeg_dir / _exe_name("ffprobe")).write_text("", encoding="utf-8")

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    manager = FFmpegManager(custom_ffmpeg_path=str(ffmpeg_dir / _exe_name("ffmpeg")))
    env = manager.get_ffmpeg_env()
    assert env == dict(os.environ)


def test_get_ffmpeg_env_shared_build(monkeypatch, tmp_path):
    """공유 빌드에서 get_ffmpeg_env는 라이브러리 경로가 앞에 붙은 사본을 반환한다."""
    ffmpeg_dir = tmp_path / "ffmpeg"
    ffmpeg_dir.mkdir()
    (ffmpeg_dir / _exe_name("ffmpeg")).write_text("", encoding="utf-8")
    (ffmpeg_dir / _exe_name("ffprobe")).write_text("", encoding="utf-8")
    (ffmpeg_dir / "avformat-61.dll").write_text("", encoding="utf-8")

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.delenv(_lib_var(sys.platform), raising=False)
    manager = FFmpegManager(custom_ffmpeg_path=str(ffmpeg_dir / _exe_name("ffmpeg")))

    var = _lib_var(sys.platform)
    env = manager.get_ffmpeg_env()
    assert env[var].startswith(str(ffmpeg_dir))
    # os.environ은 수정되지 않는다.
    assert var not in os.environ


def test_run_ffmpeg_passes_shared_env(monkeypatch, tmp_path):
    """run_ffmpeg(처리기 공용 실행기)도 공유 빌드 환경을 자식 프로세스에 전달한다."""
    from media_studio.processors.ffmpeg_runner import run_ffmpeg

    ffmpeg_dir = tmp_path / "ffmpeg"
    ffmpeg_dir.mkdir()
    tool = ffmpeg_dir / _exe_name("ffmpeg")
    tool.write_text("", encoding="utf-8")
    (ffmpeg_dir / "libavcodec.61.dylib").write_text("", encoding="utf-8")

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)

    captured: dict = {}

    class FakeProc:
        def __init__(self, cmd, **kwargs):
            captured["cmd"] = cmd
            captured["env"] = kwargs.get("env")
            self.stdout = io.BytesIO(b"")
            self.stderr = io.BytesIO(b"")
            self.returncode = 0

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr("media_studio.processors.ffmpeg_runner.subprocess.Popen", FakeProc)

    returncode, _stderr = run_ffmpeg([str(tool), "-version"])
    assert returncode == 0
    var = _lib_var(sys.platform)
    assert captured["env"] is not None
    assert captured["env"][var].startswith(str(ffmpeg_dir))


def test_run_ffmpeg_keeps_default_env_for_static(monkeypatch, tmp_path):
    """정적 빌드면 run_ffmpeg는 env를 지정하지 않는다(None → 기본 상속)."""
    from media_studio.processors.ffmpeg_runner import run_ffmpeg

    ffmpeg_dir = tmp_path / "ffmpeg"
    ffmpeg_dir.mkdir()
    tool = ffmpeg_dir / _exe_name("ffmpeg")
    tool.write_text("", encoding="utf-8")

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)

    captured: dict = {}

    class FakeProc:
        def __init__(self, cmd, **kwargs):
            captured["cmd"] = cmd
            captured["env"] = kwargs.get("env")
            self.stdout = io.BytesIO(b"")
            self.stderr = io.BytesIO(b"")
            self.returncode = 0

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr("media_studio.processors.ffmpeg_runner.subprocess.Popen", FakeProc)

    returncode, _stderr = run_ffmpeg([str(tool), "-version"])
    assert returncode == 0
    assert captured["env"] is None


def test_path_lookup_does_not_inject_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "libavcodec.61.dylib").touch()
    assert ffmpeg_env_for_tool("ffmpeg", platform="darwin") is None
