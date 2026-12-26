"""설정값이 실제 작업 파이프라인에 반영되는지 검증하는 통합 테스트."""

import threading
import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from media_studio.config.settings_manager import SettingsManager
from media_studio.gui.audio_page import AudioPage
from media_studio.gui.gif_page import GifPage
from media_studio.gui.image_page import ImagePage
from media_studio.gui.main_window import MainWindow
from media_studio.gui.video_page import VideoPage
from media_studio.tasks.task import Task
from media_studio.utils.path_utils import default_output_directory, resolve_directory, unique_path


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_resolve_directory_and_unique_path(tmp_path):
    relative = resolve_directory("output/sub")
    assert relative.is_absolute()
    assert relative == Path.cwd() / "output" / "sub"

    absolute = resolve_directory(str(tmp_path / "absolute"))
    assert absolute == tmp_path / "absolute"

    source = tmp_path / "clip.mp3"
    source.write_bytes(b"source")
    assert unique_path(source, source=source) == tmp_path / "clip_converted.mp3"

    existing = tmp_path / "clip_converted.mp3"
    existing.write_bytes(b"exists")
    assert unique_path(source, source=source) == tmp_path / "clip_converted_1.mp3"


def test_resolve_directory_falls_back_from_root_cwd(monkeypatch):
    monkeypatch.setattr(Path, "cwd", staticmethod(lambda: Path("/")))
    resolved = resolve_directory("Media Studio")
    expected_base = Path.home() / "Downloads" if (Path.home() / "Downloads").exists() else Path.home()
    assert resolved == expected_base / "Media Studio"


def test_output_directory_uses_saved_setting(tmp_path):
    mgr = SettingsManager(data_dir=str(tmp_path / "settings"))
    assert mgr.get_output_directory() == default_output_directory()

    target = tmp_path / "custom_out"
    mgr.update({"default_output_directory": str(target)})
    assert mgr.get_output_directory() == target


def test_pages_apply_saved_defaults(qapp, tmp_path):
    mgr = SettingsManager(data_dir=str(tmp_path / "settings"))
    mgr.update({
        "default_output_directory": str(tmp_path / "out"),
        "default_video_format": "webm",
        "default_audio_format": "flac",
        "default_image_format": "webp",
        "default_gif_width": 480,
        "default_gif_height": 270,
        "default_gif_fps": 10,
        "default_gif_colors": 64,
    })

    video = VideoPage(settings_manager=mgr)
    assert video.format_combo.currentText() == "WEBM"
    assert video._selected_extension() == ".webm"
    assert "VP9" in video.codec_combo.currentText()

    audio = AudioPage(settings_manager=mgr)
    assert audio.format_combo.currentText() == "FLAC"
    assert audio._selected_extension() == ".flac"

    gif = GifPage(settings_manager=mgr)
    assert gif.resolution_combo.currentText().startswith("480×270")
    assert gif.fps_combo.currentText().startswith("10 FPS")
    assert gif.colors_combo.currentText().startswith("64 Colors")

    image = ImagePage(settings_manager=mgr)
    assert "WEBP" in image.format_combo.currentText()
    assert image._selected_extension() == ".webp"


def test_audio_page_format_option_states(qapp, tmp_path):
    mgr = SettingsManager(data_dir=str(tmp_path / "settings"))
    page = AudioPage(settings_manager=mgr)

    # MP3: 모든 재인코딩 옵션 활성
    page.format_combo.setCurrentText("MP3")
    assert page.bitrate_combo.isEnabled()
    assert page.sample_rate_combo.isEnabled()
    assert page.channels_combo.isEnabled()

    # FLAC: 비트레이트 무관(CBR 없음)
    page.format_combo.setCurrentText("FLAC")
    assert not page.bitrate_combo.isEnabled()
    assert page.sample_rate_combo.isEnabled()
    assert page.channels_combo.isEnabled()

    # 원본 유지(스트림 복사): 비트레이트/샘플레이트/채널 모두 무관
    page.format_combo.setCurrentText("원본 오디오 유지")
    assert not page.bitrate_combo.isEnabled()
    assert not page.sample_rate_combo.isEnabled()
    assert not page.channels_combo.isEnabled()

    # 원본 유지는 입력 컨테이너에 맞는 확장자를 사용한다.
    assert page._selected_extension(source="/tmp/video/file.mkv") == ".mka"
    assert page._selected_extension(source="/tmp/video/song.mp3") == ".mp3"
    assert page._selected_extension(source="/tmp/video/clip.mp4") == ".m4a"


def test_pages_use_configured_output_directory(qapp, tmp_path):
    out_dir = tmp_path / "out"
    mgr = SettingsManager(data_dir=str(tmp_path / "settings"))
    mgr.update({
        "default_output_directory": str(out_dir),
        "default_video_format": "webm",
        "default_audio_format": "flac",
        "default_image_format": "webp",
    })

    source = tmp_path / "clip.mp4"
    source.write_bytes(b"media")

    video = VideoPage(settings_manager=mgr)
    audio = AudioPage(settings_manager=mgr)
    gif = GifPage(settings_manager=mgr)
    image = ImagePage(settings_manager=mgr)
    for page in (video, audio, gif, image):
        page.preview_panel.load_media = lambda *_args, **_kwargs: True

    video.load_media(str(source))
    audio.load_media(str(source))
    gif.load_media(str(source))
    image.load_media(str(source))

    assert Path(video.output_path_edit.text()) == out_dir / "clip_converted.webm"
    assert Path(audio.output_path_edit.text()) == out_dir / "clip.flac"
    assert Path(gif.output_path_edit.text()) == out_dir / "clip.gif"
    assert Path(image.output_path_edit.text()) == out_dir / "clip_00-00-00.webp"


class _BlockingTask(Task):
    """테스트용으로 취소될 때까지 대기하는 작업."""

    def __init__(self) -> None:
        super().__init__()
        self.started = threading.Event()

    def run(self) -> None:
        self.started.set()
        while not self.is_cancelled():
            time.sleep(0.01)


def _wait_until(qapp, predicate, timeout_sec: float = 5.0) -> bool:
    start = time.time()
    while not predicate() and time.time() - start < timeout_sec:
        QApplication.processEvents()
        time.sleep(0.01)
    return predicate()


def test_max_concurrent_tasks_limits_and_dispatches_queue(qapp, tmp_path):
    window = MainWindow()
    window.settings_manager = SettingsManager(data_dir=str(tmp_path / "settings"))
    window.settings_manager.update({"max_concurrent_tasks": 1})

    ids = []
    for index in range(3):
        task = _BlockingTask()
        ids.append(
            window._execute_task(
                task,
                f"task-{index}.mp4",
                "video",
                str(tmp_path / f"source-{index}.mp4"),
                window.video_page,
            )
        )

    assert len(window.active_workers) == 1
    assert len(window._pending_tasks) == 2
    assert window.queue_page.table.rowCount() == 3

    # 동시 작업 수를 늘리면 대기 작업이 즉시 시작된다.
    window.settings_manager.update({"max_concurrent_tasks": 2})
    window._on_settings_updated({"max_concurrent_tasks": 2})
    assert len(window.active_workers) == 2
    assert len(window._pending_tasks) == 1

    # 대기 작업 하나를 취소하면 실행 중인 작업 수는 그대로다.
    pending_id = next(iter(window._pending_tasks))
    window._cancel_task(pending_id)
    assert pending_id not in window._pending_tasks
    assert len(window.active_workers) == 2

    window._cancel_all_tasks()
    assert _wait_until(qapp, lambda: not window.active_workers)
