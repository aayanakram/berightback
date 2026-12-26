"""The main page. It shows the state, and changes completely between off, arming and armed."""
from __future__ import annotations

import sys
import time

import customtkinter as ctk

from ..config import load_config
from ..station import CAMERA_GAP_SECONDS, Report, Status
from .parts import (BAD, MUTED, PAD, TEXT, WARN, Page, button, card, font, link, open_outside,
                    pin_entry, shield, text)

SHOWN_EVENTS = 4


def hotkey_name(keys: str) -> str:
    """"<ctrl>+<alt>+g" becomes "Ctrl+Alt+G"."""
    return "+".join(part.strip("<>").capitalize() for part in keys.split("+"))


def describe_time(report: Report) -> str:
    def clock(when: float) -> str:
        return time.strftime("%H:%M", time.localtime(when))

    minutes = round((report.ended - report.started) / 60)
    length = "less than a minute" if minutes < 1 else "1 minute" if minutes == 1 else (
        f"{minutes} minutes" if minutes < 60 else f"{minutes // 60} h {minutes % 60} min")
    return f"{clock(report.started)} to {clock(report.ended)}, {length}"


class Home(Page):
    def __init__(self, app):
        super().__init__(app)
        self.cfg = load_config(app.path)
        self._shown: Status | None = None
        self._build(app.status)

    def tick(self) -> None:
        status = self.app.status
        if status is self._shown:
            return
        if (self._shown and status.state == self._shown.state == "arming"):
            self._shown = status
            self._update_arming(status)
        else:
            self._build(status)

    def _build(self, status: Status) -> None:
        self._shown = status
        for child in self.winfo_children():
            child.destroy()
        {"off": self._off, "arming": self._arming, "armed": self._armed}[status.state](status)

    # --- off -------------------------------------------------------------------------

    def _off(self, status: Status) -> None:
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=PAD - 8, pady=(14, 0))
        link(top, "Settings", self.app.show_settings).pack(side="right")
        ctk.CTkLabel(self, text="", image=shield("off", 104)).pack(pady=(4, 10))
        text(self, "Off", 28, bold=True, center=True).pack()
        text(self, "Your laptop is not being guarded.", 15, MUTED, center=True).pack(pady=(0, 16))
        button(self, "Arm", self.app.arm, main=True, height=60, font=font(20, True)).pack(
            fill="x", padx=PAD)
        ways = []
        if self.cfg.arm.hotkey and self.app.station and self.app.station.hotkey_works:
            ways.append(f"press {hotkey_name(self.cfg.arm.hotkey)}")
        if self.cfg.alerts.service != "none":
            ways.append("tap Arm on your phone")
        if ways:
            text(self, f"Or {', or '.join(ways)}.", 13, MUTED, center=True).pack(pady=(8, 0))
        if status.problem:
            self._note("It did not arm", status.problem, BAD)
        if self.cfg.alerts.service == "none":
            self._note("No phone connected", "You will not get alerts. Pictures are only saved "
                       "on this laptop.", WARN, "Connect a phone", self.app.connect_phone)
        if status.report:
            self._report(status.report)

    def _note(self, heading: str, words: str, color, action: str = "", command=None) -> None:
        box = card(self)
        box.pack(fill="x", padx=PAD, pady=(14, 0))
        text(box, heading, 14, color, bold=True, width=360).pack(fill="x", padx=16, pady=(10, 0))
        text(box, words, 13, width=360).pack(fill="x", padx=16, pady=(0, 4 if action else 12))
        if action:
            link(box, action, command).pack(anchor="w", padx=8, pady=(0, 6))

    def _report(self, report: Report) -> None:
        box = card(self)
        box.pack(fill="x", padx=PAD, pady=(14, 0))
        text(box, "While you were away", 14, bold=True, width=360).pack(
            fill="x", padx=16, pady=(10, 0))
        text(box, describe_time(report), 12, MUTED, width=360).pack(fill="x", padx=16)
        if not report.events:
            text(box, "Nothing happened.", 13, width=360).pack(fill="x", padx=16)
        for when, words in report.events[-SHOWN_EVENTS:]:
            text(box, f"{time.strftime('%H:%M', time.localtime(when))}   {words}", 13,
                 width=370).pack(fill="x", padx=16)
        hidden = len(report.events) - SHOWN_EVENTS
        if hidden > 0:
            text(box, f"and {hidden} earlier", 12, MUTED).pack(fill="x", padx=16)
        if report.camera_gap > CAMERA_GAP_SECONDS:
            text(box, f"The camera gave no picture for {report.camera_gap:.0f} seconds. If that "
                      "happens every time, stop Windows from sleeping while you are away.", 13,
                 WARN, width=360).pack(fill="x", padx=16, pady=(4, 0))
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=8, pady=(2, 8))
        if report.events:
            link(row, "Open pictures", self.app.open_pictures).pack(side="left")
        if report.camera_gap > CAMERA_GAP_SECONDS and sys.platform == "win32":
            link(row, "Open sleep settings",
                 lambda: open_outside("ms-settings:powersleep")).pack(side="left")

    # --- arming ----------------------------------------------------------------------

    def _arming(self, status: Status) -> None:
        ctk.CTkLabel(self, text="", image=shield("arming", 104)).pack(pady=(60, 10))
        text(self, "Arming", 28, bold=True, center=True).pack()
        self.step = text(self, "", 15, MUTED, center=True)
        self.step.pack()
        self.count = ctk.CTkLabel(self, text="", font=font(64, True), text_color=TEXT)
        self.count.pack(pady=10)
        self.warning = text(self, "", 14, WARN, center=True)
        self.warning.pack()
        button(self, "Cancel", self.app.cancel, height=48).pack(
            side="bottom", fill="x", padx=PAD, pady=24)
        self._update_arming(status)

    def _update_arming(self, status: Status) -> None:
        counting = status.seconds_left is not None
        self.step.configure(text=status.step + (" in" if counting else "\u2026"))
        self.count.configure(text=str(status.seconds_left) if counting else "")
        self.warning.configure(text="\n".join(status.warnings))

    # --- armed -----------------------------------------------------------------------

    def _armed(self, status: Status) -> None:
        ctk.CTkLabel(self, text="", image=shield("armed", 88)).pack(pady=(24, 6))
        text(self, "Armed", 28, bold=True, center=True).pack()
        text(self, "Type your PIN to disarm" + (
            ", or tap Disarm on your phone." if self.cfg.alerts.service != "none" else "."),
            14, MUTED, center=True).pack(pady=(0, 10))
        self.pin = pin_entry(self)
        self.pin.configure(width=260)
        self.pin.pack()
        self.pin.bind("<Return>", lambda _event: self._enter())
        self.answer = text(self, "", 13, BAD, center=True)
        self.answer.pack(pady=(2, 4))
        pad = ctk.CTkFrame(self, fg_color="transparent")
        pad.pack()
        for place, key in enumerate("123456789<0>"):
            words, command, main = {
                "<": ("\u232b", self._erase, False), ">": ("OK", self._enter, True),
            }.get(key, (key, lambda digit=key: self.pin.insert("end", digit), False))
            button(pad, words, command, main=main, width=82, height=54, font=font(18, main)).grid(
                row=place // 3, column=place % 3, padx=4, pady=4)
        self.after(200, self.pin.focus_set)

    def _erase(self) -> None:
        if typed := self.pin.get():
            self.pin.delete(len(typed) - 1, "end")

    def _enter(self) -> None:
        if typed := self.pin.get():
            self.pin.delete(0, "end")
            self.answer.configure(text=self.app.station.enter_pin(typed))
