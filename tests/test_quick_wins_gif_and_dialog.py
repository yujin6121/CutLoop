"""빠른 승리(Quick Wins) 기능 테스트: GIF 최적화/인라인 미리보기 + 대기열 추가.

- GifPage.optimize_combo: 3종 최적화 모드(none/balanced/max), 기본값 balanced,
  _on_generate_clicked() 가 선택된 optimize 값을 emit 하는지 검증
- GifPage.set_completed_output(): 빠른 열기 버튼 활성화, 결과 카드 표시,
  파일 크기(MB) 표시, QMovie 인라인 미리보기 연결 검증 (Pillow 실제 GIF 사용)
- UrlDownloadDialog.queue_download_btn: 초기 비활성 → info_ready 활성,
  queue_requested 페이로드(url/output_dir/audio_only/quality/format/
  output_template/title)와 accept() 종료 검증
- gif_page.py / url_download_dialog.py 인라인 setStyleSheet 제로화,
  dark/light QSS 의 #gifResultFrame / #gifResultPreview 셀렉터 정의 검증
"""

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QMovie
from PySide6.QtWidgets import QApplication, QDialog, QWidget

from media_studio.config.settings_manager import SettingsManager
from media_studio.downloaders.yt_dlp_downloader import OnlineVideoInfo
from media_studio.gui.styles import get_dark_stylesheet, get_light_stylesheet
from media_studio.processors.gif_processor import (
    OPTIMIZE_BALANCED,
    OPTIMIZE_MAX,
    OPTIMIZE_NONE,
)
from media_studio.utils.validators import sanitize_filename

PROJECT_ROOT = Path(__file__).resolve().parents[1]

INLINE_STYLE_FREE_FILES = [
    "media_studio/gui/gif_page.py",
    "media_studio/gui/url_download_dialog.py",
]

GIF_QSS_SELECTORS = ["#gifResultFrame", "#gifResultPreview"]


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture()
def gif_page(qapp, tmp_path):
    from media_studio.gui.gif_page import GifPage

    mgr = SettingsManager(data_dir=str(tmp_path / "settings"))
    page = GifPage(settings_manager=mgr)
    yield page
    page.deleteLater()


def _make_animated_gif(path: Path, width: int = 64, height: int = 48) -> Path:
    """Pillow 로 2프레임짜리 실제 애니메이션 GIF를 만든다."""
    PILImage = pytest.importorskip("PIL.Image")
    frame_a = PILImage.new("RGB", (width, height), (220, 40, 40))
    frame_b = PILImage.new("RGB", (width, height), (40, 90, 220))
    frame_a.save(
        path,
        format="GIF",
        save_all=True,
        append_images=[frame_b],
        duration=200,
        loop=0,
    )
    assert path.exists() and path.stat().st_size > 0
    return path


# ---------------------------------------------------------------------------
# 1. GifPage.optimize_combo
# ---------------------------------------------------------------------------


def test_optimize_combo_defaults_to_balanced(qapp, gif_page):
    combo = gif_page.optimize_combo
    assert combo.count() == 3
    assert combo.currentData() == OPTIMIZE_BALANCED
    assert [combo.itemData(i) for i in range(combo.count())] == [
        OPTIMIZE_BALANCED,
        OPTIMIZE_MAX,
        OPTIMIZE_NONE,
    ]


def test_optimize_combo_labels_are_korean(qapp, gif_page):
    combo = gif_page.optimize_combo
    assert "표준 최적화" in combo.itemText(0)
    # gifsicle 미설치 환경이면 안내 문구가 포함된다
    max_label = combo.itemText(1)
    assert "최대 압축" in max_label
    none_label = combo.itemText(2)
    assert "최적화 없음" in none_label


