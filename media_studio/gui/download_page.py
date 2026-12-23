"""온라인 영상 다운로드 전용 화면 (Download Page).

YouTube (yt-dlp) 및 치지직(CHZZK) VOD/클립 다운로드를 분리해 제공한다.
"""

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from media_studio.utils.validators import is_chzzk_url


class DownloadPage(QWidget):
    """YouTube 및 치지직 링크 다운로드 전용 페이지."""

    platform_url_submitted = Signal(str, str, str)  # (url, target_tab, platform)
    url_submitted = Signal(str, str)  # (url, target_tab) — 기존 호환 (YouTube)
    settings_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(28, 28, 28, 24)
        layout.setSpacing(18)

        title_label = QLabel("영상 다운로드")
        title_label.setObjectName("sectionTitle")
        layout.addWidget(title_label)

        desc_label = QLabel(
            "YouTube 영상/재생목록 또는 치지직 다시보기(VOD)/클립 주소를 입력하고 "
            "원하는 다운로드 방식을 선택하세요."
        )
        desc_label.setObjectName("sectionDescription")
        desc_label.setWordWrap(True)
        layout.addWidget(desc_label)

        # 링크 입력 및 플랫폼 선택 그룹
        url_group = QGroupBox("링크로 다운로드")
        url_layout = QVBoxLayout(url_group)
        url_layout.setSpacing(12)

        self.url_edit = QLineEdit()
        self.url_edit.setAccessibleName("온라인 영상 URL")
        self.url_edit.setClearButtonEnabled(True)
        self.url_edit.setPlaceholderText(
            "YouTube 영상/재생목록 또는 치지직 VOD/클립 링크를 붙여넣으세요"
        )
        self.url_edit.returnPressed.connect(self._on_fetch_clicked)
        url_layout.addWidget(self.url_edit)

        platform_row = QHBoxLayout()
        platform_row.setSpacing(10)

        self.youtube_fetch_btn = QPushButton("YouTube 다운로드")
        self.youtube_fetch_btn.setToolTip("YouTube 영상 또는 재생목록을 yt-dlp로 다운로드합니다")
        self.youtube_fetch_btn.setProperty("primary", True)
        self.youtube_fetch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.youtube_fetch_btn.setMinimumWidth(150)
        self.youtube_fetch_btn.setFixedHeight(38)
        self.youtube_fetch_btn.clicked.connect(lambda: self._on_platform_fetch_clicked("youtube"))
        # 기존 호환용 별칭
        self.fetch_btn = self.youtube_fetch_btn
        platform_row.addWidget(self.youtube_fetch_btn)

        self.chzzk_fetch_btn = QPushButton("치지직 다운로드")
        self.chzzk_fetch_btn.setToolTip("치지직 다시보기(VOD) 또는 클립을 전용 다운로더로 받습니다")
        self.chzzk_fetch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chzzk_fetch_btn.setMinimumWidth(150)
        self.chzzk_fetch_btn.setFixedHeight(38)
        self.chzzk_fetch_btn.clicked.connect(lambda: self._on_platform_fetch_clicked("chzzk"))
        platform_row.addWidget(self.chzzk_fetch_btn)

        platform_row.addStretch()
        url_layout.addLayout(platform_row)
        layout.addWidget(url_group)

        # 안내 카드
        guide_group = QGroupBox("지원 안내")
        guide_layout = QVBoxLayout(guide_group)
        guide_layout.setSpacing(8)

        yt_info = QLabel("• YouTube: 단일 영상, 재생목록, 오디오 추출 지원 (yt-dlp)")
        yt_info.setObjectName("sectionDescription")
        yt_info.setWordWrap(True)
        guide_layout.addWidget(yt_info)

        chzzk_info = QLabel(
            "• 치지직(CHZZK): 일반 다시보기(DASH), 인코딩 전 다시보기(HLS), "
            "클립, AES-128 암호화 VOD 지원"
        )
        chzzk_info.setObjectName("sectionDescription")
        chzzk_info.setWordWrap(True)
        guide_layout.addWidget(chzzk_info)

        cookie_row = QHBoxLayout()
        cookie_hint = QLabel("연령 제한·멤버십 전용 VOD는 설정에서 치지직 쿠키(NID_AUT, NID_SES)를 등록하세요.")
        cookie_hint.setObjectName("sectionDescription")
        cookie_hint.setWordWrap(True)
        cookie_row.addWidget(cookie_hint, stretch=1)

        self.open_settings_btn = QPushButton("설정 열기")
        self.open_settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_settings_btn.clicked.connect(self.settings_requested.emit)
        cookie_row.addWidget(self.open_settings_btn)
        guide_layout.addLayout(cookie_row)

        layout.addWidget(guide_group)
        layout.addStretch()

        scroll.setWidget(body)
        outer.addWidget(scroll)

    def _on_platform_fetch_clicked(self, platform: str) -> None:
        url = self.url_edit.text().strip()
        if not url:
            self.url_edit.setFocus()
            self.url_edit.setToolTip("링크를 입력한 뒤 다시 시도하세요.")
            if platform == "chzzk":
                QMessageBox.information(self, "링크 필요", "치지직 다시보기(VOD)나 클립 링크를 입력해주세요.")
            else:
                QMessageBox.information(self, "링크 필요", "YouTube 영상이나 재생목록 링크를 입력해주세요.")
            return
        self.platform_url_submitted.emit(url, "video", platform)
        if platform == "youtube":
            self.url_submitted.emit(url, "video")

    def _on_fetch_clicked(self) -> None:
        url = self.url_edit.text().strip()
        platform = "chzzk" if is_chzzk_url(url) else "youtube"
        self._on_platform_fetch_clicked(platform)
