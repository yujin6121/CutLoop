#!/usr/bin/env python3
"""CutLoop 실행 진입점."""

import os

# Qt 멀티미디어 FFmpeg 백엔드의 VideoToolbox HW 가속 관련 경고 억제.
# macOS에서 AV1 VideoToolbox 초기화 실패 메시지가 표준 오류로 출력되는 것을 방지.
os.environ.setdefault(
    "QT_LOGGING_RULES",
    "qt.multimedia.ffmpeg.warning=false;"
    "qt.multimedia.ffmpeg.critical=false;"
    "qt.multimedia.ffmpeg.debug=false",
)


def main() -> None:
    from media_studio.main_window import MainWindow
    from PySide6.QtWidgets import QApplication
    import sys

    app = QApplication(sys.argv)
    app.setApplicationName("CutLoop")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
