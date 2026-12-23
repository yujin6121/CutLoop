"""중간 우선순위 수정 사항 테스트 (임시 파일/프록시 정리 + UI 테마 마무리).

- TempFileManager: CutLoop 기본 prefix, register_file 중복 없는 추적,
  존재하지 않는/이미 삭제된 경로의 안전한 정리
- PreviewPanel: AV1 프록시 파일이 저장소 로컬 tmp/proxies 가 아닌
  TempFileManager 임시 디렉터리의 proxies/ 에 생성되고 정리 대상으로 등록됨
- VideoPage: "사용자 비트레이트" 폼 행(라벨+스핀박스) 초기 숨김 및 선택 시 표시
- video/audio/gif/image 페이지: 인라인 setStyleSheet 제로화,
  dark/light QSS 의 #pageStatusLabel / #fieldHint 셀렉터 정의
"""

from pathlib import Path
import tempfile

import pytest
from PySide6.QtWidgets import QApplication

from media_studio.gui.styles import get_dark_stylesheet, get_light_stylesheet
from media_studio.media_info.ffprobe import MediaInfo
from media_studio.temp_files.temp_file_manager import TempFileManager

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# 인라인 스타일이 완전히 제거되어야 하는 페이지 파일
PAGE_FILES = [
    "media_studio/gui/video_page.py",
    "media_studio/gui/audio_page.py",
    "media_studio/gui/gif_page.py",
    "media_studio/gui/image_page.py",
]


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


# ---------------------------------------------------------------------------
# 1. TempFileManager: cutloop_ prefix, register_file, safe cleanup
# ---------------------------------------------------------------------------


def test_default_prefix_is_cutloop():
    """기본 prefix 가 cutloop_ 이어야 한다 (media_studio_ → cutloop_ 변경)."""
    manager = TempFileManager()
    assert manager.temp_dir == Path(tempfile.gettempdir()) / "cutloop_"
    assert manager.temp_dir.name == "cutloop_"
    manager.cleanup_all()


def test_create_temp_dir_default_prefix_inside_temp_dir():
    """create_temp_dir 는 기본 prefix 로 temp_dir 안에 디렉터리를 만든다."""
    manager = TempFileManager(prefix="cutloop_dir_")
    sub = manager.create_temp_dir()
    try:
        assert sub.parent == manager.temp_dir
        assert sub.exists() and sub.is_dir()
    finally:
        manager.cleanup(sub)


def test_register_file_tracks_without_duplicates():
    """register_file 는 같은 경로를 중복 추적하지 않는다."""
    manager = TempFileManager(prefix="cutloop_reg_")
    proxy = manager.temp_dir / "proxies" / "clip_h264_proxy.mp4"

    returned = manager.register_file(proxy)
    assert returned == proxy
    manager.register_file(proxy)  # 중복 등록 시도
    manager.register_file(Path(proxy))  # 동등한 경로도 중복으로 본다

    assert manager._created_files.count(proxy) == 1
    assert manager.is_cleanup_needed() is True
    manager.cleanup_all()


def test_register_file_normalizes_to_path():
    """문자열 경로도 Path 로 정규화되어 추적된다."""
    manager = TempFileManager(prefix="cutloop_reg2_")
    registered = manager.register_file(str(manager.temp_dir / "x.mp4"))
    assert isinstance(registered, Path)
    manager.cleanup_all()


def test_cleanup_all_removes_registered_files_safely():
    """cleanup_all 은 등록된 파일을 삭제하고, 없는 경로도 안전하게 처리한다."""
    manager = TempFileManager(prefix="cutloop_clean_")
    existing = manager.create_temp_file(suffix=".mp4")
    existing.write_text("proxy data", encoding="utf-8")
    missing = manager.temp_dir / "never_created.mp4"
    manager.register_file(missing)
    manager.register_file(existing)  # create_temp_file 이 이미 추적 → 중복 아님

    assert len(manager._created_files) == 2
    removed = manager.cleanup_all()

    assert not existing.exists()
    assert not missing.exists()  # 여전히 없음 — 오류 없음
    assert len(manager._created_files) == 0
    assert removed == 2


def test_cleanup_handles_already_deleted_and_untracked_paths():
    """이미 삭제된 경로와 추적 목록에 없는 경로도 예외 없이 정리된다."""
    manager = TempFileManager(prefix="cutloop_gone_")
    p = manager.create_temp_file()
    p.unlink()  # 수동 삭제

    assert manager.cleanup(p) is True
    assert p not in manager._created_files

    # 중복/미추적 경로 정리도 예외를 던지지 않는다
    manager.cleanup(p)
    manager.cleanup(manager.temp_dir / "unknown.bin")
    assert manager.cleanup_all() == 0
    assert manager.is_cleanup_needed() is False


