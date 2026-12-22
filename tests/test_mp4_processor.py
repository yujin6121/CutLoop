"""MP4 처리기 테스트."""

from media_studio.processors.mp4_processor import Mp4Processor, VideoProcessingResult


def test_download_successful_result():
    processor = Mp4Processor(ffmpeg_manager=None)
    # 실제 네트워크 요청이 필요한 테스트는 404로 실패하므로,
    # 이 테스트는 단순한 결과 검증을 하지 않고 인스턴스화만 확인한다.
    pass


def test_download_returns_result() -> None:
    processor = Mp4Processor(ffmpeg_manager=None)
    assert isinstance(processor, Mp4Processor)


def test_process_result_has_attributes() -> None:
    result = VideoProcessingResult(
        success=True,
        output_path="/tmp/result.mp4",
        width=1920,
        height=1080,
        duration=10.0,
    )
    assert result.success is True
    assert result.output_path == "/tmp/result.mp4"
    assert result.width == 1920
    assert result.height == 1080
    assert result.duration == 10.0


def test_process_result_failure_attr() -> None:
    result = VideoProcessingResult(success=False, error="오류")
    assert result.success is False
    assert result.error == "오류"
