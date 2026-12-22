"""테마(Light/Dark) 및 다이얼로그 종료 안전성 수정 사항 테스트.

- get_dark_stylesheet / get_light_stylesheet 및 apply_theme 동작 검증
- 인라인 다크 색상 제거 및 시맨틱 objectName/동적 프로퍼티 전환 검증
- UrlDownloadDialog.closeEvent()의 안전한 워커 종료 (terminate() 금지) 검증
- InfoFetchWorker 협력적 취소 시 시그널 emit 억제 검증
"""

import time
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, Qt, QThread, QUrl
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent
from PySide6.QtWidgets import QApplication, QWidget

from media_studio.downloaders.yt_dlp_downloader import OnlineVideoInfo
from media_studio.gui.styles import apply_theme, get_dark_stylesheet, get_light_stylesheet

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# GUI 파일에서 금지된 하드코딩된 다크 배경색
FORBIDDEN_DARK_HEX = ["#1e1e24", "#202024", "#0c0c0e", "#1a1a1e"]

# 인라인 스타일이 제거된 소유 GUI 파일
STYLED_GUI_FILES = [
    "media_studio/gui/home_page.py",
    "media_studio/gui/timeline_panel.py",
    "media_studio/gui/preview_panel.py",
    "media_studio/gui/url_download_dialog.py",
]

# 두 테마 QSS 모두에 반드시 있어야 하는 셀렉터
REQUIRED_SELECTORS = [
    "QToolTip",
    "#sidebarWidget",
    "QGroupBox::title",
    "QPushButton[primary=\"true\"]",
    "QPushButton[danger=\"true\"]",
    "QComboBox QAbstractItemView",
    "QSlider::groove:horizontal",
    "QProgressBar::chunk",
    "QTableWidget::item:selected",
    "QHeaderView::section",
    "QScrollBar::handle:vertical",
    "#sectionTitle",
    "#sectionDescription",
    "#statusBadgeSuccess",
    "#statusBadgeWarning",
    "#statusBadgeError",
    "#dropZone[dragging=\"true\"]",
    "#dropZoneTitle",
    "#dropZoneSubtitle",
    "#homeTitle",
    "#quickNavCard",
    "#timelinePanel",
    "#timelineTitle",
    "#timelineDurationInfo",
    "#previewVideoContainer",
    "#previewPlaceholder",
    "#previewTimeLabel",
    "#previewVolumeLabel",
    "#previewInfoFrame",
    "#previewInfoTitle",
    "#previewInfoMeta",
    "#urlDialogHeader",
    "#urlDialogInfoFrame",
    "#urlDialogThumb",
    "#urlDialogTitle",
    "#urlDialogMeta",
    "#urlDialogDuration",
    "#urlDialogStatus[state=\"loading\"]",
    "#urlDialogStatus[state=\"info\"]",
    "#urlDialogStatus[state=\"success\"]",
    "#urlDialogStatus[state=\"error\"]",
]


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture()
def dialog(qapp, tmp_path):
    from media_studio.gui.url_download_dialog import UrlDownloadDialog

    dlg = UrlDownloadDialog(
        url="https://example.com/test",
        output_dir=str(tmp_path),
        auto_fetch=False,
    )
    yield dlg
    UrlDownloadDialog._active_workers.clear()
    dlg.deleteLater()


# ---------------------------------------------------------------------------
# 1. Stylesheet loading & theming
# ---------------------------------------------------------------------------


def test_dark_and_light_stylesheets_exist(qapp):
    dark = get_dark_stylesheet()
    light = get_light_stylesheet()
    assert len(dark.strip()) > 0, "dark.qss 가 비어 있습니다"
    assert len(light.strip()) > 0, "light.qss 가 비어 있습니다"


def test_dark_and_light_stylesheets_have_different_backgrounds(qapp):
    dark = get_dark_stylesheet()
    light = get_light_stylesheet()
    # Dark 기본 배경 (#141416) 은 light 테마 배경으로 쓰이지 않는다
    assert "background-color: #141416" in dark
    assert "background-color: #141416" not in light
    # Light 기본 배경 (#f5f5f7) 은 dark 테마 배경으로 쓰이지 않는다
    assert "background-color: #f5f5f7" in light
    assert "background-color: #f5f5f7" not in dark


