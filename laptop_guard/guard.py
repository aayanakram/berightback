"""The armed guard: watches every sensor and turns triggers into alerts."""
from __future__ import annotations

import hmac
import logging
import queue
import secrets
import threading
import time
from dataclasses import replace

import psutil

from .alarm import Alarm
from .camera import FROZEN, Camera
from .config import Config
from .looking import LookJudge, LookTracker
from .motion import MotionDetector
from .notify import Alert, Notifier, PhoneLink, Service, describe
from .recorder import Recorder, delete_old_media, to_jpeg
from .system import System
from .vision import FaceAnalyzer
from .watchdog import Watchdog

log = logging.getLogger(__name__)

MESSAGES = {
    "looking": "Someone is looking at your laptop",
    "moved": "Your laptop is being moved: the whole camera view shifted",
    "input": "Keyboard, mouse or touchpad used",
    "charger": "Charger unplugged",
    "lid": "Lid closed",
    "sleep": "Laptop is going to sleep; it cannot watch or alert until it wakes",
    "usb": "USB device plugged in or removed",
    "camera_lost": "Camera lost; still watching the other sensors",
    "wrong_pin": "Three wrong PINs in a row",
}
FAREWELL = Alert("Be Right Back is off", "Disarmed.", quiet=True)
CAMERA_WAKE_SECONDS = 15          # a camera may need this long after the laptop wakes up
REPEATING = ("moved", "input")    # these can go on for a long time, so they get a cooldown
PICTURE_GAP_SECONDS = 3           # between two pictures asked for by phone
USB_CHECK_SECONDS = 1
USB_WAKE_SECONDS = 15             # USB devices come and go for a moment after waking up
INPUT_TOLERANCE = 0.25            # seconds of jitter in the system's last-input time


