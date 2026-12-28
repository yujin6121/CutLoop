"""SettingsPage의 앱 업데이트 확인·다운로드·적용 로직 및 워커 스레드."""

from __future__ import annotations

from pathlib import Path
import sys
import threading

from PySide6.QtCore import QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QMessageBox

from media_studio import __version__
from media_studio.utils.updater import (
    RELEASES_PAGE_URL,
    UpdateCheckResult,
    apply_windows_update,
    check_for_updates,
    default_update_download_dir,
    download_update,
    is_frozen_app,
    open_macos_dmg,
    versioned_download_filename,
)


class _UpdateCheckThread(QThread):
    """백그라운드에서 GitHub Releases 최신 버전을 확인하는 스레드."""

    result_ready = Signal(object)

    def run(self) -> None:
        result = check_for_updates(__version__)
        self.result_ready.emit(result)


class _UpdateDownloadThread(QThread):
    """백그라운드에서 업데이트 파일을 스트리밍 다운로드하는 스레드."""

    progress = Signal(int, int)  # (downloaded_bytes, total_bytes)
    finished_download = Signal(bool, str)  # (success, path_or_error)

    def __init__(self, result: UpdateCheckResult, dest_path: Path, parent=None) -> None:
        super().__init__(parent)
        self.result = result
        self.dest_path = dest_path
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            saved = download_update(
                self.result.asset_url,
                self.dest_path,
                checksum_url=self.result.checksum_url,
                asset_name=self.result.asset_name,
                progress_callback=lambda d, t: self.progress.emit(d, t),
                cancel_event=self._cancel_event,
            )
            self.finished_download.emit(True, str(saved))
        except Exception as exc:
            self.finished_download.emit(False, str(exc))


