"""The icon next to the clock. It shows the state, and arms.

It never offers to disarm, because anyone at an unlocked laptop could click it.
"""
from __future__ import annotations

import logging
import threading
from typing import Callable

log = logging.getLogger(__name__)

COLORS = {"off": (130, 130, 130), "arming": (240, 170, 0), "armed": (215, 35, 35)}


def draw(state: str, size: int = 64):
    """A shield. The check mark makes "armed" recognisable without relying on the colour."""
    from PIL import Image, ImageDraw
    unit = size * 4 / 64  # drawn four times as large, then shrunk, for smooth edges
    image = Image.new("RGBA", (size * 4, size * 4), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)

    def scaled(points):
        return [(x * unit, y * unit) for x, y in points]

    pen.polygon(scaled([(32, 2), (58, 11), (56, 36), (32, 62), (8, 36), (6, 11)]),
                fill=COLORS[state], outline=(255, 255, 255), width=round(3 * unit))
    if state == "armed":
        pen.line(scaled([(20, 30), (29, 40), (45, 20)]), fill=(255, 255, 255),
                 width=round(7 * unit), joint="curve")
    return image.resize((size, size), Image.LANCZOS)


class Tray:
    """The app works without it, so any problem here is only logged. The callbacks run in the
    icon's own thread."""

    def __init__(self, on_open: Callable[[], None], on_arm: Callable[[], None],
                 on_quit: Callable[[], None]):
        self.state = "off"
        self._icon = None
        self.running = False
        try:
            import pystray

            def off(_item) -> bool:
                return self.state == "off"

            self._icon = pystray.Icon("be_right_back", draw("off"), self._title(), pystray.Menu(
                pystray.MenuItem(lambda _item: self._title(), None, enabled=False),
                # The default item is also what a click on the icon itself does.
                pystray.MenuItem("Open", lambda: on_open(), default=True),
                pystray.MenuItem("Arm", lambda: on_arm(), visible=off),
                pystray.MenuItem("Quit", lambda: on_quit(), visible=off)))
            self.running = True
            threading.Thread(target=self._run, name="tray", daemon=True).start()
        except Exception as error:  # also raised on import, for example without a desktop
            log.warning("No tray icon: %s", error)

    def notify(self, message: str) -> None:
        if self.running and self._icon.HAS_NOTIFICATION:
            try:
                self._icon.notify(message, "Be Right Back")
            except Exception:
                log.exception("Could not show a notification")

    def _title(self) -> str:
        return f"Be Right Back: {self.state}"

    def _run(self) -> None:
        try:
            self._icon.run()
        except Exception:
            log.exception("The tray icon stopped")
        self.running = False

    def set(self, state: str) -> None:
        self.state = state
        if self._icon:
            try:
                self._icon.icon, self._icon.title = draw(state), self._title()
                self._icon.update_menu()
            except Exception:
                log.exception("Could not update the tray icon")

    def close(self) -> None:
        if self._icon:
            try:
                self._icon.stop()
            except Exception:
                log.exception("Could not remove the tray icon")
