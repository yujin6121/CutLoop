"""치지직(CHZZK) DASH / HLS / SEA 매니페스트 파싱 및 키 URI 검증 헬퍼."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Optional
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from media_studio.downloaders.yt_dlp_downloader import OnlineVideoInfo

# MPEG-DASH SEA (ISO/IEC 23009-4) — AES-128-CBC + HTTP 키 시스템만 지원 (DRM 우회 미지원)
_DASH_NS = {
    "mpd": "urn:mpeg:dash:schema:mpd:2011",
    "nvod": "urn:naver:vod:2020",
    "sea": "urn:mpeg:dash:schema:sea:2012",
}
SEA_SCHEME_ID = "urn:mpeg:dash:sea:2012"
SEA_AES_128_CBC = "urn:mpeg:dash:sea:aes128-cbc:2013"
SEA_KEYSYS_HTTP = "urn:mpeg:dash:sea:keysys:http:2013"
_SEA_KEY_HOSTS = frozenset({"api.chzzk.naver.com"})

_ATTR_RE = re.compile(r'([A-Z0-9-]+)=("([^"]*)"|[^,]*)')


def _require_https_url(url: str, allowed_hosts: Optional[frozenset[str]] = None) -> None:
    """인증 쿠키 전송 전 HTTPS 여부와 (필요 시) 허용 호스트를 검사한다."""
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https":
        raise ValueError(f"안전하지 않은 주소에는 쿠키를 보낼 수 없습니다: {parsed.scheme}://{host}")
    if allowed_hosts is not None and host not in allowed_hosts:
        raise ValueError(f"허용되지 않은 호스트입니다: {host}")


class _TrustedCookieRedirectHandler(urllib.request.HTTPRedirectHandler):
    """리다이렉트마다 HTTPS 및 허용 호스트를 검증하는 핸들러."""

    def __init__(self, allowed_hosts: Optional[frozenset[str]] = None) -> None:
        super().__init__()
        self.allowed_hosts = allowed_hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _require_https_url(newurl, self.allowed_hosts)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@dataclass
class _ResolvedStream:
    """다운로드 실행에 필요한 해석된 스트림 정보."""

    mode: str  # "dash", "hls", "hls_aes", "mp4"
    url: str
    height: int = 0
    bandwidth: int = 0
    audio_url: Optional[str] = None
    label: str = ""


@dataclass
class _ResolvedContent:
    """메타데이터와 다운로드 가능한 스트림 목록."""

    info: OnlineVideoInfo
    streams: list[_ResolvedStream] = field(default_factory=list)
    content_type: str = "video"


def _parse_hls_attributes(attr_str: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for match in _ATTR_RE.finditer(attr_str):
        key = match.group(1)
        val = match.group(3) if match.group(3) is not None else match.group(2)
        attrs[key] = val
    return attrs


def parse_dash_streams(xml_text: str) -> tuple[list[_ResolvedStream], Optional[str]]:
    """DASH MPD XML에서 비디오 스트림 목록과 최고 음질 오디오 BaseURL을 추출한다."""
    root = ET.fromstring(xml_text)

    video_streams: list[_ResolvedStream] = []
    audio_candidates: list[tuple[int, str]] = []

    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        if tag != "AdaptationSet":
            continue

        mime = (elem.attrib.get("mimeType") or "").lower()
        content_type = (elem.attrib.get("contentType") or "").lower()
        is_video = mime.startswith("video/") or content_type == "video"
        is_audio = mime.startswith("audio/") or content_type == "audio"

        for child in elem:
            if child.tag.split("}")[-1] != "Representation":
                continue
            rep_mime = (child.attrib.get("mimeType") or mime).lower()
            rep_is_video = is_video or rep_mime.startswith("video/")
            rep_is_audio = is_audio or rep_mime.startswith("audio/")

            base_url = None
            for sub in child:
                if sub.tag.split("}")[-1] == "BaseURL" and sub.text:
                    base_url = sub.text.strip()
                    break
            if not base_url:
                continue

            bandwidth = int(child.attrib.get("bandwidth") or 0)
            if rep_is_video:
                height = int(child.attrib.get("height") or 0)
                width = int(child.attrib.get("width") or 0)
                short_side = min(width, height) if (width and height) else height
                if short_side > 0:
                    video_streams.append(
                        _ResolvedStream(
                            mode="dash",
                            url=base_url,
                            height=short_side,
                            bandwidth=bandwidth,
                            label=f"{short_side}p",
                        )
                    )
            elif rep_is_audio:
                audio_candidates.append((bandwidth, base_url))

    best_audio = None
    if audio_candidates:
        audio_candidates.sort(key=lambda x: x[0], reverse=True)
        best_audio = audio_candidates[0][1]

    dedup: dict[int, _ResolvedStream] = {}
    for s in video_streams:
        s.audio_url = best_audio
        existing = dedup.get(s.height)
        if existing is None or s.bandwidth > existing.bandwidth:
            dedup[s.height] = s

    sorted_streams = sorted(dedup.values(), key=lambda s: s.height, reverse=True)
    return sorted_streams, best_audio


def parse_hls_master_streams(master_text: str, master_url: str) -> list[_ResolvedStream]:
    """HLS 마스터 플레이리스트에서 화질별 변형 스트림 목록을 추출한다."""
    lines = [line.strip() for line in master_text.splitlines() if line.strip()]
    streams: list[_ResolvedStream] = []

    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("#EXT-X-STREAM-INF:"):
            attrs = _parse_hls_attributes(line[len("#EXT-X-STREAM-INF:") :])
            uri = ""
            j = i + 1
            while j < len(lines) and lines[j].startswith("#"):
                j += 1
            if j < len(lines):
                uri = lines[j]
            if uri:
                res = attrs.get("RESOLUTION", "")
                height = 0
                if "x" in res.lower():
                    w_str, h_str = res.lower().split("x", 1)
                    if w_str.isdigit() and h_str.isdigit():
                        height = min(int(w_str), int(h_str))
                bandwidth = int(attrs.get("BANDWIDTH") or 0) if (attrs.get("BANDWIDTH") or "").isdigit() else 0
                abs_url = urllib.parse.urljoin(master_url, uri)
                if height > 0:
                    streams.append(
                        _ResolvedStream(
                            mode="hls",
                            url=abs_url,
                            height=height,
                            bandwidth=bandwidth,
                            label=f"{height}p",
                        )
                    )
            i = j + 1
            continue
        i += 1

    dedup: dict[int, _ResolvedStream] = {}
    for s in streams:
        existing = dedup.get(s.height)
        if existing is None or s.bandwidth > existing.bandwidth:
            dedup[s.height] = s
    return sorted(dedup.values(), key=lambda s: s.height, reverse=True)


def is_supported_sea_manifest(xml_text: str) -> bool:
    """매니페스트가 지원하는 SEA 암호화(AES-128-CBC + HTTP 키)인지 판정한다.

    Widevine/PlayReady 등 라이선스 서버형 DRM 요소가 하나라도 있으면 False를 반환한다.
    """
    root = ET.fromstring(xml_text)
    found = False
    for cp in root.findall(".//mpd:ContentProtection", namespaces=_DASH_NS):
        if cp.get("schemeIdUri") != SEA_SCHEME_ID:
            return False
        enc = cp.find("sea:SegmentEncryption", namespaces=_DASH_NS)
        keysys = cp.find("sea:KeySystem", namespaces=_DASH_NS)
        if enc is None or keysys is None:
            return False
        if enc.get("encryptionSystemUrn") != SEA_AES_128_CBC:
            return False
        if keysys.get("keySystemUrn") != SEA_KEYSYS_HTTP:
            return False
        found = True
    return found


def parse_sea_streams(xml_text: str) -> list[_ResolvedStream]:
    """SEA(AES-128) 암호화 매니페스트에서 nvod:m3u 기반 비디오 스트림 목록을 추출한다."""
    root = ET.fromstring(xml_text)
    m3u_attr = f"{{{_DASH_NS['nvod']}}}m3u"
    dedup: dict[int, _ResolvedStream] = {}

    for rep in root.findall(".//mpd:Representation", namespaces=_DASH_NS):
        if rep.find("mpd:ContentProtection", namespaces=_DASH_NS) is None:
            continue
        width_str = rep.get("width")
        height_str = rep.get("height")
        m3u_url = rep.get(m3u_attr)
        if not width_str or not height_str or not m3u_url:
            continue
        width = int(width_str)
        height = int(height_str)
        short_side = min(width, height) if (width and height) else height
        if short_side <= 0:
            continue
        bandwidth = int(rep.get("bandwidth") or 0)
        existing = dedup.get(short_side)
        if existing is None or bandwidth > existing.bandwidth:
            dedup[short_side] = _ResolvedStream(
                mode="hls_aes",
                url=m3u_url,
                height=short_side,
                bandwidth=bandwidth,
                label=f"{short_side}p",
            )

    return sorted(dedup.values(), key=lambda s: s.height, reverse=True)


def validate_hls_key_uris(
    playlist_text: str,
    playlist_url: str,
    allowed_hosts: Optional[frozenset[str]] = _SEA_KEY_HOSTS,
) -> None:
    """HLS 플레이리스트의 #EXT-X-KEY URI가 안전한 HTTPS 및 허용 호스트인지 검사한다.

    예외 메시지에 토큰·키 값은 절대 포함하지 않는다.
    """
    for raw_line in playlist_text.splitlines():
        line = raw_line.strip()
        if not line.startswith("#EXT-X-KEY:"):
            continue
        attrs = _parse_hls_attributes(line[len("#EXT-X-KEY:") :])
        method = (attrs.get("METHOD") or "").upper()
        if method == "NONE":
            continue
        if method != "AES-128":
            raise RuntimeError(f"지원하지 않는 HLS 암호화 방식입니다: {method}")
        key_uri = attrs.get("URI")
        if not key_uri:
            raise RuntimeError("HLS 암호화 키 URI가 비어 있습니다.")
        abs_key_uri = urllib.parse.urljoin(playlist_url, key_uri)
        _require_https_url(abs_key_uri, allowed_hosts)
