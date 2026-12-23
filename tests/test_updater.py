"""업데이트 확인 유틸리티 및 설정 화면 업데이트 UI 테스트."""

from __future__ import annotations

import json
import urllib.error
from io import BytesIO
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from media_studio import __version__
from media_studio.gui.settings_page import SettingsPage
from media_studio.utils.updater import (
    UpdateCheckResult,
    check_for_updates,
    is_newer_version,
    parse_version,
)


class _DummyResponse:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_parse_version_and_compare() -> None:
    assert parse_version("v1.2.3") == (1, 2, 3)
    assert parse_version("0.1.0") == (0, 1, 0)
    assert parse_version("") == ()
    assert is_newer_version("v1.0.0", "0.1.0") is True
    assert is_newer_version("1.0.1", "1.0.0") is True
    assert is_newer_version("1.0.0", "v1.0.0") is False
    assert is_newer_version("0.9.9", "1.0.0") is False


def test_check_for_updates_available() -> None:
    payload = {
        "tag_name": "v1.2.0",
        "html_url": "https://github.com/yujin6121/CutLoop/releases/tag/v1.2.0",
        "body": "New features",
    }
    with patch("urllib.request.urlopen", return_value=_DummyResponse(payload)):
        result = check_for_updates(current_version="0.1.0")
    assert result.status == "update_available"
    assert result.latest_version == "1.2.0"
    assert result.release_url.endswith("/v1.2.0")


def test_check_for_updates_up_to_date() -> None:
    payload = {
        "tag_name": "v0.1.0",
        "html_url": "https://github.com/yujin6121/CutLoop/releases/tag/v0.1.0",
    }
    with patch("urllib.request.urlopen", return_value=_DummyResponse(payload)):
        result = check_for_updates(current_version="0.1.0")
    assert result.status == "up_to_date"


def test_check_for_updates_404_and_network_error() -> None:
    err_404 = urllib.error.HTTPError(
        url="https://api.github.com/repos/yujin6121/CutLoop/releases/latest",
        code=404,
        msg="Not Found",
        hdrs=None,  # type: ignore[arg-type]
        fp=BytesIO(b"{}"),
    )
    with patch("urllib.request.urlopen", side_effect=err_404):
        result_404 = check_for_updates(current_version="0.1.0")
    assert result_404.status == "up_to_date"
    assert "아직 게시된 릴리스가 없습니다" in result_404.message

    with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
        result_err = check_for_updates(current_version="0.1.0")
    assert result_err.status == "error"


def test_settings_page_update_ui() -> None:
    app = QApplication.instance() or QApplication([])
    assert app is not None
    page = SettingsPage()
    assert f"v{__version__}" in page.app_version_label.text()
    assert page.check_update_btn.text() == "업데이트 확인"
    assert page.open_release_btn.isVisible() is False

    page._on_update_check_finished(
        UpdateCheckResult(
            status="update_available",
            current_version="0.1.0",
            latest_version="1.0.0",
            release_url="https://github.com/yujin6121/CutLoop/releases/tag/v1.0.0",
            message="새 버전(v1.0.0)을 사용할 수 있습니다.",
        )
    )
    assert page.open_release_btn.isHidden() is False
    assert "v1.0.0" in page.update_status_label.text()
