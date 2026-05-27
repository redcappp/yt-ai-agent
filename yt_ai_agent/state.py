import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Iterator

from .paths import DATA_DIR


class AgentState:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or DATA_DIR / "state.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS uploads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT NOT NULL UNIQUE,
                    youtube_id TEXT,
                    content_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    uploaded_at TEXT,
                    error TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS daily_counters (
                    counter_date TEXT NOT NULL,
                    name TEXT NOT NULL,
                    value INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (counter_date, name)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS generations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    topic TEXT NOT NULL,
                    content_type TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS key_values (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )

    def uploaded_today(self, name: str) -> int:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT value FROM daily_counters WHERE counter_date = ? AND name = ?",
                (date.today().isoformat(), name),
            ).fetchone()
            return int(row["value"]) if row else 0

    def increment_today(self, name: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO daily_counters(counter_date, name, value)
                VALUES (?, ?, 1)
                ON CONFLICT(counter_date, name)
                DO UPDATE SET value = value + 1
                """,
                (date.today().isoformat(), name),
            )

    def generated_today(self) -> int:
        today = date.today().isoformat()
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS count FROM generations WHERE substr(created_at, 1, 10) = ?",
                (today,),
            ).fetchone()
            return int(row["count"]) if row else 0

    def recent_topics(self, limit: int = 25) -> set[str]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT topic FROM generations ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return {str(row["topic"]).lower() for row in rows}

    def mark_generation(self, topic: str, content_type: str, file_path: Path) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO generations(topic, content_type, file_path, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (topic, content_type, str(file_path), datetime.utcnow().isoformat()),
            )

    def get_value(self, key: str) -> str | None:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM key_values WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else None

    def set_value(self, key: str, value: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO key_values(key, value)
                VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    def mark_upload(self, file_path: Path, content_type: str, status: str, youtube_id: str | None = None, error: str | None = None) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO uploads(file_path, youtube_id, content_type, status, uploaded_at, error)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(file_path)
                DO UPDATE SET youtube_id = excluded.youtube_id,
                              status = excluded.status,
                              uploaded_at = excluded.uploaded_at,
                              error = excluded.error
                """,
                (str(file_path), youtube_id, content_type, status, datetime.utcnow().isoformat(), error),
            )
