"""업데이트 확인·다운로드·적용 유틸리티 및 설정 화면 업데이트 UI 테스트."""

from __future__ import annotations

import hashlib
import json
import threading
import urllib.error
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QApplication

from media_studio import __version__
from media_studio.gui.settings_page import SettingsPage
from media_studio.utils.updater import (
    UpdateCheckResult,
    apply_windows_update,
    build_windows_updater_script,
    check_for_updates,
    download_update,
    is_allowed_download_url,
    is_newer_version,
    parse_sha256sums,
    parse_version,
    select_release_asset,
    versioned_download_filename,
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


class _StreamResponse:
    def __init__(self, data: bytes) -> None:
        self._buf = BytesIO(data)
        self.headers = {"Content-Length": str(len(data))}

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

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
    # 프리릴리즈 비교
    assert is_newer_version("1.0.0", "1.0.0-beta.1") is True
    assert is_newer_version("1.0.0-beta.1", "1.0.0") is False
    assert is_newer_version("1.0.0-beta.2", "1.0.0-beta.1") is True
    assert is_newer_version("1.0.0-beta.1", "1.0.0-alpha.9") is True


def test_versioned_download_filename() -> None:
    assert versioned_download_filename("CutLoop-macOS.dmg", "v1.2.0", platform="darwin") == "CutLoop-v1.2.0-macOS.dmg"
    assert versioned_download_filename("CutLoop-Windows.exe", "1.2.0", platform="win32") == "CutLoop-Windows.exe"


def test_select_release_asset_by_platform() -> None:
    assets = [
        {"name": "CutLoop-Windows-Setup.exe", "browser_download_url": "https://github.com/a/CutLoop-Windows-Setup.exe", "size": 150},
        {"name": "CutLoop-Windows-Portable.exe", "browser_download_url": "https://github.com/a/CutLoop-Windows-Portable.exe", "size": 100},
        {"name": "CutLoop-macOS.dmg", "browser_download_url": "https://github.com/a/CutLoop-macOS.dmg", "size": 200},
        {"name": "sha256sums.txt", "browser_download_url": "https://github.com/a/sha256sums.txt", "size": 50},
    ]
    # Windows 포터블 기본 선택
    name, url, size, csum = select_release_asset(assets, platform="win32", prefer_installer=False)
    assert (name, size) == ("CutLoop-Windows-Portable.exe", 100)
    assert url.endswith("Portable.exe") and csum.endswith("sha256sums.txt")

    # Windows 설치형 선택
    name, url, size, csum = select_release_asset(assets, platform="win32", prefer_installer=True)
    assert (name, size) == ("CutLoop-Windows-Setup.exe", 150)
    assert url.endswith("Setup.exe") and csum.endswith("sha256sums.txt")

    # 구버전 단일 CutLoop-Windows.exe 호환
    legacy_assets = [
        {"name": "CutLoop-Windows.exe", "browser_download_url": "https://github.com/a/CutLoop-Windows.exe", "size": 90},
    ]
    name, _url, size, _csum = select_release_asset(legacy_assets, platform="win32", prefer_installer=False)
    assert (name, size) == ("CutLoop-Windows.exe", 90)

    name, url, size, csum = select_release_asset(assets, platform="darwin")
    assert (name, size) == ("CutLoop-macOS.dmg", 200)
    assert url.endswith(".dmg") and csum.endswith("sha256sums.txt")


def test_is_allowed_download_url() -> None:
    assert is_allowed_download_url("https://github.com/yujin6121/CutLoop/releases/download/v1.0.0/CutLoop.dmg") is True
    assert is_allowed_download_url("https://objects.githubusercontent.com/some/blob") is True
    assert is_allowed_download_url("http://github.com/yujin6121/CutLoop/a.exe") is False
    assert is_allowed_download_url("https://evil.example.com/CutLoop.exe") is False


def test_check_for_updates_available() -> None:
    payload = {
        "tag_name": "v1.2.0",
        "html_url": "https://github.com/yujin6121/CutLoop/releases/tag/v1.2.0",
        "body": "New features",
        "assets": [
            {"name": "CutLoop-macOS.dmg", "browser_download_url": "https://github.com/yujin6121/CutLoop/releases/download/v1.2.0/CutLoop-macOS.dmg", "size": 1234},
            {"name": "sha256sums.txt", "browser_download_url": "https://github.com/yujin6121/CutLoop/releases/download/v1.2.0/sha256sums.txt", "size": 80},
        ],
    }
    with patch("urllib.request.urlopen", return_value=_DummyResponse(payload)):
        result = check_for_updates(current_version="0.1.0", platform="darwin")
    assert result.status == "update_available"
    assert result.latest_version == "1.2.0"
    assert result.release_url.endswith("/v1.2.0")
    assert result.asset_name == "CutLoop-macOS.dmg"
    assert result.asset_size == 1234
    assert result.checksum_url.endswith("sha256sums.txt")


def test_check_for_updates_up_to_date() -> None:
    payload = {
        "tag_name": "v0.1.0",
        "html_url": "https://github.com/yujin6121/CutLoop/releases/tag/v0.1.0",
    }
    with patch("urllib.request.urlopen", return_value=_DummyResponse(payload)):
        result = check_for_updates(current_version="0.1.0")
    assert result.status == "up_to_date"


def test_check_for_updates_404_rate_limit_and_network_error() -> None:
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

    err_429 = urllib.error.HTTPError(
        url="https://api.github.com/repos/yujin6121/CutLoop/releases/latest",
        code=429,
        msg="Too Many Requests",
        hdrs=None,  # type: ignore[arg-type]
        fp=BytesIO(b"{}"),
    )
    with patch("urllib.request.urlopen", side_effect=err_429):
        result_429 = check_for_updates(current_version="0.1.0")
    assert result_429.status == "error"
    assert "요청 제한" in result_429.message

    with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
        result_err = check_for_updates(current_version="0.1.0")
    assert result_err.status == "error"


def test_download_update_verifies_sha256_and_handles_mismatch(tmp_path: Path) -> None:
    data = b"hello cutloop update" * 100
    good_hash = hashlib.sha256(data).hexdigest()
    sums_text = f"{good_hash}  CutLoop-Windows.exe\n"
    assert parse_sha256sums(sums_text, "CutLoop-Windows.exe") == good_hash

    progress_events: list[tuple[int, int]] = []
    dest = tmp_path / "CutLoop-Windows.exe"

    def fake_open(req, timeout=30.0):
        if "sha256sums" in req.full_url:
            return _StreamResponse(sums_text.encode("utf-8"))
        return _StreamResponse(data)

    with patch("urllib.request.urlopen", side_effect=fake_open):
        saved = download_update(
            "https://github.com/yujin6121/CutLoop/releases/download/v1.0.0/CutLoop-Windows.exe",
            dest,
            checksum_url="https://github.com/yujin6121/CutLoop/releases/download/v1.0.0/sha256sums.txt",
            asset_name="CutLoop-Windows.exe",
            progress_callback=lambda d, t: progress_events.append((d, t)),
            chunk_size=128,
        )
    assert saved == dest and dest.read_bytes() == data
    assert progress_events and progress_events[-1] == (len(data), len(data))

    bad_dest = tmp_path / "bad.exe"
    bad_sums = f"{'0' * 64}  CutLoop-Windows.exe\n".encode("utf-8")

    def fake_bad_open(req, timeout=30.0):
        if "sha256sums" in req.full_url:
            return _StreamResponse(bad_sums)
        return _StreamResponse(data)

    with patch("urllib.request.urlopen", side_effect=fake_bad_open):
        with pytest.raises(RuntimeError, match="SHA-256"):
            download_update(
                "https://github.com/yujin6121/CutLoop/releases/download/v1.0.0/CutLoop-Windows.exe",
                bad_dest,
                checksum_url="https://github.com/yujin6121/CutLoop/releases/download/v1.0.0/sha256sums.txt",
                asset_name="CutLoop-Windows.exe",
            )
    assert not bad_dest.exists()
    assert not bad_dest.with_name("bad.exe.part").exists()


def test_download_update_cancel_cleans_part(tmp_path: Path) -> None:
    cancel = threading.Event()
    cancel.set()
    dest = tmp_path / "cancel.dmg"
    with patch("urllib.request.urlopen", return_value=_StreamResponse(b"abcdef")):
        with pytest.raises(RuntimeError, match="취소"):
            download_update(
                "https://github.com/yujin6121/CutLoop/releases/download/v1.0.0/CutLoop-macOS.dmg",
                dest,
                cancel_event=cancel,
            )
    assert not dest.exists()
    assert not dest.with_name("cancel.dmg.part").exists()


def test_download_update_missing_checksum_fails_when_url_given(tmp_path: Path) -> None:
    data = b"hello cutloop update"
    dest = tmp_path / "missing_csum.exe"

    def fake_open(req, timeout=30.0):
        if "sha256sums" in req.full_url:
            raise urllib.error.URLError("timeout")
        return _StreamResponse(data)

    with patch("urllib.request.urlopen", side_effect=fake_open):
        with pytest.raises(RuntimeError, match="SHA-256 검증 파일"):
            download_update(
                "https://github.com/yujin6121/CutLoop/releases/download/v1.0.0/CutLoop-Windows.exe",
                dest,
                checksum_url="https://github.com/yujin6121/CutLoop/releases/download/v1.0.0/sha256sums.txt",
                asset_name="CutLoop-Windows.exe",
            )
    assert not dest.exists()
    assert not dest.with_name("missing_csum.exe.part").exists()


def test_apply_windows_update_runs_setup_installer(tmp_path: Path) -> None:
    setup_exe = tmp_path / "CutLoop-Windows-Setup.exe"
    setup_exe.write_bytes(b"setup")
    target_exe = tmp_path / "CutLoop.exe"
    with patch("subprocess.Popen") as mock_popen:
        returned = apply_windows_update(setup_exe, target_exe=target_exe)
    assert returned == setup_exe
    cmd = mock_popen.call_args.args[0]
    assert cmd[0] == str(setup_exe)
    assert "/SILENT" in cmd and "/CLOSEAPPLICATIONS" in cmd and "/RESTARTAPPLICATIONS" in cmd


def test_windows_updater_script_and_dev_guard(tmp_path: Path) -> None:
    script = build_windows_updater_script(tmp_path / "new.exe", tmp_path / "CutLoop.exe", pid=4242)
    assert "chcp 65001 >nul" in script
    assert "APP_PID=4242" in script
    assert 'findstr /R /C:" %APP_PID% "' in script
    assert "move /y" in script
    assert "copy /y" in script
    assert 'start "" "%TARGET_EXE%"' in script
    assert 'del "%~f0"' in script

    with patch("media_studio.utils.updater.is_frozen_app", return_value=False):
        with pytest.raises(RuntimeError, match="개발 모드"):
            apply_windows_update(tmp_path / "new.exe")


def test_settings_page_update_ui() -> None:
    app = QApplication.instance() or QApplication([])
    assert app is not None
    page = SettingsPage()
    assert f"v{__version__}" in page.app_version_label.text()
    assert page.check_update_btn.text() == "업데이트 확인"
    assert page.open_release_btn.isVisible() is False
    assert page.download_update_btn.isVisible() is False

    page._on_update_check_finished(
        UpdateCheckResult(
            status="update_available",
            current_version="0.1.0",
            latest_version="1.0.0",
            release_url="https://github.com/yujin6121/CutLoop/releases/tag/v1.0.0",
            release_notes="버그 수정 및 성능 개선",
            message="새 버전(v1.0.0)을 사용할 수 있습니다.",
            asset_name="CutLoop-macOS.dmg",
            asset_url="https://github.com/yujin6121/CutLoop/releases/download/v1.0.0/CutLoop-macOS.dmg",
        )
    )
    assert page.open_release_btn.isHidden() is False
    assert page.release_notes_btn.isHidden() is False
    assert page.download_update_btn.isHidden() is False
    assert "v1.0.0" in page.update_status_label.text()

    # 업데이트 차단 활성화 시 확인·자동 확인·다운로드 모두 비활성화
    page.block_updates_check.setChecked(True)
    assert page.check_update_btn.isEnabled() is False
    assert page.auto_check_updates_check.isEnabled() is False
    assert page.download_update_btn.isHidden() is True
    assert "차단" in page.update_status_label.text()
    page.check_for_app_updates()
    assert page._update_thread is None
