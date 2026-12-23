"""유튜브 및 온라인 영상 정보 조회 및 다운로드 다이얼로그 (UrlDownloadDialog).

URL로부터 썸네일, 제목, 채널, 길이, 화질 목록을 비동기 조회하여 표시하고,
사용자가 선택한 화질로 영상을 다운로드한 뒤 완료 시 로컬 미디어로 연결한다.
"""

from pathlib import Path
from typing import Optional
import urllib.request
import warnings

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from media_studio.downloaders.chzzk_downloader import ChzzkDownloader
from media_studio.downloaders.yt_dlp_downloader import OnlineVideoInfo, YtDlpDownloader
from media_studio.gui.layout_utils import make_responsive
from media_studio.gui.preview_panel import format_time
from media_studio.processors.ffmpeg_manager import FFmpegManager
from media_studio.utils.validators import is_valid_url, sanitize_filename


class InfoFetchWorker(QThread):
    """영상 메타데이터 비동기 조회 워커."""

    info_ready = Signal(object, bytes)  # (OnlineVideoInfo, thumbnail_bytes)
    error_occurred = Signal(str)

    def __init__(self, downloader: YtDlpDownloader, url: str, parent: Optional[object] = None) -> None:
        super().__init__(parent)
        self.downloader = downloader
        self.url = url
        self._is_cancelled = False

    def cancel(self) -> None:
        """협력적 취소 요청. 취소 후에는 어떤 시그널도 emit하지 않는다."""
        self._is_cancelled = True

    def run(self) -> None:
        if self._is_cancelled:
            return
        try:
            info = self.downloader.extract_info(self.url)
            thumb_bytes = b""
            if info.thumbnail and not self._is_cancelled:
                try:
                    req = urllib.request.Request(
                        info.thumbnail,
                        headers={"User-Agent": "Mozilla/5.0"},
                    )
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        thumb_bytes = resp.read()
                except Exception:
                    thumb_bytes = b""
            if not self._is_cancelled:
                self.info_ready.emit(info, thumb_bytes)
        except Exception as e:
            if not self._is_cancelled:
                self.error_occurred.emit(str(e))


class DownloadWorker(QThread):
    """비동기 영상/오디오 다운로드 워커."""

    progress_updated = Signal(dict)
    download_finished = Signal(str)  # output_path
    download_failed = Signal(str)

    def __init__(
        self,
        downloader: YtDlpDownloader,
        url: str,
        quality: str,
        is_audio_only: bool,
        output_template: Optional[str] = None,
        audio_format: str = "mp3",
        download_subtitles: bool = False,
        parent: Optional[object] = None,
    ) -> None:
        super().__init__(parent)
        self.downloader = downloader
        self.url = url
        self.quality = quality
        self.is_audio_only = is_audio_only
        self.output_template = output_template
        self.audio_format = audio_format
        self.download_subtitles = download_subtitles
        self._is_cancelled = False

    def is_set(self) -> bool:
        return self._is_cancelled

    def cancel(self) -> None:
        self._is_cancelled = True

    def run(self) -> None:
        def _hook(d: dict) -> None:
            self.progress_updated.emit(d)

        try:
            if self.is_audio_only:
                res = self.downloader.download_audio(
                    url=self.url,
                    audio_format=self.audio_format,
                    bitrate="320",
                    output_template=self.output_template,
                    progress_callback=_hook,
                    cancel_event=self,
                )
            else:
                res = self.downloader.download_video(
                    url=self.url,
                    quality=self.quality,
                    output_template=self.output_template,
                    progress_callback=_hook,
                    cancel_event=self,
                    download_subtitles=self.download_subtitles,
                )

            if res.success and res.output_path:
                self.download_finished.emit(res.output_path)
            else:
                self.download_failed.emit(res.error or "다운로드에 실패했습니다.")
        except Exception as e:
            self.download_failed.emit(str(e))