# ---------------------------------------------------------------------------
# 2. PreviewPanel: AV1 proxy under TempFileManager temp_dir
# ---------------------------------------------------------------------------


def _make_av1_panel(qapp, tmp_path, prefix):
    """AV1 MediaInfo 를 가진 PreviewPanel 과 대상 파일 경로를 만든다."""
    from media_studio.gui.preview_panel import PreviewPanel

    tfm = TempFileManager(prefix=prefix)
    panel = PreviewPanel(temp_file_manager=tfm)
    source = tmp_path / "av1_clip.mp4"
    source.write_bytes(b"\x00\x00\x00\x18ftypisom")  # 더미 파일 (재생은 안 함)
    panel.current_file_path = str(source)
    panel.current_media_info = MediaInfo(
        path=str(source), codec_name="av1", video_codec="av1"
    )
    return panel, tfm, source


def test_proxy_file_path_is_inside_temp_manager_dir(qapp, tmp_path):
    """프록시 경로는 TempFileManager 임시 디렉터리의 proxies/ 아래여야 한다."""
    panel, tfm, source = _make_av1_panel(qapp, tmp_path, "cutloop_proxy_")

    proxy = panel._proxy_file_path(str(source))

    assert proxy == tfm.temp_dir / "proxies" / "av1_clip_h264_proxy.mp4"
    assert proxy.parent == tfm.temp_dir / "proxies"
    # 저장소(repo) 로컬 tmp/proxies 가 아니어야 한다
    assert not str(proxy).startswith(str(PROJECT_ROOT / "tmp"))
    assert "tmp/proxies" not in str(proxy)
    panel.deleteLater()
    tfm.cleanup_all()


def test_default_temp_file_manager_created_when_omitted(qapp):
    """temp_file_manager 를 넘기지 않으면 기본 TempFileManager 가 생성된다."""
    from media_studio.gui.preview_panel import PreviewPanel

    panel = PreviewPanel()
    try:
        assert isinstance(panel.temp_file_manager, TempFileManager)
        assert panel.temp_file_manager.temp_dir.name == "cutloop_"
    finally:
        panel.deleteLater()
        panel.temp_file_manager.cleanup_all()


def test_ensure_playback_compatible_registers_proxy_for_cleanup(
    qapp, tmp_path, monkeypatch
):
    """_ensure_playback_compatible 가 프록시 경로를 정리 대상으로 등록한다."""
    from media_studio.gui import preview_panel as pp

    # 실제 ffmpeg 변환(스레드) 대신 워커 시작만 막는다 — 경로/등록만 검증.
    monkeypatch.setattr(pp._ProxyConvertWorker, "start", lambda self: None)

    panel, tfm, source = _make_av1_panel(qapp, tmp_path, "cutloop_av1reg_")
    try:
        result = panel._ensure_playback_compatible(str(source))
        # 변환 전이므로 원본 경로를 그대로 반환한다
        assert result == str(source)

        expected_proxy = tfm.temp_dir / "proxies" / "av1_clip_h264_proxy.mp4"
        # proxies 하위 디렉터리가 생성되었고, 프록시가 정리 대상으로 등록됨
        assert expected_proxy.parent.exists()
        assert expected_proxy.parent.parent == tfm.temp_dir
        assert expected_proxy in tfm._created_files

        # 워커가 등록된 프록시 경로로 변환을 시작한다
        assert panel._proxy_worker is not None
        assert panel._proxy_worker.proxy_path == str(expected_proxy)
    finally:
        panel.deleteLater()
        tfm.cleanup_all()


def test_ensure_playback_compatible_reuses_existing_proxy(qapp, tmp_path):
    """이미 변환된 프록시가 있으면 워커 없이 즉시 프록시를 사용한다."""
    panel, tfm, source = _make_av1_panel(qapp, tmp_path, "cutloop_av1reuse_")
    try:
        proxy = panel._proxy_file_path(str(source))
        proxy.parent.mkdir(parents=True, exist_ok=True)
        proxy.write_bytes(b"existing proxy")

        result = panel._ensure_playback_compatible(str(source))
        assert result == str(proxy)
        assert panel._proxy_worker is None
        assert proxy in tfm._created_files  # 즉시 사용분도 정리 대상
    finally:
        panel.deleteLater()
        tfm.cleanup_all()


