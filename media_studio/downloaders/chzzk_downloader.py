"""치지직(CHZZK) VOD 및 클립 다운로드/메타데이터 조회 모듈.

치지직 공개 API와 DASH/HLS/클립 매니페스트 구조를 참조해
유튜브(yt-dlp)와 분리된 전용 다운로더를 제공한다.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from media_studio.downloaders.yt_dlp_downloader import (
    DownloadCancelledException,
    DownloadResult,
    OnlineVideoInfo,
)
from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.processors.ffmpeg_runner import subprocess_creation_flags
from media_studio.utils.validators import extract_chzzk_content, sanitize_filename

CHZZK_API = "https://api.chzzk.naver.com"
NAVER_API = "https://apis.naver.com"
VIDEOHUB_API = "https://api-videohub.naver.com"
DEFAULT_USER_AGENT = "Mozilla/5.0"
REQUEST_TIMEOUT = 15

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

_TIME_RE = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")
_ATTR_RE = re.compile(r'([A-Z0-9-]+)=("([^"]*)"|[^,]*)')


def _build_cookie_header(cookies: Optional[dict[str, str]]) -> str:
    if not cookies:
        return ""
    parts = [f"{k}={v}" for k, v in cookies.items() if k and v]
    return "; ".join(parts)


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


def validate_hls_key_uris(playlist_text: str, playlist_url: str, allowed_hosts: Optional[frozenset[str]] = _SEA_KEY_HOSTS) -> None:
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


class ChzzkDownloader:
    """치지직 VOD 및 클립 전용 다운로더."""

    def __init__(
        self,
        output_dir: str = "data/downloads",
        ffmpeg_manager: Optional[FFmpegManager] = None,
        cookies: Optional[dict[str, str]] = None,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.ffmpeg_manager = ffmpeg_manager or FFmpegManager()
        self.cookies: dict[str, str] = {}
        if cookies:
            self.cookies = {k: str(v).strip() for k, v in cookies.items() if k and str(v).strip()}

    def _http_get(
        self,
        url: str,
        headers: Optional[dict[str, str]] = None,
        send_cookies: bool = True,
        allowed_hosts: Optional[frozenset[str]] = None,
        timeout: int = REQUEST_TIMEOUT,
    ) -> bytes:
        req_headers = {"User-Agent": DEFAULT_USER_AGENT}
        if headers:
            req_headers.update(headers)

        cookie_header = _build_cookie_header(self.cookies) if send_cookies else ""
        if cookie_header:
            _require_https_url(url, allowed_hosts)
            req_headers["Cookie"] = cookie_header
            opener = urllib.request.build_opener(_TrustedCookieRedirectHandler(allowed_hosts))
        else:
            opener = urllib.request.build_opener()

        req = urllib.request.Request(url, headers=req_headers)
        try:
            with opener.open(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise RuntimeError("영상을 찾을 수 없습니다. (삭제·비공개 또는 잘못된 주소)") from e
            if e.code in (401, 403):
                raise RuntimeError("시청 권한이 필요합니다. 설정에서 치지직 쿠키(NID_AUT, NID_SES)를 확인하세요.") from e
            raise RuntimeError(f"치지직 서버 응답 오류 (HTTP {e.code})") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"치지직 서버에 연결하지 못했습니다: {e.reason}") from e

    def _resolve_content(self, url: str) -> _ResolvedContent:
        content_type, content_no = extract_chzzk_content(url)
        if not content_type or not content_no:
            raise ValueError(
                "유효한 치지직 URL이 아닙니다. (예: https://chzzk.naver.com/video/12345 또는 /clips/...)"
            )

        if content_type == "clips":
            return self._resolve_clip(url.strip(), content_no)
        return self._resolve_video(url.strip(), content_no)

    def _resolve_video(self, url: str, video_no: str) -> _ResolvedContent:
        api_url = f"{CHZZK_API}/service/v2/videos/{video_no}"
        raw = self._http_get(api_url, allowed_hosts=frozenset({"api.chzzk.naver.com"}))
        payload = json.loads(raw.decode("utf-8"))
        content = payload.get("content") or {}
        if not content:
            raise RuntimeError("치지직 VOD 정보를 찾을 수 없습니다.")

        title = content.get("videoTitle") or "Unknown Chzzk VOD"
        duration = float(content.get("duration") or 0.0)
        uploader = (content.get("channel") or {}).get("channelName") or ""
        thumbnail = content.get("thumbnailImageUrl") or None
        video_id = content.get("videoId")
        in_key = content.get("inKey")
        adult = bool(content.get("adult"))
        membership_benefit = content.get("membershipBenefitType")
        encryption_type = content.get("encryptionType")
        live_rewind_json = content.get("liveRewindPlaybackJson")

        if adult and not video_id:
            raise RuntimeError(
                "연령 제한 VOD입니다. 설정 → 치지직 인증에 NID_AUT, NID_SES 쿠키를 등록해주세요."
            )

        if not in_key and membership_benefit == "MEMBER_ONLY":
            raise RuntimeError(
                "채널 멤버십 전용 VOD입니다. 시청 권한이 있는 계정의 치지직 쿠키를 등록해주세요."
            )

        streams: list[_ResolvedStream] = []
        if encryption_type:
            if not video_id or not in_key:
                raise RuntimeError("암호화된 VOD 재생 키(videoId/inKey)를 가져오지 못했습니다.")
            manifest_url = f"{NAVER_API}/neonplayer/vodplay/v2/playback/{video_id}?key={in_key}"
            manifest_text = self._http_get(
                manifest_url,
                headers={"Accept": "application/dash+xml"},
                allowed_hosts=frozenset({"apis.naver.com"}),
            ).decode("utf-8", errors="replace")
            if not is_supported_sea_manifest(manifest_text):
                raise RuntimeError(
                    f"지원하지 않는 암호화/DRM VOD({encryption_type})입니다."
                )
            streams = parse_sea_streams(manifest_text)
            if not streams:
                raise RuntimeError("AES-128 암호화 매니페스트에서 화질 정보를 찾지 못했습니다.")
        elif live_rewind_json:
            rewind_data = json.loads(live_rewind_json)
            media = rewind_data.get("media") or []
            master_url = media[0].get("path") if media else None
            if not master_url:
                raise RuntimeError("인코딩 전 다시보기의 재생 주소(m3u8)를 찾지 못했습니다.")
            master_text = self._http_get(master_url, send_cookies=bool(self.cookies)).decode("utf-8", errors="replace")
            streams = parse_hls_master_streams(master_text, master_url)
            if not streams:
                raise RuntimeError("m3u8 플레이리스트에서 화질 정보를 찾지 못했습니다.")
        else:
            if not video_id or not in_key:
                raise RuntimeError("VOD 재생 키(videoId/inKey)를 가져오지 못했습니다.")
            manifest_url = f"{NAVER_API}/neonplayer/vodplay/v2/playback/{video_id}?key={in_key}"
            manifest_text = self._http_get(
                manifest_url,
                headers={"Accept": "application/dash+xml"},
                allowed_hosts=frozenset({"apis.naver.com"}),
            ).decode("utf-8", errors="replace")
            streams, _best_audio = parse_dash_streams(manifest_text)
            if not streams:
                raise RuntimeError("DASH 매니페스트에서 다운로드 가능한 화질을 찾지 못했습니다.")

        info = OnlineVideoInfo(
            url=url,
            title=title,
            duration=duration,
            uploader=uploader,
            thumbnail=thumbnail,
            formats=[
                {"height": s.height, "bandwidth": s.bandwidth, "mode": s.mode, "url": s.url}
                for s in streams
            ],
            available_resolutions=[s.label for s in streams],
        )
        return _ResolvedContent(info=info, streams=streams, content_type="video")

    def _resolve_clip(self, url: str, clip_no: str) -> _ResolvedContent:
        detail_url = f"{CHZZK_API}/service/v1/clips/{clip_no}/detail?optionalProperties=OWNER_CHANNEL"
        raw = self._http_get(detail_url, allowed_hosts=frozenset({"api.chzzk.naver.com"}))
        content = json.loads(raw.decode("utf-8")).get("content") or {}
        if not content:
            raise RuntimeError("치지직 클립 정보를 찾을 수 없습니다.")

        video_id = content.get("videoId")
        vod_status = content.get("vodStatus")
        if vod_status == "NONE" or not video_id:
            raise RuntimeError("아직 인코딩되지 않은 클립입니다.")

        title = content.get("clipTitle") or "Unknown Chzzk Clip"
        duration = float(content.get("duration") or 0.0)
        uploader = (
            ((content.get("optionalProperty") or {}).get("ownerChannel") or {}).get("channelName")
            or ""
        )
        thumbnail = content.get("thumbnailImageUrl") or None

        feed_url = (
            f"{VIDEOHUB_API}/shortformhub/feeds/v3/card"
            f"?serviceType=CHZZK&seedMediaId={urllib.parse.quote(str(video_id))}&mediaType=VOD"
        )
        feed_raw = self._http_get(feed_url, allowed_hosts=frozenset({"api-videohub.naver.com"}))
        feed_data = json.loads(feed_raw.decode("utf-8"))
        card_content = (feed_data.get("card") or {}).get("content") or {}
        if "error" in card_content:
            err = card_content["error"]
            err_code = err.get("errorCode") if isinstance(err, dict) else str(err)
            if err_code == "ADULT_AUTH_REQUIRED":
                raise RuntimeError(
                    "연령 제한 클립입니다. 설정 → 치지직 인증에 NID_AUT, NID_SES 쿠키를 등록해주세요."
                )
            raise RuntimeError(f"클립 재생 정보를 가져오지 못했습니다: {err_code}")

        video_list = (
            (((card_content.get("vod") or {}).get("playback") or {}).get("videos") or {}).get("list")
            or []
        )
        dedup: dict[int, _ResolvedStream] = {}
        for item in video_list:
            enc = item.get("encodingOption") or {}
            width = int(enc.get("width") or 0)
            height = int(enc.get("height") or 0)
            source = item.get("source")
            if width > 0 and height > 0 and source:
                short_side = min(width, height)
                if short_side not in dedup:
                    dedup[short_side] = _ResolvedStream(
                        mode="mp4",
                        url=source,
                        height=short_side,
                        label=f"{short_side}p",
                    )

        streams = sorted(dedup.values(), key=lambda s: s.height, reverse=True)
        if not streams:
            raise RuntimeError("클립에서 다운로드 가능한 화질을 찾지 못했습니다.")

        info = OnlineVideoInfo(
            url=url,
            title=title,
            duration=duration,
            uploader=uploader,
            thumbnail=thumbnail,
            formats=[{"height": s.height, "mode": "mp4", "url": s.url} for s in streams],
            available_resolutions=[s.label for s in streams],
        )
        return _ResolvedContent(info=info, streams=streams, content_type="clips")

    def extract_info(self, url: str) -> OnlineVideoInfo:
        """치지직 VOD/클립 메타데이터와 화질 목록을 조회한다."""
        url_clean = url.strip()
        if not url_clean:
            raise ValueError("URL이 비어 있습니다.")
        return self._resolve_content(url_clean).info

    def _select_stream(self, streams: list[_ResolvedStream], quality: str) -> _ResolvedStream:
        if not streams:
            raise RuntimeError("다운로드 가능한 스트림이 없습니다.")
        if quality in ("best", "최고 화질", ""):
            return streams[0]
        digits = quality.lower().replace("p", "").strip()
        if digits.isdigit():
            target = int(digits)
            exact = [s for s in streams if s.height == target]
            if exact:
                return exact[0]
            lower = [s for s in streams if s.height <= target]
            if lower:
                return lower[0]
        return streams[0]

    def _build_output_path(self, title: str, ext: str, output_template: Optional[str]) -> Path:
        safe_title = sanitize_filename(title)
        if output_template:
            filename = output_template.replace("%(ext)s", ext).replace("%(title)s", safe_title)
            if not filename.lower().endswith(f".{ext.lower()}"):
                filename = f"{Path(filename).stem}.{ext}"
        else:
            filename = f"{safe_title}.{ext}"
        return self.output_dir / filename

    def _run_ffmpeg_download(
        self,
        cmd_args: list[str],
        duration: float,
        progress_callback: Optional[Callable[[dict], None]],
        cancel_event: Optional[object],
    ) -> tuple[bool, str]:
        cmd = self.ffmpeg_manager.get_ffmpeg_command(cmd_args)
        popen_kwargs: dict = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
        }
        flags = subprocess_creation_flags()
        if flags:
            popen_kwargs["creationflags"] = flags
        proc = subprocess.Popen(cmd, **popen_kwargs)
        stderr_lines: list[str] = []
        try:
            assert proc.stderr is not None
            for line in proc.stderr:
                if cancel_event and getattr(cancel_event, "is_set", lambda: False)():
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    raise DownloadCancelledException("사용자에 의해 다운로드가 취소되었습니다.")
                stderr_lines.append(line.strip())
                if len(stderr_lines) > 40:
                    stderr_lines.pop(0)
                if progress_callback and duration > 0:
                    match = _TIME_RE.search(line)
                    if match:
                        h, m, s = int(match.group(1)), int(match.group(2)), float(match.group(3))
                        current = h * 3600 + m * 60 + s
                        percent = min(99.5, max(0.0, (current / duration) * 100.0))
                        progress_callback({"status": "downloading", "percent": percent})
            returncode = proc.wait()
            if returncode == 0:
                return True, ""
            tail = "\n".join(stderr_lines[-5:]) or f"FFmpeg exited with code {returncode}"
            return False, tail
        except DownloadCancelledException:
            raise
        except Exception as e:
            proc.kill()
            return False, str(e)

    def _probe_range_support(self, stream_url: str) -> tuple[int, bool]:
        """HTTP Range 분할 다운로드 지원 여부와 전체 크기를 확인한다."""
        req = urllib.request.Request(
            stream_url,
            headers={"User-Agent": DEFAULT_USER_AGENT, "Range": "bytes=0-0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
                status = getattr(resp, "status", resp.getcode())
                content_range = resp.headers.get("Content-Range") or ""
                if status == 206 and "/" in content_range:
                    total_str = content_range.rsplit("/", 1)[-1].strip()
                    if total_str.isdigit():
                        return int(total_str), True
                length = int(resp.headers.get("Content-Length") or 0)
                accepts = (resp.headers.get("Accept-Ranges") or "").lower() == "bytes"
                return length, accepts and length > 0
        except Exception:
            return 0, False

    def _download_file_parallel(
        self,
        stream_url: str,
        out_path: Path,
        progress_callback: Optional[Callable[[dict], None]],
        cancel_event: Optional[object],
        max_workers: int = 8,
        chunk_size: int = 4 * 1024 * 1024,
        progress_range: tuple[float, float] = (0.0, 100.0),
    ) -> None:
        """HTTP Range 멀티스레드 분할 다운로드 (미지원/소용량 시 단일 스트림 폴백)."""
        total_size, supports_range = self._probe_range_support(stream_url)
        min_parallel_size = 2 * 1024 * 1024  # 2MB 미만은 단일 연결이 더 빠름

        if not supports_range or total_size < min_parallel_size:
            self._download_direct_mp4(
                stream_url,
                out_path,
                progress_callback,
                cancel_event,
                progress_range=progress_range,
            )
            return

        ranges: list[tuple[int, int]] = []
        offset = 0
        while offset < total_size:
            end = min(total_size - 1, offset + chunk_size - 1)
            ranges.append((offset, end))
            offset = end + 1

        # 파일 크기 미리 확보
        with open(out_path, "wb") as f:
            f.truncate(total_size)

        start_ts = time.monotonic()
        downloaded_bytes = 0
        lock = threading.Lock()
        p_start, p_end = progress_range

        def _fetch_chunk(start_b: int, end_b: int) -> None:
            nonlocal downloaded_bytes
            last_err: Optional[Exception] = None
            for attempt in range(3):
                if cancel_event and getattr(cancel_event, "is_set", lambda: False)():
                    raise DownloadCancelledException("사용자에 의해 다운로드가 취소되었습니다.")
                try:
                    req = urllib.request.Request(
                        stream_url,
                        headers={
                            "User-Agent": DEFAULT_USER_AGENT,
                            "Range": f"bytes={start_b}-{end_b}",
                        },
                    )
                    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
                        write_pos = start_b
                        while True:
                            if cancel_event and getattr(cancel_event, "is_set", lambda: False)():
                                raise DownloadCancelledException("사용자에 의해 다운로드가 취소되었습니다.")
                            buf = resp.read(256 * 1024)
                            if not buf:
                                break
                            with lock:
                                with open(out_path, "r+b") as wf:
                                    wf.seek(write_pos)
                                    wf.write(buf)
                                write_pos += len(buf)
                                downloaded_bytes += len(buf)
                                if progress_callback:
                                    elapsed = max(0.05, time.monotonic() - start_ts)
                                    speed = downloaded_bytes / elapsed
                                    remain = max(0, total_size - downloaded_bytes)
                                    eta = remain / speed if speed > 0 else None
                                    ratio = min(1.0, downloaded_bytes / total_size)
                                    percent = p_start + ratio * (p_end - p_start)
                                    progress_callback({
                                        "status": "downloading",
                                        "percent": percent,
                                        "downloaded_bytes": downloaded_bytes,
                                        "total_bytes": total_size,
                                        "speed": speed,
                                        "eta": eta,
                                    })
                    return
                except DownloadCancelledException:
                    raise
                except Exception as exc:
                    last_err = exc
                    if attempt < 2:
                        time.sleep(0.5 * (attempt + 1))
            raise RuntimeError(f"청크 다운로드 실패 ({start_b}-{end_b}): {last_err}")

        workers = max(1, min(max_workers, len(ranges)))
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(_fetch_chunk, s, e) for s, e in ranges]
                for fut in as_completed(futures):
                    fut.result()
        except Exception:
            out_path.unlink(missing_ok=True)
            raise

    def _download_direct_mp4(
        self,
        stream_url: str,
        out_path: Path,
        progress_callback: Optional[Callable[[dict], None]],
        cancel_event: Optional[object],
        progress_range: tuple[float, float] = (0.0, 100.0),
    ) -> None:
        start_ts = time.monotonic()
        p_start, p_end = progress_range
        req = urllib.request.Request(stream_url, headers={"User-Agent": DEFAULT_USER_AGENT})
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp, open(out_path, "wb") as f:
            total = int(resp.headers.get("Content-Length") or 0)
            downloaded = 0
            while True:
                if cancel_event and getattr(cancel_event, "is_set", lambda: False)():
                    raise DownloadCancelledException("사용자에 의해 다운로드가 취소되었습니다.")
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if progress_callback:
                    elapsed = max(0.05, time.monotonic() - start_ts)
                    speed = downloaded / elapsed
                    ratio = (downloaded / total) if total > 0 else 0.0
                    percent = p_start + min(1.0, ratio) * (p_end - p_start)
                    eta = ((total - downloaded) / speed) if (total > 0 and speed > 0) else None
                    progress_callback(
                        {
                            "status": "downloading",
                            "percent": percent,
                            "downloaded_bytes": downloaded,
                            "total_bytes": total,
                            "speed": speed,
                            "eta": eta,
                        }
                    )

    @staticmethod
    def _format_srt_time(ms: int) -> str:
        ms = max(0, int(ms))
        h = ms // 3_600_000
        m = (ms % 3_600_000) // 60_000
        s = (ms % 60_000) // 1000
        rem = ms % 1000
        return f"{h:02d}:{m:02d}:{s:02d},{rem:03d}"

    def download_chat_log(
        self,
        url: str,
        output_path: Path,
        cancel_event: Optional[object] = None,
        max_pages: int = 2000,
    ) -> Optional[Path]:
        """치지직 VOD 채팅 로그를 .srt 자막 파일로 저장한다."""
        content_type, content_no = extract_chzzk_content(url)
        if content_type != "video" or not content_no:
            return None

        messages: list[tuple[int, str, str]] = []
        next_ms: Optional[int] = 0
        seen_cursors: set[int] = set()

        for _ in range(max_pages):
            if next_ms is None or next_ms in seen_cursors:
                break
            if cancel_event and getattr(cancel_event, "is_set", lambda: False)():
                raise DownloadCancelledException("사용자에 의해 다운로드가 취소되었습니다.")
            seen_cursors.add(next_ms)

            chat_url = f"{CHZZK_API}/service/v1/videos/{content_no}/chats?playerMessageTime={next_ms}"
            raw = self._http_get(chat_url, allowed_hosts=frozenset({"api.chzzk.naver.com"}))
            content = json.loads(raw.decode("utf-8")).get("content") or {}
            video_chats = content.get("videoChats") or []
            for item in video_chats:
                msg_text = (item.get("content") or "").strip()
                if not msg_text:
                    continue
                msg_ms = int(item.get("playerMessageTime") or 0)
                nickname = ""
                profile_raw = item.get("profile")
                if isinstance(profile_raw, str) and profile_raw:
                    try:
                        nickname = str(json.loads(profile_raw).get("nickname") or "")
                    except Exception:
                        nickname = ""
                elif isinstance(profile_raw, dict):
                    nickname = str(profile_raw.get("nickname") or "")
                messages.append((msg_ms, nickname, msg_text))

            next_val = content.get("nextPlayerMessageTime")
            next_ms = int(next_val) if next_val is not None else None

        if not messages:
            return None

        output_path.parent.mkdir(parents=True, exist_ok=True)
        lines: list[str] = []
        for idx, (msg_ms, nick, text) in enumerate(messages, start=1):
            start_str = self._format_srt_time(msg_ms)
            end_str = self._format_srt_time(msg_ms + 4000)
            body = f"[{nick}] {text}" if nick else text
            lines.append(f"{idx}\n{start_str} --> {end_str}\n{body}\n")

        output_path.write_text("\n".join(lines), encoding="utf-8")
        return output_path

    def _build_hls_aes_input_args(self, stream_url: str) -> list[str]:
        """AES-128 HLS 복호화용 FFmpeg 입력 인자를 구성한다.

        인증 쿠키를 넘기기 전에 플레이리스트와 #EXT-X-KEY URI가
        HTTPS 및 허용 호스트인지 먼저 검증한다.
        """
        _require_https_url(stream_url)
        playlist_text = self._http_get(stream_url, send_cookies=bool(self.cookies)).decode(
            "utf-8", errors="replace"
        )
        validate_hls_key_uris(playlist_text, stream_url)

        header_lines = [f"User-Agent: {DEFAULT_USER_AGENT}"]
        cookie_header = _build_cookie_header(self.cookies)
        if cookie_header:
            header_lines.append(f"Cookie: {cookie_header}")
        headers_arg = "\r\n".join(header_lines) + "\r\n"

        return [
            "-allowed_extensions", "ALL",
            "-protocol_whitelist", "file,http,https,tcp,tls,crypto",
            "-headers", headers_arg,
            "-i", stream_url,
        ]

    def download_video(
        self,
        url: str,
        output_template: Optional[str] = None,
        quality: str = "best",
        progress_callback: Optional[Callable[[dict], None]] = None,
        cancel_event: Optional[object] = None,
        download_subtitles: bool = False,
    ) -> DownloadResult:
        """치지직 VOD 또는 클립을 MP4로 고속 병렬 다운로드한다."""
        url_clean = url.strip()
        if not url_clean:
            return DownloadResult(success=False, url=url, error="URL이 비어 있습니다.")

        try:
            resolved = self._resolve_content(url_clean)
            stream = self._select_stream(resolved.streams, quality)
            out_path = self._build_output_path(resolved.info.title, "mp4", output_template)
            out_path.parent.mkdir(parents=True, exist_ok=True)

            if stream.mode == "mp4":
                self._download_file_parallel(stream.url, out_path, progress_callback, cancel_event)
            elif stream.mode == "dash":
                if not self.ffmpeg_manager.ffmpeg_path:
                    return DownloadResult(
                        success=False,
                        url=url_clean,
                        error="DASH 스트림 병합을 위해 FFmpeg가 필요합니다. 설정에서 FFmpeg 경로를 확인하세요.",
                    )
                tmp_dir = Path(tempfile.mkdtemp(prefix="cutloop_chzzk_"))
                try:
                    tmp_video = tmp_dir / "video.mp4"
                    tmp_audio = tmp_dir / "audio.m4a"
                    if stream.audio_url:
                        self._download_file_parallel(
                            stream.url, tmp_video, progress_callback, cancel_event, progress_range=(0.0, 82.0)
                        )
                        self._download_file_parallel(
                            stream.audio_url, tmp_audio, progress_callback, cancel_event, progress_range=(82.0, 95.0)
                        )
                        args = [
                            "-y", "-i", str(tmp_video), "-i", str(tmp_audio),
                            "-c", "copy", "-movflags", "+faststart", str(out_path),
                        ]
                    else:
                        self._download_file_parallel(
                            stream.url, tmp_video, progress_callback, cancel_event, progress_range=(0.0, 95.0)
                        )
                        args = ["-y", "-i", str(tmp_video), "-c", "copy", "-movflags", "+faststart", str(out_path)]
                    ok, err = self._run_ffmpeg_download(args, 0.0, None, cancel_event)
                    if not ok:
                        out_path.unlink(missing_ok=True)
                        return DownloadResult(success=False, url=url_clean, error=err)
                finally:
                    shutil.rmtree(tmp_dir, ignore_errors=True)
            elif stream.mode == "hls_aes":
                if not self.ffmpeg_manager.ffmpeg_path:
                    return DownloadResult(
                        success=False,
                        url=url_clean,
                        error="AES-128 암호화 VOD 복호화를 위해 FFmpeg가 필요합니다. 설정에서 FFmpeg 경로를 확인하세요.",
                    )
                args = ["-y"] + self._build_hls_aes_input_args(stream.url) + [
                    "-c", "copy", "-movflags", "+faststart", str(out_path)
                ]
                ok, err = self._run_ffmpeg_download(args, resolved.info.duration, progress_callback, cancel_event)
                if not ok:
                    out_path.unlink(missing_ok=True)
                    return DownloadResult(success=False, url=url_clean, error=err)
            else:  # hls
                if not self.ffmpeg_manager.ffmpeg_path:
                    return DownloadResult(
                        success=False,
                        url=url_clean,
                        error="HLS(m3u8) 다운로드를 위해 FFmpeg가 필요합니다. 설정에서 FFmpeg 경로를 확인하세요.",
                    )
                args = ["-y", "-i", stream.url, "-c", "copy", "-movflags", "+faststart", str(out_path)]
                ok, err = self._run_ffmpeg_download(args, resolved.info.duration, progress_callback, cancel_event)
                if not ok:
                    out_path.unlink(missing_ok=True)
                    return DownloadResult(success=False, url=url_clean, error=err)

            if download_subtitles and resolved.content_type == "video" and out_path.exists():
                try:
                    chat_srt = out_path.with_name(f"{out_path.stem}.chat.srt")
                    self.download_chat_log(url_clean, chat_srt, cancel_event=cancel_event)
                except DownloadCancelledException:
                    raise
                except Exception:
                    pass

            if progress_callback:
                progress_callback({"status": "downloading", "percent": 100.0})

            return DownloadResult(
                success=True,
                url=url_clean,
                output_path=str(out_path) if out_path.exists() else None,
                title=resolved.info.title,
                duration=resolved.info.duration,
                thumbnail=resolved.info.thumbnail,
                filesize_bytes=out_path.stat().st_size if out_path.exists() else None,
            )
        except DownloadCancelledException:
            return DownloadResult(success=False, url=url_clean, error="작업이 취소되었습니다.")
        except Exception as e:
            return DownloadResult(success=False, url=url_clean, error=str(e))

    def download_audio(
        self,
        url: str,
        audio_format: str = "mp3",
        bitrate: str = "320",
        output_template: Optional[str] = None,
        progress_callback: Optional[Callable[[dict], None]] = None,
        cancel_event: Optional[object] = None,
    ) -> DownloadResult:
        """치지직 VOD 또는 클립에서 오디오를 추출하여 저장한다."""
        url_clean = url.strip()
        if not url_clean:
            return DownloadResult(success=False, url=url, error="URL이 비어 있습니다.")

        if not self.ffmpeg_manager.ffmpeg_path:
            return DownloadResult(
                success=False,
                url=url_clean,
                error="오디오 추출을 위해 FFmpeg가 필요합니다. 설정에서 FFmpeg 경로를 확인하세요.",
            )

        clean_fmt = audio_format.lower()
        if clean_fmt not in ("mp3", "opus", "flac", "m4a", "wav"):
            clean_fmt = "mp3"

        codec_map = {
            "mp3": "libmp3lame",
            "opus": "libopus",
            "flac": "flac",
            "m4a": "aac",
            "wav": "pcm_s16le",
        }
        clean_bitrate = bitrate.lower().replace("k", "").strip()
        if not clean_bitrate.isdigit():
            clean_bitrate = "320"

        try:
            resolved = self._resolve_content(url_clean)
            stream = self._select_stream(resolved.streams, "best")
            source_url = stream.audio_url if (stream.mode == "dash" and stream.audio_url) else stream.url
            out_path = self._build_output_path(resolved.info.title, clean_fmt, output_template)
            out_path.parent.mkdir(parents=True, exist_ok=True)

            if stream.mode == "hls_aes":
                args = ["-y"] + self._build_hls_aes_input_args(source_url) + ["-vn", "-c:a", codec_map[clean_fmt]]
            else:
                args = ["-y", "-i", source_url, "-vn", "-c:a", codec_map[clean_fmt]]
            if clean_fmt in ("mp3", "opus", "m4a"):
                args += ["-b:a", f"{clean_bitrate}k"]
            args.append(str(out_path))

            ok, err = self._run_ffmpeg_download(args, resolved.info.duration, progress_callback, cancel_event)
            if not ok:
                out_path.unlink(missing_ok=True)
                return DownloadResult(success=False, url=url_clean, error=err)

            if download_subtitles and resolved.content_type == "video" and out_path.exists():
                try:
                    chat_srt = out_path.with_name(f"{out_path.stem}.chat.srt")
                    self.download_chat_log(url_clean, chat_srt, cancel_event=cancel_event)
                except DownloadCancelledException:
                    raise
                except Exception:
                    pass

            if progress_callback:
                progress_callback({"status": "downloading", "percent": 100.0})

            return DownloadResult(
                success=True,
                url=url_clean,
                output_path=str(out_path) if out_path.exists() else None,
                title=resolved.info.title,
                duration=resolved.info.duration,
                thumbnail=resolved.info.thumbnail,
                filesize_bytes=out_path.stat().st_size if out_path.exists() else None,
            )
        except DownloadCancelledException:
            return DownloadResult(success=False, url=url_clean, error="작업이 취소되었습니다.")
        except Exception as e:
            return DownloadResult(success=False, url=url_clean, error=str(e))
