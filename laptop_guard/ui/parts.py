"""Colours, fonts and the few building blocks that all pages share."""
from __future__ import annotations

import os
import subprocess
import sys

import customtkinter as ctk

from ..tray import draw

WIDTH, HEIGHT = 460, 620
PAD = 28

# (light, dark)
PAGE = ("#F6F7F9", "#16181D")
CARD = ("#FFFFFF", "#21242B")
TEXT = ("#181B21", "#F1F3F6")
MUTED = ("#59616E", "#A3ABB8")
ACCENT = ("#1D4FD7", "#3D6BEA")
ACCENT_HOVER = ("#173FAE", "#5580F2")
LINK = ("#1D4FD7", "#8FB0FF")
QUIET = ("#E5E8ED", "#2E323B")
QUIET_HOVER = ("#D7DCE4", "#3A3F4A")
KNOB = ("#363D49", "#FFFFFF")
CHOSEN = ("#BFD0FB", "#3D6BEA")  # behind normal text, so it has to stay light in light mode
GOOD = ("#14753C", "#5CCB8A")
WARN = ("#8A5200", "#F2B84B")
BAD = ("#B3211E", "#FF8A80")

FAMILY = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"
CODE = "Consolas" if sys.platform == "win32" else "DejaVu Sans Mono"


def font(size: int = 14, bold: bool = False, family: str = FAMILY) -> ctk.CTkFont:
    return ctk.CTkFont(family, size, "bold" if bold else "normal")


def text(parent, words: str = "", size: int = 14, color=TEXT, bold: bool = False,
         width: int = WIDTH - 2 * PAD, center: bool = False) -> ctk.CTkLabel:
    return ctk.CTkLabel(parent, text=words, font=font(size, bold), text_color=color,
                        wraplength=width, justify="center" if center else "left",
                        anchor="center" if center else "w")


def button(parent, words: str, command, main: bool = False, height: int = 40, **more):
    colors = (dict(fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#FFFFFF") if main else
              dict(fg_color=QUIET, hover_color=QUIET_HOVER, text_color=TEXT))
    look = dict(font=font(15 if main else 14, main), height=height, corner_radius=8, **colors)
    return ctk.CTkButton(parent, text=words, command=command, **{**look, **more})


def enable(target: ctk.CTkButton, yes: bool) -> None:
    """A main button that cannot be pressed yet must not look as if it could."""
    target.configure(state="normal" if yes else "disabled", fg_color=ACCENT if yes else QUIET,
                     text_color_disabled=MUTED)


def link(parent, words: str, command) -> ctk.CTkButton:
    return ctk.CTkButton(parent, text=words, command=command, height=28, width=10,
                         fg_color="transparent", hover_color=QUIET, text_color=LINK,
                         font=font(13), corner_radius=6)


def card(parent) -> ctk.CTkFrame:
    return ctk.CTkFrame(parent, fg_color=CARD, corner_radius=10)


def switch_colors() -> dict:
    return dict(progress_color=ACCENT, fg_color=("#B9C0CB", "#4A505C"), button_color=KNOB,
                button_hover_color=KNOB)


def pin_entry(parent, hint: str = "") -> ctk.CTkEntry:
    return ctk.CTkEntry(parent, show="\u2022", placeholder_text=hint, height=44, justify="center",
                        font=font(20), corner_radius=8)


def shield(state: str, size: int = 104) -> ctk.CTkImage:
    return ctk.CTkImage(draw(state, size * 2), size=(size, size))


def qr(content: str, size: int = 132) -> ctk.CTkImage:
    """Always dark on white, because many phones cannot read inverted codes."""
    import io

    import segno
    from PIL import Image
    data = io.BytesIO()
    segno.make(content, micro=False).save(data, kind="png", scale=6, border=3)
    return ctk.CTkImage(Image.open(data).convert("RGB"), size=(size, size))


def open_outside(target) -> None:
    """Opens a folder, a file or a Windows settings page."""
    if sys.platform == "win32":
        os.startfile(target)
    else:
        subprocess.Popen(["xdg-open", str(target)])


class Page(ctk.CTkFrame):
    """One screen. The app calls tick() many times a second while the page is showing."""

    def __init__(self, app):
        super().__init__(app.window, fg_color=PAGE, corner_radius=0)
        self.app = app

    def tick(self) -> None:
        pass

    def close(self) -> None:
        self.destroy()