def test_ensure_playback_compatible_ignores_non_av1(qapp, tmp_path):
    """AV1 이 아닌 파일은 프록시 변환 없이 원본을 반환한다."""
    panel, tfm, source = _make_av1_panel(qapp, tmp_path, "cutloop_av1skip_")
    panel.current_media_info = MediaInfo(
        path=str(source), codec_name="h264", video_codec="h264"
    )
    try:
        assert panel._ensure_playback_compatible(str(source)) == str(source)
        assert panel._proxy_worker is None
        assert tfm._created_files == []
    finally:
        panel.deleteLater()
        tfm.cleanup_all()


# ---------------------------------------------------------------------------
# 3. VideoPage: "사용자 비트레이트" form row visibility
# ---------------------------------------------------------------------------


def test_video_page_bitrate_row_hidden_initially(qapp):
    """초기에는 "사용자 비트레이트" 행(라벨+스핀박스) 전체가 숨겨져야 한다."""
    from media_studio.gui.video_page import VideoPage

    page = VideoPage()
    try:
        assert hasattr(page, "settings_form")
        label = page.settings_form.labelForField(page.bitrate_spin)
        assert label is not None, "비트레이트 라벨이 폼에 연결되어야 한다"

        assert page.settings_form.isRowVisible(page.bitrate_spin) is False
        assert not page.bitrate_spin.isVisibleTo(page)
        assert not label.isVisibleTo(page), "라벨까지 함께 숨겨져야 한다"
        assert not page.bitrate_spin.isEnabled()
    finally:
        page.deleteLater()


def test_video_page_bitrate_row_shows_when_user_bitrate_selected(qapp):
    """"사용자 비트레이트" 선택 시 행 전체가 표시되고, 해제 시 다시 숨겨진다."""
    from media_studio.gui.video_page import VideoPage

    page = VideoPage()
    try:
        label = page.settings_form.labelForField(page.bitrate_spin)

        page.quality_combo.setCurrentText("사용자 비트레이트")
        assert page.settings_form.isRowVisible(page.bitrate_spin) is True
        assert page.bitrate_spin.isVisibleTo(page.options_dialog)
        assert label.isVisibleTo(page.options_dialog)
        assert page.bitrate_spin.isEnabled()

        page.quality_combo.setCurrentText("보통 화질 · 권장 (23)")
        assert page.settings_form.isRowVisible(page.bitrate_spin) is False
        assert not page.bitrate_spin.isVisibleTo(page.options_dialog)
        assert not label.isVisibleTo(page.options_dialog)
        assert not page.bitrate_spin.isEnabled()
    finally:
        page.deleteLater()


# ---------------------------------------------------------------------------
# 4. Inline styles removed + QSS selectors defined
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("rel_path", PAGE_FILES)
def test_page_files_have_zero_inline_setstylesheet(rel_path):
    """페이지 파일에는 인라인 setStyleSheet 호출이 하나도 없어야 한다."""
    source = (PROJECT_ROOT / rel_path).read_text(encoding="utf-8")
    assert "setStyleSheet(" not in source, f"{rel_path} 에 인라인 스타일이 남아 있습니다"


@pytest.mark.parametrize("selector", ["#pageStatusLabel", "#fieldHint"])
def test_theme_qss_define_status_and_hint_selectors(selector):
    """dark/light QSS 모두 #pageStatusLabel 과 #fieldHint 를 정의한다."""
    dark = get_dark_stylesheet()
    light = get_light_stylesheet()
    assert selector in dark, f"dark.qss 에 '{selector}' 누락"
    assert selector in light, f"light.qss 에 '{selector}' 누락"


def test_theme_qss_muted_colors_are_theme_specific():
    """두 테마의 상태/힌트 색상이 각 테마에 맞는 muted 색을 쓰는지 확인한다."""
    dark = get_dark_stylesheet()
    light = get_light_stylesheet()

    # Dark: 밝은 muted 색, Light: 어두운 muted 색 (서로 교차 사용 금지)
    assert "#aeaeb2" in dark.split("#pageStatusLabel")[1].split("}")[0]
    assert "#515154" in light.split("#pageStatusLabel")[1].split("}")[0]
    assert "#52525b" not in dark.split("#pageStatusLabel")[1].split("}")[0]
    assert "#a1a1aa" not in light.split("#pageStatusLabel")[1].split("}")[0]
