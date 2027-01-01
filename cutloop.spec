# -*- mode: python ; coding: utf-8 -*-
"""CutLoop PyInstaller spec (onedir / onefile 지원).

빌드 모드는 환경 변수 ``CUTLOOP_BUILD_MODE`` 로 선택한다.

* ``installer`` (기본값, ``onedir``) — Windows 설치 프로그램 / macOS .app 번들용
* ``portable``  (``onefile``) — 단일 실행 파일 배포용

FFmpeg/FFprobe 는 ``FFMPEG_DIR`` (기본: ``build/ffmpeg``) 에서 번들 최상위의
``ffmpeg/`` 폴더로 복사된다. 공유 라이브러리 빌드(``*.dylib``/``*.so*``/``*.dll``)가
같은 디렉터리에 스테이징되어 있으면 상대 경로를 유지한 채 함께 포함한다.
"""

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(SPECPATH).resolve()

# 런타임에서 전혀 사용하지 않는 무거운 모듈/패키지.
# (media_studio/ 와 run.py 의 실제 import 기준: stdlib + PySide6 + yt_dlp 만 사용)
EXCLUDED_IMPORTS = [
    "tkinter",
    "_tkinter",
    "unittest",
    "pydoc",
    "pydoc_data",
    "doctest",
    "PIL",
    "PIL.Image",
    "pytest",
    "_pytest",
    "PyQt5",
    "PyQt6",
    # PySide6 — QtMultimedia(QtSvg 포함)에 필요 없는 모듈
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtWebView",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DQuick",
    "PySide6.Qt3DQuickExtras",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtPdfQuick",
    "PySide6.QtDesigner",
    "PySide6.QtUiTools",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtSerialBus",
    "PySide6.QtXml",
    "PySide6.QtHelp",
    "PySide6.QtNetworkAuth",
    "PySide6.QtHttpServer",
    "PySide6.QtLottie",
    "PySide6.QtScxml",
    "PySide6.QtStateMachine",
    "PySide6.QtRemoteObjects",
    "PySide6.QtTextToSpeech",
]

# 실제로 사용하는 Qt 모듈(정적 분석에서 놓치지 않도록 명시).
HIDDEN_IMPORTS = [
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtSvg",
]

# 번들에 남길 Qt 플러그인 카테고리.
KEPT_QT_PLUGIN_CATEGORIES = [
    "platforms",
    "platformthemes",
    "multimedia",
    "imageformats",
    "iconengines",
    "styles",
    "generic",
    "networkinformation",
    "tls",
]

# 공유 라이브러리/바인딩 파일명에서 제거할 Qt 모듈 접두어.
EXCLUDED_QT_LIBRARY_PREFIXES = [
    "3D",
    "WebEngine",
    "WebChannel",
    "WebSockets",
    "WebView",
    "Qml",
    "Quick",
    "Charts",
    "DataVisualization",
    "Graphs",
    "Pdf",
    "Designer",
    "UiTools",
    "Sql",
    "Test",
    "Bluetooth",
    "Nfc",
    "Positioning",
    "Location",
    "Sensors",
    "SerialPort",
    "SerialBus",
    "Xml",
    "Help",
    "NetworkAuth",
    "HttpServer",
    "Lottie",
    "Scxml",
    "StateMachine",
    "RemoteObjects",
    "TextToSpeech",
]

MODE = os.environ.get("CUTLOOP_BUILD_MODE", "installer").strip().lower()
ONEFILE = MODE in {"portable", "onefile", "single-file"}
IS_MACOS = sys.platform == "darwin"
IS_WINDOWS = os.name == "nt"


