"""MainWindow의 자동 업데이트 확인 및 클립보드 URL 감지 믹스인."""

from __future__ import annotations

import os
import time
from typing import Optional

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from media_studio.utils.validators import is_chzzk_url, is_youtube_url


class AutoUpdateMixin:
    """앱 시작 시 백그라운드 업데이트 확인 및 알림 팝업을 담당한다."""

    def _should_auto_check_updates(self, now_ts: Optional[float] = None) -> bool:
        if self.settings_manager.get("block_updates", False):
            return False
        if not self.settings_manager.get("auto_check_updates", True):
            return False
        now = time.time() if now_ts is None else now_ts
        last_ts = float(self.settings_manager.get("last_update_check_ts", 0.0) or 0.0)
        return (now - last_ts) >= 24 * 3600

    def _schedule_auto_update_check(self) -> None:
        if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return
        if not self._should_auto_check_updates():
            return
        QTimer.singleShot(2500, self._run_auto_update_check)

    def _run_auto_update_check(self) -> None:
        from media_studio.gui.settings_page import _UpdateCheckThread

        self.settings_manager.update({"last_update_check_ts": time.time()})
        self._auto_update_thread = _UpdateCheckThread(self)
        self._auto_update_thread.result_ready.connect(self._on_auto_update_result)
        self._auto_update_thread.start()

    def _build_update_dialog(self, result):
        """업데이트 알림 팝업(QMessageBox)을 생성해 반환한다."""
        latest = str(getattr(result, "latest_version", "") or "").strip()
        box = QMessageBox(self)
        box.setWindowTitle("업데이트 알림")
        box.setText(f"새 버전 CutLoop v{latest}을(를) 사용할 수 있습니다.")
        if getattr(result, "release_notes", ""):
            box.setInformativeText(result.release_notes[:400])
        go_btn = box.addButton("설정에서 업데이트", QMessageBox.ButtonRole.AcceptRole)
        skip_btn = box.addButton("이 버전 건너뛰기", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("나중에", QMessageBox.ButtonRole.RejectRole)
        return box, go_btn, skip_btn

    def _on_auto_update_result(self, result) -> None:
        if self.settings_manager.get("block_updates", False):
            return
        if getattr(result, "status", "") != "update_available":
            return
        latest = str(getattr(result, "latest_version", "") or "").strip()
        skipped = str(self.settings_manager.get("skipped_update_version", "") or "").strip()
        if latest and latest == skipped:
            return
        self.statusBar().showMessage(f"새 버전(v{latest})을 사용할 수 있습니다.", 10000)
        # settings_page는 지연 생성 페이지이므로, 이미 생성된 경우에만 갱신한다.
        get_page = getattr(self, "_get_loaded_page", None)
        settings_page = get_page("settings") if callable(get_page) else None
        if settings_page is not None:
            settings_page._on_update_check_finished(result)
        box, go_btn, skip_btn = self._build_update_dialog(result)
        box.exec()
        clicked = box.clickedButton()
        if clicked is go_btn:
            self.navigate_to_page("settings")
        elif clicked is skip_btn and latest:
            self.settings_manager.update({"skipped_update_version": latest})


class ClipboardWatcherMixin:
    """클립보드에 복사된 YouTube/치지직 URL 감지 배너를 관리한다."""

    def _init_clipboard_watcher(self) -> None:
        """클립보드 변경 감지를 연결한다 (현재 클립보드 값은 최초에 무시해 불필요한 팝업 방지)."""
        app = QApplication.instance()
        if app is None:
            return
        clipboard = app.clipboard()
        if clipboard is None:
            return
        initial = (clipboard.text() or "").strip()
        if initial:
            self._handled_clipboard_urls.add(initial)
        clipboard.dataChanged.connect(self._check_clipboard_url)

    def _check_clipboard_url(self) -> None:
        app = QApplication.instance()
        if app is None:
            return
        clipboard = app.clipboard()
        if clipboard is None:
            return
        text = (clipboard.text() or "").strip()
        if not text or text in self._handled_clipboard_urls or "\n" in text:
            return
        if is_chzzk_url(text):
            platform = "chzzk"
            platform_label = "치지직"
        elif is_youtube_url(text):
            platform = "youtube"
            platform_label = "YouTube"
        else:
            return

        self._clipboard_url = text
        self._clipboard_platform = platform
        preview_url = text if len(text) <= 68 else f"{text[:65]}..."
        self.clipboard_banner_label.setText(f"복사한 {platform_label} 링크 감지: {preview_url}")
        self.clipboard_banner.setVisible(True)

    def _on_clipboard_download_clicked(self) -> None:
        url = self._clipboard_url
        platform = self._clipboard_platform
        if not url:
            app = QApplication.instance()
            clipboard = app.clipboard() if app is not None else None
            text = (clipboard.text() or "").strip() if clipboard is not None else ""
            if is_chzzk_url(text):
                url, platform = text, "chzzk"
            elif is_youtube_url(text):
                url, platform = text, "youtube"
        self._dismiss_clipboard_banner()
        if not url:
            return
        try:
            self.open_url_download_dialog(url, target_tab="video", platform=platform)
        except Exception as exc:
            QMessageBox.warning(
                self,
                "다운로드 창 열기 실패",
                f"다운로드 창을 여는 중 오류가 발생했습니다.\n{exc}",
            )

    def _dismiss_clipboard_banner(self) -> None:
        if self._clipboard_url:
            self._handled_clipboard_urls.add(self._clipboard_url)
        self._clipboard_url = ""
        self.clipboard_banner.setVisible(False)
