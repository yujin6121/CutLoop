"""작업 기록 화면(HistoryPage) 단위 테스트."""

import pytest
from PySide6.QtWidgets import QApplication

from media_studio.gui.history_page import HistoryPage, format_task_type


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_format_task_type():
    assert format_task_type("download") == "다운로드"
    assert format_task_type("video") == "동영상"
    assert format_task_type("audio") == "오디오"
    assert format_task_type("gif") == "GIF"
    assert format_task_type("image") == "이미지"


def test_history_page_order_filter_and_remove(qapp, tmp_path):
    existing_file = tmp_path / "sample.mp4"
    existing_file.write_bytes(b"1234")
    missing_file = tmp_path / "gone.mp3"

    page = HistoryPage()
    assert page.table.rowCount() == 0
    assert not page.clear_btn.isEnabled()

    page.add_history_entry("2026-12-23 09:00:00", "첫 번째 영상", "video", str(existing_file), "1.00 MB", entry_id="id1")
    page.add_history_entry("2026-12-23 09:05:00", "두 번째 오디오", "audio", str(missing_file), "0.50 MB", entry_id="id2")

    # 최신 항목이 맨 위(row 0)에 표시된다.
    assert page.table.rowCount() == 2
    assert "두 번째 오디오" in page.table.item(0, 1).text()
    assert "(파일 없음)" in page.table.item(0, 1).text()
    assert page.table.item(0, 2).text() == "오디오"
    assert page.table.item(1, 1).text() == "첫 번째 영상"
    assert page.table.item(1, 2).text() == "동영상"

    # 검색 필터
    page.search_edit.setText("첫 번째")
    assert page.table.rowCount() == 1
    assert page.table.item(0, 1).text() == "첫 번째 영상"
    page.search_edit.clear()

    # 유형 필터
    idx = page.type_filter_combo.findData("audio")
    page.type_filter_combo.setCurrentIndex(idx)
    assert page.table.rowCount() == 1
    assert page.table.item(0, 2).text() == "오디오"
    page.type_filter_combo.setCurrentIndex(0)

    # 개별 삭제 시그널 확인
    removed = []
    page.remove_entry_requested.connect(removed.append)
    page._remove_entry(page._entries[0])
    assert removed == ["id2"]
    assert page.table.rowCount() == 1
