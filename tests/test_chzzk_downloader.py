"""치지직(CHZZK) URL 파싱, 다운로더, UI 분리 테스트."""

import json
import pytest
from PySide6.QtWidgets import QApplication

from media_studio.downloaders.chzzk_downloader import (
    ChzzkDownloader,
    parse_dash_streams,
    parse_hls_master_streams,
)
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


def test_home_and_pages_split_download_buttons(qapp):
    home = HomePage()
    assert hasattr(home, "youtube_fetch_btn")
    assert hasattr(home, "chzzk_fetch_btn")
    assert home.youtube_fetch_btn.text() == "YouTube 다운로드"
    assert home.chzzk_fetch_btn.text() == "치지직 다운로드"

    emitted = []
    home.platform_url_submitted.connect(lambda u, t, p: emitted.append((u, t, p)))
    home.url_edit.setText("https://chzzk.naver.com/video/12345")
    home.chzzk_fetch_btn.click()
    assert emitted == [("https://chzzk.naver.com/video/12345", "video", "chzzk")]

    home.url_edit.setText("https://www.youtube.com/watch?v=abc")
    home.youtube_fetch_btn.click()
    assert emitted[-1] == ("https://www.youtube.com/watch?v=abc", "video", "youtube")

    window = MainWindow()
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