def _build_ffmpeg_binaries() -> list[tuple[str, str]]:
    """FFMPEG_DIR 의 ffmpeg/ffprobe 와 공유 라이브러리를 (원본, 번들경로) 로 변환."""
    ffmpeg_dir = Path(os.environ.get("FFMPEG_DIR", PROJECT_ROOT / "build" / "ffmpeg")).resolve()
    suffix = ".exe" if IS_WINDOWS else ""
    binaries: list[tuple[str, str]] = []

    for tool in ("ffmpeg", "ffprobe"):
        source = ffmpeg_dir / f"{tool}{suffix}"
        if source.is_file():
            binaries.append((str(source), "ffmpeg"))
        else:
            print(f"[cutloop.spec] 경고: {source} 파일이 없어 번들에서 제외합니다.")

    # FFmpeg 공유 라이브러리 빌드 대비(있을 때만 포함, 상대 디렉터리 유지).
    for pattern in ("*.dylib", "*.so", "*.so.*", "*.dll"):
        for library in sorted(ffmpeg_dir.rglob(pattern)):
            relative_parent = library.parent.relative_to(ffmpeg_dir)
            destination = os.path.join("ffmpeg", str(relative_parent))
            normalized = destination.replace("\\", "/")
            if normalized == "ffmpeg/.":
                destination = "ffmpeg"
            binaries.append((str(library), destination))

    return binaries


def _strip_qt_prefix(segment: str) -> str | None:
    for prefix in ("libQt6", "libQt", "Qt6", "Qt"):
        if segment.startswith(prefix):
            return segment[len(prefix):]
    return None


def _should_prune(destination: str) -> bool:
    """불필요한 Qt 번역/플러그인/라이브러리 항목인지 판별."""
    normalized = destination.replace("\\", "/")
    lower = normalized.lower()
    parts = [part for part in normalized.split("/") if part]

    # Qt 번역: 영어/한국어만 유지하고 나머지 언어 .qm 제거.
    if lower.endswith(".qm") and "/translations/" in f"/{lower}":
        stem = Path(normalized).stem
        return not (stem.endswith("_ko") or stem.endswith("_en"))

    # QML/Qt Quick 런타임 및 libexec(WebEngine helper 등)는 사용하지 않음.
    if "qml" in parts or "libexec" in parts:
        return True

    # 허용 목록에 없는 Qt 플러그인 카테고리 제거.
    if "plugins" in parts:
        index = parts.index("plugins")
        if index + 1 < len(parts):
            category = parts[index + 1]
            if category not in KEPT_QT_PLUGIN_CATEGORIES:
                return True

    # 제외 대상 Qt 공유 라이브러리/바인딩 제거.
    for part in parts:
        if part.startswith(("Qt", "libQt")):
            rest = _strip_qt_prefix(part)
            if rest and any(rest.startswith(prefix) for prefix in EXCLUDED_QT_LIBRARY_PREFIXES):
                return True

    return False


def _prune_toc(entries: list[tuple]) -> list[tuple]:
    return [entry for entry in entries if not _should_prune(str(entry[0]))]


assets_dir = PROJECT_ROOT / "media_studio" / "assets"
datas: list[tuple[str, str]] = [
    (str(assets_dir), os.path.join("media_studio", "assets")),
]
binaries = _build_ffmpeg_binaries()

analysis = Analysis(
    [str(PROJECT_ROOT / "run.py")],
    pathex=[str(PROJECT_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=HIDDEN_IMPORTS,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDED_IMPORTS,
    noarchive=False,
)

analysis.datas = _prune_toc(analysis.datas)
analysis.binaries = _prune_toc(analysis.binaries)

pyz = PYZ(analysis.pure)

if ONEFILE:
    exe = EXE(
        pyz,
        analysis.scripts,
        analysis.binaries,
        analysis.datas,
        [],
        name="CutLoop",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
    )
    bundle_target = exe
else:
    exe = EXE(
        pyz,
        analysis.scripts,
        [],
        exclude_binaries=True,
        name="CutLoop",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
    )
    collect = COLLECT(
        exe,
        analysis.binaries,
        analysis.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name="CutLoop",
    )
    bundle_target = collect

if IS_MACOS:
    app = BUNDLE(
        bundle_target,
        name="CutLoop.app",
        icon=None,
        bundle_identifier="com.cutloop.app",
        info_plist={
            "NSHighResolutionCapable": True,
        },
    )
