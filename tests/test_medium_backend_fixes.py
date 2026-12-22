import json
import logging
from pathlib import Path
from types import SimpleNamespace

from media_studio.config.settings_manager import SettingsManager
from media_studio.history.history_manager import HistoryManager
from media_studio.processors.audio_processor import AudioProcessor
from media_studio.processors.image_processor import ImageProcessor
from media_studio.processors.mp4_processor import Mp4Processor
from media_studio.tasks.task_queue import TaskQueue
from media_studio.utils.log_utils import get_logger


class DummyFFmpegManager:
    def __init__(self):
        self.last_args = None

    def get_ffmpeg_command(self, args):
        self.last_args = args
        return args


def _assert_trim_args(args, input_path):
    input_index = args.index("-i")
    assert args.index("-ss") < input_index
    assert args[args.index("-ss") + 1] == "2"
    assert args.index("-t") > input_index
    assert args[args.index("-t") + 1] == "3"
    assert args.index(input_path) == input_index + 1


def test_processor_trim_args_order(tmp_path, monkeypatch):
    manager = DummyFFmpegManager()
    mp4 = Mp4Processor(manager).build_convert_args("input.mp4", "out.mp4", start_time=2, end_time=5)
    audio = AudioProcessor(manager).build_ffmpeg_args("input.mp4", "out.mp3", start_time=2, end_time=5)
    monkeypatch.setattr("media_studio.processors.image_processor.run_ffmpeg", lambda *a, **k: (0, ""))
    monkeypatch.setattr("media_studio.processors.image_processor.compute_total_duration", lambda *a, **k: 3)
    source = tmp_path / "input.mp4"
    source.touch()
    ImageProcessor(manager).extract_interval_frames(str(source), str(tmp_path / "frames"), start_time=2, end_time=5)
    _assert_trim_args(mp4, "input.mp4")
    _assert_trim_args(audio, "input.mp4")
    _assert_trim_args(manager.last_args, str(source))


def test_processors_use_to_after_input_without_start(tmp_path, monkeypatch):
    manager = DummyFFmpegManager()
    args_list = [
        Mp4Processor(manager).build_convert_args("input.mp4", "out.mp4", end_time=5),
        AudioProcessor(manager).build_ffmpeg_args("input.mp4", "out.mp3", end_time=5),
    ]
    source = tmp_path / "input.mp4"
    source.touch()
    monkeypatch.setattr("media_studio.processors.image_processor.run_ffmpeg", lambda *a, **k: (0, ""))
    monkeypatch.setattr("media_studio.processors.image_processor.compute_total_duration", lambda *a, **k: 5)
    ImageProcessor(manager).extract_interval_frames(str(source), str(tmp_path / "frames"), end_time=5)
    args_list.append(manager.last_args)
    for args in args_list:
        i = args.index("-i")
        assert args.index("-to") > i


def test_history_atomic_save_and_migration(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    legacy = tmp_path / ".media_studio" / "history.json"
    legacy.parent.mkdir()
    legacy.write_text('[{"id":"old","title":"legacy"}]', encoding="utf-8")
    manager = HistoryManager()
    assert manager.get_all()[0].id == "old"
    manager.save()
    assert isinstance(json.loads(manager.history_file.read_text(encoding="utf-8")), list)
    assert not manager.history_file.with_suffix(".json.tmp").exists()
    assert legacy.exists()


def test_settings_migration(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    legacy = tmp_path / ".media_studio" / "settings.json"
    legacy.parent.mkdir()
    legacy.write_text('{"theme":"light"}', encoding="utf-8")
    manager = SettingsManager()
    assert manager.get("theme") == "light"
    assert legacy.exists()


def test_logger_deduplicates_handlers(tmp_path):
    name = "medium_backend_logger_test"
    path = tmp_path / "app.log"
    logger = get_logger(name, path)
    get_logger(name, path)
    assert sum(type(h) is logging.StreamHandler for h in logger.handlers) == 1
    assert sum(isinstance(h, logging.FileHandler) for h in logger.handlers) == 1
    assert logger.propagate is False
    for handler in logger.handlers[:]:
        handler.close()
        logger.removeHandler(handler)


def test_task_queue_error_signals_optional():
    queue = TaskQueue()
    task = SimpleNamespace(error=None)
    queue._handle_error(task, RuntimeError("plain"))
    assert task.error == "plain"

    emitted = []
    signal = SimpleNamespace(emit=emitted.append)
    queue = TaskQueue(SimpleNamespace(failed=signal))
    queue._handle_error(task, RuntimeError("queue"))
    assert emitted == ["queue"]

    emitted.clear()
    task.signals = SimpleNamespace(failed=signal)
    TaskQueue()._handle_error(task, RuntimeError("task"))
    assert emitted == ["task"]
