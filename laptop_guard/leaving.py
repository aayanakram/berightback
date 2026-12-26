"""Arms the guard when the owner's phone leaves Bluetooth range. Runs during standby only.

It knocks on a Bluetooth channel that the phone does not offer. A refusal proves that the phone is
near; no answer at all means that it is out of range. Nothing is installed on the phone.
"""
from __future__ import annotations

import logging
import socket
import threading
import time
from typing import Callable

from .config import save_value
from .system import System

log = logging.getLogger(__name__)

CHANNEL = 30
NEAR_PAUSE, AWAY_PAUSE = 5, 2     # seconds between knocks; one without an answer takes 5 s itself
MIN_MISSES = 3
BLIND_SECONDS = 60                # no usable result for this long is reported once
# Codes above 10000 are from Windows ("Bluetooth and connect" on Microsoft Learn), the others from
# Linux. The errno names must not be used: EHOSTDOWN means "refused" on Windows, "gone" on Linux.
NO_ANSWER = {10060, 110, 112}
REFUSED = {10013, 10048, 10054, 10058, 10061, 10064, 10101, 13, 104, 111}


def knock(address: str) -> tuple[bool | None, int]:
    """Returns (is it near, error code). None means that this computer could not tell."""
    try:
        with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM,
                           socket.BTPROTO_RFCOMM) as connection:
            connection.connect((address, CHANNEL))
        return True, 0
    except (OSError, AttributeError) as error:
        code = getattr(error, "winerror", None) or getattr(error, "errno", None) or -1
        return False if code in NO_ANSWER else True if code in REFUSED else None, code


class Departure:
    """Decides when the owner has left: the phone was near, then gave no answer for a while, and
    nobody used the laptop in that time. Fires once, until the phone has been near again."""

    def __init__(self, away_seconds: float):
        self.away_seconds = away_seconds
        self.was_near = False
        self._misses, self._first_miss, self._last = 0, 0.0, float("-inf")

    def reset(self) -> None:
        self.was_near, self._misses = False, 0

    def update(self, near: bool | None, idle_since: float, now: float,
               asked: float | None = None) -> bool:
        """`asked` is when the knock began; the wait for an answer counts as time away."""
        if now - self._last > 60:  # the laptop slept, so earlier misses say nothing
            self._misses = 0
        self._last = now
        if near:
            self.was_near, self._misses = True, 0
        elif near is False:
            if not self._misses:
                self._first_miss = now if asked is None else asked
            self._misses += 1
            if (self.was_near and self._misses >= MIN_MISSES
                    and now - max(self._first_miss, idle_since) >= self.away_seconds):
                self.reset()
                return True
        return False


class PhoneWatch:
    """on_leave() is called when the owner has left; on_blind() when Bluetooth stopped working."""

    def __init__(self, system: System, address: str, away_seconds: float,
                 on_leave: Callable[[], None], on_blind: Callable[[], None], knock=knock):
        self.address = address
        self.departure = Departure(away_seconds)
        self._system, self._on_leave, self._on_blind, self._knock = system, on_leave, on_blind, knock
        self._running, self._stop = threading.Event(), threading.Event()
        self._running.set()
        self._thread = threading.Thread(target=self._run, name="phone-watch", daemon=True)
        self._thread.start()

    def pause(self) -> None:
        self._running.clear()

    def resume(self, still_away: bool = False) -> None:
        """With `still_away` it may fire again without the phone coming back first."""
        self.departure.reset()
        self.departure.was_near = still_away
        self._running.set()

    def close(self) -> None:
        self._stop.set()
        self._running.set()

    def _run(self) -> None:
        idle_since, last_input = time.monotonic(), None
        state, blind_since = "?", None
        while not self._stop.is_set():
            self._running.wait()
            address = self.address
            if not address:
                self._stop.wait(1)
                continue
            asked = time.monotonic()
            near, code = self._knock(address)
            now = time.monotonic()
            if near is not state:
                state = near
                log.info("Phone %s (code %d)", {True: "in range", False: "does not answer",
                                                None: "cannot be checked"}[near], code)
            current = self._system.last_input()
            if current is not None and (last_input is None or abs(current - last_input) > 0.25):
                idle_since, last_input = now, current
            if near is not None:
                blind_since = None
            elif blind_since is None:
                blind_since = now
            elif 0 < blind_since < now - BLIND_SECONDS:
                blind_since = 0  # reported
                self._on_blind()
            if (self._running.is_set() and address == self.address
                    and self.departure.update(near, idle_since, now, asked)):
                log.info("Arming because the phone has left")
                self._running.clear()
                self._on_leave()
            self._stop.wait(AWAY_PAUSE if near is False else NEAR_PAUSE)


def switch_on(system: System, config, knock=knock) -> tuple[str, str]:
    """Finds the owner's phone and saves it. Returns (address or "", message for the owner)."""
    phones = system.paired_phones()
    if phones is None:
        return "", "Phones can only be listed on Windows. Put the address in arm.bluetooth_phone."
    if not phones:
        return "", "No paired phone. Pair it in Settings > Bluetooth & devices, then try again."
    results = {address: knock(address) for address in phones}
    log.info("Paired phones: %s", {phones[a]: result for a, result in results.items()})
    answering = [address for address, (near, _) in results.items() if near]
    if len(answering) != 1:
        return "", ("Several paired phones answer. Remove the others in Windows, then try again."
                    if answering else "Your phone does not answer. Turn on Bluetooth on both "
                                      "devices and hold the phone close, then try again.")
    address = answering[0]
    save_value(config, "arm.bluetooth_phone", address)
    return address, f"On. The guard arms when {phones[address]} leaves."


def switch_off(config) -> None:
    save_value(config, "arm.bluetooth_phone", "")
