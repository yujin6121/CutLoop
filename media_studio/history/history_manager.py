"""작업 내역 기록 및 조회 관리자 (HistoryManager).

JSON 파일에 완료되거나 실패한 미디어 작업 이력을 영구 저장하고 관리한다.
"""

from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
import json
import os
import shutil
import uuid


@dataclass
class HistoryItem:
    """작업 이력 항목."""
    id: str
    timestamp: str
    title: str
    task_type: str
    output_path: str
    file_size_bytes: int = 0
    status: str = "success"
    error: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "HistoryItem":
        return cls(
            id=data.get("id", ""),
            timestamp=data.get("timestamp", ""),
            title=data.get("title", ""),
            task_type=data.get("task_type", ""),
            output_path=data.get("output_path", ""),
            file_size_bytes=data.get("file_size_bytes", 0),
            status=data.get("status", "success"),
            error=data.get("error"),
        )


class HistoryManager:
    """작업 기록 JSON 저장소."""

    def __init__(self, data_dir: Optional[str] = None) -> None:
        use_default_dir = data_dir is None
        if use_default_dir:
            data_dir = os.path.join(str(Path.home()), ".cutloop")
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.history_file = self.data_dir / "history.json"
        legacy_file = Path.home() / ".media_studio" / "history.json"
        if use_default_dir and not self.history_file.exists() and legacy_file.exists():
            try:
                shutil.copy2(legacy_file, self.history_file)
            except OSError:
                pass
        self._items: list[HistoryItem] = []
        self.load()

    def load(self) -> None:
        """이력 파일을 읽어온다."""
        if self.history_file.exists():
            try:
                with open(self.history_file, encoding="utf-8") as f:
                    raw_data = json.load(f)
                    if isinstance(raw_data, list):
                        self._items = [HistoryItem.from_dict(d) for d in raw_data]
            except (json.JSONDecodeError, OSError):
                self._items = []

    def save(self) -> None:
        """이력을 파일에 저장한다."""
        tmp_path = self.history_file.with_suffix(".json.tmp")
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                data = [item.to_dict() for item in self._items]
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp_path, self.history_file)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    def add_entry(
        self,
        title: str,
        task_type: str,
        output_path: str,
        file_size_bytes: int = 0,
        status: str = "success",
        error: Optional[str] = None,
    ) -> HistoryItem:
        """새 이력을 추가한다."""
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        entry_id = f"hist_{int(datetime.now().timestamp())}_{uuid.uuid4().hex[:8]}"

        # If file exists and size not specified, auto-measure
        if file_size_bytes <= 0 and output_path:
            p = Path(output_path)
            if p.exists() and p.is_file():
                file_size_bytes = p.stat().st_size

        item = HistoryItem(
            id=entry_id,
            timestamp=now_str,
            title=title,
            task_type=task_type,
            output_path=output_path,
            file_size_bytes=file_size_bytes,
            status=status,
            error=error,
        )
        self._items.insert(0, item)
        self.save()
        return item

    def get_all(self) -> list[HistoryItem]:
        """모든 이력을 반환한다."""
        return list(self._items)

    def clear(self) -> None:
        """모든 이력을 삭제한다."""
        self._items = []
        self.save()

    def remove(self, entry_id: str) -> bool:
        """특정 이력을 삭제한다."""
        before_len = len(self._items)
        self._items = [item for item in self._items if item.id != entry_id]
        if len(self._items) != before_len:
            self.save()
            return True
        return False
