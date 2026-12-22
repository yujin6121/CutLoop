"""End-to-End GUI 워크플로우 통합 테스트.

GUI 이벤트(동영상 변환, 오디오 추출, GIF 제작, 이미지 캡처) 요청 시
백그라운드 스레드 워커가 실행되고 결과 파일 및 작업 기록이 정상 갱신되는지 검증한다.
"""

from pathlib import Path
import pytest
import subprocess
import time
from PySide6.QtWidgets import QApplication

from media_studio.gui.main_window import MainWindow


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture(scope="session")
def sample_media(tmp_path_factory):
    tmp_dir = tmp_path_factory.mktemp("e2e_media")
    video_path = tmp_dir / "e2e_sample.mp4"
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=15",
        "-f", "lavfi", "-i", "sine=frequency=1000:duration=2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    assert res.returncode == 0
    return str(video_path)


def wait_for_workers(window: MainWindow, timeout_sec: float = 10.0) -> None:
    """모든 활성 워커 스레드가 종료될 때까지 Qt 이벤트를 처리하며 대기."""
    start = time.time()
    while window.active_workers and (time.time() - start < timeout_sec):
        QApplication.processEvents()
        time.sleep(0.05)


def test_e2e_video_convert_workflow(qapp, sample_media, tmp_path):
    window = MainWindow()
    out_file = tmp_path / "e2e_video.mp4"

    settings = {
        "type": "video",
        "input_path": sample_media,
        "output_path": str(out_file),
        "video_codec": "libx264",
        "crf": 28,
        "resolution": "360p",
        "include_audio": True,
        "start_time": 0.0,
        "end_time": 1.0,
    }

    window._start_video_task(settings)
    assert len(window.active_workers) == 1
    assert window.queue_page.table.rowCount() >= 1

    wait_for_workers(window)
    assert len(window.active_workers) == 0
    assert out_file.exists()
    assert out_file.stat().st_size > 0
    assert len(window.history_manager.get_all()) >= 1


def test_e2e_audio_extract_workflow(qapp, sample_media, tmp_path):
    window = MainWindow()
    out_file = tmp_path / "e2e_audio.mp3"

    settings = {
        "type": "audio",
        "input_path": sample_media,
        "output_path": str(out_file),
        "format": "mp3",
        "bitrate": "192k",
        "start_time": 0.0,
        "end_time": 1.0,
    }

    window._start_audio_task(settings)
    wait_for_workers(window)

    assert out_file.exists()
    assert out_file.stat().st_size > 0


def test_e2e_audio_same_path_workflow(qapp, sample_media):
    """출력 경로가 입력 파일과 같아도 실패하지 않는다."""
    window = MainWindow()
    src = Path(sample_media)

    window._start_audio_task(
        {
            "type": "audio",
            "input_path": sample_media,
            "output_path": sample_media,
            "format": "mp3",
            "bitrate": "192k",
        }
    )
    wait_for_workers(window)

    converted = src.with_name(f"{src.stem}_converted.mp3")
    assert converted.exists()
    assert converted.stat().st_size > 0
    assert src.exists()
    assert src.stat().st_size > 0


def test_e2e_gif_create_workflow(qapp, sample_media, tmp_path):
    window = MainWindow()
    out_file = tmp_path / "e2e_anim.gif"

    settings = {
        "type": "gif",
        "input_path": sample_media,
        "output_path": str(out_file),
        "start_time": 0.0,
        "end_time": 1.0,
        "fps": 10,
        "width": 160,
        "height": 120,
        "colors": 32,
        "dither": "none",
        "loop": 0,
    }

    window._start_gif_task(settings)
    wait_for_workers(window)

    assert out_file.exists()
    assert out_file.stat().st_size > 0


def test_e2e_image_capture_workflow(qapp, sample_media, tmp_path):
    window = MainWindow()
    out_file = tmp_path / "e2e_frame.png"

    settings = {
        "type": "image",
        "input_path": sample_media,
        "output_path": str(out_file),
        "capture_mode": "current",
        "time_point": 0.5,
        "format": "png",
    }

    window._start_image_task(settings)
    wait_for_workers(window)

    assert out_file.exists()
    assert out_file.stat().st_size > 0
