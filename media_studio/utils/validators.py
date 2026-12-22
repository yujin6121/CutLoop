"""URL 및 파일명 유효성 검증 유틸 (Validators)."""

import re
from urllib.parse import parse_qs, urlparse


def is_valid_url(url: str) -> bool:
    """유효한 HTTP/HTTPS URL인지 검증한다."""
    if not url or not isinstance(url, str):
        return False
    url = url.strip()
    try:
        parsed = urlparse(url)
        return parsed.scheme in ["http", "https"] and bool(parsed.netloc)
    except Exception:
        return False


def is_youtube_url(url: str) -> bool:
    """유튜브 관련 URL인지 검증한다."""
    if not is_valid_url(url):
        return False
    url_lower = url.lower()
    youtube_domains = [
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "youtu.be",
        "music.youtube.com",
    ]
    parsed = urlparse(url_lower)
    return any(parsed.netloc.endswith(domain) for domain in youtube_domains)


def is_playlist_url(url: str) -> bool:
    """유튜브 재생목록 URL인지 검증한다."""
    if not is_valid_url(url):
        return False
    parsed = urlparse(url.strip())
    path_lower = parsed.path.lower()
    if path_lower.rstrip("/").endswith("/playlist"):
        return True
    query = parse_qs(parsed.query)
    return bool(query.get("list"))


def sanitize_filename(filename: str, replacement: str = "_") -> str:
    """운영체제에서 파일명으로 사용할 수 없는 특수문자를 안전하게 대체한다."""
    if not filename:
        return "untitled"
    # Windows/macOS/Linux 금지 문자 제거: \ / : * ? " < > |
    sanitized = re.sub(r'[\\/*?:"<>|]', replacement, filename)
    sanitized = re.sub(r"\s+", " ", sanitized).strip()
    return sanitized or "untitled"
