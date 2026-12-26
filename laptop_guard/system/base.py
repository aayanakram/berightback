from __future__ import annotations

from pathlib import Path
from typing import Callable

import psutil


class System:
    """What the guard needs from the operating system. Works, but does nothing, by default."""

    def lock(self) -> bool:
        """Locks the screen. Returns False if that failed."""
        return False

    def last_input(self) -> float | None:
        """Time in seconds (any fixed starting point) of the last key press, mouse movement or
        touch, or None if the system cannot tell."""
        return None

    def on_charger(self) -> bool | None:
        battery = psutil.sensors_battery()
        return None if battery is None else battery.power_plugged

    def usb_devices(self) -> frozenset[str] | None:
        """One name for each connected USB device, or None if the system cannot tell."""
        return None

    def paired_phones(self) -> dict[str, str] | None:
        """Phones paired over Bluetooth as {address: name}, or None if the system cannot tell."""
        return None

    def start_power_events(self, callback: Callable[[str], None]) -> None:
        """Calls callback("lid"), callback("sleep") or callback("resume") from another thread.
        The system may wait for the callback before it sleeps, but only for about 2 seconds."""

    def stop_power_events(self) -> None:
        pass

    def keep_awake(self, on: bool) -> None:
        """Asks the system not to sleep. Always call this from the same thread."""

    def play_loop(self, wav: Path) -> None:
        pass

    def stop_sound(self) -> None:
        pass
