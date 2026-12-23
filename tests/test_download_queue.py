"""다운로드 대기열·일괄 처리 및 실패 항목 재시도 테스트."""

from unittest.mock import MagicMock, patch

from PySide6.QtWidgets import QApplication, QPushButton

from media_studio.gui.download_page import DownloadPage
from media_studio.gui.queue_page import QueuePage


def _ensure_app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_download_page_batch_urls_filters_and_detects_platform() -> None:
    _ensure_app()
    page = DownloadPage()
    received: list[list[dict]] = []
    page.batch_urls_submitted.connect(received.append)

    page.batch_urls_edit.setPlainText(
        "\n".join(
            [
                "https://www.youtube.com/watch?v=abc123",
                "  ",
                "not-a-valid-url",
                "https://chzzk.naver.com/video/99999",
                "https://www.youtube.com/watch?v=abc123",  # duplicate
            ]
        )
    )
    page.batch_mode_combo.setCurrentIndex(1)  # audio
    page.batch_quality_combo.setCurrentIndex(2)  # 720
    page._on_batch_add_clicked()

    assert len(received) == 1
    items = received[0]
    assert len(items) == 2
    assert items[0] == {
        "url": "https://www.youtube.com/watch?v=abc123",
        "platform": "youtube",
        "mode": "audio",
        "quality": "720",
    }
    assert items[1] == {
        "url": "https://chzzk.naver.com/video/99999",
        "platform": "chzzk",
        "mode": "audio",
        "quality": "720",
    }
    assert page.batch_urls_edit.toPlainText() == ""
    assert "2개" in page.batch_status_label.text()
    assert "1개 제외" in page.batch_status_label.text()


def test_download_page_batch_urls_rejects_all_invalid() -> None:
    _ensure_app()
    page = DownloadPage()
    received: list[list[dict]] = []
    page.batch_urls_submitted.connect(received.append)

    page.batch_urls_edit.setPlainText("invalid-link\nftp://example.com")
    page._on_batch_add_clicked()

    assert received == []
    assert "유효한 링크" in page.batch_status_label.text()


def test_queue_page_retry_button_states_and_signals() -> None:
    _ensure_app()
    page = QueuePage()
    retried: list[str] = []
    retry_all_called: list[bool] = []
    page.retry_task_requested.connect(retried.append)
    page.retry_all_failed_requested.connect(lambda: retry_all_called.append(True))

    assert not page.retry_failed_btn.isEnabled()

    page.add_or_update_task("t1", "Video 1", "download", "https://example.com/1", "RUNNING", 30)
    assert not page.retry_failed_btn.isEnabled()
    btn = page.table.cellWidget(0, 5)
    assert isinstance(btn, QPushButton)
    assert btn.text() == "취소"

    page.add_or_update_task("t1", "Video 1", "download", "https://example.com/1", "FAILED", 0)
    assert page.retry_failed_btn.isEnabled()
    retry_btn = page.table.cellWidget(0, 5)
    assert isinstance(retry_btn, QPushButton)
    assert retry_btn.text() == "재시도"
    assert retry_btn.isEnabled()

    retry_btn.click()
    assert retried == ["t1"]

    page.retry_failed_btn.click()
    assert retry_all_called == [True]

    page.add_or_update_task("t1", "Video 1", "download", "https://example.com/1", "COMPLETED", 100)
    assert not page.retry_failed_btn.isEnabled()
    done_btn = page.table.cellWidget(0, 5)
    assert isinstance(done_btn, QPushButton)
    assert not done_btn.isEnabled()
    assert done_btn.text() == "완료"


def test_main_window_enqueue_batch_and_retry_download() -> None:
    _ensure_app()
    from media_studio.gui.main_window import MainWindow

    win = MainWindow()
    executed: list[tuple[str, str]] = []

    def fake_execute(task, name, task_type, source, page_widget):
        tid = f"task-{len(executed) + 1}"
        executed.append((tid, source))
        win.queue_page.add_or_update_task(tid, name, task_type, source, "QUEUED", 0)
        return tid

    with patch.object(win, "_execute_task", side_effect=fake_execute):
        ids = win._enqueue_batch_downloads(
            [
                {"url": "https://www.youtube.com/watch?v=1", "platform": "youtube", "mode": "video", "quality": "best"},
                {"url": "https://chzzk.naver.com/video/2", "platform": "chzzk", "mode": "audio", "quality": "1080"},
            ]
        )
        assert ids == ["task-1", "task-2"]
        assert "task-1" in win._retryable_downloads
        assert "task-2" in win._retryable_downloads

        win.queue_page.add_or_update_task("task-2", "https://chzzk.naver.com/video/2", "download", "https://chzzk.naver.com/video/2", "FAILED", 0)
        new_ids = win._retry_all_failed_tasks()
        assert new_ids == ["task-3"]
        assert executed[-1] == ("task-3", "https://chzzk.naver.com/video/2")

    win.close()
