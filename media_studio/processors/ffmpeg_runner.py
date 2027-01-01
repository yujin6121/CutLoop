"""FFmpeg 서브프로세스 안전 실행기 (FFmpegRunner).

 여러 프로세서에서 반복되던 아래 문제들을 공통으로 해결한다.

1. 파이프 데드락 방지: stdout/stderr=PIPE 로 열어두고 읽지 않은 채 poll()만 돌리면
   FFmpeg가 stderr에 로그를 계속 쓰다가 OS 파이프 버퍼(64KB)가 가득 차는 순간
   영구 정지한다. 이 모듈은 별도 스레드에서 양쪽 파이프를 실시간으로 소비한다.
2. 취소 지원: cancel_event가 설정되면 terminate → kill 순으로 즉시 종료하고
   좀비 프로세스를 남기지 않는다.
3. 진행률 파싱: -progress pipe:1 의 머신 판독형 출력(out_time=)을 1차로 사용하고,
   stderr의 "time=HH:MM:SS.nn" 통계는 폴백으로 파싱해 0~100 진행률 콜백을 제공한다.
4. busy-wait 제거: wait() 블로킹 + 타임아웃으로 폴링하므로 CPU를 100% 태우지 않는다.
"""

import math
import os
import re
import subprocess
import sys
import threading
from typing import Callable, Optional

from media_studio.processors.ffmpeg_manager import ffmpeg_env_for_tool


def subprocess_creation_flags() -> int:
    """Windows GUI(.exe) 환경에서 FFmpeg 실행 시 콘솔 창 깜빡임/파이프 간섭을 방지한다."""
    if sys.platform == "win32" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        return subprocess.CREATE_NO_WINDOW
    return 0


def subprocess_text_kwargs() -> dict:
    """크로스플랫폼 text=True subprocess 호출용 공통 kwargs (Windows cp949 디코딩 오류 방지)."""
    kwargs: dict = {"text": True, "encoding": "utf-8", "errors": "replace"}
    flags = subprocess_creation_flags()
    if flags:
        kwargs["creationflags"] = flags
    return kwargs

_TIME_RE = re.compile(r"time=(\d+):(\d+):(\d+)\.(\d+)")
_SEP_RE = re.compile(rb"[\r\n]")


def _is_cancelled(cancel_event: Optional[object]) -> bool:
    """threading.Event와 is_set()을 제공하는 어떤 객체든 지원한다."""
    if cancel_event is None:
        return False
    setter = getattr(cancel_event, "is_set", None)
    return bool(setter()) if callable(setter) else False


def parse_progress_time(line: str) -> Optional[float]:
    """FFmpeg 로그 라인에서 time= 값을 초 단위로 추출한다 (없으면 None)."""
    m = _TIME_RE.search(line)
    if not m:
        return None
    h, mnt, s, cs = (int(part) for part in m.groups())
    fraction = int(cs) / (10 ** len(m.group(4)))
    return h * 3600 + mnt * 60 + s + fraction


def compute_total_duration(
    input_path: str,
    start_time: Optional[float] = None,
    end_time: Optional[float] = None,
    ffmpeg_manager: Optional[object] = None,
    duration_hint: Optional[float] = None,
) -> Optional[float]:
    """진행률 계산용 총 변환 길이(초)를 구한다.

    - 종료 시각이 있으면 ffprobe를 호출하지 않고 (end - start)를 즉시 반환한다.
    - duration_hint가 주어지면 ffprobe를 건너뛰고 재사용한다.
    - 아니면 ffprobe로 입력 파일 길이를 조회한 뒤 start만큼 뺀 값을 사용.
    - 조회 실패 시 None을 반환하며, 이 경우 진행률 파싱은 생략된다.
    """
    if end_time is not None and end_time > 0:
        return end_time - (start_time if (start_time or 0) > 0 else 0)

    if duration_hint is not None and duration_hint > 0:
        duration: Optional[float] = float(duration_hint)
    else:
        try:
            from media_studio.media_info.ffprobe import MediaInfoExtractor

            info = MediaInfoExtractor(ffmpeg_manager).get_info(input_path)
            duration = float(info.duration) if info.duration and info.duration > 0 else None
        except Exception:
            duration = None

    if duration is None:
        return None
    if start_time is not None and start_time > 0:
        return max(0.1, duration - start_time)
    return duration


def _emit_progress(
    on_progress: Optional[Callable[[int], None]],
    last: list,
    seconds: Optional[float],
    total_duration: Optional[float],
) -> None:
    """파싱된 시각을 0~100%로 환산해 콜백 호출 (중복 퍼센트는 무시)."""
    if on_progress is None or not total_duration or total_duration <= 0 or seconds is None:
        return
    pct = min(99, max(0, int(seconds / total_duration * 100)))
    if pct > last[0]:
        last[0] = pct
        try:
            on_progress(pct)
        except Exception:
            pass


