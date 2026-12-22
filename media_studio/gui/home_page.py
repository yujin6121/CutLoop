"""홈 화면 (Home Page).

URL 입력 및 분석, 로컬 파일 열기, 드래그 앤 드롭, 빠른 작업 바로가기를 제공한다.
"""

from pathlib import Path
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
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class DropZoneWidget(QFrame):
    """로컬 파일 드래그 앤 드롭 영역 위젯."""

    file_dropped = Signal(str)
    files_dropped = Signal(list)
    batch_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setObjectName("dropZone")
        # 테마 QSS(#dropZone[dragging="true"])로 드래그 상태를 표현한다.
        self.setProperty("dragging", "false")

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(12)

        icon_label = QLabel("📥")
        icon_label.setObjectName("dropZoneIcon")
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(icon_label)

        text_label = QLabel("로컬 동영상이나 오디오 파일을 여기로 끌어다 놓으세요")
        text_label.setObjectName("dropZoneTitle")
        text_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text_label.setWordWrap(True)
        layout.addWidget(text_label)

        sub_label = QLabel("또는 아래 버튼을 클릭하여 파일을 선택할 수 있습니다")
        sub_label.setObjectName("dropZoneSubtitle")
        sub_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub_label.setWordWrap(True)
        layout.addWidget(sub_label)

        btn_row = QHBoxLayout()
        btn_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        btn_row.setSpacing(10)
        self.open_file_btn = QPushButton("파일 열기 (Browse)")
        self.open_file_btn.setProperty("primary", True)
        self.open_file_btn.setMinimumWidth(160)
        self.open_file_btn.clicked.connect(self._browse_file)
        btn_row.addWidget(self.open_file_btn)

        self.batch_btn = QPushButton("일괄 변환 (Batch)")
        self.batch_btn.setToolTip("여러 파일을 한 번에 변환 대기열에 추가합니다")
        self.batch_btn.setMinimumWidth(140)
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
        """드래그 상태 동적 프로퍼티를 갱신하고 스타일을 다시 적용한다."""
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
    """홈 메인 페이지."""

    url_submitted = Signal(str, str)  # (url, target_tab)
    local_file_opened = Signal(str)  # file_path
    local_files_opened = Signal(list)  # list[file_path]
    batch_requested = Signal()
    navigate_requested = Signal(str)  # tab_id ('video', 'audio', 'gif', 'image')

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 28, 28, 28)
        layout.setSpacing(20)

        # Header Title
        title_label = QLabel("CutLoop")
        title_label.setObjectName("homeTitle")
        layout.addWidget(title_label)

        sub_label = QLabel("유튜브 영상 다운로드, 오디오 추출, GIF 변환 및 이미지 캡처 통합 도구")
        sub_label.setObjectName("sectionDescription")
        sub_label.setWordWrap(True)
        layout.addWidget(sub_label)

        # URL Input Group
        url_group = QGroupBox("온라인 영상 URL 입력")
        url_layout = QVBoxLayout(url_group)
        url_layout.setSpacing(12)

        input_row = QHBoxLayout()
        input_row.setSpacing(10)

        self.url_edit = QLineEdit()
        self.url_edit.setAccessibleName("온라인 영상 URL")
        self.url_edit.setClearButtonEnabled(True)
        self.url_edit.setPlaceholderText("YouTube 영상 URL을 입력하세요 (예: https://www.youtube.com/watch?v=…)")
        self.url_edit.returnPressed.connect(self._on_fetch_clicked)
        input_row.addWidget(self.url_edit, stretch=1)

        self.fetch_btn = QPushButton("가져오기")
        self.fetch_btn.setToolTip("URL을 분석하고 다운로드 옵션을 엽니다 (Enter)")
        self.fetch_btn.setProperty("primary", True)
        self.fetch_btn.setMinimumWidth(100)
        self.fetch_btn.clicked.connect(self._on_fetch_clicked)
        input_row.addWidget(self.fetch_btn)
        url_layout.addLayout(input_row)

        layout.addWidget(url_group)

        # Drop Zone (Local file)
        self.drop_zone = DropZoneWidget()
        self.drop_zone.file_dropped.connect(self._on_file_selected)
        self.drop_zone.files_dropped.connect(self.local_files_opened.emit)
        self.drop_zone.batch_requested.connect(self.batch_requested.emit)
        layout.addWidget(self.drop_zone)

        # Quick Navigation Cards
        nav_group = QGroupBox("주요 작업 바로가기")
        nav_layout = QGridLayout(nav_group)
        nav_layout.setSpacing(12)

        cards = [
            ("🎬 Video", "MP4 동영상 다운로드 및 포맷 변환", "video"),
            ("🎵 Audio", "MP3 / Opus / FLAC 고음질 오디오 추출", "audio"),
            ("🎞 GIF", "구간 선택, FPS, 해상도 조절 및 고화질 GIF 제작", "gif"),
            ("📷 Image", "원하는 장면 고화질 정지 이미지 및 프레임 캡처", "image"),
        ]

        for i, (title, desc, target) in enumerate(cards):
            card = QPushButton(f"{title}\n{desc}")
            card.setObjectName("quickNavCard")
            card.setMinimumHeight(78)
            card.setToolTip(f"{desc} 화면으로 이동")
            card.clicked.connect(lambda checked=False, t=target: self.navigate_requested.emit(t))
            nav_layout.addWidget(card, i // 2, i % 2)

        layout.addWidget(nav_group)
        layout.addStretch()

    def _on_fetch_clicked(self) -> None:
        url = self.url_edit.text().strip()
        if not url:
            self.url_edit.setFocus()
            self.url_edit.setToolTip("URL을 입력한 뒤 다시 시도하세요.")
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(self, "URL 필요", "유튜브 또는 동영상 URL을 입력해주세요.")
            return
        # Default to video tab for URL
        self.url_submitted.emit(url, "video")

    def _on_file_selected(self, file_path: str) -> None:
        self.local_file_opened.emit(file_path)
