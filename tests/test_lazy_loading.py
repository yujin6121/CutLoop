"""앱 시작 지연 로딩(lazy loading) 회귀 테스트.

- ``media_studio.gui.main_window`` 임포트 시 ``yt_dlp``가 로드되지 않아야 한다.
- ``MainWindow``는 home 페이지만 즉시 생성하고 나머지는 첫 접근/네비게이션 시 생성한다.
- ``PreviewPanel``은 첫 미디어 로드 전까지 ``QMediaPlayer``를 생성하지 않는다.
"""

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_main_window_import_does_not_load_yt_dlp():
    """main_window 임포트만으로는 yt_dlp가 sys.modules에 올라오지 않는다."""
    code = textwrap.dedent(
        """
        import sys
        import media_studio.gui.main_window
        assert "yt_dlp" not in sys.modules, "yt_dlp가 시작 시 임포트되었습니다."
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parent.parent,
    )
    assert result.returncode == 0, result.stderr


def test_main_window_defers_non_home_pages(qapp):
    from media_studio.gui.main_window import MainWindow

    window = MainWindow()
    try:
        # home만 생성되고 나머지는 플레이스홀더 상태여야 한다.
        assert set(window._pages.keys()) == {"home"}
        assert window.stack.count() == 9
        for key in window._PAGE_ORDER[1:]:
            assert key in window._placeholders

        # 첫 네비게이션 시 해당 페이지만 생성된다.
        window.navigate_to_page("video")
        assert set(window._pages.keys()) == {"home", "video"}
        assert window.stack.widget(2) is window.video_page
        assert window.stack.currentIndex() == 2

        # 다른 페이지로 이동해도 이미 만든 페이지만 재사용된다.
        window.show()
        window.navigate_to_page("settings")
        assert window.video_page.preview_panel._player is None
        assert set(window._pages.keys()) == {"home", "video", "settings"}
        video_page = window.video_page
        window.navigate_to_page("video")
        assert window.video_page is video_page

        # 속성 직접 접근도 동일하게 지연 생성된다.
        assert isinstance(window.queue_page.table, object)
        assert "queue" in window._pages
    finally:
        window.close()


def test_main_window_history_entries_deferred(qapp):
    from media_studio.gui.main_window import MainWindow

    window = MainWindow()
    try:
        # 히스토리 페이지 미생성 상태에서 항목 추가 → 보관만 된다.
        before = len(window._pending_history_entries)
        window._add_history_entry_ui(
            date_str="2027-01-01", title="t", task_type="video",
            output_path="/tmp/x.mp4", size_str="1 MB", entry_id="abc",
        )
        assert "history" not in window._pages
        assert len(window._pending_history_entries) == before + 1

        # 페이지 생성 시 보관된 항목이 반영된다.
        window.navigate_to_page("history")
        assert "history" in window._pages
        assert window._pending_history_entries == []
    finally:
        window.close()


def test_preview_panel_defers_qmediaplayer(qapp):
    from media_studio.gui.preview_panel import PreviewPanel
    from PySide6.QtMultimedia import QMediaPlayer

    panel = PreviewPanel()
    try:
        assert panel._player is None
        assert panel._audio_output is None
        # 읽기 전용 접근은 플레이어를 만들지 않는다.
        assert panel.get_current_position_seconds() == 0.0
        assert panel.get_duration_seconds() == 0.0
        panel.pause()
        panel.stop()
        panel.seek_seconds(1.0)
        assert panel._player is None

        # 명시적 player 접근 시 생성된다.
        assert isinstance(panel.player, QMediaPlayer)
        assert panel._player is not None
        assert panel.audio_output is not None
    finally:
        panel.deleteLater()