def test_generate_emits_selected_optimize_value(qapp, gif_page, tmp_path):
    """_on_generate_clicked() 는 콤보에서 선택한 optimize 값을 emit 해야 한다."""
    source = tmp_path / "input.mp4"
    source.write_bytes(b"dummy video")
    out = tmp_path / "out.gif"

    gif_page.file_path_edit.setText(str(source))
    gif_page.output_path_edit.setText(str(out))

    received: list[dict] = []
    gif_page.convert_requested.connect(received.append)

    # 기본값(balanced)
    gif_page._on_generate_clicked()
    assert len(received) == 1
    assert received[0]["optimize"] == OPTIMIZE_BALANCED

    # none 선택
    gif_page.optimize_combo.setCurrentIndex(2)
    assert gif_page.optimize_combo.currentData() == OPTIMIZE_NONE
    gif_page._on_generate_clicked()
    assert len(received) == 2
    assert received[1]["optimize"] == OPTIMIZE_NONE

    # max 선택
    gif_page.optimize_combo.setCurrentIndex(1)
    assert gif_page.optimize_combo.currentData() == OPTIMIZE_MAX
    gif_page._on_generate_clicked()
    assert len(received) == 3
    assert received[2]["optimize"] == OPTIMIZE_MAX


def test_generate_payload_still_has_core_gif_settings(qapp, gif_page, tmp_path):
    source = tmp_path / "input.mp4"
    source.write_bytes(b"dummy video")
    gif_page.file_path_edit.setText(str(source))
    gif_page.output_path_edit.setText(str(tmp_path / "out.gif"))

    received: list[dict] = []
    gif_page.convert_requested.connect(received.append)
    gif_page._on_generate_clicked()

    payload = received[0]
    assert payload["type"] == "gif"
    assert payload["input_path"] == str(source)
    assert payload["output_path"] == str(tmp_path / "out.gif")
    for key in ("start_time", "end_time", "fps", "width", "height", "colors", "dither", "loop"):
        assert key in payload


# ---------------------------------------------------------------------------
# 2. GifPage.set_completed_output (quick-open + inline QMovie preview)
# ---------------------------------------------------------------------------


def test_quick_open_buttons_disabled_initially(qapp, gif_page):
    assert gif_page.open_file_btn.isEnabled() is False
    assert gif_page.open_folder_btn.isEnabled() is False
    assert gif_page.result_frame.isHidden() is True
    assert gif_page._gif_movie is None


def test_set_completed_output_enables_buttons_and_shows_result_card(
    qapp, gif_page, tmp_path
):
    gif_path = _make_animated_gif(tmp_path / "result.gif")

    gif_page.set_completed_output(str(gif_path))

    assert gif_page.last_output_path == str(gif_path)
    assert gif_page.open_file_btn.isEnabled() is True
    assert gif_page.open_folder_btn.isEnabled() is True
    assert gif_page.result_frame.isHidden() is False

    # 파일명 + MB 크기 표시
    info_text = gif_page.gif_result_info_label.text()
    assert "result.gif" in info_text
    size_mb = gif_path.stat().st_size / (1024 * 1024)
    assert f"{size_mb:.2f} MB" in info_text

    # QMovie 연결 및 재생 상태
    movie = gif_page._gif_movie
    assert movie is not None
    assert movie.isValid() is True
    assert gif_page.gif_preview_label.movie() is movie
    assert movie.state() == QMovie.MovieState.Paused
    gif_page.show()
    assert movie.state() == QMovie.MovieState.Running
    gif_page.hide()
    assert movie.state() == QMovie.MovieState.Paused

    # 결과 카드가 폼 안에 들어있다 (objectName 시맨틱 스타일링 대상)
    assert gif_page.result_frame.objectName() == "gifResultFrame"
    assert gif_page.gif_preview_label.objectName() == "gifResultPreview"
    assert gif_page.gif_result_info_label.objectName() == "fieldHint"


def test_set_completed_output_scales_movie_to_max_height(qapp, gif_page, tmp_path):
    """세로로 긴 GIF 는 비율을 유지한 채 높이 상한(180px) 이하로 축소된다."""
    gif_path = _make_animated_gif(tmp_path / "tall.gif", width=120, height=400)

    gif_page.set_completed_output(str(gif_path))

    movie = gif_page._gif_movie
    assert movie is not None
    scaled = movie.scaledSize()
    assert scaled.isValid() and not scaled.isEmpty()
    assert scaled.height() <= 180
    # 비율 유지 확인 (120:400 → 54:180)
    assert scaled.width() == 54
    # 미리보기 라벨도 180px 로 상한이 걸려 있다
    assert gif_page.gif_preview_label.maximumHeight() == 180
    assert bool(gif_page.gif_preview_label.alignment() & Qt.AlignmentFlag.AlignHCenter)


