"""The steps of the first start: camera, PIN, phone. Settings opens the same pages one by one."""
from __future__ import annotations

import logging
import secrets
import sys
import threading

import customtkinter as ctk
from PIL import Image

from .. import shortcuts
from ..config import load_config, save_value
from ..notify import Alert, PhoneLink, describe
from ..notify.ntfy import Ntfy
from ..notify.telegram import Telegram
from ..pin import hash_pin, valid_new_pin
from .parts import (ACCENT, ACCENT_HOVER, BAD, CARD, CHOSEN, CODE, GOOD, MUTED, PAD, QUIET, QUIET_HOVER, TEXT, WARN, WIDTH, Page, button,
                    card, enable, font, link, open_outside, pin_entry, qr, shield, text)
from .preview import Preview

log = logging.getLogger(__name__)

APP_STORE = "https://apps.apple.com/app/id1625396347"
PLAY_STORE = "https://play.google.com/store/apps/details?id=io.heckel.ntfy"
LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"  # without i, l, o, 0 and 1, which look alike


def new_topic() -> str:
    """Secret enough that nobody can guess it, and short enough to type on a phone."""
    groups = ("".join(secrets.choice(LETTERS) for _ in range(4)) for _ in range(3))
    return "brb-" + "-".join(groups)


class Step(Page):
    """A title, a body, and a footer with Back or Cancel on the left and the way on at the right."""
    title = ""

    def __init__(self, app, on_done, on_back=None, progress: str = "", next_words: str = "Save"):
        super().__init__(app)
        self.on_done = on_done
        if progress:
            text(self, progress, 13, MUTED).pack(fill="x", padx=PAD, pady=(20, 0))
        text(self, self.title, 24, bold=True).pack(fill="x", padx=PAD, pady=(4 if progress else 22, 6))
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(side="bottom", fill="x", padx=PAD, pady=(8, 20))
        if on_back:
            button(footer, "Back", on_back, width=90).pack(side="left")
        self.next = button(footer, next_words, self.finish, main=True, width=130)
        enable(self.next, False)
        self.next.pack(side="right")
        self.footer = footer
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=PAD)

    def allow(self, yes: bool) -> None:
        if (self.next.cget("state") == "normal") != yes:
            enable(self.next, yes)

    def finish(self) -> None:
        self.on_done()


class Welcome(Page):
    def __init__(self, app, on_done):
        super().__init__(app)
        ctk.CTkLabel(self, text="", image=shield("armed", 96)).pack(pady=(44, 14))
        text(self, "Be Right Back", 28, bold=True, center=True).pack()
        text(self, "Leave your laptop on the table. Your phone tells you when someone looks at it, "
                   "touches it or takes it.", 15, MUTED, width=360, center=True).pack(pady=(6, 20))
        box = card(self)
        box.pack(fill="x", padx=PAD)
        for heading, detail in (
                ("Your camera stays private", "Video is analysed on this laptop only. A picture "
                 "is saved and sent to your phone only when something happens."),
                ("You need", "A webcam, a phone and an internet connection."),
                ("It warns you, but it cannot stop a thief", "Do not leave a laptop where you "
                 "would not leave it without this app.")):
            text(box, heading, 14, bold=True, width=360).pack(fill="x", padx=16, pady=(12, 0))
            text(box, detail, 13, MUTED, width=360).pack(fill="x", padx=16)
        ctk.CTkFrame(box, height=12, fg_color="transparent").pack()
        button(self, "Set up", on_done, main=True, height=48).pack(side="bottom", fill="x",
                                                                    padx=PAD, pady=24)


