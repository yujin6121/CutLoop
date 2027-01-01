"""번들/배포 설정 검증: cutloop.spec, requirements, 빌드 스크립트."""

from __future__ import annotations

import ast
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = PROJECT_ROOT / "cutloop.spec"
REQUIREMENTS_PATH = PROJECT_ROOT / "requirements.txt"
REQUIREMENTS_DEV_PATH = PROJECT_ROOT / "requirements-dev.txt"
MACOS_BUILD_PATH = PROJECT_ROOT / "scripts" / "build_macos.sh"
WINDOWS_BUILD_PATH = PROJECT_ROOT / "scripts" / "build_windows.bat"
INSTALLER_PATH = PROJECT_ROOT / "scripts" / "cutloop_installer.iss"


def _spec_constants() -> dict[str, object]:
    tree = ast.parse(SPEC_PATH.read_text(encoding="utf-8"), filename=str(SPEC_PATH))
    constants: dict[str, object] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name):
                try:
                    constants[target.id] = ast.literal_eval(node.value)
                except (ValueError, SyntaxError):
                    continue
    return constants


def test_spec_is_valid_python_and_has_build_modes() -> None:
    source = SPEC_PATH.read_text(encoding="utf-8")
    compile(source, str(SPEC_PATH), "exec")

    assert "CUTLOOP_BUILD_MODE" in source
    assert "portable" in source and "installer" in source
    assert "FFMPEG_DIR" in source
    assert "media_studio" in source and "assets" in source
    assert "EXE(" in source and "COLLECT(" in source and "BUNDLE(" in source


def test_spec_excludes_unused_heavy_modules() -> None:
    constants = _spec_constants()
    excluded = set(constants["EXCLUDED_IMPORTS"])
    required_excludes = {
        "tkinter",
        "unittest",
        "pydoc",
        "doctest",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtQuick3D",
        "PySide6.Qt3DCore",
        "PySide6.QtCharts",
        "PySide6.QtPdf",
        "PySide6.QtDesigner",
        "PySide6.QtSql",
        "PySide6.QtTest",
        "PySide6.QtBluetooth",
        "PySide6.QtNfc",
        "PySide6.QtPositioning",
        "PySide6.QtSensors",
        "PySide6.QtSerialPort",
        "PySide6.QtWebChannel",
        "PySide6.QtWebSockets",
        "PySide6.QtXml",
    }
    assert required_excludes <= excluded
    # 런타임에서 사용하지 않는 Pillow 는 개발 의존성으로만 둔다.
    assert "PIL" in excluded


def test_spec_keeps_required_qt_modules_and_plugins() -> None:
    constants = _spec_constants()
    excluded = set(constants["EXCLUDED_IMPORTS"])
    hidden = set(constants["HIDDEN_IMPORTS"])
    kept_plugins = set(constants["KEPT_QT_PLUGIN_CATEGORIES"])

    required_qt = {
        "PySide6.QtCore",
        "PySide6.QtGui",
        "PySide6.QtWidgets",
        "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets",
        "PySide6.QtSvg",
    }
    assert required_qt <= hidden
    assert not (required_qt & excluded)

    assert {"platforms", "multimedia", "imageformats", "iconengines", "styles"} <= kept_plugins


def test_requirements_separate_runtime_and_dev_dependencies() -> None:
    runtime = [
        line.strip()
        for line in REQUIREMENTS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    dev_text = REQUIREMENTS_DEV_PATH.read_text(encoding="utf-8")

    assert not any(re.match(r"^(?:Pillow|PIL)\b", line, re.IGNORECASE) for line in runtime)
    assert any(line.lower().startswith("pyside6") for line in runtime)
    assert any(line.lower().startswith("yt-dlp") for line in runtime)

    assert "-r requirements.txt" in dev_text
    assert re.search(r"^Pillow\b", dev_text, re.MULTILINE | re.IGNORECASE)


def test_runtime_does_not_import_pillow() -> None:
    files = [PROJECT_ROOT / "run.py", *PROJECT_ROOT.joinpath("media_studio").rglob("*.py")]
    pattern = re.compile(r"^\s*(?:from\s+PIL(?:\.[\w.]+)?\s+import|import\s+PIL\b)", re.MULTILINE)
    offenders = [str(path.relative_to(PROJECT_ROOT)) for path in files if pattern.search(path.read_text(encoding="utf-8"))]
    assert offenders == []


def test_macos_build_uses_spec_dmg_compression_and_keeps_ffmpeg() -> None:
    source = MACOS_BUILD_PATH.read_text(encoding="utf-8")
    assert "cutloop.spec" in source
    assert "CUTLOOP_BUILD_MODE" in source
    assert "FFMPEG_DIR" in source
    assert "ffmpeg.martin-riedl.de" in source
    assert "-format UDZO" in source
    assert "-imagekey zlib-level=9" in source


def test_windows_build_uses_spec_and_keeps_ffmpeg() -> None:
    source = WINDOWS_BUILD_PATH.read_text(encoding="utf-8")
    assert "cutloop.spec" in source
    assert 'set "CUTLOOP_BUILD_MODE=portable"' in source
    assert 'set "CUTLOOP_BUILD_MODE=installer"' in source
    assert "FFMPEG_DIR" in source
    assert "gyan.dev/ffmpeg" in source


def _paren_delta(line: str) -> int:
    delta = 0
    in_quotes = False
    index = 0
    while index < len(line):
        char = line[index]
        if char == '"':
            in_quotes = not in_quotes
        elif not in_quotes:
            if char == "^":
                index += 1
            elif char == "(":
                delta += 1
            elif char == ")":
                delta -= 1
        index += 1
    return delta


def _echo_paren_violations(text: str) -> list[tuple[int, str]]:
    depth = 0
    violations: list[tuple[int, str]] = []
    for lineno, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("::") or stripped.lower().startswith("rem "):
            continue
        is_echo = stripped.lower().startswith("echo") and (
            len(stripped) == 4 or stripped[4] in " \t."
        )
        if depth > 0 and is_echo and re.search(r"(?<!\^)\)", stripped):
            violations.append((lineno, raw))
        depth = max(0, depth + _paren_delta(stripped))
    return violations


def test_windows_echo_has_no_closing_paren_inside_if_blocks() -> None:
    # 테스트 자체가 실제 위반을 잡는지 먼저 확인한다.
    bad_batch = 'if errorlevel 1 (\n    echo [error] failed (reason)\n)\n'
    assert _echo_paren_violations(bad_batch)

    source = WINDOWS_BUILD_PATH.read_text(encoding="utf-8")
    assert _echo_paren_violations(source) == []


def test_inno_setup_uses_solid_lzma2_ultra64() -> None:
    source = INSTALLER_PATH.read_text(encoding="utf-8")
    assert re.search(r"^Compression=lzma2/ultra64$", source, re.MULTILINE)
    assert re.search(r"^SolidCompression=yes$", source, re.MULTILINE)
