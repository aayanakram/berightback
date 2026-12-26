"""Ubuntu 24.04 with GNOME. Not yet tried on a real Ubuntu laptop."""
from __future__ import annotations

import logging
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from .base import System

log = logging.getLogger(__name__)

IDLE_COMMAND = ["gdbus", "call", "--session", "--dest", "org.gnome.Mutter.IdleMonitor",
                "--object-path", "/org/gnome/Mutter/IdleMonitor/Core",
                "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime"]
SLEEP_COMMAND = ["gdbus", "monitor", "--system", "--dest", "org.freedesktop.login1",
                 "--object-path", "/org/freedesktop/login1"]


class LinuxSystem(System):
    def __init__(self):
        self._last_input: float | None = None
        self._next_input_check = 0.0
        self._stop = threading.Event()
        self._sleep_monitor: subprocess.Popen | None = None
        self._inhibitor: subprocess.Popen | None = None
        self._player: subprocess.Popen | None = None

    @staticmethod
    def _start(command, **options) -> subprocess.Popen | None:
        if not shutil.which(command[0]):
            log.warning("%s is not installed; the feature that needs it is off", command[0])
            return None
        return subprocess.Popen(command, stderr=subprocess.DEVNULL, **options)

    def lock(self) -> bool:
        try:
            return subprocess.run(["loginctl", "lock-session"], timeout=5).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def last_input(self) -> float | None:
        now = time.monotonic()
        if now >= self._next_input_check:  # Each check starts a process, so once a second.
            self._next_input_check = now + 1
            try:
                output = subprocess.run(IDLE_COMMAND, capture_output=True, text=True,
                                        timeout=2).stdout
            except (OSError, subprocess.TimeoutExpired):
                output = ""
            match = re.search(r"uint64 (\d+)", output)
            self._last_input = time.monotonic() - int(match[1]) / 1000 if match else None
        return self._last_input

    def usb_devices(self) -> frozenset[str] | None:
        folder = Path("/sys/bus/usb/devices")
        if not folder.is_dir():
            return None
        # Names like "1-4.2" are devices; "usb1" is a controller and "1-4:1.0" a part of a device.
        return frozenset(p.name for p in folder.iterdir()
                         if ":" not in p.name and not p.name.startswith("usb"))

    def start_power_events(self, callback) -> None:
        self._stop = threading.Event()
        threading.Thread(target=self._watch_lid, args=(callback, self._stop), daemon=True).start()
        self._sleep_monitor = self._start(SLEEP_COMMAND, stdout=subprocess.PIPE, text=True)
        if self._sleep_monitor:
            threading.Thread(target=self._watch_sleep, args=(callback, self._sleep_monitor),
                             daemon=True).start()

    def stop_power_events(self) -> None:
        self._stop.set()
        if self._sleep_monitor:
            self._sleep_monitor.terminate()
            self._sleep_monitor = None

    @staticmethod
    def _watch_lid(callback, stop) -> None:
        state_file = next(iter(Path("/proc/acpi/button/lid").glob("*/state")), None)
        was_open = None
        while state_file and not stop.wait(0.25):
            is_open = "open" in state_file.read_text()
            if was_open and not is_open:
                callback("lid")
            was_open = is_open

    @staticmethod
    def _watch_sleep(callback, monitor) -> None:
        for line in monitor.stdout:
            if "PrepareForSleep" in line:
                callback("sleep" if "true" in line else "resume")

    def keep_awake(self, on: bool) -> None:
        if on and self._inhibitor is None:
            self._inhibitor = self._start(["systemd-inhibit", "--what=idle:sleep",
                                           "--who=Be Right Back", "--why=Armed",
                                           "sleep", "infinity"])
        elif not on and self._inhibitor:
            self._inhibitor.terminate()
            self._inhibitor = None

    def play_loop(self, wav) -> None:
        self.stop_sound()
        self._player = self._start(["sh", "-c", 'while aplay -q "$1"; do :; done', "sh", str(wav)],
                                   start_new_session=True)

    def stop_sound(self) -> None:
        if self._player:
            import os
            import signal
            try:
                os.killpg(self._player.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            self._player = None
