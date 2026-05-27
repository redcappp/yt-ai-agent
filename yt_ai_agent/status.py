import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .paths import DATA_DIR

STATUS_PATH = DATA_DIR / "status.json"
STATUS_HISTORY_PATH = DATA_DIR / "status_history.jsonl"


class StatusReporter:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or STATUS_PATH
        self.history_path = self.path.with_name("status_history.jsonl")
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def update(self, activity: str, *, detail: str = "", level: str = "info", extra: dict[str, Any] | None = None) -> None:
        payload = {
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "activity": activity,
            "detail": detail,
            "level": level,
            "extra": extra or {},
        }
        self._append_history(payload)
        tmp = self.path.with_name(f"{self.path.stem}.{os.getpid()}.{time.time_ns()}.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        for _ in range(5):
            try:
                tmp.replace(self.path)
                return
            except PermissionError:
                time.sleep(0.1)
        tmp.unlink(missing_ok=True)

    def current(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}

    def _append_history(self, payload: dict[str, Any]) -> None:
        try:
            with self.history_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(payload, ensure_ascii=True) + "\n")
        except OSError:
            pass
