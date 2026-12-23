"""OS 데스크톱 알림 유틸 및 설정 연동 단위 테스트."""

import pytest
from PySide6.QtWidgets import QApplication

from media_studio.config.settings_manager import SettingsManager
from media_studio.gui.main_window import MainWindow
from media_studio.utils.notifier import build_notification_command, send_desktop_notification


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_build_notification_command_darwin_escapes_quotes():
    cmd = build_notification_command('CutLoop "완료"', '파일 "test.mp4" 저장됨', platform="darwin")
    assert cmd is not None
    assert cmd[0] == "osascript"
    assert '\\"test.mp4\\"' in cmd[2]
    assert '\\"완료\\"' in cmd[2]


def test_build_notification_command_win32():
    cmd = build_notification_command("CutLoop", "Don't stop", platform="win32")
    assert cmd is not None
    assert cmd[0] == "powershell"
    assert "Don''t stop" in cmd[-1]


def test_send_desktop_notification_skipped_in_test_env():
    # pytest / offscreen 환경에서는 실제 OS 알림을 띄우지 않는다.
    assert send_desktop_notification("CutLoop", "완료") is False


def test_main_window_notify_respects_setting(qapp, tmp_path, monkeypatch):
    window = MainWindow()
    window.settings_manager = SettingsManager(data_dir=str(tmp_path))

    called = []
    monkeypatch.setattr(
        "media_studio.gui.main_window.send_desktop_notification",
        lambda t, m: called.append((t, m)) or True,
    )

    window.settings_manager.set("enable_notifications", False)
    assert window._notify_desktop("제목", "메시지") is False
    assert called == []

    window.settings_manager.set("enable_notifications", True)
    assert window._notify_desktop("제목", "메시지") is True
    assert called == [("제목", "메시지")]
