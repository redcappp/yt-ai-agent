import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .settings import Settings, resolve_project_path

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm"}


@dataclass(frozen=True)
class QueuedContent:
    path: Path
    content_type: str
    metadata: dict[str, Any]


class ContentQueue:
    def __init__(self, settings: Settings) -> None:
        config = settings.config.get("content", {})
        self.shorts_dir = resolve_project_path(config.get("shorts_dir", "content/ready/shorts"))
        self.videos_dir = resolve_project_path(config.get("videos_dir", "content/ready/videos"))
        self.uploaded_dir = resolve_project_path(config.get("uploaded_dir", "content/uploaded"))
        self.failed_dir = resolve_project_path(config.get("failed_dir", "content/failed"))
        self.default_privacy = settings.default_privacy_status

    def next_items(self) -> list[QueuedContent]:
        return self._scan(self.shorts_dir, "short") + self._scan(self.videos_dir, "video")

    def ready_count(self, content_type: str) -> int:
        directory = self.shorts_dir if content_type == "short" else self.videos_dir
        return len(self._scan(directory, content_type))

    def move_uploaded(self, item: QueuedContent) -> Path:
        return self._move_with_sidecar(item, self.uploaded_dir / item.content_type)

    def move_failed(self, item: QueuedContent) -> Path:
        return self._move_with_sidecar(item, self.failed_dir / item.content_type)

    def _scan(self, directory: Path, content_type: str) -> list[QueuedContent]:
        directory.mkdir(parents=True, exist_ok=True)
        items: list[QueuedContent] = []
        for path in sorted(directory.iterdir(), key=lambda p: p.stat().st_mtime):
            if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS:
                items.append(QueuedContent(path=path, content_type=content_type, metadata=self._load_metadata(path)))
        return items

    def _load_metadata(self, video_path: Path) -> dict[str, Any]:
        sidecar = video_path.with_suffix(".json")
        if sidecar.exists():
            data = json.loads(sidecar.read_text(encoding="utf-8"))
        else:
            data = {}
        data.setdefault("privacy_status", self.default_privacy)
        data.setdefault("made_for_kids", False)
        return data

    def _move_with_sidecar(self, item: QueuedContent, destination_dir: Path) -> Path:
        destination_dir.mkdir(parents=True, exist_ok=True)
        destination = destination_dir / item.path.name
        shutil.move(str(item.path), destination)
        sidecar = item.path.with_suffix(".json")
        if sidecar.exists():
            shutil.move(str(sidecar), destination.with_suffix(".json"))
        return destination