class SettingsUpdateMixin:
    """SettingsPage에 업데이트 확인/차단/다운로드/적용 메서드를 제공한다."""

    def _apply_update_block_state(self, blocked: bool) -> None:
        self.check_update_btn.setEnabled(not blocked)
        self.auto_check_updates_check.setEnabled(not blocked)
        if blocked:
            self.cancel_update_download()
            self.download_update_btn.setVisible(False)
            self.open_release_btn.setVisible(False)
            self.release_notes_btn.setVisible(False)
            self.update_status_label.setText("업데이트가 차단되어 있습니다.")
        elif not (self._update_thread is not None and self._update_thread.isRunning()):
            if self.update_status_label.text() == "업데이트가 차단되어 있습니다.":
                self.update_status_label.setText("GitHub Releases에서 새 버전이 있는지 확인합니다.")

    def check_for_app_updates(self) -> None:
        """GitHub Releases에서 최신 버전을 비동기로 확인한다."""
        if self.block_updates_check.isChecked():
            self.update_status_label.setText("업데이트가 차단되어 있습니다.")
            return
        if self._update_thread is not None and self._update_thread.isRunning():
            return
        if self._update_download_thread is not None and self._update_download_thread.isRunning():
            return
        self.check_update_btn.setEnabled(False)
        self.check_update_btn.setText("확인 중...")
        self.download_update_btn.setVisible(False)
        self.open_release_btn.setVisible(False)
        self.update_status_label.setText("최신 버전을 확인하고 있습니다...")

        self._update_thread = _UpdateCheckThread(self)
        self._update_thread.result_ready.connect(self._on_update_check_finished)
        self._update_thread.start()

    def _on_update_check_finished(self, result: UpdateCheckResult) -> None:
        self.check_update_btn.setEnabled(True)
        self.check_update_btn.setText("업데이트 확인")
        self._latest_update_result = result
        self._latest_release_url = result.release_url or RELEASES_PAGE_URL
        self.update_status_label.setText(result.message)
        has_update = result.status == "update_available"
        self.open_release_btn.setVisible(has_update)
        self.release_notes_btn.setVisible(bool(result.release_notes))
        self.download_update_btn.setVisible(has_update and bool(result.asset_url))

    def _show_release_notes(self) -> None:
        result = self._latest_update_result
        if not result or not result.release_notes:
            return
        version_label = f"v{result.latest_version}" if result.latest_version else "최신 버전"
        QMessageBox.information(
            self,
            f"변경 사항 ({version_label})",
            result.release_notes,
        )

    def start_update_download(self) -> None:
        """감지된 최신 버전 설치 파일을 앱 내에서 다운로드한다."""
        if self.block_updates_check.isChecked():
            self.update_status_label.setText("업데이트가 차단되어 있습니다.")
            return
        result = self._latest_update_result
        if not result or not result.asset_url:
            return
        if self._update_download_thread is not None and self._update_download_thread.isRunning():
            return

        download_dir = default_update_download_dir()
        filename = versioned_download_filename(result.asset_name, result.latest_version)
        dest_path = download_dir / filename

        self.check_update_btn.setEnabled(False)
        self.download_update_btn.setVisible(False)
        self.cancel_update_btn.setVisible(True)
        self.update_progress_bar.setRange(0, 100)
        self.update_progress_bar.setValue(0)
        self.update_progress_bar.setVisible(True)
        self.update_status_label.setText(f"{filename} 다운로드 중...")

        self._update_download_thread = _UpdateDownloadThread(result, dest_path, self)
        self._update_download_thread.progress.connect(self._on_update_download_progress)
        self._update_download_thread.finished_download.connect(self._on_update_download_finished)
        self._update_download_thread.start()

    def cancel_update_download(self) -> None:
        if self._update_download_thread is not None and self._update_download_thread.isRunning():
            self._update_download_thread.cancel()
            self.cancel_update_btn.setEnabled(False)
            self.update_status_label.setText("다운로드 취소 중...")

    def shutdown_update_threads(self, wait_ms: int = 2000) -> None:
        """앱 종료 시 실행 중인 업데이트 확인·다운로드 스레드를 안전하게 정리한다."""
        if self._update_download_thread is not None and self._update_download_thread.isRunning():
            self._update_download_thread.cancel()
            self._update_download_thread.wait(wait_ms)
        if self._update_thread is not None and self._update_thread.isRunning():
            self._update_thread.wait(wait_ms)

    def _on_update_download_progress(self, downloaded: int, total: int) -> None:
        if total > 0:
            self.update_progress_bar.setRange(0, 100)
            pct = min(100, int(downloaded * 100 / total))
            self.update_progress_bar.setValue(pct)
            self.update_status_label.setText(
                f"다운로드 중... {downloaded / (1024 * 1024):.1f}MB / {total / (1024 * 1024):.1f}MB ({pct}%)"
            )
        else:
            self.update_progress_bar.setRange(0, 0)
            self.update_status_label.setText(
                f"다운로드 중... {downloaded / (1024 * 1024):.1f}MB"
            )

    def _on_update_download_finished(self, success: bool, path_or_error: str) -> None:
        self.check_update_btn.setEnabled(True)
        self.cancel_update_btn.setVisible(False)
        self.cancel_update_btn.setEnabled(True)
        self.update_progress_bar.setVisible(False)

        if not success:
            self.update_status_label.setText(f"업데이트 실패: {path_or_error}")
            has_asset = bool(self._latest_update_result and self._latest_update_result.asset_url)
            self.download_update_btn.setVisible(has_asset)
            return

        downloaded_path = Path(path_or_error)
        self.update_status_label.setText(f"다운로드 완료: {downloaded_path.name}")

        if sys.platform == "win32" and is_frozen_app():
            reply = QMessageBox.question(
                self,
                "업데이트 설치",
                f"{downloaded_path.name} 다운로드가 완료되었습니다.\n"
                "지금 앱을 종료하고 새 버전으로 자동 업데이트할까요?",
            )
            if reply == QMessageBox.StandardButton.Yes:
                try:
                    apply_windows_update(downloaded_path)
                    app = QApplication.instance()
                    if app is not None:
                        app.quit()
                except Exception as exc:
                    QMessageBox.warning(self, "업데이트 오류", f"자동 업데이트 실행 실패: {exc}")
        elif sys.platform == "darwin" and downloaded_path.suffix.lower() == ".dmg":
            open_macos_dmg(downloaded_path)
            QMessageBox.information(
                self,
                "업데이트 준비 완료",
                "새 버전 DMG 파일을 열었습니다.\n"
                "앱을 종료한 뒤 CutLoop 아이콘을 Applications 폴더로 드래그해 교체하세요.",
            )
        else:
            QMessageBox.information(
                self,
                "업데이트 다운로드 완료",
                f"파일이 저장되었습니다:\n{downloaded_path}",
            )

    def _open_release_page(self) -> None:
        QDesktopServices.openUrl(QUrl(self._latest_release_url))
