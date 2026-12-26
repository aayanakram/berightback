"""Everything that depends on the operating system."""
from __future__ import annotations

import sys

from .base import System


def get_system() -> System:
    if sys.platform == "win32":
        from .windows import WindowsSystem
        return WindowsSystem()
    from .linux import LinuxSystem
    return LinuxSystem()


__all__ = ["System", "get_system"]
