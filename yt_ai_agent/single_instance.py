import msvcrt
from pathlib import Path
from typing import TextIO

from .paths import DATA_DIR


class SingleInstance:
    def __init__(self, name: str) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.path = DATA_DIR / f"{name}.lock"
        self.handle: TextIO | None = None

    def acquire(self) -> bool:
        self.handle = self.path.open("a+", encoding="utf-8")
        self.handle.seek(0)
        try:
            msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            self.handle.close()
            self.handle = None
            return False
        return True
