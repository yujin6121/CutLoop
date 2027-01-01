"""치지직(CHZZK) URL 파싱, 다운로더, UI 분리 테스트."""

import json
import pytest
from PySide6.QtWidgets import QApplication

from media_studio.downloaders.chzzk_downloader import (
    ChzzkDownloader,
    is_supported_sea_manifest,
    parse_dash_streams,
    parse_hls_master_streams,
    parse_sea_streams,
    validate_hls_key_uris,
)
from media_studio.gui.download_page import DownloadPage
from media_studio.gui.home_page import HomePage
from media_studio.gui.main_window import MainWindow
from media_studio.gui.url_download_dialog import UrlDownloadDialog
from media_studio.tasks.media_tasks import DownloadTask
from media_studio.utils.validators import extract_chzzk_content, is_chzzk_url


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_chzzk_url_validators():
    assert extract_chzzk_content("https://chzzk.naver.com/video/1234567") == ("video", "1234567")
    assert extract_chzzk_content("https://www.chzzk.naver.com/video/1234567/?t=42") == ("video", "1234567")
    assert extract_chzzk_content("https://chzzk.naver.com/clips/AbCdEf123") == ("clips", "AbCdEf123")
    assert extract_chzzk_content("https://chzzk.naver.com/live/1234567") == (None, None)
    assert extract_chzzk_content("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == (None, None)

    assert is_chzzk_url("https://chzzk.naver.com/video/1234567") is True
    assert is_chzzk_url("https://chzzk.naver.com/clips/AbCdEf") is True
    assert is_chzzk_url("https://chzzk.naver.com/live/1234567") is False
    assert is_chzzk_url("https://youtu.be/dQw4w9WgXcQ") is False


def test_parse_dash_streams():
    sample_mpd = """<?xml version="1.0" encoding="utf-8"?>
    <MPD xmlns="urn:mpeg:dash:schema:mpd:2011">
      <Period>
        <AdaptationSet mimeType="video/mp4">
          <Representation id="v1080" width="1920" height="1080" bandwidth="8000000">
            <BaseURL>https://cdn.example.com/video_1080.mp4</BaseURL>
          </Representation>
          <Representation id="v720" width="1280" height="720" bandwidth="4000000">
            <BaseURL>https://cdn.example.com/video_720.mp4</BaseURL>
          </Representation>
        </AdaptationSet>
        <AdaptationSet mimeType="audio/mp4">
          <Representation id="a192" bandwidth="192000">
            <BaseURL>https://cdn.example.com/audio_192.m4a</BaseURL>
          </Representation>
          <Representation id="a128" bandwidth="128000">
            <BaseURL>https://cdn.example.com/audio_128.m4a</BaseURL>
          </Representation>
        </AdaptationSet>
      </Period>
    </MPD>
    """
    streams, best_audio = parse_dash_streams(sample_mpd)
    assert best_audio == "https://cdn.example.com/audio_192.m4a"
    assert [s.label for s in streams] == ["1080p", "720p"]
    assert streams[0].audio_url == best_audio


def test_parse_hls_master_streams():
    master = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=4000000,RESOLUTION=1280x720,FRAME-RATE=60.0
720p/chunklist.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=8000000,RESOLUTION=1920x1080,FRAME-RATE=60.0
1080p/chunklist.m3u8
"""
    streams = parse_hls_master_streams(master, "https://cdn.example.com/live/master.m3u8")
    assert [s.label for s in streams] == ["1080p", "720p"]
    assert streams[0].url == "https://cdn.example.com/live/1080p/chunklist.m3u8"


def test_chzzk_downloader_error_cases(monkeypatch, tmp_path):
    dl = ChzzkDownloader(output_dir=str(tmp_path))

    # Adult VOD without videoId
    def fake_adult_get(url, **kwargs):
        return json.dumps({"content": {"videoTitle": "성인 VOD", "adult": True, "videoId": None}}).encode("utf-8")

    monkeypatch.setattr(dl, "_http_get", fake_adult_get)
    with pytest.raises(RuntimeError, match="연령 제한"):
        dl.extract_info("https://chzzk.naver.com/video/111")

    # Membership-only VOD without inKey
    def fake_member_get(url, **kwargs):
        return json.dumps({
            "content": {
                "videoTitle": "멤버십 VOD",
                "adult": False,
                "videoId": "vid",
                "inKey": None,
                "membershipBenefitType": "MEMBER_ONLY",
            }
        }).encode("utf-8")

    monkeypatch.setattr(dl, "_http_get", fake_member_get)
    with pytest.raises(RuntimeError, match="멤버십 전용"):
        dl.extract_info("https://chzzk.naver.com/video/222")


def test_chzzk_downloader_cookie_https_guard(tmp_path):
    dl = ChzzkDownloader(output_dir=str(tmp_path), cookies={"NID_AUT": "a", "NID_SES": "b"})
    with pytest.raises(ValueError, match="안전하지 않은 주소"):
        dl._http_get("http://api.chzzk.naver.com/service/v2/videos/1")


def test_download_page_and_home_quick_nav(qapp):
    download_page = DownloadPage()
    assert hasattr(download_page, "youtube_fetch_btn")
    assert hasattr(download_page, "chzzk_fetch_btn")
    assert download_page.youtube_fetch_btn.text() == "YouTube 다운로드"
    assert download_page.chzzk_fetch_btn.text() == "치지직 다운로드"

    emitted = []
    download_page.platform_url_submitted.connect(lambda u, t, p: emitted.append((u, t, p)))
    download_page.url_edit.setText("https://chzzk.naver.com/video/12345")
    download_page.chzzk_fetch_btn.click()
    assert emitted == [("https://chzzk.naver.com/video/12345", "video", "chzzk")]

    download_page.url_edit.setText("https://www.youtube.com/watch?v=abc")
    download_page.youtube_fetch_btn.click()
    assert emitted[-1] == ("https://www.youtube.com/watch?v=abc", "video", "youtube")

    home = HomePage()
    assert len(home._card_buttons) == 8
    window = MainWindow()
    # download_page는 지연 생성 페이지: 속성 접근이 페이지를 만든 뒤 스택과 비교한다.
    assert window.download_page is window.stack.widget(1)
    for page in (window.video_page, window.audio_page, window.gif_page, window.image_page):
        assert not hasattr(page, "url_btn")
        assert not hasattr(page, "chzzk_btn")


def test_url_download_dialog_and_task_platform_routing(qapp, tmp_path):
    chzzk_dialog = UrlDownloadDialog(
        url="https://chzzk.naver.com/video/12345",
        output_dir=str(tmp_path),
        auto_fetch=False,
        platform="chzzk",
        chzzk_cookies={"NID_AUT": "x"},
    )
    assert chzzk_dialog.windowTitle() == "치지직 VOD 다운로드"
    assert isinstance(chzzk_dialog.downloader, ChzzkDownloader)

    chzzk_task = DownloadTask({"url": "https://chzzk.naver.com/video/12345", "platform": "chzzk"})
    assert isinstance(chzzk_task.downloader, ChzzkDownloader)

    yt_task = DownloadTask({"url": "https://www.youtube.com/watch?v=abc", "platform": "youtube"})
    assert not isinstance(yt_task.downloader, ChzzkDownloader)


def test_sea_aes128_manifest_detection_and_parsing():
    sea_mpd = """<?xml version="1.0" encoding="utf-8"?>
    <MPD xmlns="urn:mpeg:dash:schema:mpd:2011"
         xmlns:nvod="urn:naver:vod:2020"
         xmlns:sea="urn:mpeg:dash:schema:sea:2012">
      <Period>
        <AdaptationSet mimeType="video/mp4">
          <Representation id="v1080" width="1920" height="1080" bandwidth="8000000"
                          nvod:m3u="https://cdn.example.com/1080p.m3u8">
            <ContentProtection schemeIdUri="urn:mpeg:dash:sea:2012">
              <sea:SegmentEncryption encryptionSystemUrn="urn:mpeg:dash:sea:aes128-cbc:2013" />
              <sea:KeySystem keySystemUrn="urn:mpeg:dash:sea:keysys:http:2013" />
            </ContentProtection>
          </Representation>
          <Representation id="v720" width="1280" height="720" bandwidth="4000000"
                          nvod:m3u="https://cdn.example.com/720p.m3u8">
            <ContentProtection schemeIdUri="urn:mpeg:dash:sea:2012">
              <sea:SegmentEncryption encryptionSystemUrn="urn:mpeg:dash:sea:aes128-cbc:2013" />
              <sea:KeySystem keySystemUrn="urn:mpeg:dash:sea:keysys:http:2013" />
            </ContentProtection>
          </Representation>
        </AdaptationSet>
      </Period>
    </MPD>
    """
    assert is_supported_sea_manifest(sea_mpd) is True
    streams = parse_sea_streams(sea_mpd)
    assert [s.label for s in streams] == ["1080p", "720p"]
    assert all(s.mode == "hls_aes" for s in streams)
    assert streams[0].url == "https://cdn.example.com/1080p.m3u8"

    drm_mpd = """<?xml version="1.0" encoding="utf-8"?>
    <MPD xmlns="urn:mpeg:dash:schema:mpd:2011">
      <Period>
        <AdaptationSet mimeType="video/mp4">
          <Representation id="v1080" width="1920" height="1080">
            <ContentProtection schemeIdUri="urn:uuid:edef8ba9-79d6-4ace-a3c8-27dcd51d21ed" />
          </Representation>
        </AdaptationSet>
      </Period>
    </MPD>
    """
    assert is_supported_sea_manifest(drm_mpd) is False


def test_validate_hls_key_uris_and_ffmpeg_args(monkeypatch, tmp_path):
    valid_playlist = """#EXTM3U
#EXT-X-KEY:METHOD=AES-128,URI="https://api.chzzk.naver.com/service/v1/key?token=abc"
#EXTINF:4.0,
seg0.ts
"""
    validate_hls_key_uris(valid_playlist, "https://cdn.example.com/1080p.m3u8")

    bad_host_playlist = """#EXTM3U
#EXT-X-KEY:METHOD=AES-128,URI="https://evil.example.com/key"
"""
    with pytest.raises(ValueError, match="허용되지 않은 호스트"):
        validate_hls_key_uris(bad_host_playlist, "https://cdn.example.com/1080p.m3u8")

    http_playlist = """#EXTM3U
#EXT-X-KEY:METHOD=AES-128,URI="http://api.chzzk.naver.com/key"
"""
    with pytest.raises(ValueError, match="안전하지 않은 주소"):
        validate_hls_key_uris(http_playlist, "https://cdn.example.com/1080p.m3u8")

    dl = ChzzkDownloader(output_dir=str(tmp_path), cookies={"NID_AUT": "a1", "NID_SES": "s2"})
    monkeypatch.setattr(dl, "_http_get", lambda url, **kwargs: valid_playlist.encode("utf-8"))
    args = dl._build_hls_aes_input_args("https://cdn.example.com/1080p.m3u8")
    assert "-allowed_extensions" in args
    assert "ALL" in args
    assert "-headers" in args
    headers_val = args[args.index("-headers") + 1]
    assert "Cookie: NID_AUT=a1; NID_SES=s2" in headers_val


def test_chzzk_parallel_range_download_reassembles_bytes(tmp_path):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading

    payload = bytes(range(256)) * (10 * 1024)  # 2.5MB (> 2MB threshold)

    class RangeHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                s_str, e_str = rng[6:].split("-", 1)
                start = int(s_str)
                end = int(e_str) if e_str else len(payload) - 1
                chunk = payload[start : end + 1]
                self.send_response(206)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
                self.send_header("Content-Length", str(len(chunk)))
                self.end_headers()
                self.wfile.write(chunk)
            else:
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        dl = ChzzkDownloader(output_dir=str(tmp_path))
        out = tmp_path / "reassembled.bin"
        progress_events = []
        dl._download_file_parallel(
            f"http://127.0.0.1:{port}/video.mp4",
            out,
            progress_callback=progress_events.append,
            cancel_event=None,
            max_workers=4,
            chunk_size=512 * 1024,
        )
        assert out.read_bytes() == payload
        assert progress_events and progress_events[-1]["downloaded_bytes"] == len(payload)
    finally:
        server.shutdown()
        server.server_close()


def test_chzzk_chat_log_srt_export(monkeypatch, tmp_path):
    dl = ChzzkDownloader(output_dir=str(tmp_path))
    pages = {
        0: {
            "content": {
                "nextPlayerMessageTime": 5000,
                "videoChats": [
                    {"playerMessageTime": 1500, "profile": json.dumps({"nickname": "유저A"}), "content": "안녕하세요"},
                ],
            }
        },
        5000: {
            "content": {
                "nextPlayerMessageTime": None,
                "videoChats": [
                    {"playerMessageTime": 62000, "profile": json.dumps({"nickname": "유저B"}), "content": "ㅋㅋㅋ"},
                ],
            }
        },
    }

    def fake_get(url, **kwargs):
        cursor = int(url.split("playerMessageTime=")[-1])
        return json.dumps(pages[cursor]).encode("utf-8")

    monkeypatch.setattr(dl, "_http_get", fake_get)
    srt_path = tmp_path / "vod.chat.srt"
    res = dl.download_chat_log("https://chzzk.naver.com/video/12345", srt_path)
    assert res == srt_path
    text = srt_path.read_text(encoding="utf-8")
    assert "00:00:01,500 --> 00:00:05,500" in text
    assert "[유저A] 안녕하세요" in text
    assert "00:01:02,000 --> 00:01:06,000" in text
    assert "[유저B] ㅋㅋㅋ" in text


def test_clipboard_banner_detects_urls(qapp):
    window = MainWindow()
    window._handled_clipboard_urls.clear()
    qapp.clipboard().setText("https://chzzk.naver.com/video/987654")
    window._check_clipboard_url()
    assert window.clipboard_banner.isVisibleTo(window)
    assert "치지직" in window.clipboard_banner_label.text()
    assert window._clipboard_platform == "chzzk"

    window._dismiss_clipboard_banner()
    assert not window.clipboard_banner.isVisibleTo(window)
    # 이미 닫은 URL은 다시 뜨지 않는다.
    window._check_clipboard_url()
    assert not window.clipboard_banner.isVisibleTo(window)

    # YouTube URL 감지 확인
    qapp.clipboard().setText("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    window._check_clipboard_url()
    assert window.clipboard_banner.isVisibleTo(window)
    assert "YouTube" in window.clipboard_banner_label.text()
    assert window._clipboard_platform == "youtube"
    window._dismiss_clipboard_banner()
