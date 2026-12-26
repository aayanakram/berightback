"""Standby and arming, without any window. The app shows `status` and calls arm(), cancel() and
enter_pin(); the hotkey, the phone and a second start of the app arm it as well."""
from __future__ import annotations

import hmac
import logging
import secrets
import threading
import time
from dataclasses import dataclass, field, replace

from .config import Config, ConfigError, load_config
from .guard import Guard
from .instance import Request
from .leaving import PhoneWatch
from .notify import Alert, Notifier, PhoneLink, make_service
from .pin import verify_pin
from .system import System, get_system

log = logging.getLogger(__name__)

LOCKOUT_AFTER, LOCKOUT_SECONDS = 5, 30
NEW_BUTTON_SECONDS = 10  # at most one answer to old buttons in this time
CAMERA_GAP_SECONDS = 10  # a longer gap while armed is worth telling the owner


@dataclass(frozen=True)
class Report:
    """What happened while the owner was away."""
    started: float
    ended: float
    events: tuple[tuple[float, str], ...]
    camera_gap: float


@dataclass(frozen=True)
class Status:
    state: str = "off"               # off, arming or armed
    step: str = ""                   # what arming is doing right now
    seconds_left: int | None = None  # of the countdown
    warnings: tuple[str, ...] = field(default=())
    problem: str = ""                # why the last arming did not work
    report: Report | None = None


class InputCheck:
    """Tells whether anybody has used the laptop since this was created."""

    def __init__(self, system: System):
        self._system, self._before = system, system.last_input()

    def __call__(self) -> bool:
        now = self._system.last_input()
        return None not in (now, self._before) and now > self._before + 0.25


def _off_alert() -> Alert:
    return Alert("Be Right Back is off", "Tap Arm to switch it on.", token=secrets.token_hex(16),
                 action="arm", quiet=True)


