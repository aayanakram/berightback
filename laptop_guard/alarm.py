"""The loud alarm: a two-tone siren that starts after a delay unless the guard is disarmed."""
from __future__ import annotations

import logging
import math
import struct
import threading
import wave
from pathlib import Path

from .config import AlarmConfig

log = logging.getLogger(__name__)


def write_siren(path: Path, rate: int = 22050) -> None:
    samples = bytearray()
    phase = 0.0
    for i in range(rate):
        phase += 2 * math.pi * (960 if i < rate // 2 else 770) / rate
        # Slightly clipped, which sounds louder than a clean tone.
        value = max(-1.0, min(1.0, 1.6 * math.sin(phase)))
        samples += struct.pack("<h", int(value * 32000))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(bytes(samples))


class Alarm:
    def __init__(self, cfg: AlarmConfig, system, wav: Path):
        self.cfg, self.system, self.wav = cfg, system, wav
        self._timer: threading.Timer | None = None
        self._lock = threading.Lock()
        self._closed = False
        if cfg.enabled:
            wav.parent.mkdir(parents=True, exist_ok=True)
            write_siren(wav)

    def trigger(self, kind: str) -> None:
        with self._lock:
            if (self.cfg.enabled and kind in self.cfg.triggers
                    and self._timer is None and not self._closed):
                log.info("Alarm sounds in %g s unless disarmed", self.cfg.delay_seconds)
                self._schedule(self.cfg.delay_seconds, self._start)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._timer:
                self._timer.cancel()
                self._timer = None
                self.system.stop_sound()

    def _schedule(self, seconds: float, action) -> None:
        self._timer = threading.Timer(seconds, action)
        self._timer.daemon = True
        self._timer.start()

    def _start(self) -> None:
        with self._lock:
            if self._closed:
                return
            log.warning("Alarm sounding")
            try:
                self.system.play_loop(self.wav)
            except Exception:
                log.exception("Could not play the alarm")
            self._schedule(self.cfg.duration_seconds, self._end)

    def _end(self) -> None:
        with self._lock:
            if not self._closed:
                self.system.stop_sound()
                self._timer = None  # A later event may start it again.
