"""Everything most people want to change. The rest is in config.yaml."""
from __future__ import annotations

import logging
import subprocess
import sys

import customtkinter as ctk

from .. import __version__, shortcuts
from ..config import load_config, save_value
from ..leaving import switch_off, switch_on
from ..notify import Alert, describe
from .home import hotkey_name
from .parts import (BAD, GOOD, MUTED, PAD, QUIET, QUIET_HOVER, TEXT, Page, card, font, link,
                    open_outside, switch_colors, text)

log = logging.getLogger(__name__)

INNER = 350

COUNTDOWN = {"3 seconds": 3, "10 seconds": 10, "30 seconds": 30}
DISTANCE = {"Up to 0.7 m": 0.15, "Up to 1.3 m": 0.08, "Up to 2 m": 0.05}
PATIENCE = {"2 seconds": 2, "5 seconds": 5, "10 seconds": 10, "20 seconds": 20}
ALARM_DELAY = {"At once": 0, "After 10 seconds": 10, "After 30 seconds": 30}
KEEP = {"1 day": 1, "7 days": 7, "30 days": 30}
TRIGGERS = (
    (("looking",), "Someone looks at it"), (("moved",), "It is moved or carried off"),
    (("input",), "Keyboard, mouse or touchpad is used"), (("charger",), "Charger is unplugged"),
    (("lid", "sleep"), "Lid is closed, or it goes to sleep"),
    (("usb",), "A USB device is plugged in or removed"))


