"""임시 파일 관리 모듈.

모든 임시 파일은 임시 디렉터리에 생성되고, 작업 완료 시 자동으로 삭제된다.
"""

import atexit
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Optional

_STALE_AFTER_SECONDS = 7 * 24 * 60 * 60


class TempFileManager:
    """임시 파일 관리자.

    임시 파일 생성, 삭제 등록, 정리 상태를 추적한다.
    """

    def __init__(self, prefix: str = "cutloop_") -> None:
        if not prefix or prefix in (".", "..") or Path(prefix).name != prefix:
            raise ValueError("Expected a single temporary directory name")
        self._temp_dir = Path(tempfile.gettempdir()) / prefix
        if self._temp_dir.is_symlink():
            raise ValueError("Temporary directory cannot be a symlink")
        self._temp_dir.mkdir(parents=True, exist_ok=True)
        self._created_files: list[Path] = []
        atexit.register(self._cleanup_paths, self._created_files)
        self.prune_stale_files()

    def create_temp_file(self, suffix: str = "", prefix: str = "tmp_") -> Path:
        """임시 파일을 생성하고 경로를 반환한다."""
        fd, path = tempfile.mkstemp(suffix=suffix, prefix=prefix, dir=str(self._temp_dir))
        os.close(fd)
        path_obj = Path(path)
        self._created_files.append(path_obj)
        return path_obj

    def create_temp_dir(self, prefix: str = "cutloop_") -> Path:
        """임시 디렉터리를 생성하고 경로를 반환한다."""
        path = Path(tempfile.mkdtemp(prefix=prefix, dir=str(self._temp_dir)))
        self._created_files.append(path)
        return path

    def register_file(self, path: Path) -> Path:
        """이미 존재하거나 이후 생성될 파일 경로를 정리 대상으로 등록한다.

        프록시 파일처럼 외부(예: FFmpeg 워커)에서 생성되는 결과물도
        atexit 시 자동으로 삭제되도록 추적 목록에 추가한다.
        중복 등록은 무시되며, 등록된 경로를 그대로 반환한다.
        """
        path_obj = Path(path)
        if path_obj not in self._created_files:
            self._created_files.append(path_obj)
        return path_obj

    def cleanup(self, path: Path) -> bool:
        """특정 임시 파일(또는 디렉터리)을 삭제한다.

        존재하지 않거나 이미 삭제된 경로도 안전하게 처리하며,
        추적 목록에 없는 경로(중복 정리 등)도 오류로 보지 않는다.
        """
        path_obj = Path(path)
        try:
            if path_obj.is_symlink():
                path_obj.unlink(missing_ok=True)
            elif path_obj.is_dir():
                shutil.rmtree(path_obj)
            else:
                path_obj.unlink(missing_ok=True)
        except OSError:
            return False
        try:
            self._created_files.remove(path_obj)
        except ValueError:
            pass
        return True

    def cleanup_all(self) -> int:
        """모든 임시 파일을 삭제한다. 이미 삭제된 경로도 안전하게 건너뛴다."""
        removed = 0
        for path in self._created_files[:]:
            if self.cleanup(path):
                removed += 1
        return removed

    @staticmethod
    def _cleanup_paths(paths: list[Path]) -> None:
        """atexit 용 정리 경로 목록으로부터 관리 객체를 붙잡지 않고 삭제한다."""
        for path in list(paths):
            try:
                if path.is_symlink():
                    path.unlink(missing_ok=True)
                elif path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink(missing_ok=True)
            except OSError:
                continue
            try:
                paths.remove(path)
            except ValueError:
                pass

    def prune_stale_files(self, max_age_seconds: float = _STALE_AFTER_SECONDS) -> int:
        """관리 전용 임시 폴더에서 오래된 항목만 안전하게 정리한다."""
        if self._temp_dir.is_symlink():
            return 0
        cutoff = time.time() - max_age_seconds
        protected = tuple(self._created_files)
        removed = 0
        try:
            candidates = sorted(
                self._temp_dir.rglob("*"),
                key=lambda item: len(item.parts),
                reverse=True,
            )
        except OSError:
            return 0

        for path in candidates:
            if any(path == item or item in path.parents for item in protected):
                continue
            try:
                stat = path.lstat()
                if stat.st_mtime >= cutoff:
                    continue
                if path.is_symlink() or not path.is_dir():
                    path.unlink(missing_ok=True)
                    removed += 1
                else:
                    path.rmdir()
                    removed += 1
            except (OSError, FileNotFoundError):
                continue
        return removed

    def is_cleanup_needed(self) -> bool:
        """정리가 필요한 파일이 있는지 확인한다."""
        return bool(self._created_files)

    @property
    def temp_dir(self) -> Path:
        """임시 디렉터리 경로를 반환한다."""
        return self._temp_dir

    def get_output_dir(self, sub_dir: Optional[str] = None) -> Path:
        """출력 디렉터리를 반환한다."""
        output_dir = Path("output")
        if sub_dir:
            output_dir /= sub_dir
        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir
