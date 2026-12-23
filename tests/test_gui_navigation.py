"""GUI 네비게이션, 화면 전환, 설정 및 미리보기 패널 단위 테스트."""

from pathlib import Path
import pytest
from PySide6.QtWidgets import QApplication

from media_studio.gui.main_window import MainWindow
from media_studio.gui.preview_panel import PreviewPanel, format_time
from media_studio.gui.timeline_panel import TimelinePanel
from media_studio.gui.styles import get_dark_stylesheet, apply_theme


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_main_window_pages_and_navigation(qapp):
    window = MainWindow()
    assert window.windowTitle() == "CutLoop"
    assert window.stack.count() == 9

    # Check page switching
    page_keys = ["home", "download", "video", "audio", "gif", "image", "queue", "history", "settings"]
    for idx, key in enumerate(page_keys):
        window.navigate_to_page(key)
        assert window.stack.currentIndex() == idx
        assert window.nav_buttons[key].isChecked() is True

    # 사이드바 기본 접힘(아이콘 전용) → 토글 시 펼침/접힘 동작 확인
    assert window._sidebar_collapsed is True
    assert window.sidebar.width() == 60
    assert window.nav_buttons["home"].text() == ""
    window.sidebar_toggle_btn.click()
    assert window._sidebar_collapsed is False
    assert window.sidebar.width() == 176
    assert "홈" in window.nav_buttons["home"].text()
    window.sidebar_toggle_btn.click()
    assert window._sidebar_collapsed is True


def test_dark_stylesheet_exists_and_loads(qapp):
    sheet = get_dark_stylesheet()
    assert len(sheet) > 0
    assert "CutLoop Dark Theme" in sheet

    window = MainWindow()
    apply_theme(window, "dark")
    assert len(window.styleSheet()) > 0


def test_settings_page_integration(qapp, tmp_path):
    from media_studio.config.settings_manager import SettingsManager

    mgr = SettingsManager(data_dir=str(tmp_path))
    window = MainWindow()
    settings_page = window.settings_page
    settings_page.settings_manager = mgr

    # Test modifying setting in UI
    settings_page.output_dir_edit.setText(str(tmp_path / "custom_out"))
    settings_page.video_format_combo.setCurrentText("mkv")
    settings_page.save_settings(show_dialog=False)

    # Verify settings_manager was updated
    assert mgr.get("default_output_directory") == str(tmp_path / "custom_out")
    assert mgr.get("default_video_format") == "mkv"


def test_preview_panel_and_format_time(qapp):
    assert format_time(0) == "00:00"
    assert format_time(65) == "01:05"
    assert format_time(3665) == "01:01:05"

    panel = PreviewPanel()
    assert panel.time_label_current.text() == "00:00"
    assert panel.get_current_position_seconds() == 0.0

    # Load test video
    test_video = Path("_test_video.mp4")
    if test_video.exists():
        success = panel.load_media(str(test_video))
        assert success is True
        assert panel.current_file_path is not None
        assert panel.current_media_info is not None
        assert panel.current_media_info.duration is not None


def test_timeline_panel_ranges(qapp):
    timeline = TimelinePanel()
    timeline.set_duration(100.0)
    assert timeline.total_duration == 100.0
    assert timeline.end_spin.value() == 100.0

    # Change start & end
    timeline.start_spin.setValue(10.0)
    timeline.end_spin.setValue(40.0)
    start, end = timeline.get_range()
    assert start == 10.0
    assert end == 40.0
    assert "00:30" in timeline.duration_info_label.text() and "30.0초" in timeline.duration_info_label.text()


def test_main_window_load_local_media(qapp):
    window = MainWindow()
    test_video = Path("_test_video.mp4")
    if test_video.exists():
        window.load_local_media(str(test_video), target_page="video")
        assert window.stack.currentIndex() == 2
        assert window.video_page.file_path_edit.text() == str(test_video)
