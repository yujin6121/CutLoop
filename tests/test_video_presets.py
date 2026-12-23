"""동영상 용량 맞춤 / 비율 크롭 원클릭 프리셋 단위 테스트."""

import pytest
from PySide6.QtWidgets import QApplication

from media_studio.gui.video_page import VideoPage
from media_studio.processors.mp4_processor import Mp4Processor


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_mp4_processor_target_size_bitrate_calculation():
    proc = Mp4Processor()
    v_kbps, a_kbps = proc.calculate_target_bitrates(target_size_mb=10.0, duration_sec=60.0, include_audio=True)
    # 10MB * 0.92 * 8 * 1024 / 60 ~= 1256 kbps total
    assert 1000 <= v_kbps + a_kbps <= 1300
    assert a_kbps == 128

    args = proc.build_convert_args(
        input_path="in.mp4",
        output_path="out.mp4",
        target_size_mb=9.8,
        duration_hint=60.0,
    )
    assert "-b:v" in args
    assert "-maxrate" in args
    assert "-bufsize" in args


def test_mp4_processor_aspect_ratio_crop_filters():
    proc = Mp4Processor()

    args_916 = proc.build_convert_args(
        input_path="in.mp4",
        output_path="shorts.mp4",
        resolution="1080p (FHD)",
        aspect_ratio="9:16",
    )
    vf_916 = args_916[args_916.index("-vf") + 1]
    assert "crop='min(iw,ih*9/16)':'min(ih,iw*16/9)'" in vf_916
    assert "scale=1080:1920" in vf_916

    args_11 = proc.build_convert_args(
        input_path="in.mp4",
        output_path="square.mp4",
        resolution="1080p (FHD)",
        aspect_ratio="1:1",
    )
    vf_11 = args_11[args_11.index("-vf") + 1]
    assert "crop='min(iw,ih)':'min(iw,ih)'" in vf_11
    assert "scale=1080:1080" in vf_11


def test_video_page_one_click_presets_emit_settings(qapp):
    page = VideoPage()
    emitted = []
    page.convert_requested.connect(emitted.append)
    page.file_path_edit.setText("input.mp4")
    page.output_path_edit.setText("output.mp4")

    # 디스코드 10MB 이하
    page.preset_combo.setCurrentText("디스코드 10MB 이하")
    assert "디스코드 10MB 이하" in page.options_summary_label.text()
    page._on_convert_clicked()
    assert emitted[-1]["target_size_mb"] == 9.8
    assert emitted[-1]["aspect_ratio"] is None

    # 쇼츠/릴스 9:16
    page.preset_combo.setCurrentText("쇼츠/릴스 세로 (9:16 크롭)")
    page._on_convert_clicked()
    assert emitted[-1]["target_size_mb"] is None
    assert emitted[-1]["aspect_ratio"] == "9:16"

    # 직접 설정 복귀
    page.preset_combo.setCurrentText("직접 설정")
    page._on_convert_clicked()
    assert emitted[-1]["target_size_mb"] is None
    assert emitted[-1]["aspect_ratio"] is None
