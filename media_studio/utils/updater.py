"""GitHub Releases 기반 업데이트 확인 유틸리티."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Optional

from media_studio import __version__

GITHUB_REPO = "yujin6121/CutLoop"
RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases"


@dataclass(frozen=True)
class UpdateCheckResult:
    """업데이트 확인 결과."""

    status: str  # "update_available" | "up_to_date" | "error"
    current_version: str
    latest_version: str = ""
    release_url: str = RELEASES_PAGE_URL
    release_notes: str = ""
    message: str = ""


def parse_version(version_str: str) -> tuple[int, ...]:
    """'v1.2.3' 또는 '1.2.3' 같은 버전 문자열을 정수 튜플로 변환한다."""
    cleaned = version_str.strip().lstrip("vV")
    if not cleaned:
        return ()
    parts: list[int] = []
    for token in re.split(r"[.\-+_]", cleaned):
        if token.isdigit():
            parts.append(int(token))
        else:
            break
    return tuple(parts)


def is_newer_version(latest: str, current: str) -> bool:
    """latest 버전이 current 버전보다 새로운지 비교한다."""
    latest_t = parse_version(latest)
    current_t = parse_version(current)
    if not latest_t or not current_t:
        return False
    max_len = max(len(latest_t), len(current_t))
    latest_padded = latest_t + (0,) * (max_len - len(latest_t))
    current_padded = current_t + (0,) * (max_len - len(current_t))
    return latest_padded > current_padded


def check_for_updates(
    current_version: str = __version__,
    api_url: str = RELEASES_API_URL,
    timeout: float = 8.0,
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
        )

    return UpdateCheckResult(
        status="up_to_date",
        current_version=current_version,
        latest_version=tag_name.lstrip("vV"),
        release_url=html_url,
        release_notes=body,
        message=f"최신 버전을 사용 중입니다 (v{current_version.lstrip('vV')}).",
    )