class UrlDownloadDialog(QDialog):
    """유튜브 영상 조회 및 다운로드 팝업 다이얼로그."""

    download_completed = Signal(str)  # downloaded file path
    queue_requested = Signal(dict)  # 대기열 추가 요청 (다운로드 설정 dict)

    # 다이얼로그가 닫힌 뒤에도 실행 중인 워커에 대한 참조를 유지하는 클래스 리스트.
    # 실행 중인 QThread가 파이썬 GC/Qt에 의해 조기 파괴되는 것을 막는다.
    _active_workers: list = []

    def __init__(
        self,
        url: str,
        output_dir: str = "output",
        auto_fetch: bool = True,
        parent: Optional[QWidget] = None,
        ffmpeg_manager: Optional[FFmpegManager] = None,
        default_quality: str = "best",
        audio_format: str = "mp3",
        platform: str = "youtube",
        chzzk_cookies: Optional[dict[str, str]] = None,
    ) -> None:
        super().__init__(parent)
        self.url = url.strip()
        self.output_dir = output_dir
        self.ffmpeg_manager = ffmpeg_manager
        self.default_quality = default_quality
        self.audio_format = audio_format.lower()
        self.platform = platform.lower() if platform else "youtube"
        self.chzzk_cookies = dict(chzzk_cookies) if chzzk_cookies else None
        if self.platform == "chzzk":
            self.downloader = ChzzkDownloader(
                output_dir=output_dir,
                ffmpeg_manager=ffmpeg_manager,
                cookies=self.chzzk_cookies,
            )
            window_title = "치지직 VOD 다운로드"
        else:
            self.downloader = YtDlpDownloader(
                output_dir=output_dir,
                ffmpeg_manager=ffmpeg_manager,
            )
            window_title = "YouTube 영상 다운로드"
        self.video_info: Optional[OnlineVideoInfo] = None
        self.fetch_worker: Optional[InfoFetchWorker] = None
        self.download_worker: Optional[DownloadWorker] = None
        self.downloaded_path: Optional[str] = None

        self.setWindowTitle(window_title)
        # 고정 크기 대신 최소 크기 + 리사이즈 허용 (작은 화면/큰 글꼴에서도 잘리지 않음)
        self.setMinimumSize(600, 580)
        self.resize(640, 620)
        self._init_ui()
        make_responsive(self)
        if auto_fetch and self.url:
            self._start_fetch_info()

    def closeEvent(self, event) -> None:
        self._shutdown_worker(
            self.fetch_worker,
            signal_names=("info_ready", "error_occurred"),
            wait_ms=500,
        )
        self._shutdown_worker(
            self.download_worker,
            signal_names=("progress_updated", "download_finished", "download_failed"),
            wait_ms=1000,
        )
        super().closeEvent(event)

    @classmethod
    def _discard_worker(cls, worker) -> None:
        """종료된 워커를 활성 참조 리스트에서 제거한다."""
        try:
            cls._active_workers.remove(worker)
        except ValueError:
            pass

    @classmethod
    def _shutdown_worker(cls, worker: Optional[QThread], signal_names: tuple, wait_ms: int) -> None:
        """워커를 협력적으로 취소하고 안전하게 종료한다.

        - 실행 중이면 ``cancel()`` 로 협력적 취소를 요청한다.
        - 늦게 도착하는 시그널이 닫힌 다이얼로그를 건드리지 않도록 연결을 끊는다.
        - 잠시 대기하고, 그래도 실행 중이면 ``terminate()`` 를 호출하지 않고
          참조를 유지한 채 ``finished`` 시점에 ``deleteLater()`` 로 정리한다.
        """
        if worker is None:
            return

        if worker.isRunning():
            # 1. 협력적 취소 요청
            if hasattr(worker, "cancel"):
                try:
                    worker.cancel()
                except Exception:
                    pass

            # 2. 시그널 연결 해제 (늦은 emit 방지)
            # 연결된 슬롯이 없으면 PySide6가 RuntimeWarning과 RuntimeError를
            # 함께 내므로, 예외와 경고를 모두 무시한다.
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                for name in signal_names:
                    try:
                        getattr(worker, name).disconnect()
                    except (TypeError, RuntimeError):
                        pass

            # 3. 짧게 대기 (네트워크 호출 등으로 블록된 경우를 대비해 제한 시간만)
            worker.wait(wait_ms)

            # 4. 그래도 실행 중이면 terminate() 대신 참조를 유지하고 종료 시 정리
            if worker.isRunning():
                if worker not in cls._active_workers:
                    cls._active_workers.append(worker)
                try:
                    worker.finished.connect(worker.deleteLater)
                    worker.finished.connect(
                        lambda w=worker: UrlDownloadDialog._discard_worker(w)
                    )
                except (TypeError, RuntimeError):
                    pass

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        # Header with URL
        url_header = QLabel(f"URL: {self.url}")
        url_header.setObjectName("urlDialogHeader")
        url_header.setWordWrap(True)
        layout.addWidget(url_header)

        # Main Info Frame (Thumbnail + Metadata)
        self.info_frame = QFrame()
        self.info_frame.setObjectName("urlDialogInfoFrame")
        info_layout = QHBoxLayout(self.info_frame)
        info_layout.setSpacing(14)

        # Thumbnail Label
        self.thumb_label = QLabel()
        self.thumb_label.setObjectName("urlDialogThumb")
        self.thumb_label.setFixedSize(220, 124)
        self.thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_label.setText("썸네일 로딩 중...")
        info_layout.addWidget(self.thumb_label)

        # Metadata Layout
        meta_layout = QVBoxLayout()
        meta_layout.setSpacing(6)

        self.title_label = QLabel("영상 정보를 가져오는 중입니다...")
        self.title_label.setObjectName("urlDialogTitle")
        self.title_label.setWordWrap(True)
        meta_layout.addWidget(self.title_label)

        self.uploader_label = QLabel("")
        self.uploader_label.setObjectName("urlDialogMeta")
        meta_layout.addWidget(self.uploader_label)

        self.duration_label = QLabel("")
        self.duration_label.setObjectName("urlDialogDuration")
        meta_layout.addWidget(self.duration_label)

        meta_layout.addStretch()
        info_layout.addLayout(meta_layout, stretch=1)
        layout.addWidget(self.info_frame)

        # Download Options Group
        self.opts_group = QGroupBox("다운로드 옵션")
        opts_form = QFormLayout(self.opts_group)
        opts_form.setContentsMargins(16, 18, 16, 14)
        opts_form.setHorizontalSpacing(14)
        opts_form.setVerticalSpacing(12)
        opts_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        # Type radio
        type_row = QHBoxLayout()
        self.radio_video = QRadioButton("동영상 다운로드 (MP4)")
        self.radio_video.setChecked(True)
        self.radio_video.toggled.connect(self._on_type_toggled)
        type_row.addWidget(self.radio_video)

        self.radio_audio = QRadioButton(f"오디오만 추출 ({self.audio_format.upper()})")
        self.radio_audio.toggled.connect(self._on_type_toggled)
        type_row.addWidget(self.radio_audio)
        type_row.addStretch()
        opts_form.addRow("다운로드 형식:", type_row)

        # Quality Combo
        self.quality_combo = QComboBox()
        self.quality_combo.addItem("최고 화질 (Best)")
        opts_form.addRow("영상 화질:", self.quality_combo)

        # Subtitles / Chat Log Checkbox
        sub_text = (
            "채팅 로그 자막 함께 저장 (.chat.srt)"
            if self.platform == "chzzk"
            else "자막 함께 저장 (.srt · 한국어/영어)"
        )
        self.subtitles_check = QCheckBox(sub_text)
        opts_form.addRow("부가 저장:", self.subtitles_check)

        # Save Directory Row
        save_row = QHBoxLayout()
        self.save_dir_edit = QLineEdit(str(self.output_dir))
        save_row.addWidget(self.save_dir_edit)

        self.browse_btn = QPushButton("폴더 선택")
        self.browse_btn.clicked.connect(self._browse_dir)
        save_row.addWidget(self.browse_btn)
        opts_form.addRow("저장 폴더:", save_row)

        layout.addWidget(self.opts_group)
        self.opts_group.setEnabled(False)  # Disabled until info loaded

        # Status & Progress Section
        server_label = "치지직" if self.platform == "chzzk" else "유튜브"
        self.status_label = QLabel(f"{server_label} 서버에서 영상 정보를 가져오는 중...")
        self.status_label.setObjectName("urlDialogStatus")
        self.status_label.setWordWrap(True)
        self._set_status_state("loading")
        layout.addWidget(self.status_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)  # Indeterminate while fetching info
        layout.addWidget(self.progress_bar)

        # Button Row
        btn_row = QHBoxLayout()
        self.cancel_btn = QPushButton("취소")
        self.cancel_btn.clicked.connect(self._on_cancel_clicked)
        btn_row.addWidget(self.cancel_btn)

        btn_row.addStretch()

        # 대기열에 추가: 다이얼로그를 닫고 Queue 탭에서 백그라운드 다운로드
        self.queue_download_btn = QPushButton("대기열에 추가")
        self.queue_download_btn.setEnabled(False)
        self.queue_download_btn.clicked.connect(self._queue_download)
        btn_row.addWidget(self.queue_download_btn)

        self.start_download_btn = QPushButton("다운로드 시작")
        self.start_download_btn.setProperty("primary", True)
        self.start_download_btn.setEnabled(False)
        self.start_download_btn.clicked.connect(self._start_download)
        btn_row.addWidget(self.start_download_btn)

        layout.addLayout(btn_row)

    def _set_status_state(self, state: str) -> None:
        """상태 라벨의 동적 프로퍼티를 갱신하고 스타일을 다시 적용한다."""
        self.status_label.setProperty("state", state)
        style = self.status_label.style()
        style.unpolish(self.status_label)
        style.polish(self.status_label)

    def _start_fetch_info(self) -> None:
        self.fetch_worker = InfoFetchWorker(self.downloader, self.url)
        self.fetch_worker.info_ready.connect(self._on_info_ready)
        self.fetch_worker.error_occurred.connect(self._on_info_error)
        self.fetch_worker.start()

    def _on_info_ready(self, info: OnlineVideoInfo, thumb_bytes: bytes) -> None:
        self.video_info = info
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)

        self.title_label.setText(info.title)
        self.uploader_label.setText(f"채널: {info.uploader}" if info.uploader else "")
        self.duration_label.setText(f"재생 시간: {format_time(info.duration)}")

        if thumb_bytes:
            pixmap = QPixmap()
            if pixmap.loadFromData(thumb_bytes):
                scaled = pixmap.scaled(
                    220, 124,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self.thumb_label.setPixmap(scaled)
        else:
            self.thumb_label.setText("썸네일 없음")

        # Populate qualities
        self.quality_combo.clear()
        self.quality_combo.addItem("최고 화질 (Best)")
        for res in info.available_resolutions:
            self.quality_combo.addItem(f"{res}")

        if self.default_quality and self.default_quality.lower() != "best":
            quality_index = self.quality_combo.findText(self.default_quality)
            if quality_index >= 0:
                self.quality_combo.setCurrentIndex(quality_index)

        self.opts_group.setEnabled(True)
        self.start_download_btn.setEnabled(True)
        self.queue_download_btn.setEnabled(True)
        self.status_label.setText("영상 정보를 확인했습니다. 옵션을 선택하고 다운로드를 시작하세요.")
        self._set_status_state("success")

    def _on_info_error(self, err_msg: str) -> None:
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setText(f"정보 조회 실패: {err_msg[:120]}")
        self._set_status_state("error")
        QMessageBox.warning(self, "조회 오류", f"영상 정보를 불러올 수 없습니다.\n\n원인: {err_msg}")

    def _on_type_toggled(self) -> None:
        is_video = self.radio_video.isChecked()
        self.quality_combo.setEnabled(is_video)
        self.subtitles_check.setEnabled(is_video)

    def _browse_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "저장 폴더 선택", self.save_dir_edit.text())
        if d:
            self.save_dir_edit.setText(d)

    def _start_download(self) -> None:
        if not self.video_info:
            return

        out_dir = Path(self.save_dir_edit.text().strip() or "output")
        out_dir.mkdir(parents=True, exist_ok=True)
        self.downloader.output_dir = out_dir

        is_audio = self.radio_audio.isChecked()
        quality_str = self.quality_combo.currentText()
        quality = "best"
        if "p" in quality_str:
            quality = quality_str.split()[0]

        safe_title = sanitize_filename(self.video_info.title)
        out_tmpl = f"{safe_title}.%(ext)s"

        self.start_download_btn.setEnabled(False)
        self.queue_download_btn.setEnabled(False)
        self.opts_group.setEnabled(False)
        self.status_label.setText("다운로드 진행 중...")
        self._set_status_state("info")

        self.download_worker = DownloadWorker(
            downloader=self.downloader,
            url=self.url,
            quality=quality,
            is_audio_only=is_audio,
            output_template=out_tmpl,
            audio_format=self.audio_format,
            download_subtitles=(not is_audio) and self.subtitles_check.isChecked(),
        )
        self.download_worker.progress_updated.connect(self._on_download_progress)
        self.download_worker.download_finished.connect(self._on_download_finished)
        self.download_worker.download_failed.connect(self._on_download_failed)
        self.download_worker.start()

    def _queue_download(self) -> None:
        """대기열(Queue 탭)에 다운로드 작업을 추가하고 다이얼로그를 닫는다.

        다이얼로그에서 지정한 저장 폴더/형식/화질 설정을 그대로 전달하며,
        저장 폴더가 없으면 미리 생성한다. 다이얼로그는 즉시 닫혀 사용자가
        다른 작업을 계속할 수 있고, 다운로드는 백그라운드에서 진행된다.
        """
        if not self.video_info:
            return

        out_dir = Path(self.save_dir_edit.text().strip() or "output")
        out_dir.mkdir(parents=True, exist_ok=True)

        is_audio = self.radio_audio.isChecked()
        quality_str = self.quality_combo.currentText()
        quality = "best"
        if "p" in quality_str:
            quality = quality_str.split()[0]

        payload = {
            "url": self.url,
            "platform": self.platform,
            "output_dir": str(out_dir),
            "audio_only": is_audio,
            "quality": quality,
            "format": self.audio_format,
            "download_subtitles": (not is_audio) and self.subtitles_check.isChecked(),
            "output_template": f"{sanitize_filename(self.video_info.title)}.%(ext)s",
            "title": self.video_info.title,
        }
        if self.platform == "chzzk" and self.chzzk_cookies:
            payload["chzzk_cookies"] = dict(self.chzzk_cookies)
        self.queue_requested.emit(payload)
        self.accept()

    def _on_download_progress(self, d: dict) -> None:
        percent = d.get("percent", 0.0)
        self.progress_bar.setValue(int(percent))

        speed = d.get("speed")
        eta = d.get("eta")
        total = d.get("total_bytes") or 0
        downloaded = d.get("downloaded_bytes") or 0

        info_parts = [f"진행률: {percent:.1f}%"]
        if total > 0:
            info_parts.append(f"{downloaded / (1024*1024):.1f}MB / {total / (1024*1024):.1f}MB")
        if speed:
            info_parts.append(f"속도: {speed / (1024*1024):.1f} MB/s")
        if eta is not None:
            info_parts.append(f"남은시간: {format_time(eta)}")

        self.status_label.setText(" | ".join(info_parts))

    def _on_download_finished(self, output_path: str) -> None:
        self.downloaded_path = output_path
        self.progress_bar.setValue(100)
        self.status_label.setText("✔ 다운로드 완료!")
        self._set_status_state("success")
        self.download_completed.emit(output_path)
        self.accept()

    def _on_download_failed(self, error: str) -> None:
        self.start_download_btn.setEnabled(True)
        self.queue_download_btn.setEnabled(True)
        self.opts_group.setEnabled(True)
        self.status_label.setText(f"✖ 다운로드 실패: {error[:100]}")
        self._set_status_state("error")
        QMessageBox.critical(self, "다운로드 실패", f"다운로드 중 오류가 발생했습니다:\n\n{error}")

    def _on_cancel_clicked(self) -> None:
        if self.download_worker and self.download_worker.isRunning():
            self.download_worker.cancel()
        self.reject()