def test_set_completed_output_clears_previous_movie(qapp, gif_page, tmp_path):
    """연속 호출 시 이전 QMovie 를 정리하고 새 무비로 교체한다."""
    first = _make_animated_gif(tmp_path / "first.gif")
    second = _make_animated_gif(tmp_path / "second.gif", width=80, height=60)

    gif_page.set_completed_output(str(first))
    old_movie = gif_page._gif_movie
    assert old_movie is not None

    gif_page.set_completed_output(str(second))
    new_movie = gif_page._gif_movie
    assert new_movie is not None and new_movie is not old_movie
    assert old_movie.state() == QMovie.MovieState.NotRunning
    assert gif_page.gif_preview_label.movie() is new_movie


def test_set_completed_output_with_missing_file_disables_everything(
    qapp, gif_page, tmp_path
):
    """완료 파일이 존재하지 않으면 버튼/카드가 모두 비활성·숨김 상태를 유지한다."""
    gif_page.set_completed_output(str(tmp_path / "never_made.gif"))

    assert gif_page.open_file_btn.isEnabled() is False
    assert gif_page.open_folder_btn.isEnabled() is False
    assert gif_page.result_frame.isHidden() is True
    assert gif_page._gif_movie is None


def test_open_path_helpers_exist(qapp, gif_page):
    """빠른 열기 핸들러가 플랫폼 안전하게 구현되어 있다 (호출 가능 + no-op 안전)."""
    # 출력물이 없는 상태에서 호출해도 예외가 없어야 한다
    gif_page._open_output_file()
    gif_page._open_output_folder()
    assert callable(gif_page._open_output_file)
    assert callable(gif_page._open_output_folder)


# ---------------------------------------------------------------------------
# 3. UrlDownloadDialog: 대기열에 추가 (queue_requested)
# ---------------------------------------------------------------------------


@pytest.fixture()
def dialog(qapp, tmp_path):
    from media_studio.gui.url_download_dialog import UrlDownloadDialog

    dlg = UrlDownloadDialog(
        url="https://example.com/queue-test",
        output_dir=str(tmp_path),
        auto_fetch=False,
    )
    yield dlg
    UrlDownloadDialog._active_workers.clear()
    dlg.deleteLater()


def _info_ready(dialog, title: str = "Queue Test Video") -> None:
    info = OnlineVideoInfo(
        url=dialog.url,
        title=title,
        duration=95.0,
        uploader="Test Channel",
        thumbnail=None,
        available_resolutions=["720p"],
    )
    dialog._on_info_ready(info, b"")


def test_queue_button_disabled_until_info_ready(qapp, dialog):
    assert dialog.queue_download_btn.isEnabled() is False
    assert dialog.start_download_btn.isEnabled() is False

    _info_ready(dialog)

    assert dialog.queue_download_btn.isEnabled() is True
    assert dialog.start_download_btn.isEnabled() is True


def test_queue_button_reenabled_on_download_failure(qapp, dialog, monkeypatch):
    from media_studio.gui import url_download_dialog as udd

    # 모달 QMessageBox 가 오프스크린 테스트를 블록하지 않도록 스텁한다
    monkeypatch.setattr(udd.QMessageBox, "critical", lambda *a, **k: None)

    _info_ready(dialog)
    dialog._on_download_failed("network broke")
    assert dialog.queue_download_btn.isEnabled() is True
    assert dialog.start_download_btn.isEnabled() is True