class CameraStep(Step):
    title = "Can the camera see you?"
    SIZE = (WIDTH - 2 * PAD, (WIDTH - 2 * PAD) * 3 // 4)

    def __init__(self, app, **more):
        super().__init__(app, **more)
        # A Tk canvas would flicker; a label with a changing picture does not.
        self.view = ctk.CTkLabel(self.body, text="Looking for your camera\u2026", font=font(14),
                                 text_color=MUTED, fg_color=CARD, corner_radius=10,
                                 width=self.SIZE[0], height=self.SIZE[1],
                                 wraplength=self.SIZE[0] - 60)
        self.view.pack(pady=(4, 8))
        self.message = text(self.body, "")
        self.message.pack(fill="x")
        row = ctk.CTkFrame(self.body, fg_color="transparent")
        row.pack(fill="x", pady=4)
        self.other = link(row, "Use a different camera", self._other)
        self.other.pack(side="left")
        self.settings = link(row, "Open Windows camera settings",
                             lambda: open_outside("ms-settings:privacy-webcam"))
        self.preview = Preview(load_config(app.path))
        self._drawn, self._state = None, ""

    def _other(self) -> None:
        self.preview.next()

    def tick(self) -> None:
        preview = self.preview
        state = preview.state
        if state == "live":
            state = "black" if preview.black else "face" if preview.face_seen else "live"
        self.allow(preview.state == "live")
        if preview.state == "live" and preview.picture is not self._drawn:
            self._drawn = preview.picture
            image = Image.fromarray(self._drawn)
            image.thumbnail((self.SIZE[0] * 2, self.SIZE[1] * 2))
            ratio = min(self.SIZE[0] / image.width, self.SIZE[1] / image.height)
            self.view.configure(text="", image=ctk.CTkImage(
                image, size=(round(image.width * ratio), round(image.height * ratio))))
        if state == self._state:
            return
        self._state = state
        if preview.state != "live":
            self.view.configure(image=None)
        searching = "Looking for your camera\u2026"
        none = ("The camera only shows a still image. Its switch, shutter or camera key may be off."
                if preview.saw_still else
                "No camera found. Close other apps that use it, such as Teams or Zoom, and allow "
                "desktop apps to use the camera in Windows settings.")
        words, color = {
            "searching": ("", MUTED), "none": ("", BAD),
            "live": ("Sit in front of the laptop. A green box should appear around your face.",
                     MUTED),
            "black": ("The picture is black. Open the camera's shutter.", WARN),
            "face": ("Your face is found. The camera works.", GOOD)}[state]
        self.message.configure(text=words, text_color=color)
        if preview.state != "live":
            self.view.configure(text=none if state == "none" else searching)
        self.other.configure(text="Try again" if state == "none" else "Use a different camera")
        if state == "none" and sys.platform == "win32":
            self.settings.pack(side="right")
        else:
            self.settings.pack_forget()

    def finish(self) -> None:
        camera = self.preview.camera
        save_value(self.app.path, "camera.source", camera.source)
        save_value(self.app.path, "camera.backend", camera.backend)
        super().finish()

    def close(self) -> None:
        self.preview.close()
        super().close()


class PinStep(Step):
    title = "Choose a PIN"

    def __init__(self, app, **more):
        super().__init__(app, **more)
        text(self.body, "You type it on this laptop to switch the guard off. Use 4 to 12 digits, "
                        "and not your Windows PIN.", color=MUTED).pack(fill="x", pady=(0, 18))
        self.entries = []
        for label in ("New PIN", "Same PIN again"):
            text(self.body, label, 13, bold=True).pack(fill="x", pady=(0, 4))
            entry = pin_entry(self.body)
            entry.pack(fill="x", pady=(0, 14))
            entry.bind("<KeyRelease>", self._typed)
            self.entries.append(entry)
        self.entries[0].bind("<Return>", lambda _event: self.entries[1].focus_set())
        self.entries[1].bind("<Return>", lambda _event: self._ready() and self.finish())
        self.message = text(self.body, "")
        self.message.pack(fill="x")
        text(self.body, "If you forget it, tap Disarm on your phone and set a new one here.",
             13, MUTED).pack(fill="x", pady=(8, 0))
        self.after(150, self.entries[0].focus_set)

    def _ready(self) -> bool:
        first, second = (entry.get() for entry in self.entries)
        return valid_new_pin(first) and first == second

    def _typed(self, _event=None) -> None:
        first, second = (entry.get() for entry in self.entries)
        words = ""
        if first and not first.isdigit():
            words = "Use digits only."
        elif len(first) > 12:
            words = "Use at most 12 digits."
        elif second and not first.startswith(second):
            words = "The two PINs are different."
        self.message.configure(text=words, text_color=BAD)
        self.allow(self._ready())

    def finish(self) -> None:
        save_value(self.app.path, "arm.pin_hash", hash_pin(self.entries[0].get()))
        super().finish()


class PhoneStep(Step):
    """Done once the phone has answered, which proves that messages get through both ways."""
    title = "Connect your phone"

    def __init__(self, app, on_skip=None, **more):
        super().__init__(app, **more)
        self.cfg = load_config(app.path)
        self.topic = new_topic()
        self.telegram: Telegram | None = None
        self._link: PhoneLink | None = None
        self._service = self._listening_for = None
        self._confirmed = threading.Event()
        self._token = secrets.token_hex(16)
        if on_skip:
            link(self.footer, "Skip for now", on_skip).pack(side="right", padx=10)
        self._show_ntfy()

    # --- ntfy ------------------------------------------------------------------------

    def _clear(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()

    def _heading(self, number: int, words: str) -> None:
        text(self.body, f"{number}.  {words}", 14, bold=True).pack(fill="x", pady=(6, 4))

    def _show_ntfy(self) -> None:
        self._clear()
        self.kind = ctk.CTkSegmentedButton(self.body, values=["iPhone", "Android"], font=font(13),
                                           command=lambda _value: self._show_codes(), height=32,
                                           fg_color=QUIET, unselected_color=QUIET,
                                           unselected_hover_color=QUIET_HOVER,
                                           selected_color=CHOSEN,
                                           selected_hover_color=CHOSEN, text_color=TEXT)
        self.kind.set("iPhone")
        self._heading(1, "Get the free app \u201cntfy\u201d on your phone")
        self.kind.pack(fill="x")
        self.codes = ctk.CTkFrame(self.body, fg_color="transparent")
        self.codes.pack(fill="x", pady=(8, 0))
        self._heading(2, "In the ntfy app, tap + and type this topic name")
        code = ctk.CTkEntry(self.body, font=font(19, True, CODE), height=42, justify="center",
                            corner_radius=8, border_width=0, fg_color=CARD, text_color=TEXT)
        code.insert(0, self.topic)
        code.configure(state="readonly")
        code.pack(fill="x")
        self._heading(3, "Send a test, then tap Confirm on your phone")
        self._add_test("Use Telegram instead", self._show_telegram)
        self._show_codes()

    def _show_codes(self) -> None:
        for child in self.codes.winfo_children():
            child.destroy()
        android = self.kind.get() == "Android"
        codes = [(PLAY_STORE if android else APP_STORE, "Scan with the phone's camera to get the app")]
        if android:
            server = self.cfg.alerts.ntfy.server.split("://")[-1].rstrip("/")
            codes.append((f"ntfy://{server}/{self.topic}",
                          "Then scan this to skip step 2, if your camera app opens it"))
        for column, (content, words) in enumerate(codes):
            self.codes.grid_columnconfigure(column, weight=1)
            size = 96 if android else 104
            ctk.CTkLabel(self.codes, text="", image=qr(content, size)).grid(row=0, column=column)
            text(self.codes, words, 12, MUTED, width=180 if android else 320, center=True).grid(
                row=1, column=column, pady=(2, 0))

    def _add_test(self, other_words: str, other) -> None:
        self.test = button(self.body, "Send test message", self._send_test)
        self.test.pack(fill="x")
        self.message = text(self.body, "", 13, MUTED)
        self.message.pack(fill="x", pady=(4, 0))
        link(self.body, other_words, other).pack(side="bottom", anchor="w")

    def _say(self, words: str, color=MUTED) -> None:
        if self.winfo_exists():
            self.message.configure(text=words, text_color=color)

    def _send_test(self) -> None:
        alerts = self.cfg.alerts
        service = self.telegram or Ntfy(alerts.ntfy.server, self.topic, alerts.ntfy.access_token)
        self.test.configure(state="disabled", text="Sending\u2026")

        def send():
            # Listening starts first, so that a quick tap is not missed.
            if self._link is None or type(self._service) is not type(service):
                if self._link:
                    self._link.close()
                self._service, self._link = service, PhoneLink(service)
                self._link.handler = self._on_phone
            service.send(Alert("Be Right Back test", "Tap Confirm to connect this phone.",
                               token=self._token, action="confirm"), timeout=15)

        def sent(error, _result):
            if not self.winfo_exists():
                return
            self.test.configure(state="normal", text="Send again")
            if error:
                log.warning("The test message failed: %s", describe(error))
                self._say("The message could not be sent. Check the internet connection.", BAD)
            elif not self._confirmed.is_set():
                self._say("Sent. Waiting for you to tap Confirm. Nothing arrived? "
                          + ("Send your bot a message, then try again." if self.telegram else
                             "Compare the topic name letter by letter, and allow notifications "
                             "for ntfy."))

        self.app.in_background(send, sent)

    def _on_phone(self, message: str) -> None:
        if message.strip() == f"confirm {self._token}":
            self._confirmed.set()

    def tick(self) -> None:
        if self._confirmed.is_set() and self.next.cget("state") == "disabled":
            self.allow(True)
            self._say("Your phone is connected.", GOOD)

    # --- Telegram --------------------------------------------------------------------

    def _show_telegram(self) -> None:
        self._clear()
        self._heading(1, "In Telegram, write /newbot to @BotFather")
        text(self.body, "Follow its questions. It then gives you a token.", 13, MUTED).pack(fill="x")
        self._heading(2, "Paste the token here")
        token = ctk.CTkEntry(self.body, height=40, font=font(13, family=CODE), corner_radius=8)
        token.pack(fill="x")
        self._heading(3, "Send your new bot any message, then connect")
        find = button(self.body, "Find my chat", None)
        find.pack(fill="x", pady=(0, 8))
        self._heading(4, "Send a test, then tap Confirm in Telegram")
        self._add_test("Use ntfy instead", self._back_to_ntfy)
        self.test.configure(state="disabled")

        def look():
            bot = Telegram(token.get().strip(), "")
            chats = bot.recent_chats()
            return token.get().strip(), chats

        def found(error, result):
            if not self.winfo_exists():
                return
            find.configure(state="normal")
            if error:
                self._say("Telegram did not answer. Check the token and the connection.", BAD)
            elif len(result[1]) != 1:
                self._say("Send your bot any message in Telegram, then try again." if not result[1]
                          else "Several people have written to this bot. Make a new one.", BAD)
            else:
                chat, name = next(iter(result[1].items()))
                self.telegram, self._chat = Telegram(result[0], chat), (result[0], chat)
                self.test.configure(state="normal")
                self._say(f"Found {name or 'your chat'}. Now send the test message.", GOOD)

        def start():
            find.configure(state="disabled")
            self.app.in_background(look, found)

        find.configure(command=start)

    def _back_to_ntfy(self) -> None:
        self.telegram = None
        self._show_ntfy()

    def finish(self) -> None:
        path = self.app.path
        if self.telegram:
            save_value(path, "alerts.telegram.bot_token", self._chat[0])
            save_value(path, "alerts.telegram.chat_id", self._chat[1])
            save_value(path, "alerts.service", "telegram")
        else:
            save_value(path, "alerts.ntfy.topic", self.topic)
            save_value(path, "alerts.service", "ntfy")
        super().finish()

    def close(self) -> None:
        if self._link:
            self._link.close()
        super().close()


class Ready(Page):
    def __init__(self, app, on_done):
        super().__init__(app)
        self.on_done = on_done
        ctk.CTkLabel(self, text="", image=shield("off", 80)).pack(pady=(32, 10))
        text(self, "Ready", 28, bold=True, center=True).pack()
        text(self, "Try it once now, while you sit here.", 15, MUTED, center=True).pack(pady=(4, 16))
        box = card(self)
        box.pack(fill="x", padx=PAD)
        for number, words in enumerate((
                "Press Arm. After a short countdown, the screen locks.",
                "Look at the laptop for 5 seconds. Your phone gets a picture.",
                "Tap Disarm on your phone. Or unlock Windows and type your PIN here.",
                ), 1):
            text(box, f"{number}.  {words}", 14, width=360).pack(
                fill="x", padx=16, pady=(12 if number == 1 else 4, 12 if number == 3 else 4))
        self.startup = self.desktop = None
        if shortcuts.available():
            self.startup = self._tick_box("Start with Windows, so I can arm from my phone")
            if not shortcuts.installed():
                self.desktop = self._tick_box("Put a shortcut on the desktop")
        button(self, "Finish", self._finish, main=True, height=48).pack(
            side="bottom", fill="x", padx=PAD, pady=24)

    def _tick_box(self, words: str) -> ctk.CTkCheckBox:
        box = ctk.CTkCheckBox(self, text=words, font=font(14), text_color=TEXT,
                              fg_color=ACCENT, hover_color=ACCENT_HOVER)
        box.select()
        box.pack(anchor="w", padx=PAD, pady=(14, 0))
        return box

    def _finish(self) -> None:
        if self.startup:
            shortcuts.set_startup(bool(self.startup.get()))
        if self.desktop and self.desktop.get():
            self.app.in_background(shortcuts.add_to_desktop, lambda _error, _result: None)
        self.on_done()
