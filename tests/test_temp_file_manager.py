"""TempFileManager 테스트."""

import os
from pathlib import Path

from media_studio.temp_files.temp_file_manager import TempFileManager


def test_create_temp_file():
    manager = TempFileManager(prefix="test_")
    path = manager.create_temp_file(suffix=".txt")
    assert path.exists()
    assert path.suffix == ".txt"
    assert str(path).startswith(str(manager.temp_dir))
    manager.cleanup(path)


def test_cleanup_all():
    manager = TempFileManager(prefix="test_cleanup_")
    files = [manager.create_temp_file() for _ in range(3)]
    assert len(manager._created_files) == 3
    removed = manager.cleanup_all()
    assert removed == 3
    assert len(manager._created_files) == 0
