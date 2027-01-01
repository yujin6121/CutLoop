#!/usr/bin/env python3
"""macOS용 FFmpeg 공유 라이브러리(shared) 빌드 staging 도우미.

정적(static) 빌드는 ffmpeg/ffprobe가 코덱 라이브러리를 각자 내장하지만,
공유 라이브러리 빌드는 두 실행 파일이 avcodec/avformat/avutil 등의
.dylib를 함께 사용한다. 이 스크립트는 그런 빌드를 PyInstaller 번들에 안전하게
들어가도록 staging 한다.

하는 일:
1. --src(공유 빌드 디렉터리, bin/ 하위 레이아웃도 지원)에서 ffmpeg/ffprobe를 찾는다.
   --src를 생략하면 --dest 자체를 소스로 쓴다(이미 stage된 내용 정리).
2. otool -L로 의존성을 재귀적으로 조사해 시스템(/System, /usr/lib)이 아닌
   dylib만 dest에 평면(flat)으로 복사한다.
3. 모든 dylib의 install name(id)과 참조를 @loader_path/<이름> 으로 고쳐서
   번들 위치에 상관없이 실행되게 한다. 이렇게 하면 DYLD_LIBRARY_PATH 같은
   환경 변수 없이도 로딩되고, 앱 자신(Qt/QtMultimedia)의 라이브러리 검색 경로를
   건드릴 일도 없다.
4. install_name_tool로 수정한 Mach-O는 서명이 무효화되므로 ad-hoc 재서명한다.
   (codesign -f -s -)

폴백: 소스가 정적 빌드(dylib 의존성이 없음)면 바이너리만 복사하고 종료한다.
기존 정적 빌드 파이프라인과 호환된다.

사용 예:
    python3 scripts/stage_ffmpeg_shared.py --dest build/ffmpeg --src ~/Downloads/ffmpeg-shared
    python3 scripts/stage_ffmpeg_shared.py --dest build/ffmpeg   # 이미 stage된 내용 정리

빌드 스크립트에서는 CUTLOOP_FFMPEG_VARIANT=shared 로 설정하면 호출된다.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

# 시스템 라이브러리 접두사: 복사/수정하지 않는다.
_SYSTEM_DEP_PREFIXES = ("/System/", "/usr/lib/", "@executable_path", "@dyld")

_TOOL_NAMES = ("ffmpeg", "ffprobe")
_MACHO_SUFFIXES = (".dylib", ".so")


def run_cmd(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=check,
    )


def find_tool(source_dir: Path, name: str) -> Path | None:
    """소스 트리에서 실행 파일을 찾는다. bin/ 하위 레이아웃도 지원."""
    for candidate in (source_dir / name, source_dir / "bin" / name):
        if candidate.is_file() and candidate.stat().st_mode & 0o111:
            return candidate
    hits = [p for p in source_dir.rglob(name) if p.is_file() and p.stat().st_mode & 0o111]
    return hits[0] if hits else None


def otool_deps(path: Path) -> list[str]:
    """otool -L 의존성 install name 목록(자기 자신의 id 제외)."""
    try:
        result = run_cmd(["otool", "-L", str(path)])
    except (OSError, subprocess.CalledProcessError):
        return []
    deps: list[str] = []
    for line in result.stdout.splitlines()[1:]:
        name = line.strip().split(" (")[0].strip()
        if name:
            deps.append(name)
    return deps


def has_dynamic_ffmpeg_deps(tool_path: Path) -> bool:
    """공유 빌드인지 판별: FFmpeg 코덱 dylib 의존성이 있는지 확인."""
    for dep in otool_deps(tool_path):
        stem = Path(dep).name.lower()
        if stem.startswith("lib") and stem[3:].split(".")[0] in (
            "avcodec", "avformat", "avutil", "swscale", "swresample", "avfilter",
        ):
            return True
    return False


def is_system_dep(dep: str) -> bool:
    return dep.startswith(_SYSTEM_DEP_PREFIXES) or dep.startswith("/usr/lib")


def build_source_lib_index(source_dir: Path) -> dict[str, Path]:
    """소스 트리의 모든 dylib을 이름 → 경로로 색인한다."""
    index: dict[str, Path] = {}
    for pattern in ("*.dylib*", "*.so*"):
        for p in source_dir.rglob(pattern):
            if p.is_file():
                index.setdefault(p.name, p)
    return index


def resolve_dep(dep: str, source_dir: Path, index: dict[str, Path]) -> Path | None:
    """install name을 실제 파일로 해석한다."""
    if dep.startswith("/"):
        candidate = Path(dep)
        if candidate.is_file():
            return candidate
        # 빌드 머신의 절대 경로로 기록되어 실제로는 없는 경우가 많다.
        # 소스 트리 색인에서 같은 이름의 파일을 찾아 재해석한다.
        return index.get(Path(dep).name)
    if dep.startswith("@loader_path/"):
        candidate = source_dir / dep[len("@loader_path/"):].lstrip("/")
        if candidate.is_file():
            return candidate
        return index.get(Path(dep).name)
    # @rpath/... 또는 맨 이름: 소스 트리 색인에서 파일 이름으로 해석한다.
    return index.get(Path(dep).name)


def stage_shared(source_dir: Path, dest_dir: Path) -> int:
    tools = {name: find_tool(source_dir, name) for name in _TOOL_NAMES}
    missing = [name for name, path in tools.items() if path is None]
    if missing:
        print(f"[오류] 소스에서 실행 파일을 찾지 못했습니다: {', '.join(missing)}")
        return 2

    if not all(has_dynamic_ffmpeg_deps(p) for p in tools.values()):
        # 정적 빌드 폴백: 기존 파이프라인과 동일하게 바이너리만 복사.
        print("[안내] 정적 빌드로 보입니다. 바이너리만 복사합니다(공유 라이브러리 staging 생략).")
        return stage_static(tools, dest_dir)

    index = build_source_lib_index(source_dir)
    in_place = source_dir.resolve() == dest_dir.resolve()

    # 1) 복사 대상 수집: 실행 파일 + (시스템이 아닌) dylib 의존성 전체.
    to_copy: dict[Path, str] = {p.resolve(): p.name for p in tools.values()}
    queue = list(tools.values())
    visited: set[Path] = set()
    while queue:
        current = queue.pop()
        real = current.resolve()
        if real in visited:
            continue
        visited.add(real)
        for dep in otool_deps(current):
            if is_system_dep(dep):
                continue
            resolved = resolve_dep(dep, source_dir, index)
            if resolved is None:
                print(f"[오류] 의존성을 해석하지 못했습니다: {dep} ({current.name}에서 참조)")
                return 2
            if resolved.resolve() not in to_copy:
                to_copy[resolved.resolve()] = resolved.name
                queue.append(resolved)

    # 2) 복사. 새 소스에서 staging할 때는 이전 staging 찌꺼기를 남기지 않도록
    # dest를 먼저 비운다. 재정리 모드(dest == src)에서는 지우면 안 된다.
    if not in_place:
        if dest_dir.exists():
            for p in sorted(dest_dir.iterdir()):
                if p.is_file():
                    p.unlink()
                else:
                    shutil.rmtree(p)
    dest_dir.mkdir(parents=True, exist_ok=True)
    for real, filename in to_copy.items():
        target = dest_dir / filename
        if real == target.resolve():
            continue  # 재정리 모드: 이미 제자리에 있다.
        shutil.copy2(real, target)

    # 3) install name 정리: 모든 dylib id와 참조를 @loader_path/<이름>으로.
    # dylib 자기 자신의 id(LC_ID_DYLIB)는 -change가 아니라 -id로 다룬다.
    dest_tools = {name: dest_dir / tools[name].name for name in _TOOL_NAMES}
    staged = sorted(dest_dir.iterdir())
    for p in staged:
        for dep in otool_deps(p):
            if is_system_dep(dep) or Path(dep).name == p.name:
                continue
            target_name = Path(dep).name
            if (dest_dir / target_name).is_file():
                run_cmd([
                    "install_name_tool", "-change", dep, f"@loader_path/{target_name}", str(p),
                ])
    for p in staged:
        if p.suffix in _MACHO_SUFFIXES:
            run_cmd(["install_name_tool", "-id", f"@loader_path/{p.name}", str(p)])

    # 4) ad-hoc 재서명(수정된 Mach-O는 서명이 무효화되므로).
    for p in staged:
        try:
            run_cmd(["codesign", "--force", "--sign", "-", str(p)])
        except (OSError, subprocess.CalledProcessError) as exc:
            print(f"[경고] 재서명 실패({p.name}): {exc}")

    for p in dest_tools.values():
        p.chmod(0o755)

    print(f"[완료] 공유 라이브러리 staging: {dest_dir} (파일 {len(list(dest_dir.iterdir()))}개)")
    print("[안내] dylib install name이 @loader_path 기준으로 수정되어 DYLD_* 환경 변수 없이 동작합니다.")
    return 0


def stage_static(tools: dict[str, Path], dest_dir: Path) -> int:
    dest_dir.mkdir(parents=True, exist_ok=True)
    for name, path in tools.items():
        target = dest_dir / name
        if path.resolve() != target.resolve():
            shutil.copy2(path, target)
        target.chmod(0o755)
    print(f"[완료] 바이너리만 staging: {dest_dir}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="macOS FFmpeg shared-build stager")
    parser.add_argument("--dest", required=True, help="staging 대상 디렉터리 (예: build/ffmpeg)")
    parser.add_argument(
        "--src",
        help="공유 빌드 소스 디렉터리. 생략하면 --dest를 소스로 사용(재정리 모드).",
    )
    args = parser.parse_args()

    if sys.platform != "darwin":
        print("[오류] 이 스크립트는 macOS 전용입니다. otool/install_name_tool이 필요합니다.")
        return 2

    dest_dir = Path(args.dest).resolve()
    source_dir = Path(args.src).resolve() if args.src else dest_dir
    if not source_dir.is_dir():
        print(f"[오류] 소스 디렉터리가 없습니다: {source_dir}")
        return 2

    return stage_shared(source_dir, dest_dir)


if __name__ == "__main__":
    sys.exit(main())
