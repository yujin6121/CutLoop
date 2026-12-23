"""홈 화면 (Home Page).

초보자도 바로 시작할 수 있도록 링크 입력, 파일 끌어다 놓기, 주요 작업 바로가기를 제공한다.
"""

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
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

from media_studio.gui.styles import load_svg_pixmap


class DropZoneWidget(QFrame):
    """로컬 파일 드래그 앤 드롭 영역 위젯."""

    file_dropped = Signal(str)
    files_dropped = Signal(list)
    batch_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setObjectName("dropZone")
        self.setProperty("dragging", "false")

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        layout.setSpacing(10)

        self.icon_label = QLabel()
        self.icon_label.setObjectName("dropZoneIcon")
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_label.setPixmap(load_svg_pixmap("upload", color="#8e8e93", size=34))
        layout.addWidget(self.icon_label)

        text_label = QLabel("여기에 동영상이나 오디오 파일을 끌어다 놓으세요")
        text_label.setObjectName("dropZoneTitle")
        text_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text_label.setWordWrap(True)
        layout.addWidget(text_label)

        sub_label = QLabel("한 번에 여러 개를 놓으면 일괄 변환 창이 열립니다")
        sub_label.setObjectName("dropZoneSubtitle")
        sub_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub_label.setWordWrap(True)
        layout.addWidget(sub_label)

        btn_row = QHBoxLayout()
        btn_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        btn_row.setSpacing(10)
        self.open_file_btn = QPushButton("파일 열기")
        self.open_file_btn.setProperty("primary", True)
        self.open_file_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_file_btn.setMinimumWidth(120)
        self.open_file_btn.clicked.connect(self._browse_file)
        btn_row.addWidget(self.open_file_btn)

        self.batch_btn = QPushButton("여러 파일 한 번에")
        self.batch_btn.setToolTip("여러 파일을 선택해 한꺼번에 변환 대기열에 추가합니다")
        self.batch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.batch_btn.setMinimumWidth(136)
        self.batch_btn.clicked.connect(self.batch_requested.emit)
        btn_row.addWidget(self.batch_btn)
        layout.addLayout(btn_row)

    def _browse_file(self) -> None:
        file_paths, _ = QFileDialog.getOpenFileNames(
            self,
            "미디어 파일 열기",
            "",
            "미디어 파일 (*.mp4 *.mkv *.webm *.mov *.avi *.mp3 *.opus *.flac *.m4a *.wav);;모든 파일 (*.*)",
        )
        if not file_paths:
            return
        if len(file_paths) == 1:
            self.file_dropped.emit(file_paths[0])
        else:
            self.files_dropped.emit(file_paths)

    def _set_dragging(self, dragging: bool) -> None:
        self.setProperty("dragging", "true" if dragging else "false")
        style = self.style()
        style.unpolish(self)
        style.polish(self)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            urls = event.mimeData().urls()
            if any(url.isLocalFile() for url in urls):
                event.acceptProposedAction()
                self._set_dragging(True)
                return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._set_dragging(False)
        event.accept()

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_dragging(False)
        local_files = [
            url.toLocalFile()
            for url in event.mimeData().urls()
            if url.isLocalFile()
        ]
        if not local_files:
            event.ignore()
            return
        if len(local_files) == 1:
            self.file_dropped.emit(local_files[0])
        else:
            self.files_dropped.emit(local_files)
        event.acceptProposedAction()


