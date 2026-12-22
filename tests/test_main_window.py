"""메인 윈도우 테스트."""

def test_main_window_import():
    from media_studio.main_window import MainWindow

    assert MainWindow is not None