def test_queue_download_emits_payload_and_accepts(qapp, dialog, tmp_path):
    """queue_requested 가 올바른 dict 를 emit 하고 accept() 로 닫힌다."""
    _info_ready(dialog)

    queued_dir = tmp_path / "queued"
    dialog.save_dir_edit.setText(str(queued_dir))

    received: list[dict] = []
    dialog.queue_requested.connect(received.append)

    dialog.queue_download_btn.click()

    assert len(received) == 1
    payload = received[0]
    assert payload["url"] == "https://example.com/queue-test"
    assert payload["output_dir"] == str(queued_dir)
    # 저장 폴더가 미리 생성되어 있어야 한다
    assert queued_dir.is_dir()
    assert payload["audio_only"] is False
    assert payload["quality"] == "best"
    assert payload["format"] == "mp3"
    assert payload["output_template"] == (
        f"{sanitize_filename('Queue Test Video')}.%(ext)s"
    )
    assert payload["output_template"].endswith(".%(ext)s")
    assert payload["title"] == "Queue Test Video"

    # accept() 로 닫혀 사용자가 계속 작업할 수 있다
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_queue_download_audio_only_payload(qapp, dialog, tmp_path):
    """오디오만 추출 선택 시 audio_only=True 와 설정된 포맷이 전달된다."""
    _info_ready(dialog)
    dialog.radio_audio.setChecked(True)

    received: list[dict] = []
    dialog.queue_requested.connect(received.append)
    dialog.queue_download_btn.click()

    payload = received[0]
    assert payload["audio_only"] is True
    assert payload["format"] == "mp3"


def test_queue_download_respects_selected_quality(qapp, dialog, tmp_path):
    """화질 콤보에서 선택한 해상도가 quality 로 전달된다."""
    _info_ready(dialog)
    dialog.quality_combo.setCurrentText("720p")

    received: list[dict] = []
    dialog.queue_requested.connect(received.append)
    dialog.queue_download_btn.click()

    assert received[0]["quality"] == "720p"


def test_queue_download_without_info_is_noop(qapp, dialog):
    """영상 정보가 없으면 아무것도 emit 하지 않고 닫히지도 않는다."""
    received: list[dict] = []
    dialog.queue_requested.connect(received.append)
    dialog.queue_download_btn.click()
    assert received == []
    assert dialog.result() != QDialog.DialogCode.Accepted


def test_queue_button_has_no_inline_styles(qapp, dialog):
    """다이얼로그의 어떤 위젯도 인라인 스타일시트를 갖지 않는다."""
    widgets = [dialog]
    widgets.extend(dialog.findChildren(QWidget))
    for w in widgets:
        assert w.styleSheet() == ""


# ---------------------------------------------------------------------------
# 4. Inline setStyleSheet 제로화 + QSS 셀렉터 정의
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("rel_path", INLINE_STYLE_FREE_FILES)
def test_quick_win_files_have_zero_inline_setstylesheet(rel_path):
    source = (PROJECT_ROOT / rel_path).read_text(encoding="utf-8")
    assert "setStyleSheet(" not in source, f"{rel_path} 에 인라인 스타일이 남아 있습니다"


@pytest.mark.parametrize("selector", GIF_QSS_SELECTORS)
def test_theme_qss_define_gif_result_selectors(selector):
    """dark/light QSS 모두 GIF 결과 카드 셀렉터를 정의한다."""
    dark = get_dark_stylesheet()
    light = get_light_stylesheet()
    assert selector in dark, f"dark.qss 에 '{selector}' 누락"
    assert selector in light, f"light.qss 에 '{selector}' 누락"


def test_theme_qss_gif_result_colors_are_theme_specific():
    """GIF 결과 카드 색상이 각 테마에 맞게 정의되어 있다."""
    dark = get_dark_stylesheet()
    light = get_light_stylesheet()

    dark_frame = dark.split("#gifResultFrame")[1].split("}")[0]
    light_frame = light.split("#gifResultFrame")[1].split("}")[0]

    assert "#1c1c1e" in dark_frame
    assert "#2c2c2e" in dark_frame
    assert "#ffffff" in light_frame
    assert "#e5e5ea" in light_frame

    dark_preview = dark.split("#gifResultPreview")[1].split("}")[0]
    light_preview = light.split("#gifResultPreview")[1].split("}")[0]
    assert "max-height: 180px" in dark_preview
    assert "max-height: 180px" in light_preview
