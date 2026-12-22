"""SettingsManager 테스트."""

import pytest
from media_studio.config.settings_manager import SettingsManager


@pytest.fixture()
def temp_settings_dir(tmp_path):
    settings = SettingsManager(str(tmp_path / "data"))
    yield settings
    settings.clear()


def test_set_and_get(temp_settings_dir):
    temp_settings_dir.set("test_key", "test_value")
    assert temp_settings_dir.get("test_key") == "test_value"


def test_get_missing_key(temp_settings_dir):
    assert temp_settings_dir.get("missing", "default") == "default"


def test_delete(temp_settings_dir):
    temp_settings_dir.set("del_key", "del_value")
    temp_settings_dir.delete("del_key")
    assert temp_settings_dir.get("del_key") is None