@pytest.mark.parametrize("selector", REQUIRED_SELECTORS)
def test_required_selectors_in_both_themes(qapp, selector):
    assert selector in get_dark_stylesheet(), f"dark.qss 에 '{selector}' 누락"
    assert selector in get_light_stylesheet(), f"light.qss 에 '{selector}' 누락"


def test_apply_theme_applies_distinct_stylesheets(qapp):
    widget = QWidget()
    try:
        apply_theme(widget, "dark")
        dark_sheet = widget.styleSheet()
        apply_theme(widget, "light")
        light_sheet = widget.styleSheet()

        assert dark_sheet == get_dark_stylesheet()
        assert light_sheet == get_light_stylesheet()
        assert dark_sheet.strip() and light_sheet.strip()
        assert dark_sheet != light_sheet
    finally:
        widget.deleteLater()


def test_apply_theme_light_is_default_off_but_loadable(qapp):
    """존재하지 않는 테마 이름은 스타일시트를 지운다."""
    widget = QWidget()
    try:
        apply_theme(widget, "dark")
        assert widget.styleSheet() != ""
        apply_theme(widget, "unknown-theme")
        assert widget.styleSheet() == ""
    finally:
        widget.deleteLater()


# ---------------------------------------------------------------------------
# 2. No hardcoded dark inline colors
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("rel_path", STYLED_GUI_FILES)
def test_no_hardcoded_dark_hex_in_source(qapp, rel_path):
    source = (PROJECT_ROOT / rel_path).read_text(encoding="utf-8")
    for hex_color in FORBIDDEN_DARK_HEX:
        assert hex_color not in source, f"{rel_path} 에 하드코딩된 {hex_color} 이 남아 있습니다"


def test_widgets_have_no_inline_dark_stylesheets(qapp, dialog, tmp_path):
    """런타임에 위젯들의 인라인 styleSheet()에 다크 배경색이 없어야 한다."""
    from media_studio.gui.home_page import HomePage
    from media_studio.gui.preview_panel import PreviewPanel
    from media_studio.gui.timeline_panel import TimelinePanel

    home = HomePage()
    timeline = TimelinePanel()
    preview = PreviewPanel()

    widgets = [home, timeline, preview, dialog]
    for w in widgets:
        widgets.extend(w.findChildren(QWidget))

    try:
        for w in widgets:
            sheet = w.styleSheet().lower()
            for hex_color in FORBIDDEN_DARK_HEX:
                assert hex_color not in sheet, (
                    f"{type(w).__name__} 의 인라인 스타일에 {hex_color} 이 있습니다"
                )
    finally:
        home.deleteLater()
        timeline.deleteLater()
        preview.deleteLater()


# ---------------------------------------------------------------------------
# 3. Semantic objectNames / dynamic properties
# ---------------------------------------------------------------------------


def test_home_page_semantic_object_names(qapp):
    from media_studio.gui.home_page import HomePage

    home = HomePage()
    try:
        assert home.drop_zone.objectName() == "dropZone"
        assert home.drop_zone.property("dragging") == "false"
        assert home.findChild(QWidget, "homeTitle") is not None
        cards = home.findChildren(QWidget, "quickNavCard")
        assert len(cards) == 4
        assert home.drop_zone.findChild(QWidget, "dropZoneIcon") is not None
        assert home.drop_zone.findChild(QWidget, "dropZoneTitle") is not None
        assert home.drop_zone.findChild(QWidget, "dropZoneSubtitle") is not None
    finally:
        home.deleteLater()


