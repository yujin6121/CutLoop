"""path_utils 테스트."""

from media_studio.utils.path_utils import ensure_dir


def test_ensure_dir(tmp_path):
    result = ensure_dir(tmp_path / "nested" / "dir")
    assert result == tmp_path / "nested" / "dir"
    assert result.exists()
