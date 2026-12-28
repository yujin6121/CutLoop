"""경로 관련 유틸리티."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional, Union


def ensure_dir(p: Optional[Path] = None) -> Path:
    """디렉터리를 보장하고 Path 객체를 반환한다."""
    if p is None:
        return Path(".")
    p = Path(p)
    p.mkdir(parents=True, exist_ok=True)
    return p


def default_output_directory() -> Path:
    """기본 저장 폴더(~/Downloads/CutLoop, Downloads가 없으면 ~/CutLoop)를 반환한다."""
    downloads = Path.home() / "Downloads"
    base = downloads if downloads.exists() else Path.home()
    return base / "CutLoop"


def resolve_directory(
    path: Optional[Union[str, Path]],
    default: Optional[Union[str, Path]] = None,
) -> Path:
    """사용자 설정 경로를 절대 경로로 변환한다.

    빈 값이면 default(지정하지 않으면 ~/Downloads/CutLoop)를 사용하고,
    상대 경로는 현재 작업 디렉터리 기준으로 해석한다.
    macOS 앱 번들 실행 등으로 작업 디렉터리가 루트(/)이거나 쓰기 불가능한 경우
    ~/Downloads(없으면 홈 디렉터리) 기준으로 해석한다.
    디렉터리 자체는 만들지 않는다.
    """
    raw = str(path).strip() if path is not None else ""
    if not raw:
        raw = str(default) if default is not None else str(default_output_directory())
    p = Path(os.path.expandvars(raw)).expanduser()
    if not p.is_absolute():
        base = Path.cwd()
        if base == Path(base.anchor) or not os.access(base, os.W_OK):
            downloads = Path.home() / "Downloads"
            base = downloads if downloads.exists() else Path.home()
        p = base / p
    return p


def unique_path(
    path: Path,
    source: Optional[Path] = None,
    same_path_suffix: str = "_converted",
) -> Path:
    """기존 파일/폴더와 겹치지 않는 경로를 만든다.

    source와 같은 경로가 되면 same_path_suffix를 붙이고(예: 입력 MP3를
    같은 이름으로 덮어쓰는 문제 방지), 이미 존재하면 _1, _2 ...를 붙인다.
    """
    p = Path(path)
    if source is not None:
        try:
            if p.resolve() == Path(source).resolve():
                p = p.with_name(f"{p.stem}{same_path_suffix}{p.suffix}")
        except OSError:
            pass

    if not p.exists():
        return p

    for index in range(1, 10_000):
        candidate = p.with_name(f"{p.stem}_{index}{p.suffix}")
        if not candidate.exists():
            return candidate
    return p


def find_program(name: str, extra_paths: Optional[list[str]] = None) -> Optional[str]:
    """실행 파일 이름을 PATH에서 찾는다."""
    exe_name = name + (".exe" if os.name == "nt" else "")
    found = shutil.which(exe_name)
    if found:
        return found
    if extra_paths:
        for extra in extra_paths:
            candidate = Path(extra) / exe_name
            if candidate.exists():
                return str(candidate)
    return None


def exe_ext() -> str:
    """현재 플랫폼의 실행 파일 확장자를 반환한다."""
    return ".exe" if os.name == "nt" else ""


def open_path(path: Optional[Union[str, Path]], folder: bool = False) -> bool:
    """파일 또는 폴더를 OS 기본 앱/파일 탐색기로 연다."""
    if not path:
        return False
    p = Path(path)
    target = p if (p.is_dir() or not folder) else p.parent
    if not target.exists():
        return False
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(target)])
    elif os.name == "nt":
        os.startfile(str(target))  # noqa: S606
    else:
        subprocess.Popen(["xdg-open", str(target)])
    return True
