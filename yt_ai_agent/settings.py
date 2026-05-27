import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from .paths import ROOT


@dataclass(frozen=True)
class Settings:
    channel_name: str
    timezone: str
    default_privacy_status: str
    loop_seconds: int
    uploads_per_day: int
    shorts_per_day: int
    videos_per_day: int
    config: dict[str, Any]


def load_settings() -> Settings:
    load_dotenv(ROOT / ".env")
    config_path = ROOT / "config.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8")) if config_path.exists() else {}
    automation = config.get("automation", {})

    return Settings(
        channel_name=os.getenv("CHANNEL_NAME", "YouTube Channel"),
        timezone=os.getenv("TIMEZONE", "Asia/Calcutta"),
        default_privacy_status=os.getenv(
            "DEFAULT_PRIVACY_STATUS",
            automation.get("default_privacy_status", "private"),
        ),
        loop_seconds=int(os.getenv("AGENT_LOOP_SECONDS", automation.get("loop_seconds", 900))),
        uploads_per_day=int(os.getenv("UPLOADS_PER_DAY", automation.get("uploads_per_day", 3))),
        shorts_per_day=int(os.getenv("SHORTS_PER_DAY", automation.get("shorts_per_day", 2))),
        videos_per_day=int(os.getenv("VIDEOS_PER_DAY", automation.get("videos_per_day", 1))),
        config=config,
    )


def resolve_project_path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else ROOT / path

