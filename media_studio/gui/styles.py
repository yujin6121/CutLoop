"""UI 테마 및 스타일시트 로더."""

from pathlib import Path

_STYLES_DIR = Path(__file__).resolve().parent.parent / "assets" / "styles"


def _load_stylesheet(filename: str) -> str:
    """스타일 디렉터리에서 QSS 파일을 읽어 반환한다 (없으면 빈 문자열)."""
    qss_path = _STYLES_DIR / filename
    if qss_path.exists():
        try:
            return qss_path.read_text(encoding="utf-8")
        except OSError:
            pass
    return ""


def get_dark_stylesheet() -> str:
    """Dark 테마 QSS 문자열을 반환한다."""
    return _load_stylesheet("dark.qss")


def get_light_stylesheet() -> str:
    """Light 테마 QSS 문자열을 반환한다."""
    return _load_stylesheet("light.qss")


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
