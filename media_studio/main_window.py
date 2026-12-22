"""CutLoop 메인 윈도우 진입점 모듈."""

from media_studio.gui.main_window import MainWindow

__all__ = ["MainWindow"]


if __name__ == "__main__":
    import sys
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
