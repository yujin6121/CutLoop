"""사용자 설정을 JSON 파일로 관리하는 모듈."""

import json
import os
import shutil
from pathlib import Path
from typing import Any, Optional

from media_studio.utils.path_utils import default_output_directory

DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "dark",
    "default_output_directory": str(default_output_directory()),
    "default_video_format": "mp4",
    "default_audio_format": "mp3",
    "default_gif_fps": 15,
    "default_gif_width": 640,
    "default_gif_height": 360,
    "default_gif_colors": 256,
    "default_image_format": "png",
    "download_quality": "best",
    "max_concurrent_tasks": 1,
    "ffmpeg_path": "",
    "ffprobe_path": "",
    "chzzk_nid_aut": "",
    "chzzk_nid_ses": "",
    "enable_notifications": True,
    "hardware_acceleration": "auto",
    "auto_check_updates": True,
    "block_updates": False,
    "last_update_check_ts": 0.0,
    "skipped_update_version": "",
    "enable_cli": True,
    "enable_mcp": True,
}


class SettingsManager:
    """JSON 파일 기반 설정 관리자."""

    def __init__(self, data_dir: Optional[str] = None) -> None:
        use_default_dir = data_dir is None
        if use_default_dir:
            data_dir = os.path.join(str(Path.home()), ".cutloop")
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.settings_path = self.data_dir / "settings.json"
        legacy_path = Path.home() / ".media_studio" / "settings.json"
        if use_default_dir and not self.settings_path.exists() and legacy_path.exists():
            try:
                shutil.copy2(legacy_path, self.settings_path)
            except OSError:
                pass
        self._settings: dict[str, Any] = {}
        self.load()

    def load(self) -> None:
        """설정 파일을 로드한다."""
        if self.settings_path.exists():
            try:
                with open(self.settings_path, encoding="utf-8") as f:
                    data = json.load(f)
                self._settings = data if isinstance(data, dict) else {}
            except (json.JSONDecodeError, OSError):
                self._settings = {}

    def save(self) -> None:
        """설정을 저장한다 (원자적 교체)."""
        tmp_path = self.settings_path.with_suffix(".json.tmp")
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(self._settings, f, ensure_ascii=False, indent=2)
            os.replace(tmp_path, self.settings_path)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    def get(self, key: str, default: Any = None) -> Any:
        """설정 값을 조회한다."""
        if key in self._settings:
            return self._settings[key]
        if default is not None:
            return default
        return DEFAULT_SETTINGS.get(key, default)

    def get_all(self) -> dict[str, Any]:
        """모든 설정을 반환한다 (기본값과 병합)."""
        merged = dict(DEFAULT_SETTINGS)
        merged.update(self._settings)
        return merged

    def get_output_directory(self) -> Path:
        """기본 저장 폴더를 절대 경로로 반환한다."""
        from media_studio.utils.path_utils import resolve_directory

        return resolve_directory(
            self.get("default_output_directory"),
            default=DEFAULT_SETTINGS["default_output_directory"],
        )

    def set(self, key: str, value: Any) -> None:
        """설정 값을 저장한다."""
        self._settings[key] = value
        self.save()

    def update(self, updates: dict[str, Any]) -> None:
        """여러 설정을 한 번에 업데이트한다."""
        self._settings.update(updates)
        self.save()

    def delete(self, key: str) -> None:
        """설정을 삭제한다."""
        self._settings.pop(key, None)
        self.save()

    def clear(self) -> None:
        """모든 설정을 삭제한다."""
        self._settings = {}
        self.save()

    def reset_to_defaults(self) -> None:
        """기본값으로 설정을 초기화한다."""
        self._settings = dict(DEFAULT_SETTINGS)
        self.save()
