"""CutLoop 메인 윈도우.

사이드바 네비게이션, QStackedWidget 페이지 전환, 다크 테마 적용,
드래그 앤 드롭 및 백그라운드 미디어 처리 작업/이력 연동을 총괄한다.
"""

from dataclasses import dataclass
import os
from pathlib import Path
import time
from typing import Optional
import uuid

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from media_studio.config.settings_manager import SettingsManager
from media_studio.gui.audio_page import AudioPage
from media_studio.gui.batch_convert_dialog import BatchConvertDialog
from media_studio.gui.download_page import DownloadPage
from media_studio.gui.gif_page import GifPage
from media_studio.gui.history_page import HistoryPage
from media_studio.gui.home_page import HomePage
from media_studio.gui.image_page import ImagePage
from media_studio.gui.layout_utils import make_responsive
from media_studio.gui.playlist_dialog import PlaylistDownloadDialog
from media_studio.gui.queue_page import QueuePage
from media_studio.gui.settings_page import SettingsPage
from media_studio.gui.styles import apply_theme, load_svg_icon
from media_studio.gui.url_download_dialog import UrlDownloadDialog
from media_studio.gui.video_page import VideoPage
from media_studio.history.history_manager import HistoryManager
from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.tasks.media_tasks import (
    AudioExtractTask,
    DownloadTask,
    GifCreateTask,
    ImageCaptureTask,
    VideoConvertTask,
)
from media_studio.tasks.task import Task
from media_studio.tasks.task_worker import TaskWorker
from media_studio.utils.notifier import send_desktop_notification
from media_studio.utils.path_utils import ensure_dir
from media_studio.utils.validators import is_chzzk_url, is_playlist_url, is_valid_url, is_youtube_url


@dataclass
class PendingTask:
    """최대 동시 작업 수 제한으로 대기 중인 작업."""

    task: Task
    task_name: str
    task_type: str
    source: str
    page_widget: QWidget
    task_id: str


class MainWindow(QMainWindow):
    """CutLoop 통합 메인 윈도우."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("CutLoop")
        self.resize(1280, 820)
        self.setMinimumSize(820, 560)
        self.setAcceptDrops(True)

        # Core services
        self.settings_manager = SettingsManager()
        self.ffmpeg_manager = FFmpegManager(
            custom_ffmpeg_path=self.settings_manager.get("ffmpeg_path") or None,
            custom_ffprobe_path=self.settings_manager.get("ffprobe_path") or None,
        )
        self.history_manager = HistoryManager()
        self.active_workers: dict[str, TaskWorker] = {}
        self._pending_tasks: dict[str, PendingTask] = {}
        self._task_meta: dict[str, dict] = {}
        self._open_dialogs = []

        self._init_ui()
        self._apply_initial_theme()
        self._load_saved_history()
        self.statusBar().showMessage("준비됨")
        self._schedule_auto_update_check()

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
        if hasattr(self, "settings_page"):
            self.settings_page._on_update_check_finished(result)
        box, go_btn, skip_btn = self._build_update_dialog(result)
        box.exec()
        clicked = box.clickedButton()
        if clicked is go_btn:
            self.navigate_to_page("settings")
        elif clicked is skip_btn and latest:
            self.settings_manager.update({"skipped_update_version": latest})

    def _init_ui(self) -> None:
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QHBoxLayout(central_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # 1. 접이식 사이드바 (기본: 아이콘만 보이는 접힌 상태)
        self.sidebar = QFrame()
        self.sidebar.setObjectName("sidebarWidget")
        self._sidebar_collapsed: bool = True
        sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout.setContentsMargins(0, 10, 0, 14)
        sidebar_layout.setSpacing(4)

        header_widget = QWidget()
        header_widget.setObjectName("sidebarHeader")
        header_row = QHBoxLayout(header_widget)
        header_row.setContentsMargins(10, 4, 10, 8)
        header_row.setSpacing(6)

        self._logo_container = QWidget()
        logo_col = QVBoxLayout(self._logo_container)
        logo_col.setContentsMargins(4, 0, 0, 0)
        logo_col.setSpacing(1)
        logo_label = QLabel("CutLoop")
        logo_label.setObjectName("appLogoTitle")
        subtitle_label = QLabel("미디어 도구")
        subtitle_label.setObjectName("appSubtitle")
        logo_col.addWidget(logo_label)
        logo_col.addWidget(subtitle_label)
        header_row.addWidget(self._logo_container, stretch=1)

        self.sidebar_toggle_btn = QPushButton("")
        self.sidebar_toggle_btn.setObjectName("sidebarToggleBtn")
        self.sidebar_toggle_btn.setFixedSize(36, 34)
        self.sidebar_toggle_btn.setIconSize(self.sidebar_toggle_btn.iconSize().__class__(18, 18))
        self.sidebar_toggle_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.sidebar_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sidebar_toggle_btn.setToolTip("사이드바 펼치기")
        self.sidebar_toggle_btn.clicked.connect(self.toggle_sidebar)
        header_row.addWidget(self.sidebar_toggle_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        sidebar_layout.addWidget(header_widget)

        # Navigation Buttons Group
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)

        self.nav_buttons: dict[str, QPushButton] = {}
        self._nav_icon_names: dict[str, str] = {}
        self._nav_labels: dict[str, str] = {}
        nav_items = [
            ("home", "홈", "nav_home"),
            ("download", "다운로드", "nav_download"),
            ("video", "동영상", "nav_video"),
            ("audio", "오디오", "nav_audio"),
            ("gif", "GIF", "nav_gif"),
            ("image", "이미지", "nav_image"),
            ("queue", "대기열", "nav_queue"),
            ("history", "기록", "nav_history"),
            ("settings", "설정", "nav_settings"),
        ]

        for idx, (page_id, label_text, icon_name) in enumerate(nav_items):
            btn = QPushButton(f"  {label_text}")
            btn.setObjectName("sidebarNavButton")
            btn.setToolTip(label_text)
            btn.setCheckable(True)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setIconSize(btn.iconSize().__class__(18, 18))
            if idx == 0:
                btn.setChecked(True)
            self.nav_group.addButton(btn, idx)
            self.nav_buttons[page_id] = btn
            self._nav_icon_names[page_id] = icon_name
            self._nav_labels[page_id] = label_text
            sidebar_layout.addWidget(btn)

            if page_id == "history":
                sidebar_layout.addStretch()

        self.nav_group.idClicked.connect(self._on_nav_button_clicked)
        self.set_sidebar_collapsed(True)
        main_layout.addWidget(self.sidebar)

        # 2. 메인 스택 위젯
        self.stack = QStackedWidget()
        self.home_page = HomePage()
        self.download_page = DownloadPage()
        self.video_page = VideoPage(
            settings_manager=self.settings_manager,
            ffmpeg_manager=self.ffmpeg_manager,
        )
        self.audio_page = AudioPage(
            settings_manager=self.settings_manager,
            ffmpeg_manager=self.ffmpeg_manager,
        )
        self.gif_page = GifPage(
            settings_manager=self.settings_manager,
            ffmpeg_manager=self.ffmpeg_manager,
        )
        self.image_page = ImagePage(
            settings_manager=self.settings_manager,
            ffmpeg_manager=self.ffmpeg_manager,
        )
        self.queue_page = QueuePage()
        self.history_page = HistoryPage()
        self.settings_page = SettingsPage(
            settings_manager=self.settings_manager,
            ffmpeg_manager=self.ffmpeg_manager,
        )

        self.pages = [
            self.home_page,
            self.download_page,
            self.video_page,
            self.audio_page,
            self.gif_page,
            self.image_page,
            self.queue_page,
            self.history_page,
            self.settings_page,
        ]

        for page in self.pages:
            # 콤보박스가 긴 항목 텍스트로 창 최소 폭을 강제하지 않도록 보정
            make_responsive(page)
            self.stack.addWidget(page)

        # 클립보드 URL 자동 감지 상태
        self._clipboard_url: str = ""
        self._clipboard_platform: str = "youtube"
        self._handled_clipboard_urls: set[str] = set()

        # 오른쪽 영역: 클립보드 감지 배너 + 메인 스택 위젯
        content_col = QVBoxLayout()
        content_col.setContentsMargins(0, 0, 0, 0)
        content_col.setSpacing(0)

        self.clipboard_banner = QFrame()
        self.clipboard_banner.setObjectName("clipboardBanner")
        banner_layout = QHBoxLayout(self.clipboard_banner)
        banner_layout.setContentsMargins(16, 8, 14, 8)
        banner_layout.setSpacing(10)

        self.clipboard_banner_label = QLabel("")
        self.clipboard_banner_label.setObjectName("clipboardBannerLabel")
        self.clipboard_banner_label.setWordWrap(True)
        banner_layout.addWidget(self.clipboard_banner_label, stretch=1)

        self.clipboard_download_btn = QPushButton("바로 다운로드")
        self.clipboard_download_btn.setProperty("primary", True)
        self.clipboard_download_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clipboard_download_btn.clicked.connect(self._on_clipboard_download_clicked)
        banner_layout.addWidget(self.clipboard_download_btn)

        self.clipboard_dismiss_btn = QPushButton("닫기")
        self.clipboard_dismiss_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clipboard_dismiss_btn.clicked.connect(self._dismiss_clipboard_banner)
        banner_layout.addWidget(self.clipboard_dismiss_btn)

        self.clipboard_banner.setVisible(False)
        content_col.addWidget(self.clipboard_banner)

        content_col.addWidget(self.stack, stretch=1)
        main_layout.addLayout(content_col, stretch=1)
        self.stack.currentChanged.connect(self._update_status_and_icons)

        self._wire_signals()
        self._init_clipboard_watcher()

    def _refresh_nav_icons(self, theme: str) -> None:
        is_light = str(theme).lower() == "light"
        inactive_color = "#6e6e73" if is_light else "#98989d"
        active_color = "#0071e3" if is_light else "#409cff"
        for page_id, btn in self.nav_buttons.items():
            icon_name = self._nav_icon_names.get(page_id)
            if icon_name:
                color = active_color if btn.isChecked() else inactive_color
                btn.setIcon(load_svg_icon(icon_name, color=color, size=17))
        if hasattr(self, "sidebar_toggle_btn"):
            self.sidebar_toggle_btn.setIcon(load_svg_icon("nav_sidebar", color=inactive_color, size=18))
        if hasattr(self.home_page, "apply_icon_theme"):
            self.home_page.apply_icon_theme(theme)

    def toggle_sidebar(self) -> None:
        """사이드바 접기/펼치기를 전환한다."""
        self.set_sidebar_collapsed(not self._sidebar_collapsed)

    def set_sidebar_collapsed(self, collapsed: bool) -> None:
        """사이드바를 아이콘 전용(접힘) 또는 텍스트 포함(펼침) 상태로 설정한다."""
        self._sidebar_collapsed = bool(collapsed)
        self.sidebar.setFixedWidth(60 if self._sidebar_collapsed else 176)
        self._logo_container.setVisible(not self._sidebar_collapsed)
        self.sidebar_toggle_btn.setToolTip("사이드바 펼치기" if self._sidebar_collapsed else "사이드바 접기")

        for page_id, btn in self.nav_buttons.items():
            label = self._nav_labels.get(page_id, "")
            btn.setText("" if self._sidebar_collapsed else f"  {label}")
            btn.setProperty("collapsed", "true" if self._sidebar_collapsed else "false")
            style = btn.style()
            style.unpolish(btn)
            style.polish(btn)

    def _update_status_and_icons(self, index: int) -> None:
        btn = self.nav_group.button(index)
        if btn:
            label = btn.toolTip() or btn.text().strip()
            self.statusBar().showMessage(label)
        else:
            self.statusBar().showMessage("준비됨")
        self._refresh_nav_icons(self.settings_manager.get("theme", "dark"))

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

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self._check_clipboard_url()
        super().changeEvent(event)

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

    def _wire_signals(self) -> None:
        self.home_page.navigate_requested.connect(self.navigate_to_page)
        self.download_page.platform_url_submitted.connect(self._handle_platform_url_submitted)
        self.download_page.batch_urls_submitted.connect(self._enqueue_batch_downloads)
        self.download_page.settings_requested.connect(lambda: self.navigate_to_page("settings"))
        self.home_page.local_file_opened.connect(self.load_local_media)
        self.home_page.local_files_opened.connect(self.open_batch_convert_dialog)
        self.home_page.batch_requested.connect(self.open_batch_convert_dialog)

        self.settings_page.settings_updated.connect(self._on_settings_updated)

        # Worker tasks
        self.video_page.convert_requested.connect(self._start_video_task)
        self.audio_page.convert_requested.connect(self._start_audio_task)
        self.gif_page.convert_requested.connect(self._start_gif_task)
        self.image_page.capture_requested.connect(self._start_image_task)

        self.history_page.clear_all_requested.connect(self.history_manager.clear)
        self.history_page.remove_entry_requested.connect(self.history_manager.remove)

        # Queue cancellation & retry
        self.queue_page.cancel_task_requested.connect(self._cancel_task)
        self.queue_page.cancel_all_requested.connect(self._cancel_all_tasks)
        self.queue_page.retry_task_requested.connect(self._retry_task)
        self.queue_page.retry_all_failed_requested.connect(self._retry_all_failed_tasks)

    def _apply_initial_theme(self) -> None:
        theme = self.settings_manager.get("theme", "dark")
        apply_theme(self, theme)
        self._refresh_nav_icons(theme)

    def _on_settings_updated(self, settings: dict) -> None:
        theme = settings.get("theme", "dark")
        apply_theme(self, theme)
        self._refresh_nav_icons(theme)

        merged = self.settings_manager.get_all()
        merged.update(settings or {})
        for page in (self.video_page, self.audio_page, self.gif_page, self.image_page):
            apply = getattr(page, "apply_settings", None)
            if callable(apply):
                apply(merged)

        # 최대 동시 작업 수가 늘어났다면 대기 중인 작업을 바로 시작한다.
        self._dispatch_pending_tasks()

    def _load_saved_history(self) -> None:
        for item in self.history_manager.get_all():
            size_mb = f"{item.file_size_bytes / (1024 * 1024):.2f} MB" if item.file_size_bytes > 0 else "-"
            self.history_page.add_history_entry(
                date_str=item.timestamp,
                title=item.title,
                task_type=item.task_type,
                output_path=item.output_path,
                size_str=size_mb,
                entry_id=item.id,
                prepend=False,
            )

    def _on_nav_button_clicked(self, index: int) -> None:
        self.stack.setCurrentIndex(index)

    def navigate_to_page(self, page_id: str) -> None:
        page_map = {
            "home": 0,
            "download": 1,
            "video": 2,
            "audio": 3,
            "gif": 4,
            "image": 5,
            "queue": 6,
            "history": 7,
            "settings": 8,
        }
        if page_id in page_map:
            idx = page_map[page_id]
            self.stack.setCurrentIndex(idx)
            btn = self.nav_group.button(idx)
            if btn:
                btn.setChecked(True)

    def _handle_url_submitted(self, url: str, target_tab: str) -> None:
        platform = "chzzk" if is_chzzk_url(url) else "youtube"
        self.open_url_download_dialog(url, target_tab, platform=platform)

    def _handle_platform_url_submitted(self, url: str, target_tab: str, platform: str) -> None:
        self.open_url_download_dialog(url, target_tab, platform=platform)

    def _get_chzzk_cookies(self) -> Optional[dict[str, str]]:
        nid_aut = str(self.settings_manager.get("chzzk_nid_aut", "")).strip()
        nid_ses = str(self.settings_manager.get("chzzk_nid_ses", "")).strip()
        cookies: dict[str, str] = {}
        if nid_aut:
            cookies["NID_AUT"] = nid_aut
        if nid_ses:
            cookies["NID_SES"] = nid_ses
        return cookies or None

    def open_url_download_dialog(self, url: str, target_tab: str = "video", platform: str = "youtube") -> None:
        """YouTube 또는 치지직 영상 다운로드 팝업을 열고 다운로드 완료 시 페이지로 연동한다."""
        selected_platform = (platform or "youtube").lower()
        clean_url = url.strip()
        if not clean_url:
            from PySide6.QtWidgets import QInputDialog
            if selected_platform == "chzzk":
                title, prompt = "치지직 URL 입력", "다운로드할 치지직 VOD/클립 URL을 입력하세요:"
            else:
                title, prompt = "YouTube URL 입력", "다운로드할 YouTube 영상/재생목록 URL을 입력하세요:"
            text, ok = QInputDialog.getText(self, title, prompt)
            if not ok or not text.strip():
                return
            clean_url = text.strip()

        if not is_valid_url(clean_url):
            QMessageBox.warning(
                self, "URL 오류", "올바른 동영상 URL 형식(http:// 또는 https://)을 입력해주세요."
            )
            return

        if selected_platform == "chzzk" and not is_chzzk_url(clean_url):
            QMessageBox.warning(
                self,
                "치지직 URL 오류",
                "치지직 다시보기(VOD) 또는 클립 주소를 입력해주세요.\n"
                "예: https://chzzk.naver.com/video/12345\n"
                "예: https://chzzk.naver.com/clips/AbCdEf",
            )
            return

        out_dir = ensure_dir(self.settings_manager.get_output_directory())
        if selected_platform != "chzzk" and is_playlist_url(clean_url):
            dialog = PlaylistDownloadDialog(
                url=clean_url,
                output_dir=str(out_dir),
                parent=self,
                ffmpeg_manager=self.ffmpeg_manager,
                default_quality=str(self.settings_manager.get("download_quality", "best")),
                audio_format=str(self.settings_manager.get("default_audio_format", "mp3")),
            )
            dialog.queue_requested.connect(self._enqueue_playlist_downloads)
            self._open_dialogs.append(dialog)
            dialog.finished.connect(
                lambda _result, d=dialog: self._open_dialogs.remove(d) if d in self._open_dialogs else None
            )
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()
            return

        dialog = UrlDownloadDialog(
            url=clean_url,
            output_dir=str(out_dir),
            parent=self,
            ffmpeg_manager=self.ffmpeg_manager,
            default_quality=str(self.settings_manager.get("download_quality", "best")),
            audio_format=str(self.settings_manager.get("default_audio_format", "mp3")),
            platform=selected_platform,
            chzzk_cookies=self._get_chzzk_cookies() if selected_platform == "chzzk" else None,
        )
        dialog.download_completed.connect(
            lambda file_path, tab=target_tab: self._on_url_download_completed(file_path, tab)
        )
        dialog.queue_requested.connect(self._enqueue_url_download)
        self._open_dialogs.append(dialog)
        dialog.finished.connect(lambda _result, d=dialog: self._open_dialogs.remove(d) if d in self._open_dialogs else None)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _enqueue_url_download(self, download_settings: dict) -> str:
        task = DownloadTask(download_settings, ffmpeg_manager=self.ffmpeg_manager)
        name = download_settings.get("title") or download_settings.get("url")
        task_id = self._execute_task(task, str(name), "download", download_settings["url"], self.queue_page)
        if not hasattr(self, "_retryable_downloads"):
            self._retryable_downloads = {}
        self._retryable_downloads[task_id] = dict(download_settings)
        self.navigate_to_page("queue")
        return task_id

    def _enqueue_playlist_downloads(self, payloads: list[dict]) -> list[str]:
        task_ids: list[str] = []
        if not hasattr(self, "_retryable_downloads"):
            self._retryable_downloads = {}
        for payload in payloads:
            task = DownloadTask(payload, ffmpeg_manager=self.ffmpeg_manager)
            name = payload.get("title") or payload.get("url")
            task_id = self._execute_task(task, str(name), "download", payload["url"], self.queue_page)
            self._retryable_downloads[task_id] = dict(payload)
            task_ids.append(task_id)
        if task_ids:
            self.navigate_to_page("queue")
        return task_ids

    def _enqueue_batch_downloads(self, items: list[dict]) -> list[str]:
        """여러 YouTube/치지직 URL을 대기열에 일괄 추가한다."""
        if not items:
            return []
        if not hasattr(self, "_retryable_downloads"):
            self._retryable_downloads = {}

        out_dir = str(ensure_dir(self.settings_manager.get_output_directory()))
        audio_format = str(self.settings_manager.get("default_audio_format", "mp3"))
        chzzk_cookies = self._get_chzzk_cookies()

        task_ids: list[str] = []
        for item in items:
            url = str(item.get("url", "")).strip()
            if not url:
                continue
            platform = str(item.get("platform") or ("chzzk" if is_chzzk_url(url) else "youtube")).lower()
            mode = str(item.get("mode", "video"))
            quality = str(item.get("quality", "best"))
            payload = {
                "url": url,
                "output_dir": out_dir,
                "platform": platform,
                "quality": quality,
                "mode": mode,
                "audio_only": mode == "audio",
                "audio_format": audio_format,
                "title": url,
            }
            if platform == "chzzk" and chzzk_cookies:
                payload["chzzk_cookies"] = chzzk_cookies
            task = DownloadTask(payload, ffmpeg_manager=self.ffmpeg_manager)
            task_id = self._execute_task(task, url, "download", url, self.queue_page)
            self._retryable_downloads[task_id] = dict(payload)
            task_ids.append(task_id)

        if task_ids:
            self.navigate_to_page("queue")
        return task_ids

    def _retry_task(self, task_id: str) -> Optional[str]:
        """실패하거나 취소된 다운로드 작업을 다시 대기열에 추가한다."""
        retry_map = getattr(self, "_retryable_downloads", {})
        payload = retry_map.get(task_id)
        if not payload:
            QMessageBox.information(self, "재시도 불가", "이 작업은 재시도 정보가 저장되어 있지 않습니다.")
            return None
        task = DownloadTask(dict(payload), ffmpeg_manager=self.ffmpeg_manager)
        name = payload.get("title") or payload.get("url")
        new_id = self._execute_task(task, str(name), "download", payload["url"], self.queue_page)
        retry_map[new_id] = dict(payload)
        return new_id

    def _retry_all_failed_tasks(self) -> list[str]:
        """대기열에서 실패/취소된 재시도 가능 다운로드 작업을 모두 다시 실행한다."""
        table = self.queue_page.table
        retry_ids: list[str] = []
        for row in range(table.rowCount()):
            status_item = table.item(row, 3)
            name_item = table.item(row, 0)
            if not status_item or not name_item:
                continue
            if status_item.text() in ["FAILED", "CANCELLED", "실패", "취소됨"]:
                tid = name_item.data(Qt.ItemDataRole.UserRole)
                if tid and tid in getattr(self, "_retryable_downloads", {}):
                    retry_ids.append(tid)
        new_ids: list[str] = []
        for tid in retry_ids:
            new_id = self._retry_task(tid)
            if new_id:
                new_ids.append(new_id)
        return new_ids

    def open_batch_convert_dialog(self, files: Optional[list[str]] = None) -> None:
        out_dir = ensure_dir(self.settings_manager.get_output_directory())
        dialog = BatchConvertDialog(
            files=files or [],
            output_dir=str(out_dir),
            parent=self,
        )
        dialog.queue_requested.connect(self._enqueue_batch_tasks)
        self._open_dialogs.append(dialog)
        dialog.finished.connect(
            lambda _result, d=dialog: self._open_dialogs.remove(d) if d in self._open_dialogs else None
        )
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _enqueue_batch_tasks(self, items: list[dict]) -> list[str]:
        task_ids: list[str] = []
        for item in items:
            task_type = item.get("task_type", "video")
            settings = item.get("settings", {})
            if task_type == "audio":
                task: Task = AudioExtractTask(settings, ffmpeg_manager=self.ffmpeg_manager)
            elif task_type == "gif":
                task = GifCreateTask(settings, ffmpeg_manager=self.ffmpeg_manager)
            else:
                video_settings = dict(settings)
                video_settings.setdefault(
                    "hardware_acceleration",
                    str(self.settings_manager.get("hardware_acceleration", "auto")),
                )
                task = VideoConvertTask(video_settings, ffmpeg_manager=self.ffmpeg_manager)
            task_ids.append(
                self._execute_task(
                    task,
                    str(item.get("name") or Path(settings.get("output_path", "")).name),
                    task_type,
                    str(item.get("source") or settings.get("input_path", "")),
                    self.queue_page,
                )
            )
        if task_ids:
            self.navigate_to_page("queue")
        return task_ids

    def _on_url_download_completed(self, file_path: str, target_tab: str) -> None:
        """다운로드 완료 시 타겟 페이지로 전환 및 미디어 로드."""
        self.load_local_media(file_path, target_page=target_tab)

        p = Path(file_path)
        file_size = p.stat().st_size if p.exists() else 0
        item = self.history_manager.add_entry(
            title=p.stem,
            task_type="download",
            output_path=file_path,
            file_size_bytes=file_size,
            status="success",
        )
        size_mb = f"{file_size / (1024 * 1024):.2f} MB" if file_size > 0 else "-"
        self.history_page.add_history_entry(
            date_str=item.timestamp,
            title=item.title,
            task_type=item.task_type,
            output_path=item.output_path,
            size_str=size_mb,
            entry_id=item.id,
        )
        self._notify_desktop("CutLoop 다운로드 완료", f"{p.name} 다운로드가 완료되었습니다.")

    def _notify_desktop(self, title: str, message: str) -> bool:
        """설정이 켜져 있을 때만 OS 데스크톱 알림을 보낸다."""
        if not self.settings_manager.get("enable_notifications", True):
            return False
        return send_desktop_notification(title, message)

    def load_local_media(self, file_path: str, target_page: Optional[str] = None) -> None:
        if not target_page:
            current_widget = self.stack.currentWidget()
            if current_widget is self.audio_page:
                target_page = "audio"
            elif current_widget is self.gif_page:
                target_page = "gif"
            elif current_widget is self.image_page:
                target_page = "image"
            else:
                target_page = "video"

        self.navigate_to_page(target_page)

        if target_page == "video":
            self.video_page.load_media(file_path)
        elif target_page == "audio":
            self.audio_page.load_media(file_path)
        elif target_page == "gif":
            self.gif_page.load_media(file_path)
        elif target_page == "image":
            self.image_page.load_media(file_path)

    # Task Execution Management
    def _effective_max_concurrent(self) -> int:
        """설정에 저장된 최대 동시 작업 수 (최소 1)."""
        try:
            value = int(self.settings_manager.get("max_concurrent_tasks", 1))
        except (TypeError, ValueError):
            value = 1
        return max(1, value)

    def _execute_task(
        self,
        task: Task,
        task_name: str,
        task_type: str,
        source: str,
        page_widget: QWidget,
    ) -> str:
        task_id = uuid.uuid4().hex[:8]

        # Check if source is online URL
        is_url = source.startswith("http://") or source.startswith("https://")
        if is_url and not isinstance(task, DownloadTask):
            # Wrap as DownloadTask if downloading
            out_dir = ensure_dir(self.settings_manager.get_output_directory())
            task = DownloadTask(
                {
                    "url": source,
                    "output_dir": str(out_dir),
                    "audio_only": (task_type == "audio"),
                    "quality": str(self.settings_manager.get("download_quality", "best")),
                    "format": str(self.settings_manager.get("default_audio_format", "mp3")),
                },
                ffmpeg_manager=self.ffmpeg_manager,
            )

        self._task_meta[task_id] = {
            "name": task_name,
            "task_type": task_type,
            "source": source,
        }

        pending = PendingTask(
            task=task,
            task_name=task_name,
            task_type=task_type,
            source=source,
            page_widget=page_widget,
            task_id=task_id,
        )

        if len(self.active_workers) < self._effective_max_concurrent():
            self._start_pending_task(pending)
        else:
            self._pending_tasks[task_id] = pending
            self.queue_page.add_or_update_task(
                task_id=task_id,
                name=task_name,
                task_type=task_type,
                source=source,
                status="PENDING",
                progress=0,
            )
            if hasattr(page_widget, "progress_bar"):
                page_widget.progress_bar.setValue(0)
                page_widget.progress_bar.setVisible(False)
            if hasattr(page_widget, "status_label"):
                page_widget.status_label.setText(f"대기 중: {task_name}")

        return task_id

    def _start_pending_task(self, pending: PendingTask) -> None:
        """대기 작업을 실제 워커로 시작한다."""
        task_id = pending.task_id
        self._pending_tasks.pop(task_id, None)

        self.queue_page.add_or_update_task(
            task_id=task_id,
            name=pending.task_name,
            task_type=pending.task_type,
            source=pending.source,
            status="RUNNING",
            progress=10,
        )

        page_widget = pending.page_widget
        if hasattr(page_widget, "progress_bar"):
            page_widget.progress_bar.setValue(10)
            page_widget.progress_bar.setVisible(True)
        if hasattr(page_widget, "status_label"):
            page_widget.status_label.setText(f"변환 작업 진행 중: {pending.task_name}")

        worker = TaskWorker(pending.task)
        self.active_workers[task_id] = worker

        worker.progress.connect(
            lambda pct, tid=task_id, pw=page_widget: self._on_task_progress(tid, pct, pw)
        )
        worker.finished_success.connect(
            lambda t, tid=task_id, n=pending.task_name, tp=pending.task_type, pw=page_widget: self._on_task_success(tid, n, tp, t, pw)
        )
        worker.finished_failed.connect(
            lambda err, tid=task_id, n=pending.task_name, pw=page_widget: self._on_task_failed(tid, n, err, pw)
        )
        worker.finished_cancelled.connect(
            lambda tid=task_id, n=pending.task_name, pw=page_widget: self._on_task_cancelled(tid, n, pw)
        )

        worker.start()

    def _dispatch_pending_tasks(self) -> None:
        """설정된 최대 동시 작업 수까지 대기 작업을 시작한다."""
        while self._pending_tasks and len(self.active_workers) < self._effective_max_concurrent():
            task_id = next(iter(self._pending_tasks))
            pending = self._pending_tasks.pop(task_id)
            self._start_pending_task(pending)

    def _on_task_progress(self, task_id: str, percent: int, page_widget: QWidget) -> None:
        """진행률 갱신 (작업 대기열 행 및 페이지 진행률 바)."""
        meta = self._task_meta.get(task_id, {})
        self.queue_page.add_or_update_task(
            task_id=task_id,
            name=meta.get("name", ""),
            task_type=meta.get("task_type", ""),
            source=meta.get("source", ""),
            status="RUNNING",
            progress=percent,
        )
        if hasattr(page_widget, "progress_bar"):
            page_widget.progress_bar.setValue(percent)
            page_widget.progress_bar.setVisible(True)
        if hasattr(page_widget, "status_label"):
            page_widget.status_label.setText(f"진행 중... {percent}%")

    def _on_task_success(self, task_id: str, name: str, task_type: str, task, page_widget: QWidget) -> None:
        meta = self._task_meta.get(task_id, {})
        self.queue_page.add_or_update_task(
            task_id=task_id,
            name=name,
            task_type=task_type,
            source=meta.get("source", ""),
            status="COMPLETED",
            progress=100,
        )

        out_path = getattr(task, "output_path", "") or ""
        if hasattr(page_widget, "set_completed_output") and out_path:
            page_widget.set_completed_output(out_path)
        p = Path(out_path)
        file_size = p.stat().st_size if p.exists() and p.is_file() else 0

        # Save to history
        item = self.history_manager.add_entry(
            title=name,
            task_type=task_type,
            output_path=out_path,
            file_size_bytes=file_size,
            status="success",
        )
        size_mb = f"{file_size / (1024 * 1024):.2f} MB" if file_size > 0 else "-"
        self.history_page.add_history_entry(
            date_str=item.timestamp,
            title=item.title,
            task_type=item.task_type,
            output_path=item.output_path,
            size_str=size_mb,
            entry_id=item.id,
        )

        if hasattr(page_widget, "progress_bar"):
            page_widget.progress_bar.setValue(100)
            page_widget.progress_bar.setVisible(False)
        if hasattr(page_widget, "status_label"):
            done_text = f"✔ 완료: {p.name if p else '성공'}"
            if task_type == "gif":
                result = getattr(task, "result", None)
                parts = []
                if getattr(result, "fps", None):
                    parts.append(f"실제 {result.fps:.1f} FPS")
                if file_size > 0:
                    parts.append(f"{file_size / (1024 * 1024):.2f} MB")
                orig = getattr(result, "original_size_bytes", None)
                if orig and file_size and orig > file_size:
                    parts.append(f"-{(1 - file_size / orig) * 100:.0f}% 최적화")
                if getattr(result, "gifsicle_used", False):
                    parts.append("gifsicle")
                if parts:
                    done_text += f" ({', '.join(parts)})"
            page_widget.status_label.setText(done_text)

        worker = self.active_workers.pop(task_id, None)
        if worker is not None:
            worker.deleteLater()
        self._task_meta.pop(task_id, None)
        if hasattr(self, "_retryable_downloads"):
            self._retryable_downloads.pop(task_id, None)
        self._notify_desktop("CutLoop 작업 완료", f"{p.name if p else name} 저장이 완료되었습니다.")
        self._dispatch_pending_tasks()

    def _on_task_failed(self, task_id: str, name: str, error_msg: str, page_widget: QWidget) -> None:
        meta = self._task_meta.get(task_id, {})
        self.queue_page.add_or_update_task(
            task_id=task_id,
            name=name,
            task_type=meta.get("task_type", ""),
            source=meta.get("source", ""),
            status="FAILED",
            progress=0,
        )
        if hasattr(page_widget, "progress_bar"):
            page_widget.progress_bar.setValue(0)
            page_widget.progress_bar.setVisible(False)
        if hasattr(page_widget, "status_label"):
            page_widget.status_label.setText(f"✖ 실패: {error_msg[:120]}")

        worker = self.active_workers.pop(task_id, None)
        if worker is not None:
            worker.deleteLater()
        self._task_meta.pop(task_id, None)
        self._notify_desktop("CutLoop 작업 실패", f"{name}: {error_msg[:80]}")
        self._dispatch_pending_tasks()

    def _on_task_cancelled(self, task_id: str, name: str, page_widget: QWidget) -> None:
        meta = self._task_meta.get(task_id, {})
        self.queue_page.add_or_update_task(
            task_id=task_id,
            name=name,
            task_type=meta.get("task_type", ""),
            source=meta.get("source", ""),
            status="CANCELLED",
            progress=0,
        )
        if hasattr(page_widget, "progress_bar"):
            page_widget.progress_bar.setValue(0)
            page_widget.progress_bar.setVisible(False)
        if hasattr(page_widget, "status_label"):
            page_widget.status_label.setText("작업이 취소되었습니다.")

        worker = self.active_workers.pop(task_id, None)
        if worker is not None:
            worker.deleteLater()
        self._task_meta.pop(task_id, None)
        self._dispatch_pending_tasks()

    def closeEvent(self, event) -> None:
        self._pending_tasks.clear()
        auto_thread = getattr(self, "_auto_update_thread", None)
        if auto_thread is not None and auto_thread.isRunning():
            auto_thread.wait(1500)
        if hasattr(self, "settings_page") and hasattr(self.settings_page, "shutdown_update_threads"):
            self.settings_page.shutdown_update_threads()
        for worker in list(self.active_workers.values()):
            worker.cancel()
        for worker in list(self.active_workers.values()):
            if worker.isRunning():
                worker.wait(5000)
        super().closeEvent(event)

    def _start_video_task(self, settings: dict) -> None:
        name = Path(settings["output_path"]).name
        if settings.get("type") == "audio":
            task = AudioExtractTask(settings, ffmpeg_manager=self.ffmpeg_manager)
            self._execute_task(task, name, "audio", settings["input_path"], self.video_page)
        else:
            video_settings = dict(settings)
            video_settings.setdefault(
                "hardware_acceleration",
                str(self.settings_manager.get("hardware_acceleration", "auto")),
            )
            task = VideoConvertTask(video_settings, ffmpeg_manager=self.ffmpeg_manager)
            self._execute_task(task, name, "video", settings["input_path"], self.video_page)

    def _start_audio_task(self, settings: dict) -> None:
        task = AudioExtractTask(settings, ffmpeg_manager=self.ffmpeg_manager)
        name = Path(settings["output_path"]).name
        self._execute_task(task, name, "audio", settings["input_path"], self.audio_page)

    def _start_gif_task(self, settings: dict) -> None:
        task = GifCreateTask(settings, ffmpeg_manager=self.ffmpeg_manager)
        name = Path(settings["output_path"]).name
        self._execute_task(task, name, "gif", settings["input_path"], self.gif_page)

    def _start_image_task(self, settings: dict) -> None:
        task = ImageCaptureTask(settings, ffmpeg_manager=self.ffmpeg_manager)
        name = Path(settings["output_path"]).name
        self._execute_task(task, name, "image", settings["input_path"], self.image_page)

    def _cancel_task(self, task_id: str) -> None:
        pending = self._pending_tasks.pop(task_id, None)
        if pending is not None:
            self._task_meta.pop(task_id, None)
            self.queue_page.add_or_update_task(
                task_id=task_id,
                name=pending.task_name,
                task_type=pending.task_type,
                source=pending.source,
                status="CANCELLED",
                progress=0,
            )
            if hasattr(pending.page_widget, "progress_bar"):
                pending.page_widget.progress_bar.setValue(0)
                pending.page_widget.progress_bar.setVisible(False)
            if hasattr(pending.page_widget, "status_label"):
                pending.page_widget.status_label.setText("작업이 취소되었습니다.")
            return

        worker = self.active_workers.get(task_id)
        if worker:
            worker.cancel()

    def _cancel_all_tasks(self) -> None:
        for task_id in list(self._pending_tasks):
            self._cancel_task(task_id)
        for worker in list(self.active_workers.values()):
            worker.cancel()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            urls = event.mimeData().urls()
            if any(url.isLocalFile() for url in urls):
                event.acceptProposedAction()
                return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        local_files = [
            url.toLocalFile()
            for url in event.mimeData().urls()
            if url.isLocalFile()
        ]
        if not local_files:
            event.ignore()
            return
        if len(local_files) == 1:
            self.load_local_media(local_files[0])
        else:
            self.open_batch_convert_dialog(local_files)
        event.acceptProposedAction()
