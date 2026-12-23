"""UI 테마, 스타일시트 및 SVG 아이콘 로더."""

from pathlib import Path
import sys

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap


def _resolve_assets_dir() -> Path:
    """소스 실행 및 PyInstaller 번들(sys._MEIPASS) 양쪽에서 assets 경로를 찾는다."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "media_studio" / "assets"
        if bundled.exists():
            return bundled
    return Path(__file__).resolve().parent.parent / "assets"


_ASSETS_DIR = _resolve_assets_dir()
_STYLES_DIR = _ASSETS_DIR / "styles"
_ICONS_DIR = _ASSETS_DIR / "icons"


def _load_stylesheet(filename: str) -> str:
    """스타일 디렉터리에서 QSS 파일을 읽어 반환한다 (없으면 빈 문자열)."""
    qss_path = _STYLES_DIR / filename
    if qss_path.exists():
        try:
            content = qss_path.read_text(encoding="utf-8")
            return content.replace("__ICONS_DIR__", _ICONS_DIR.as_posix())
        except OSError:
            pass
    return ""


def get_dark_stylesheet() -> str:
    """Dark 테마 QSS 문자열을 반환한다."""
    return _load_stylesheet("dark.qss")


def get_light_stylesheet() -> str:
    """Light 테마 QSS 문자열을 반환한다."""
    return _load_stylesheet("light.qss")


def load_svg_pixmap(name: str, color: str = "#8e8e93", size: int = 20) -> QPixmap:
    """assets/icons/<name>.svg 를 지정 색상으로 렌더링해 QPixmap으로 반환한다."""
    svg_path = _ICONS_DIR / f"{name}.svg"
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    pixmap.setDevicePixelRatio(2.0)

    if not svg_path.exists():
        return pixmap

    try:
        from PySide6.QtSvg import QSvgRenderer

        svg_text = svg_path.read_text(encoding="utf-8").replace("currentColor", color)
        renderer = QSvgRenderer(QByteArray(svg_text.encode("utf-8")))
        if not renderer.isValid():
            return pixmap
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter, QRectF(0, 0, size, size))
        painter.end()
    except Exception:
        pass
    return pixmap


def load_svg_icon(name: str, color: str = "#8e8e93", size: int = 18) -> QIcon:
    """단색 SVG 아이콘을 QIcon으로 반환한다."""
    return QIcon(load_svg_pixmap(name, color=color, size=size))


def apply_theme(app_or_widget, theme_name: str = "dark") -> None:
    """테마를 적용한다.

    "dark" / "light" 는 각 QSS 파일을 적용하고, 파일이 없으면 기존
    스타일시트를 지운다. 그 외 값은 스타일시트를 비운다.
    """
    name = (theme_name or "").lower()
    if name == "light":
        stylesheet = get_light_stylesheet()
    elif name == "dark":
        stylesheet = get_dark_stylesheet()
    else:
        app_or_widget.setStyleSheet("")
        return
    app_or_widget.setStyleSheet(stylesheet)
