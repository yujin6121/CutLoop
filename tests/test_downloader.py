"""다운로드 테스트."""

from media_studio.downloaders.yt_dlp_downloader import DownloadResult, YtDlpDownloader


def test_download_result_init():
    result = DownloadResult(success=True, url="https://example.com/video", output_path="/tmp/out.mp4")
    assert result.success is True
    assert result.url == "https://example.com/video"
    assert result.output_path == "/tmp/out.mp4"


def test_download_result_failure():
    result = DownloadResult(success=False, url="https://example.com/video", error="오류 발생")
    assert result.success is False
    assert result.error == "오류 발생"


def test_yt_dlp_downloader_creation():
    downloader = YtDlpDownloader(output_dir="temp_downloads_test")
    assert downloader is not None
    assert downloader.output_dir.exists()

    results = [downloader.download("https://example.com/video") for _ in range(3)]
    assert len(results) == 3
    for r in results:
        assert isinstance(r, DownloadResult)
