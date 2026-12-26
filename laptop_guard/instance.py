"""Keeps two guards from running at once, for example one from Windows start and one by hand."""
from __future__ import annotations

import sys
from pathlib import Path


def claim(path: Path):
    """Returns an open file to keep for as long as the guard runs, or None if another has it.
    The system releases the claim when the process ends, however it ends."""
    path.parent.mkdir(parents=True, exist_ok=True)
    file = open(path, "a+")
    try:
        if sys.platform == "win32":
            import msvcrt
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        file.close()
        return None
    return file


class Request:
    """Lets a second start, such as another double-click, tell the running app what to do."""

    def __init__(self, folder: Path, name: str):
        self.path = folder / f"{name}.request"

    def make(self) -> None:
        self.path.touch()

    def take(self) -> bool:
        try:
            self.path.unlink()
            return True
        except OSError:
            return False
