"""Release test windows while Qt still owns a working event dispatcher."""

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="session", autouse=True)
def dispose_test_windows():
    yield
    app = QApplication.instance()
    if app is not None:
        for window in app.topLevelWidgets():
            if window.parent() is None:
                window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