def _drain_pipe(stream, on_line: Callable[[str], None]) -> None:
    """파이프 스트림을 끝까지 읽어 \r/\n 단위로 분리해 on_line에 전달한다.

    FFmpeg의 진행률 통계는 줄바꿈이 아니라 \r 로 이어지므로 둘 다 구분자로 쓴다.
    Windows에서도 안전하도록 raw fd(os.read) 대신 unbuffered 파이프 read()를 사용한다.
    """
    buf = b""
    while True:
        try:
            chunk = stream.read(8192)
        except (OSError, ValueError):
            break
        if not chunk:
            break
        buf += chunk
        while True:
            m = _SEP_RE.search(buf)
            if not m:
                break
            line = buf[: m.start()]
            buf = buf[m.end():]
            if line:
                on_line(line.decode("utf-8", errors="replace"))
    if buf:
        on_line(buf.decode("utf-8", errors="replace"))


def run_ffmpeg(
    cmd: list[str],
    cancel_event: Optional[object] = None,
    on_progress: Optional[Callable[[int], None]] = None,
    total_duration: Optional[float] = None,
    wait_timeout: float = 0.2,
) -> tuple[int, str]:
    """FFmpeg를 실행하고 (returncode, stderr 전체)를 반환한다.

    - -progress pipe:1(머신 판독형) 출력을 1차 진행률 소스로, stderr time= 을
      폴백으로 사용한다. 두 파이프 모두 실시간으로 소비해 데드락을 방지한다.
    - cancel_event가 설정되면 즉시 종료하고 (특수 코드 -255, "")를 반환한다.
    - total_duration이 주어지면 on_progress(0~100)를 호출한다.
    """
    # -progress/-nostats는 전역 옵션 → 실행 파일 경로 바로 뒤에 삽입
    if "-progress" not in cmd:
        cmd = [cmd[0], "-progress", "pipe:1", "-nostats", *cmd[1:]]

    popen_kwargs: dict = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "bufsize": 0,
    }
    flags = subprocess_creation_flags()
    if flags:
        popen_kwargs["creationflags"] = flags

    # 공유 라이브러리(shared) 빌드의 ffmpeg가 자기 DLL/dylib을 찾도록
    # 필요한 경우에만 자식 프로세스 환경을 조정한다(정적/시스템 빌드는
    # None → 기본 환경 상속, 기존 동작 유지).
    tool_env = ffmpeg_env_for_tool(cmd[0])
    if tool_env is not None:
        popen_kwargs["env"] = tool_env

    process = subprocess.Popen(cmd, **popen_kwargs)
    assert process.stdout is not None and process.stderr is not None

    stderr_chunks: list[str] = []
    last_progress = [-1]

    def _on_out_line(line: str) -> None:
        # -progress 출력: out_time=00:00:12.345678 / progress=continue|end
        seconds = parse_progress_time(line)
        if seconds is None and "out_time_ms=" in line:
            try:
                seconds = int(line.split("out_time_ms=")[1].split()[0]) / 1_000_000.0
            except (ValueError, IndexError):
                seconds = None
        _emit_progress(on_progress, last_progress, seconds, total_duration)

    def _on_err_line(line: str) -> None:
        stderr_chunks.append(line)
        # 폴백: stderr의 time= 통계 (진행률이 아직 한 번도 안 나왔을 때만 사용)
        if last_progress[0] < 0:
            seconds = parse_progress_time(line)
            _emit_progress(on_progress, last_progress, seconds, total_duration)

    out_reader = threading.Thread(target=_drain_pipe, args=(process.stdout, _on_out_line), daemon=True)
    err_reader = threading.Thread(target=_drain_pipe, args=(process.stderr, _on_err_line), daemon=True)
    out_reader.start()
    err_reader.start()

    cancelled = False
    returncode: Optional[int] = None
    try:
        while True:
            if _is_cancelled(cancel_event):
                cancelled = True
                process.terminate()
                try:
                    process.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    process.kill()
                    try:
                        process.wait(timeout=3.0)
                    except subprocess.TimeoutExpired:
                        pass
                returncode = process.returncode if process.returncode is not None else -255
                break

            try:
                returncode = process.wait(timeout=wait_timeout)
                break
            except subprocess.TimeoutExpired:
                continue
    finally:
        out_reader.join(timeout=2.0)
        err_reader.join(timeout=2.0)
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass

    stderr_text = "".join(stderr_chunks)
    return (returncode if returncode is not None else -255), stderr_text
