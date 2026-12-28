"""GitHub Releases 기반 업데이트 확인·다운로드·적용 유틸리티."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from media_studio import __version__

GITHUB_REPO = "yujin6121/CutLoop"
RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases"
ALLOWED_DOWNLOAD_HOSTS = frozenset({
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "codeload.github.com",
})


@dataclass(frozen=True)
class UpdateCheckResult:
    """업데이트 확인 결과."""

    status: str  # "update_available" | "up_to_date" | "error"
    current_version: str
    latest_version: str = ""
    release_url: str = RELEASES_PAGE_URL
    release_notes: str = ""
    message: str = ""
    asset_name: str = ""
    asset_url: str = ""
    asset_size: int = 0
    checksum_url: str = ""


def _parse_prerelease(pre_str: str) -> tuple[tuple[int, int | str], ...]:
    if not pre_str:
        return ()
    tokens: list[tuple[int, int | str]] = []
    for part in re.split(r"[.\-_]", pre_str):
        if not part:
            continue
        if part.isdigit():
            tokens.append((0, int(part)))
        else:
            tokens.append((1, part.lower()))
    return tuple(tokens)


def parse_version_info(version_str: str) -> tuple[tuple[int, ...], tuple[tuple[int, int | str], ...]]:
    """버전 문자열을 (숫자 튜플, 프리릴리즈 식별자 튜플)로 파싱한다."""
    cleaned = version_str.strip().lstrip("vV")
    if not cleaned:
        return (), ()
    # 빌드 메타데이터(+...) 제거 후 프리릴리즈(-...) 분리
    without_build = cleaned.split("+", 1)[0]
    if "-" in without_build:
        core_str, pre_str = without_build.split("-", 1)
    else:
        core_str, pre_str = without_build, ""

    parts: list[int] = []
    for token in core_str.split("."):
        if token.isdigit():
            parts.append(int(token))
        else:
            break
    if not parts:
        return (), ()
    return tuple(parts), _parse_prerelease(pre_str)


def parse_version(version_str: str) -> tuple[int, ...]:
    """'v1.2.3' 또는 '1.2.3' 같은 버전 문자열을 정수 튜플로 변환한다."""
    core, _pre = parse_version_info(version_str)
    return core


def is_newer_version(latest: str, current: str) -> bool:
    """latest 버전이 current 버전보다 새로운지 비교한다 (프리릴리즈 구분 지원)."""
    latest_core, latest_pre = parse_version_info(latest)
    current_core, current_pre = parse_version_info(current)
    if not latest_core or not current_core:
        return False
    max_len = max(len(latest_core), len(current_core))
    latest_padded = latest_core + (0,) * (max_len - len(latest_core))
    current_padded = current_core + (0,) * (max_len - len(current_core))
    if latest_padded != current_padded:
        return latest_padded > current_padded
    # 같은 숫자 버전일 때 정식 릴리즈(pre 없음) > 프리릴리즈
    if not latest_pre and current_pre:
        return True
    if latest_pre and not current_pre:
        return False
    return latest_pre > current_pre


def versioned_download_filename(
    asset_name: str,
    latest_version: str,
    platform: Optional[str] = None,
) -> str:
    """macOS DMG 저장 시 버전명을 포함해 이전 설치 파일 덮어쓰기를 방지한다."""
    plat = platform or sys.platform
    ver = latest_version.strip().lstrip("vV")
    if plat == "darwin" and ver and (not asset_name or asset_name.lower().endswith(".dmg")):
        return f"CutLoop-v{ver}-macOS.dmg"
    return asset_name or (f"CutLoop-v{ver}" if ver else "CutLoop-update")


def is_frozen_app() -> bool:
    """PyInstaller 등 패키징된 실행 파일로 구동 중인지 반환한다."""
    return bool(getattr(sys, "frozen", False))


def is_allowed_download_url(url: str) -> bool:
    """HTTPS + 허용된 GitHub 다운로드 호스트인지 검증한다."""
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").lower()
    return host in ALLOWED_DOWNLOAD_HOSTS


def is_windows_installed_app(exe_path: Optional[Path] = None) -> bool:
    """Windows Inno Setup으로 설치된 버전인지(unins000.exe 존재 여부) 판별한다."""
    if exe_path is None:
        if not is_frozen_app():
            return False
        exe_path = Path(sys.executable)
    return (Path(exe_path).resolve().parent / "unins000.exe").is_file()


def select_release_asset(
    assets: list[dict],
    platform: Optional[str] = None,
    prefer_installer: Optional[bool] = None,
) -> tuple[str, str, int, str]:
    """현재 OS(및 Windows 설치형/포터블 여부)에 맞는 릴리스 파일과 checksum_url을 고른다."""
    plat = platform or sys.platform
    preferred_names: tuple[str, ...] = ()
    fallback_ext = ""
    if plat == "win32":
        use_installer = is_windows_installed_app() if prefer_installer is None else prefer_installer
        if use_installer:
            preferred_names = (
                "cutloop-windows-setup.exe",
                "cutloop-windows-portable.exe",
                "cutloop-windows.exe",
            )
        else:
            preferred_names = (
                "cutloop-windows-portable.exe",
                "cutloop-windows.exe",
                "cutloop-windows-setup.exe",
            )
        fallback_ext = ".exe"
    elif plat == "darwin":
        preferred_names = ("cutloop-macos.dmg",)
        fallback_ext = ".dmg"

    chosen_name = ""
    chosen_url = ""
    chosen_size = 0
    chosen_rank = len(preferred_names) + 1
    checksum_url = ""

    for asset in assets or []:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "").strip()
        url = str(asset.get("browser_download_url") or "").strip()
        size = int(asset.get("size") or 0)
        low = name.lower()
        if low == "sha256sums.txt" and url:
            checksum_url = url
            continue
        if not url:
            continue
        if low in preferred_names:
            rank = preferred_names.index(low)
            if rank < chosen_rank:
                chosen_name, chosen_url, chosen_size, chosen_rank = name, url, size, rank
        elif chosen_rank > len(preferred_names) and fallback_ext and low.endswith(fallback_ext):
            chosen_name, chosen_url, chosen_size = name, url, size
            chosen_rank = len(preferred_names)

    return chosen_name, chosen_url, chosen_size, checksum_url


def default_update_download_dir(platform: Optional[str] = None) -> Path:
    """플랫폼에 맞는 업데이트 파일 기본 저장 폴더를 반환한다.

    Windows 패키징 실행 중에는 동일 볼륨에서 원자적 교체가 가능하도록
    실행 파일이 있는 폴더(쓰기 가능 시)를 우선 사용한다.
    """
    plat = platform or sys.platform
    if plat == "win32":
        if is_frozen_app() and not is_windows_installed_app():
            exe_dir = Path(sys.executable).resolve().parent
            if os.access(exe_dir, os.W_OK):
                return exe_dir
        return Path(tempfile.gettempdir()) / "CutLoopUpdate"
    downloads = Path.home() / "Downloads"
    if downloads.exists():
        return downloads
    return Path(tempfile.gettempdir()) / "CutLoopUpdate"


def check_for_updates(
    current_version: str = __version__,
    api_url: str = RELEASES_API_URL,
    timeout: float = 8.0,
    platform: Optional[str] = None,
) -> UpdateCheckResult:
    """GitHub Releases 최신 버전을 조회해 현재 버전과 비교한다."""
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"CutLoop/{current_version}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return UpdateCheckResult(
                status="up_to_date",
                current_version=current_version,
                latest_version=current_version,
                release_url=RELEASES_PAGE_URL,
                message="아직 게시된 릴리스가 없습니다.",
            )
        if exc.code in (403, 429):
            return UpdateCheckResult(
                status="error",
                current_version=current_version,
                release_url=RELEASES_PAGE_URL,
                message="GitHub API 요청 제한에 도달했습니다. 잠시 후 다시 시도해주세요.",
            )
        return UpdateCheckResult(
            status="error",
            current_version=current_version,
            release_url=RELEASES_PAGE_URL,
            message=f"업데이트 서버 응답 오류 (HTTP {exc.code})",
        )
    except (urllib.error.URLError, TimeoutError, OSError):
        return UpdateCheckResult(
            status="error",
            current_version=current_version,
            release_url=RELEASES_PAGE_URL,
            message="네트워크 오류로 업데이트를 확인하지 못했습니다.",
        )
    except (ValueError, UnicodeDecodeError):
        return UpdateCheckResult(
            status="error",
            current_version=current_version,
            release_url=RELEASES_PAGE_URL,
            message="업데이트 응답을 해석하지 못했습니다.",
        )

    tag_name = str(payload.get("tag_name") or "").strip()
    html_url = str(payload.get("html_url") or RELEASES_PAGE_URL).strip()
    body = str(payload.get("body") or "").strip()
    asset_name, asset_url, asset_size, checksum_url = select_release_asset(
        payload.get("assets") or [], platform=platform
    )

    if not tag_name:
        return UpdateCheckResult(
            status="error",
            current_version=current_version,
            release_url=html_url or RELEASES_PAGE_URL,
            message="최신 버전 정보를 찾을 수 없습니다.",
        )

    if is_newer_version(tag_name, current_version):
        return UpdateCheckResult(
            status="update_available",
            current_version=current_version,
            latest_version=tag_name.lstrip("vV"),
            release_url=html_url,
            release_notes=body,
            message=f"새 버전({tag_name})을 사용할 수 있습니다.",
            asset_name=asset_name,
            asset_url=asset_url,
            asset_size=asset_size,
            checksum_url=checksum_url,
        )

    return UpdateCheckResult(
        status="up_to_date",
        current_version=current_version,
        latest_version=tag_name.lstrip("vV"),
        release_url=html_url,
        release_notes=body,
        message=f"최신 버전을 사용 중입니다 (v{current_version.lstrip('vV')}).",
        asset_name=asset_name,
        asset_url=asset_url,
        asset_size=asset_size,
        checksum_url=checksum_url,
    )


def compute_sha256(file_path: Path) -> str:
    """파일의 SHA-256 해시(소문자 hex)를 계산한다."""
    digest = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def parse_sha256sums(text: str, asset_name: str) -> Optional[str]:
    """sha256sums.txt 내용에서 asset_name에 해당하는 해시를 찾는다."""
    target = asset_name.lower()
    for line in text.splitlines():
        parts = line.strip().split()
        if len(parts) < 2:
            continue
        digest = parts[0].lower()
        name = parts[-1].lstrip("*").replace("\\", "/").split("/")[-1].lower()
        if name == target and re.fullmatch(r"[0-9a-f]{64}", digest):
            return digest
    return None


def fetch_expected_sha256(
    checksum_url: str,
    asset_name: str,
    timeout: float = 10.0,
) -> Optional[str]:
    """checksum_url에서 sha256sums.txt를 받아 대상 파일의 기대 해시를 반환한다."""
    if not checksum_url or not asset_name or not is_allowed_download_url(checksum_url):
        return None
    req = urllib.request.Request(
        checksum_url,
        headers={"User-Agent": f"CutLoop/{__version__}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8", errors="replace")
        return parse_sha256sums(text, asset_name)
    except Exception:
        return None


def download_update(
    asset_url: str,
    dest_path: Path,
    *,
    checksum_url: str = "",
    asset_name: str = "",
    progress_callback: Optional[Callable[[int, int], None]] = None,
    cancel_event: Optional[object] = None,
    timeout: float = 30.0,
    chunk_size: int = 256 * 1024,
) -> Path:
    """업데이트 파일을 .part로 스트리밍 다운로드·검증한 뒤 원자적으로 교체한다."""
    if not is_allowed_download_url(asset_url):
        raise ValueError(f"허용되지 않은 업데이트 다운로드 URL입니다: {asset_url}")

    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest.with_name(f"{dest.name}.part")

    req = urllib.request.Request(
        asset_url,
        headers={"User-Agent": f"CutLoop/{__version__}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            headers = getattr(resp, "headers", None)
            raw_len = headers.get("Content-Length") if headers is not None else None
            total_bytes = int(raw_len) if raw_len and str(raw_len).isdigit() else 0
            downloaded = 0

            with open(part_path, "wb") as out:
                while True:
                    if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
                        raise RuntimeError("업데이트 다운로드가 취소되었습니다.")
                    chunk = resp.read(chunk_size)
                    if not chunk:
                        break
                    out.write(chunk)
                    downloaded += len(chunk)
                    if progress_callback:
                        progress_callback(downloaded, total_bytes)

        expected_name = asset_name or dest.name
        if checksum_url:
            expected_hash = fetch_expected_sha256(checksum_url, expected_name)
            if not expected_hash:
                raise RuntimeError("SHA-256 검증 파일을 확인하지 못해 업데이트를 중단했습니다.")
            actual_hash = compute_sha256(part_path)
            if actual_hash != expected_hash:
                raise RuntimeError("다운로드 파일의 SHA-256 무결성 검증에 실패했습니다.")

        os.replace(part_path, dest)
        return dest
    except Exception:
        part_path.unlink(missing_ok=True)
        raise


def build_windows_updater_script(
    new_exe: Path,
    target_exe: Path,
    pid: int,
) -> str:
    """실행 중인 Windows EXE 종료를 기다린 뒤 교체·재실행하는 배치 스크립트."""
    new_s = str(new_exe)
    target_s = str(target_exe)
    return "\r\n".join([
        "@echo off",
        "chcp 65001 >nul",
        "setlocal",
        f'set "NEW_EXE={new_s}"',
        f'set "TARGET_EXE={target_s}"',
        f'set "APP_PID={int(pid)}"',
        ":wait_loop",
        'tasklist /FI "PID eq %APP_PID%" /NH 2>NUL | findstr /R /C:" %APP_PID% " >NUL',
        "if not errorlevel 1 (",
        "    timeout /t 1 /nobreak >NUL",
        "    goto wait_loop",
        ")",
        "set /a RETRIES=0",
        ":move_loop",
        'move /y "%NEW_EXE%" "%TARGET_EXE%" >NUL 2>&1',
        "if errorlevel 1 (",
        '    copy /y "%NEW_EXE%" "%TARGET_EXE%" >NUL 2>&1 && del /f /q "%NEW_EXE%" >NUL 2>&1',
        ")",
        "if errorlevel 1 (",
        "    set /a RETRIES+=1",
        "    if %RETRIES% GEQ 10 exit /b 1",
        "    timeout /t 1 /nobreak >NUL",
        "    goto move_loop",
        ")",
        'start "" "%TARGET_EXE%"',
        '(goto) 2>nul & del "%~f0"',
        "",
    ])


def apply_windows_update(
    new_exe: Path,
    target_exe: Optional[Path] = None,
) -> Path:
    """Windows 업데이트 적용: 설치형(Setup)은 인스톨러 실행, 포터블은 .bat로 교체·재실행."""
    if target_exe is None and not is_frozen_app():
        raise RuntimeError("개발 모드에서는 자동 EXE 교체를 실행하지 않습니다.")
    new_path = Path(new_exe)
    if not new_path.is_file():
        raise FileNotFoundError(f"업데이트 파일을 찾을 수 없습니다: {new_path}")

    popen_kwargs: dict = {}
    if sys.platform == "win32" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    # Inno Setup 설치형 파일은 자체 업그레이드·앱 종료·재실행 지원
    if "setup" in new_path.name.lower():
        subprocess.Popen(
            [str(new_path), "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"],
            **popen_kwargs,
        )
        return new_path

    target = Path(target_exe) if target_exe is not None else Path(sys.executable)
    bat_path = Path(tempfile.gettempdir()) / f"cutloop_update_{os.getpid()}.bat"
    script = build_windows_updater_script(new_path, target, os.getpid())
    bat_path.write_text(script, encoding="utf-8")

    subprocess.Popen(["cmd", "/c", str(bat_path)], **popen_kwargs)
    return bat_path


def open_macos_dmg(dmg_path: Path) -> None:
    """다운로드된 macOS DMG를 Finder에서 마운트해 연다."""
    subprocess.Popen(["open", str(dmg_path)])