class Station:
    def __init__(self, cfg: Config, system: System | None = None, make_guard=Guard):
        self.path = cfg.path
        self.status = Status()
        self.system = system or get_system()
        self.service = make_service(cfg)
        self._make_guard = make_guard
        self._phone = PhoneLink(self.service) if self.service else None
        self._notifier = Notifier(self.service)
        self._request = Request(cfg.log_file.parent, "arm")
        self._request.take()
        self._wake, self._left = threading.Event(), threading.Event()
        self._cancelled, self._closing = threading.Event(), threading.Event()
        self._changing = threading.Lock()
        self._guard: Guard | None = None
        self._pin_hash = ""
        self._wrong, self._locked_until = 0, 0.0
        self._off = _off_alert()
        self._next_new_button = 0.0
        self.watch = PhoneWatch(self.system, cfg.arm.bluetooth_phone, cfg.arm.away_seconds,
                                self._phone_left, self._bluetooth_failed)
        self._hotkey = self._start_hotkey(cfg.arm.hotkey)
        self.hotkey_works = self._hotkey is not None
        self._notifier.send(self._off)
        self._thread = threading.Thread(target=self._run, name="station", daemon=True)
        self._thread.start()

    # --- called by the app -----------------------------------------------------------

    def arm(self) -> None:
        with self._changing:
            if self.status.state == "off" and not self._closing.is_set():
                self.status = Status("arming", "Getting ready", report=self.status.report)
                self._wake.set()

    def cancel(self) -> None:
        """Stops the arming. Does nothing once armed; that takes the PIN or the phone."""
        if self.status.state == "arming":
            self._cancelled.set()
            if guard := self._guard:
                guard.disarmed.set()  # so that it stops waiting for a slow camera

    def enter_pin(self, pin: str) -> str:
        """Returns "" after disarming, or a message for the person who typed it."""
        guard = self._guard
        if self.status.state != "armed" or guard is None:
            return ""
        wait = self._locked_until - time.monotonic()
        if wait > 0:
            return f"Too many wrong PINs. Wait {wait:.0f} seconds."
        if verify_pin(pin, self._pin_hash):
            guard.disarm("PIN")
            return ""
        self._wrong += 1
        log.warning("Wrong PIN")
        if self._wrong % 3 == 0:
            guard.report("wrong_pin")
        if self._wrong % LOCKOUT_AFTER == 0:
            self._locked_until = time.monotonic() + LOCKOUT_SECONDS
            return f"Too many wrong PINs. Wait {LOCKOUT_SECONDS} seconds."
        return "Wrong PIN. Try again."

    def close(self, farewell: bool = True) -> None:
        """Only while off. Without `farewell`, the phone keeps its last message."""
        self._closing.set()
        self._cancelled.set()
        self._wake.set()
        self._thread.join(30)
        if self._hotkey:
            self._hotkey.stop()
        self.watch.close()
        if self._phone:
            self._phone.close()
        if farewell:
            self._notifier.send(Alert("Be Right Back is closed",
                                      "Open it on the laptop to arm it again.", quiet=True))
        self._notifier.close(3)

    # --- reasons to arm --------------------------------------------------------------

    def _start_hotkey(self, keys: str):
        if not keys:
            return None
        try:
            from pynput import keyboard
            hotkey = keyboard.GlobalHotKeys({keys: self.arm})
            hotkey.start()
            return hotkey
        except Exception as error:  # also raised on import, for example without a desktop
            log.warning("The hotkey %r does not work: %s", keys, error)
            return None

    def _phone_left(self) -> None:
        self._left.set()
        self._wake.set()

    def _bluetooth_failed(self) -> None:
        self._notifier.send(Alert("Automatic arming is not working",
                                  "The laptop cannot use Bluetooth. Arm it yourself."))

    def _on_phone(self, message: str) -> None:
        action, _, token = message.strip().partition(" ")
        if action != "arm":
            return
        if hmac.compare_digest(token.encode(), self._off.token.encode()):
            log.info("Arming from the phone")
            self.arm()
        elif self.status.state == "off" and time.monotonic() >= self._next_new_button:
            # Without an answer, the owner could walk away believing that the laptop is guarded.
            log.info("An old Arm button was tapped; sending a new one")
            self._next_new_button = time.monotonic() + NEW_BUTTON_SECONDS
            self._notifier.send(replace(self._off, title="Not armed: that button was too old",
                                        text="Tap Arm on this message instead."))

    # --- the station thread ----------------------------------------------------------

    def _run(self) -> None:
        in_use = False
        while not self._closing.is_set():
            self.watch.resume(still_away=in_use)
            in_use = False
            if self._phone:
                self._phone.handler = self._on_phone
            while not self._wake.wait(0.3) and not self._request.take():
                pass
            if self._closing.is_set():
                return
            self.watch.pause()
            left = self._left.is_set()
            self.status = Status("arming", "Starting the camera", report=self.status.report)
            try:
                in_use = self._arm(load_config(self.path), left)
            except Exception as error:
                if not isinstance(error, ConfigError):
                    log.exception("Arming failed")
                self._fail(str(error))
                self._notifier.send(self._off)
            finally:
                self._guard = None

    def _go_off(self, status: Status) -> None:
        """Whatever asked to arm until now is out of date; whatever asks from now on counts."""
        with self._changing:
            self._left.clear()
            self._cancelled.clear()
            self._request.take()
            if not self._closing.is_set():
                self._wake.clear()
            self.status = status

    def _fail(self, problem: str) -> None:
        log.error("Not armed: %s", problem)
        self._go_off(Status(problem=problem, report=self.status.report))
        self._notifier.send(Alert("Be Right Back could NOT arm", f"Reason: {problem}"[:300]))

    def _arm(self, cfg: Config, left: bool) -> bool:
        """Runs until disarmed. Returns True if it gave up because somebody uses the laptop."""
        used = InputCheck(self.system) if left else None
        self._pin_hash, self._wrong, self._locked_until = cfg.arm.pin_hash, 0, 0.0
        guard = self._guard = self._make_guard(cfg, self.system, self.service, self._phone)
        try:
            if not self._prepare(cfg, guard, used):
                return bool(used and used())
            if cfg.arm.lock_screen and not self.system.lock():
                log.error("The screen could not be locked")
                guard.warnings.append("The screen could not be locked.")
            started = time.time()
            guard.start()
            self.status = Status("armed", warnings=tuple(guard.warnings))
            guard.disarmed.wait()
            # The window shows this at once; saying goodbye to the phone can take a few seconds.
            self._go_off(Status(report=Report(started, time.time(), tuple(guard.events),
                                              guard.longest_gap)))
            return False
        finally:
            self._off = _off_alert()
            guard.close(self._off)

    def _prepare(self, cfg: Config, guard: Guard, used: InputCheck | None) -> bool:
        """Everything before the lock. If it returns False, the state is off again."""
        problem = guard.prepare()
        if problem and not self._cancelled.is_set():
            self._fail(problem[0].upper() + problem[1:] + ".")
            return False
        if not self._cancelled.is_set() and self.service:
            self.status = replace(self.status, step="Telling your phone")
            if not guard.announce("Your phone went out of range. " if used else ""):
                guard.warnings.append("The phone message failed. Alerts only arrive once the "
                                      "laptop is online.")
        end = time.monotonic() + cfg.arm.countdown_seconds
        while (remaining := end - time.monotonic()) > 0 or self._cancelled.is_set():
            if self._cancelled.is_set() or guard.disarmed.is_set() or (used and used()):
                log.info("Arming cancelled")
                self._go_off(Status(report=self.status.report))
                return False
            self.status = replace(self.status, step="Locking the screen",
                                  seconds_left=int(remaining) + 1, warnings=tuple(guard.warnings))
            self._cancelled.wait(min(remaining, 0.1))
        return True