class Settings(Page):
    def __init__(self, app):
        super().__init__(app)
        self.cfg = load_config(app.path)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=PAD - 8, pady=(14, 0))
        link(top, "\u2190 Back", app.show_home).pack(side="left")
        text(self, "Settings", 24, bold=True).pack(fill="x", padx=PAD, pady=(0, 6))
        self.list = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.list.pack(fill="both", expand=True, padx=(PAD - 8, 6), pady=(0, 10))
        self._phone()
        self._arming()
        self._detection()
        self._alarm()
        self._laptop()

    # --- building blocks -------------------------------------------------------------

    def _group(self, title: str) -> ctk.CTkFrame:
        text(self.list, title, 13, MUTED, bold=True).pack(fill="x", padx=8, pady=(12, 4))
        box = card(self.list)
        box.pack(fill="x", padx=4)
        return box

    def _row(self, box, words: str, detail: str = "", width: int = 220) -> ctk.CTkFrame:
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=7)
        words_box = ctk.CTkFrame(row, fg_color="transparent")
        words_box.pack(side="left", fill="x", expand=True)
        text(words_box, words, 14, width=width).pack(fill="x")
        if detail:
            text(words_box, detail, 12, MUTED, width=width).pack(fill="x")
        return row

    def _switch(self, box, words: str, on: bool, command, detail: str = "") -> ctk.CTkSwitch:
        row = self._row(box, words, detail, 270)
        switch = ctk.CTkSwitch(row, text="", width=44, command=lambda: command(bool(switch.get())),
                               **switch_colors())
        switch.pack(side="right")
        if on:
            switch.select()
        return switch

    def _choice(self, box, words: str, key: str, value: float, options: dict,
                detail: str = "") -> None:
        """A value set by hand in config.yaml is shown as it is, and kept until another is picked."""
        options = dict(options)
        current = next((name for name, option in options.items() if option == value), None)
        if current is None:
            current = f"Custom ({value:g})"
            options[current] = value
        row = self._row(box, words, detail, 200)
        menu = ctk.CTkOptionMenu(row, values=list(options), width=150, height=32, font=font(13),
                                 dropdown_font=font(13), fg_color=QUIET, button_color=QUIET,
                                 button_hover_color=QUIET_HOVER, text_color=TEXT,
                                 command=lambda name: self._save(key, options[name]))
        menu.set(current)
        menu.pack(side="right")

    def _links(self, box, *items) -> None:
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=6, pady=(0, 6))
        for words, command in items:
            link(row, words, command).pack(side="left")

    def _save(self, key: str, value) -> None:
        save_value(self.app.path, key, value)

    # --- groups ----------------------------------------------------------------------

    def _phone(self) -> None:
        box = self._group("Phone")
        service = self.cfg.alerts.service
        if service == "none":
            self._row(box, "No phone connected", "You get no alerts.")
            self._links(box, ("Connect a phone", self.app.connect_phone))
            return
        row = self._row(box, "Connected through " + ("Telegram" if service == "telegram" else "ntfy"))
        self.tested = text(row.winfo_children()[0], "", 12, MUTED, width=INNER)
        self._links(box, ("Send a test", self._test), ("Connect another phone",
                                                       self.app.connect_phone))
        self._switch(box, "Send pictures", self.cfg.alerts.send_snapshot,
                     lambda on: self._save("alerts.send_snapshot", on),
                     "They pass through Telegram's servers." if service == "telegram" else
                     "They pass through the ntfy server, which deletes them after 3 hours.")

    def _test(self) -> None:
        self.tested.configure(text="Sending\u2026", text_color=MUTED)
        self.tested.pack(fill="x")

        def sent(error, _result):
            if self.winfo_exists():
                self.tested.configure(
                    text="It could not be sent. Check the internet connection." if error else
                         "Sent. It should be on your phone now.", text_color=BAD if error else GOOD)
            if error:
                log.warning("The test message failed: %s", describe(error))

        self.app.in_background(lambda: self.app.station.service.send(
            Alert("Be Right Back test", "Alerts from your laptop arrive.", quiet=True), timeout=15),
            sent)

    def _arming(self) -> None:
        box = self._group("Arming")
        self._choice(box, "Countdown", "arm.countdown_seconds", self.cfg.arm.countdown_seconds,
                     COUNTDOWN)
        if self.cfg.arm.hotkey:
            row = self._row(box, "Keyboard shortcut")
            text(row, hotkey_name(self.cfg.arm.hotkey), 13, MUTED).pack(side="right")
        self.leaving = self._switch(
            box, "Arm when my phone leaves", bool(self.cfg.arm.bluetooth_phone), self._leaving,
            "Uses Bluetooth. Pair the phone with Windows first, and hold it close now.")
        self.leaving_answer = text(box, "", 12, MUTED, width=INNER)
        if shortcuts.available():
            self._switch(box, "Start with Windows", shortcuts.starts_with_windows(),
                         shortcuts.set_startup, "Opens next to the clock, so you can arm by phone.")

    def _leaving(self, on: bool) -> None:
        self.leaving.configure(state="disabled")
        self.leaving_answer.configure(text="Looking for your phone\u2026" if on else "",
                                      text_color=MUTED)
        self.leaving_answer.pack(fill="x", padx=14, pady=(0, 8))
        station = self.app.station

        def switch():
            if on:
                return switch_on(station.system, self.app.path)
            switch_off(self.app.path)
            return "", ""

        def done(error, result):
            address, message = result or ("", f"That did not work: {error}")
            station.watch.departure.reset()
            station.watch.address = address
            if self.winfo_exists():
                self.leaving.configure(state="normal")
                self.leaving.select() if address else self.leaving.deselect()
                self.leaving_answer.configure(text=message,
                                              text_color=GOOD if address else BAD)

        self.app.in_background(switch, done)

    def _detection(self) -> None:
        box = self._group("Alert me when")
        for names, words in TRIGGERS:
            self._switch(box, words, any(getattr(self.cfg.triggers, name) for name in names),
                         lambda on, names=names: [self._save(f"triggers.{name}", on)
                                                  for name in names])
        box = self._group("Looking")
        self._choice(box, "Distance", "detection.min_face_width",
                     self.cfg.detection.min_face_width, DISTANCE, "How near someone must be.")
        self._choice(box, "Alert after", "detection.stay_seconds", self.cfg.detection.stay_seconds,
                     PATIENCE, "Shorter looks are ignored.")
        self._links(box, ("See what the camera detects", self._live_view))

    def _live_view(self) -> None:
        if shortcuts.installed():
            command = [sys.executable]
        else:
            command = [sys.executable, str(shortcuts.ROOT / "BeRightBack.pyw")]
        subprocess.Popen([*command, "--config", str(self.app.path), "test"])

    def _alarm(self) -> None:
        box = self._group("Loud alarm on the laptop")
        self._switch(box, "Sound an alarm", self.cfg.alarm.enabled,
                     lambda on: self._save("alarm.enabled", on),
                     "Uses the current Windows volume. Keep it off in quiet places.")
        self._choice(box, "Start", "alarm.delay_seconds", self.cfg.alarm.delay_seconds, ALARM_DELAY)

    def _laptop(self) -> None:
        box = self._group("This laptop")
        self._choice(box, "Keep pictures for", "storage.keep_days", self.cfg.storage.keep_days, KEEP)
        self._links(box, ("Open pictures", self.app.open_pictures))
        self._links(box, ("Change PIN", self.app.change_pin), ("Change camera",
                                                               self.app.change_camera))
        self._links(box, ("All settings (config.yaml)", lambda: open_outside(self.app.path)),
                    ("Log", lambda: open_outside(self.cfg.log_file)))
        text(self.list, f"Be Right Back {__version__}", 12, MUTED).pack(fill="x", padx=8, pady=10)
