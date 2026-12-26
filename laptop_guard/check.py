"""Checks what works on this computer, including what still works behind the lock screen."""
from __future__ import annotations

import logging
import time

from .camera import FROZEN, Camera
from .config import Config, ConfigError
from .notify import Alert, describe, make_service
from .system import System

log = logging.getLogger(__name__)


def _show(ok: bool | None, name: str, detail: str) -> bool:
    result = "OK" if ok else "??" if ok is None else "FAIL"
    print(f"  [{result}] {name}: {detail}")
    log.info("Check [%s] %s: %s", result, name, detail)
    return ok is not False


def run(cfg: Config, system: System, lock_seconds: int) -> int:
    print("Checking...")
    good = _show(bool(cfg.arm.pin_hash), "PIN",
                 "set" if cfg.arm.pin_hash else "not set; open the app to choose one")
    charger = system.on_charger()
    _show(None if charger is None else True, "Charger",
          "no battery found, so unplugging cannot be detected" if charger is None
          else "plugged in" if charger else "running on battery")
    _show(None if system.last_input() is None else True, "Keyboard and mouse",
          "not detectable" if system.last_input() is None else "detectable")
    usb = system.usb_devices()
    _show(None if usb is None else True, "USB",
          "not detectable" if usb is None else f"{len(usb)} devices connected")
    events: list[str] = []
    system.start_power_events(events.append)
    camera = Camera(cfg.camera)
    camera.start()
    try:
        good &= _check_camera(camera)
        good &= _check_phone(cfg)
        if lock_seconds:
            good &= _check_locked(system, camera, lock_seconds)
        if events:
            print("  Lid and sleep events seen:", ", ".join(events))
    finally:
        camera.stop()
        system.stop_power_events()
    print("All good." if good else "Something needs attention; see FAIL above.")
    return 0 if good else 1


def _check_camera(camera: Camera) -> bool:
    started = time.monotonic()
    while camera.latest() is None:
        if time.monotonic() - started > 20:
            return _show(False, "Camera", "no picture; close other camera apps and check "
                                          "Settings > Privacy & security > Camera")
        time.sleep(0.05)
    waited, picture = time.monotonic() - started, camera.latest()[1]
    if camera.is_frozen():
        return _show(False, "Camera", FROZEN)
    height, width = picture.shape[:2]
    note = "" if picture.mean() >= 4 else "; the picture is BLACK, is the shutter closed?"
    return _show(not note, "Camera", f"{width}x{height}, first picture after {waited:.1f} s{note}")


def _check_phone(cfg: Config) -> bool:
    try:
        service = make_service(cfg)
        if service is None:
            return _show(None, "Phone", "alerts.service is none, so no phone alerts")
        service.send(Alert("Be Right Back test", "Phone alerts work.", quiet=True), timeout=15)
        return _show(True, "Phone", "test message sent; check that it arrived")
    except ConfigError as error:
        return _show(False, "Phone", str(error))
    except Exception as error:
        return _show(False, "Phone", f"could not send ({describe(error)})")


def _check_locked(system: System, camera: Camera, seconds: int) -> bool:
    print(f"""
  The screen locks in 5 seconds, for a {seconds}-second test.
  1. Do not touch anything for the first {seconds - 20} seconds, even if the screen goes dark.
  2. Then move the mouse and press a key, but stay on the lock screen.
  3. Unlock when the {seconds} seconds are over, and read the result here.""")
    time.sleep(5)
    system.keep_awake(True)
    try:
        if not system.lock():
            return _show(False, "Lock", "the screen could not be locked")
        time.sleep(3)
        started = previous_time = time.monotonic()
        baseline = system.last_input()
        frames, longest_gap, last_frame, previous_stamp = 0, 0.0, started, None
        inputs: list[int] = []
        while (now := time.monotonic()) - started < seconds:
            latest = camera.latest()
            if latest and latest[0] != previous_stamp:
                previous_stamp, frames = latest[0], frames + 1
                longest_gap, last_frame = max(longest_gap, now - last_frame), now
            current = system.last_input()
            if current is not None and baseline is not None and current > baseline + 0.25:
                baseline = current
                if not inputs or inputs[-1] != int(now - started):
                    inputs.append(int(now - started))
            previous_time = now
            time.sleep(0.05)
        longest_gap = max(longest_gap, previous_time - last_frame)
    finally:
        system.keep_awake(False)
    good = _show(longest_gap < 5, "Camera while locked",
                 f"{frames} pictures, longest gap {longest_gap:.1f} s")
    seen = ", ".join(f"{second} s" for second in inputs[:10])
    good &= _show(bool(inputs), "Input while locked",
                  f"seen at {seen}" if inputs else "nothing seen (did you touch the mouse?)")
    return good