def test_drop_zone_dragging_property_toggles(qapp):
    """드래그 이벤트 시 dragging 동적 프로퍼티가 true/false 로 바뀌어야 한다."""
    from media_studio.gui.home_page import DropZoneWidget

    drop_zone = DropZoneWidget()
    try:
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile("/tmp/test_video.mp4")])
        enter = QDragEnterEvent(
            QPoint(10, 10),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        drop_zone.dragEnterEvent(enter)
        assert drop_zone.property("dragging") == "true"

        drop_zone.dragLeaveEvent(QDragLeaveEvent())
        assert drop_zone.property("dragging") == "false"
    finally:
        drop_zone.deleteLater()


def test_timeline_panel_semantic_object_names(qapp):
    from media_studio.gui.timeline_panel import TimelinePanel

    panel = TimelinePanel()
    try:
        assert panel.objectName() == "timelinePanel"
        assert panel.duration_info_label.objectName() == "timelineDurationInfo"
        assert panel.findChild(QWidget, "timelineTitle") is not None
    finally:
        panel.deleteLater()


def test_preview_panel_semantic_object_names(qapp):
    from media_studio.gui.preview_panel import PreviewPanel

    panel = PreviewPanel()
    try:
        assert panel.video_container.objectName() == "previewVideoContainer"
        assert panel.placeholder_label.objectName() == "previewPlaceholder"
        assert panel.time_label_current.objectName() == "previewTimeLabel"
        assert panel.time_label_total.objectName() == "previewTimeLabel"
        assert panel.info_frame.objectName() == "previewInfoFrame"
        assert panel.info_title_label.objectName() == "previewInfoTitle"
        assert panel.info_meta_label.objectName() == "previewInfoMeta"
    finally:
        panel.deleteLater()


def test_url_dialog_semantic_object_names_and_status_states(qapp, dialog):
    assert dialog.info_frame.objectName() == "urlDialogInfoFrame"
    assert dialog.thumb_label.objectName() == "urlDialogThumb"
    assert dialog.title_label.objectName() == "urlDialogTitle"
    assert dialog.uploader_label.objectName() == "urlDialogMeta"
    assert dialog.duration_label.objectName() == "urlDialogDuration"
    assert dialog.status_label.objectName() == "urlDialogStatus"

    # 상태 프로퍼티 전환
    assert dialog.status_label.property("state") == "loading"
    for state in ("success", "error", "info", "loading"):
        dialog._set_status_state(state)
        assert dialog.status_label.property("state") == state


def test_url_dialog_status_state_updates_on_events(qapp, dialog, monkeypatch):
    from media_studio.gui import url_download_dialog as udd

    # 모달 QMessageBox 가 오프스크린 테스트를 블록하지 않도록 스텁한다
    monkeypatch.setattr(udd.QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(udd.QMessageBox, "critical", lambda *a, **k: None)

    mock_info = OnlineVideoInfo(
        url="https://example.com/test",
        title="Test Title",
        duration=120.0,
        uploader="Channel",
        thumbnail=None,
        available_resolutions=["1080p"],
    )
    dialog._on_info_ready(mock_info, b"")
    assert dialog.status_label.property("state") == "success"

    dialog._on_info_error("boom")
    assert dialog.status_label.property("state") == "error"

    dialog._set_status_state("info")
    assert dialog.status_label.property("state") == "info"

    dialog._on_download_failed("disk full")
    assert dialog.status_label.property("state") == "error"

    output_path = str(Path(dialog.output_dir) / "out.mp4")
    dialog._on_download_finished(output_path)
    assert dialog.status_label.property("state") == "success"
    assert dialog.downloaded_path == output_path


# ---------------------------------------------------------------------------
# 4. Safe worker shutdown in closeEvent (no terminate)
# ---------------------------------------------------------------------------


@pytest.fixture()
def forbid_terminate(monkeypatch):
    """QThread.terminate 호출을 감시하고 즉시 실패시킨다."""
    calls = []

    def _spy_terminate(self):
        calls.append(self)
        raise AssertionError("closeEvent 가 terminate() 를 호출했습니다!")

    monkeypatch.setattr(QThread, "terminate", _spy_terminate)
    return calls


def test_close_event_does_not_terminate_running_workers(
    qapp, dialog, forbid_terminate, monkeypatch
):
    """실행 중인 워커가 있어도 terminate() 를 호출하지 않아야 한다."""
    from media_studio.gui.url_download_dialog import (
        DownloadWorker,
        InfoFetchWorker,
        UrlDownloadDialog,
    )

    fetch = InfoFetchWorker(dialog.downloader, dialog.url)
    download = DownloadWorker(dialog.downloader, dialog.url, "best", False)
    dialog.fetch_worker = fetch
    dialog.download_worker = download

    # 실제 스레드를 시작하지 않고 "실행 중" 상태만 흉내 낸다
    monkeypatch.setattr(fetch, "isRunning", lambda: True)
    monkeypatch.setattr(download, "isRunning", lambda: True)

    dialog.close()

    assert forbid_terminate == []
    # 협력적 취소가 요청되었는지 확인
    assert fetch._is_cancelled is True
    assert download._is_cancelled is True
    # 여전히 실행 중으로 간주되는 워커는 클래스 참조로 추적되어야 한다
    assert fetch in UrlDownloadDialog._active_workers
    assert download in UrlDownloadDialog._active_workers


def test_close_event_with_blocked_fetch_worker_never_terminates(
    qapp, tmp_path, forbid_terminate
):
    """네트워크 호출에 블록된 fetch 워커를 terminate 하지 않고 추적해야 한다."""
    import threading

    from media_studio.gui.url_download_dialog import InfoFetchWorker, UrlDownloadDialog

    class BlockedDownloader:
        """extract_info 진입을 이벤트로 알리고 네트워크 지연을 흉내 낸다."""

        def __init__(self):
            self.entered = threading.Event()

        def extract_info(self, url):
            self.entered.set()
            time.sleep(1.5)
            raise RuntimeError("no network in test")

    dlg = UrlDownloadDialog(
        url="https://example.com/slow",
        output_dir=str(tmp_path),
        auto_fetch=False,
    )
    downloader = BlockedDownloader()
    worker = InfoFetchWorker(downloader, dlg.url)
    dlg.fetch_worker = worker
    worker.start()

    # 워커가 실제로 extract_info 내부(취소 검사 이후)에 진입한 뒤에 닫는다.
    # 그래야 cancel() 이 run() 초기 검사에 먼저 반영되는 경쟁 상태를 피한다.
    assert downloader.entered.wait(5.0)

    try:
        dlg.close()
        assert forbid_terminate == []
        # wait(500) 으로는 끝나지 않았으므로 실행 중 상태로 추적되어야 한다
        assert worker.isRunning()
        assert worker in UrlDownloadDialog._active_workers
        assert worker._is_cancelled is True
    finally:
        worker.wait(5000)
        UrlDownloadDialog._discard_worker(worker)
        dlg.deleteLater()


# ---------------------------------------------------------------------------
# 5. InfoFetchWorker cooperative cancellation
# ---------------------------------------------------------------------------


def test_info_fetch_worker_cancel_prevents_emission(qapp):
    """취소된 InfoFetchWorker 는 info_ready / error_occurred 를 emit 하지 않는다."""
    from media_studio.gui.url_download_dialog import InfoFetchWorker

    class FakeDownloader:
        def extract_info(self, url):
            return OnlineVideoInfo(
                url=url, title="t", duration=1.0, uploader="u", thumbnail=None
            )

    received = {"info": None, "error": None}
    worker = InfoFetchWorker(FakeDownloader(), "https://example.com/v")
    # GUI 이벤트 루프 없이 결과를 즉시 관찰하기 위해 DirectConnection 사용
    worker.info_ready.connect(
        lambda info, thumb: received.__setitem__("info", info),
        Qt.ConnectionType.DirectConnection,
    )
    worker.error_occurred.connect(
        lambda msg: received.__setitem__("error", msg),
        Qt.ConnectionType.DirectConnection,
    )

    worker.cancel()
    worker.start()
    assert worker.wait(5000)

    assert received["info"] is None
    assert received["error"] is None
    assert worker._is_cancelled is True


def test_info_fetch_worker_emits_when_not_cancelled(qapp):
    """취소되지 않은 워커는 정상적으로 info_ready 를 emit 한다 (대조군)."""
    from media_studio.gui.url_download_dialog import InfoFetchWorker

    class FakeDownloader:
        def extract_info(self, url):
            return OnlineVideoInfo(
                url=url, title="ok", duration=9.0, uploader="ch", thumbnail=None
            )

    received = {"info": None, "error": None}
    worker = InfoFetchWorker(FakeDownloader(), "https://example.com/v")
    worker.info_ready.connect(
        lambda info, thumb: received.__setitem__("info", info),
        Qt.ConnectionType.DirectConnection,
    )
    worker.error_occurred.connect(
        lambda msg: received.__setitem__("error", msg),
        Qt.ConnectionType.DirectConnection,
    )

    worker.start()
    assert worker.wait(5000)

    assert received["error"] is None
    assert received["info"] is not None
    assert received["info"].title == "ok"