class HomePage(QWidget):
    """홈 메인 페이지 (스크롤 가능, 작은 화면에서도 잘림 없음)."""

    url_submitted = Signal(str, str)  # (url, target_tab)
    local_file_opened = Signal(str)  # file_path
    local_files_opened = Signal(list)  # list[file_path]
    batch_requested = Signal()
    navigate_requested = Signal(str)  # tab_id ('video', 'audio', 'gif', 'image')

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._card_buttons: list[tuple[QPushButton, QLabel, str]] = []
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

        # Header
        title_label = QLabel("무엇을 만들어볼까요?")
        title_label.setObjectName("homeTitle")
        layout.addWidget(title_label)

        sub_label = QLabel("유튜브 링크를 붙여넣거나 파일을 끌어다 놓으면 바로 시작할 수 있어요.")
        sub_label.setObjectName("sectionDescription")
        sub_label.setWordWrap(True)
        layout.addWidget(sub_label)

        # URL Input Group
        url_group = QGroupBox("링크로 가져오기")
        url_layout = QVBoxLayout(url_group)
        url_layout.setSpacing(10)

        input_row = QHBoxLayout()
        input_row.setSpacing(10)

        self.url_edit = QLineEdit()
        self.url_edit.setAccessibleName("온라인 영상 URL")
        self.url_edit.setClearButtonEnabled(True)
        self.url_edit.setPlaceholderText("YouTube 영상 또는 재생목록 링크를 붙여넣으세요")
        self.url_edit.returnPressed.connect(self._on_fetch_clicked)
        input_row.addWidget(self.url_edit, stretch=1)

        self.fetch_btn = QPushButton("불러오기")
        self.fetch_btn.setToolTip("링크 정보를 확인하고 저장 옵션을 엽니다 (Enter)")
        self.fetch_btn.setProperty("primary", True)
        self.fetch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fetch_btn.setMinimumWidth(96)
        self.fetch_btn.clicked.connect(self._on_fetch_clicked)
        input_row.addWidget(self.fetch_btn)
        url_layout.addLayout(input_row)

        layout.addWidget(url_group)

        # Drop Zone
        self.drop_zone = DropZoneWidget()
        self.drop_zone.file_dropped.connect(self._on_file_selected)
        self.drop_zone.files_dropped.connect(self.local_files_opened.emit)
        self.drop_zone.batch_requested.connect(self.batch_requested.emit)
        layout.addWidget(self.drop_zone)

        # Quick Navigation Cards
        nav_group = QGroupBox("작업 선택")
        nav_layout = QGridLayout(nav_group)
        nav_layout.setSpacing(10)

        cards = [
            ("동영상", "저장 · MP4 변환 · 구간 자르기", "video", "nav_video"),
            ("오디오", "영상에서 MP3 · Opus · FLAC 추출", "audio", "nav_audio"),
            ("GIF", "짧은 구간을 움직이는 짤로 만들기", "gif", "nav_gif"),
            ("이미지", "원하는 장면 저장 또는 연속 캡처", "image", "nav_image"),
        ]

        for i, (title, desc, target, icon_name) in enumerate(cards):
            card = QPushButton()
            card.setObjectName("quickNavCard")
            card.setAccessibleName(f"{title}: {desc}")
            card.setMinimumHeight(70)
            card.setCursor(Qt.CursorShape.PointingHandCursor)
            card.setToolTip(f"{title} 화면으로 이동")
            card.clicked.connect(lambda checked=False, t=target: self.navigate_requested.emit(t))

            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(14, 10, 14, 10)
            card_layout.setSpacing(12)

            icon_label = QLabel()
            icon_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            icon_label.setFixedSize(22, 22)
            icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            card_layout.addWidget(icon_label)

            text_col = QVBoxLayout()
            text_col.setContentsMargins(0, 0, 0, 0)
            text_col.setSpacing(2)

            title_lbl = QLabel(title)
            title_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            title_lbl.setStyleSheet("font-weight: 600; background: transparent;")
            title_lbl.setWordWrap(True)
            desc_lbl = QLabel(desc)
            desc_lbl.setObjectName("sectionDescription")
            desc_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            desc_lbl.setStyleSheet("background: transparent;")
            desc_lbl.setWordWrap(True)
            text_col.addWidget(title_lbl)
            text_col.addWidget(desc_lbl)
            card_layout.addLayout(text_col, stretch=1)

            nav_layout.addWidget(card, i // 2, i % 2)
            self._card_buttons.append((card, icon_label, icon_name))

        layout.addWidget(nav_group)
        layout.addStretch()

        scroll.setWidget(body)
        outer.addWidget(scroll)
        self.apply_icon_theme("dark")

    def apply_icon_theme(self, theme: str) -> None:
        is_light = str(theme).lower() == "light"
        muted = "#6e6e73" if is_light else "#98989d"
        self.drop_zone.icon_label.setPixmap(load_svg_pixmap("upload", color=muted, size=34))
        for _card, icon_label, icon_name in self._card_buttons:
            icon_label.setPixmap(load_svg_pixmap(icon_name, color=muted, size=20))

    def _on_fetch_clicked(self) -> None:
        url = self.url_edit.text().strip()
        if not url:
            self.url_edit.setFocus()
            self.url_edit.setToolTip("링크를 입력한 뒤 다시 시도하세요.")
            QMessageBox.information(self, "링크 필요", "YouTube 영상이나 재생목록 링크를 입력해주세요.")
            return
        self.url_submitted.emit(url, "video")

    def _on_file_selected(self, file_path: str) -> None:
        self.local_file_opened.emit(file_path)