class Guard:
    """prepare(), then start(), then close(). `disarmed` is set once somebody disarms."""

    def __init__(self, cfg: Config, system: System, service: Service | None,
                 phone: PhoneLink | None = None):
        self.cfg, self.system, self.service = cfg, system, service
        self.disarmed = threading.Event()
        self.token = secrets.token_hex(16)
        self.camera = Camera(cfg.camera)
        self.recorder = Recorder(cfg.media_dir, cfg.storage.clip_seconds)
        self.notifier = Notifier(service)
        self.alarm = Alarm(cfg.alarm, system, cfg.log_file.parent / "siren.wav")
        self.tracker, self.judge = LookTracker(), LookJudge()
        self.motion = MotionDetector(cfg.motion)
        self.watchdog: Watchdog | None = None
        self._phone, self._own_phone = phone, None
        self.analyzer: FaceAnalyzer | None = None
        self._reports: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._last_fired: dict[str, float] = {}
        self._last_frame = 0.0
        self._armed_at = 0.0
        self._camera_lost = False
        self._camera_excused_until = 0.0
        self._asleep_at = float("-inf")
        self._last_input: float | None = None
        self._on_charger: bool | None = None
        self._usb: frozenset[str] | None = None
        self._usb_seen: frozenset[str] | None = None
        self._next_usb = 0.0
        self._last_picture = float("-inf")
        self.warnings: list[str] = []                # for the owner, found while arming
        self.events: list[tuple[float, str]] = []    # (wall time, message) of every alert
        self.longest_gap = 0.0                       # seconds without a camera picture while armed
        self._process = psutil.Process()
        self._next_hourly = self._next_minute = 0.0

    # --- before arming ---------------------------------------------------------------

    def prepare(self, camera_timeout: float = 20) -> str | None:
        """Gets everything running while the owner is still here. Returns a problem or None."""
        self.analyzer = FaceAnalyzer(self.cfg.detection)
        self.camera.start()
        deadline = time.monotonic() + camera_timeout
        while (latest := self.camera.latest()) is None:
            if time.monotonic() > deadline:
                return ("the camera gives no picture. Close other camera apps and check "
                        "Settings > Privacy & security > Camera")
            if self.disarmed.wait(0.1):
                return "it was cancelled"
        if self.camera.is_frozen():
            return FROZEN
        if latest[1].mean() < 4:
            self.warnings.append("The camera picture is black. Is the privacy shutter closed?")
        if self.service:
            if self._phone is None:
                self._phone = self._own_phone = PhoneLink(self.service)
            self._phone.handler = self._on_phone
        if self.cfg.triggers.moved and not self._view_has_detail():
            log.warning("The camera view is too plain or dark for carry-off detection")
            self.warnings.append("The camera view is too plain or dark to notice the laptop being "
                                 "moved.")
        return None

    def _view_has_detail(self) -> bool:
        detector, seen, end = MotionDetector(self.cfg.motion), 0.0, time.monotonic() + 3
        while time.monotonic() < end and not detector.usable:
            latest = self.camera.latest()
            if latest and latest[0] != seen:
                seen = latest[0]
                detector.update(latest[1], latest[0])
            time.sleep(0.05)
        return detector.usable

    def _alert(self, text: str, jpeg: bytes | None = None, title: str = "Laptop alert",
               quiet: bool = False) -> Alert:
        return Alert(title, text, jpeg, self.token, quiet=quiet,
                     offer_picture=self.cfg.alerts.send_snapshot)

    def announce(self, reason: str = "") -> bool:
        """Sends the "arming" message right away, which also proves that alerts get through."""
        alert = self._alert(f"{reason}Tap Disarm to switch it off.", title="Be Right Back is arming",
                            quiet=True)
        try:
            self.service.send(alert, timeout=10)
            return True
        except Exception as error:
            log.warning("The arming message failed: %s", describe(error))
            self.notifier.send(alert)
            return False

    # --- armed -----------------------------------------------------------------------

    def start(self) -> None:
        self._armed_at = time.monotonic()
        self._on_charger = self.system.on_charger()
        self.system.start_power_events(self._on_power)
        self._thread = threading.Thread(target=self._run, name="guard", daemon=True)
        self._thread.start()
        if self.cfg.alerts.silence_alert and hasattr(self.service, "schedule"):
            self.watchdog = Watchdog(self.service, self.notifier, self.cfg.alerts)
        log.info("ARMED")

    def disarm(self, how: str) -> None:
        if not self.disarmed.is_set():
            log.info("DISARMED (%s)", how)
            self.disarmed.set()
            self.alarm.close()

    def report(self, kind: str) -> None:
        """Hands an event from another thread to the guard thread."""
        self._reports.put(kind)

    def close(self, farewell: Alert | None = None) -> None:
        """`farewell` replaces the usual last message, and is sent even if never armed."""
        self.disarmed.set()
        self.alarm.close()
        if self._thread:
            self.system.stop_power_events()
            self._thread.join(10)
            farewell = farewell or FAREWELL
        if self.watchdog:
            self.watchdog.close()
            farewell = replace(farewell, replaces=self.watchdog.name)
        if farewell:
            self.notifier.send(farewell)
        if self._phone:
            self._phone.handler = None
        if self._own_phone:
            self._own_phone.close()
        self.camera.stop()
        self.recorder.finish()
        self.notifier.close()
        if self.analyzer and not (self._thread and self._thread.is_alive()):
            self.analyzer.close()
            self.analyzer = None

    def _on_phone(self, message: str) -> None:
        action, _, token = message.strip().partition(" ")
        if not hmac.compare_digest(token.encode(), self.token.encode()):
            log.warning("Ignored a phone command with an old or wrong code")
        elif action == "disarm":
            self.disarm("phone")
        elif action == "picture" and self.cfg.alerts.send_snapshot:
            self.report("picture")

    def _on_power(self, event: str) -> None:
        if event == "resume":
            log.info("The laptop woke up")
            self._camera_excused_until = time.monotonic() + CAMERA_WAKE_SECONDS
            self._next_usb = time.monotonic() + USB_WAKE_SECONDS
            if self.cfg.triggers.sleep and not self.disarmed.is_set():
                self.notifier.send(self._alert("The laptop woke up and is watching again."))
            return
        if event == "sleep":
            self._camera_excused_until = float("inf")  # until it wakes up
            self._asleep_at = time.monotonic()
            self._next_usb = self._asleep_at + USB_WAKE_SECONDS
        if self.disarmed.is_set() or not getattr(self.cfg.triggers, event):
            return
        # Only moments may be left before the laptop sleeps, so text goes first. The picture
        # follows through the guard thread if there is time, or after waking up.
        sent = self.notifier.send_urgent(self._alert(MESSAGES[event]))
        self.report(event)
        if event == "sleep":
            sent.wait(1.8)

    def _run(self) -> None:
        if self.cfg.arm.keep_awake:
            self.system.keep_awake(True)
        interval = 1 / self.cfg.camera.process_fps
        while not self.disarmed.is_set():
            started = time.monotonic()
            try:
                self.step(started)
            except Exception:
                log.exception("Error in the guard loop; carrying on")
                self.disarmed.wait(1)
            self.disarmed.wait(max(0.0, interval - (time.monotonic() - started)))
        if self.cfg.arm.keep_awake:
            self.system.keep_awake(False)

    def step(self, now: float) -> None:
        # Quick sensors first, so that nothing in the picture analysis can hold them up.
        while not self._reports.empty():
            kind = self._reports.get_nowait()
            if kind == "picture":
                self._send_picture(now)
            else:
                self._fire(kind, now)
        self._check_charger(now)
        self._check_input(now)
        self._check_usb(now)
        self._check_camera(now)
        self.recorder.tick(now)
        self._housekeeping(now)

    def _check_charger(self, now: float) -> None:
        plugged = self.system.on_charger()
        if self._on_charger and plugged is False:
            self._fire("charger", now)
        if plugged is not None:
            self._on_charger = plugged

    def _check_input(self, now: float) -> None:
        latest = self.system.last_input()
        if latest is None:
            return
        previous = self._last_input
        settling = now - self._armed_at < self.cfg.arm.input_settle_seconds
        if previous is None or settling or latest < previous - INPUT_TOLERANCE:
            self._last_input = latest
        elif latest > previous + INPUT_TOLERANCE:
            self._last_input = latest
            self._fire("input", now)

    def _check_usb(self, now: float) -> None:
        if not self.cfg.triggers.usb or now < self._next_usb:
            return
        self._next_usb = now + USB_CHECK_SECONDS
        devices = self.system.usb_devices()
        # Some devices restart by themselves, so a change counts once it is seen twice in a row.
        settled, self._usb_seen = devices == self._usb_seen, devices
        if devices is None or (self._usb is not None and not settled):
            return
        before, self._usb = self._usb, devices
        if before is None or devices == before:
            return
        added, removed = devices - before, before - devices
        self._fire("usb", now, "USB device swapped" if added and removed else
                   "USB device plugged in" if added else "USB device removed")

    def _send_picture(self, now: float) -> None:
        """Answers the "Picture now" button. The picture is not saved on the laptop."""
        if now - self._last_picture < PICTURE_GAP_SECONDS:
            return
        self._last_picture = now
        log.info("Picture requested from the phone")
        latest = self.camera.latest()
        if latest and now - latest[0] < self.cfg.camera.lost_after_seconds:
            text, jpeg = f"Taken at {time.strftime('%H:%M:%S')}", to_jpeg(latest[1])
        else:
            text, jpeg = "The camera gives no picture right now.", None
        self.notifier.send(self._alert(text, jpeg, "Laptop picture", quiet=True))

    def _check_camera(self, now: float) -> None:
        latest = self.camera.latest()
        if now > self._camera_excused_until:
            self.longest_gap = max(self.longest_gap,
                                   self.camera.seconds_without_picture(self._armed_at))
        if latest and latest[0] != self._last_frame:
            self._last_frame = latest[0]
            if now > self._asleep_at + 5:
                self._camera_excused_until = 0.0
            if self._camera_lost:
                self._camera_lost = False
                log.info("The camera is back")
            self.recorder.add(*latest)
            if self.cfg.triggers.moved and self.motion.update(latest[1], latest[0]):
                self._fire("moved", now)
            if self.cfg.triggers.looking:
                faces = self.analyzer.analyze(latest[1], self.cfg.detection)
                people = self.tracker.update(faces, latest[0], self.cfg.detection)
                verdict = self.judge.update(people, latest[0], self.cfg.detection)
                if verdict == "alert":
                    self._fire("looking", now)
                elif verdict == "glance":
                    log.info("Someone looked at the laptop; no alert unless it goes on")
        elif (not self._camera_lost and now > self._camera_excused_until
              and self.camera.seconds_without_picture(self._armed_at)
              > self.cfg.camera.lost_after_seconds):
            self._camera_lost = True
            self._fire("camera_lost", now)

    def _fire(self, kind: str, now: float, message: str = "") -> None:
        if self.disarmed.is_set() or not getattr(self.cfg.triggers, kind):
            return
        if kind in REPEATING:
            if now - self._last_fired.get(kind, float("-inf")) < self.cfg.alerts.cooldown_seconds:
                return
        self._last_fired[kind] = now
        message = message or MESSAGES[kind]
        self.events.append((time.time(), message))
        log.warning("TRIGGER %s: %s", kind, message)
        self.alarm.trigger(kind)
        jpeg = None
        try:
            jpeg = self.recorder.record(kind, now, time.time())
        except Exception:
            log.exception("Could not take a snapshot")
        if not self.cfg.alerts.send_snapshot:
            jpeg = None
        if kind == "sleep" and now - self._last_fired.get("lid", float("-inf")) < 10:
            jpeg = None  # The lid alert has just delivered the same picture.
        # Lid and sleep alerts already went out as text; only a picture adds anything.
        if jpeg or kind not in ("lid", "sleep"):
            text = f"{message} ({time.strftime('%H:%M:%S')})"
            self.notifier.send(self._alert(text, jpeg))

    def _housekeeping(self, now: float) -> None:
        if now >= self._next_hourly:
            self._next_hourly = now + 3600
            delete_old_media(self.cfg.media_dir, self.cfg.storage.keep_days)
        if now >= self._next_minute:
            if self._next_minute:
                log.info("Still armed; CPU %.1f%% of the whole computer",
                         self._process.cpu_percent() / psutil.cpu_count())
            else:
                self._process.cpu_percent()  # The first call only starts the measurement.
            self._next_minute = now + 60
