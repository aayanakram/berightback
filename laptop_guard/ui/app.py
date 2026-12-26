"""The app: one window, a tray icon, and the station that does the work."""
from __future__ import annotations

import gc
import logging
import queue
import sys
import threading
import time
from pathlib import Path
from typing import Callable

import customtkinter as ctk

from .. import shortcuts
from ..config import load_config, needs_setup, save_value
from ..instance import Request
from ..station import Station, Status
from ..tray import Tray
from .home import Home
from .parts import HEIGHT, PAGE, WIDTH, Page, open_outside
from .settings import Settings
from .setup import CameraStep, PhoneStep, PinStep, Ready, Step, Welcome

log = logging.getLogger(__name__)

TICK_MS = 80
CLEAN_UP_SECONDS = 10
TITLE_BAR = 40  # with the borders; a little more than Windows needs


def work_area(window) -> tuple[int, int, int, int]:
    """Left, top, right and bottom of the screen, without the Windows taskbar."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        area = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0):
            return area.left, area.top, area.right, area.bottom
    return 0, 0, window.winfo_screenwidth(), window.winfo_screenheight()


def placement(area: tuple[int, int, int, int], scaling: float) -> tuple[int, int, float]:
    """Where the window goes so that all of it is visible: in the middle of the area. If the screen
    is too low for it, the last number says how much smaller everything must be."""
    left, top, right, bottom = area
    height = (HEIGHT + TITLE_BAR) * scaling
    shrink = min(1, (bottom - top) / height)
    x = left + (right - left - WIDTH * scaling * shrink) / 2
    y = top + (bottom - top - height * shrink) / 2
    return round(x), round(y), shrink


class App:
    def __init__(self, path: Path, arm: bool = False, hidden: bool = False,
                 make_station: Callable = Station, make_tray: Callable = Tray):
        self.path = path
        self._make_station = make_station
        self.station: Station | None = None
        self.page: Page | None = None
        self._results: queue.Queue = queue.Queue()  # calls that other threads want made here
        self._last_state = "off"
        self._told_about_tray = False
        # Python cleans up unused objects in whichever thread happens to trigger it. For window
        # objects that must be this thread: otherwise the guard thread waits for the window.
        gc.disable()
        self._next_clean_up = 0.0
        cfg = load_config(path)
        self._show_request = Request(cfg.log_file.parent, "show")
        self._show_request.take()

        ctk.set_appearance_mode("system")
        if sys.platform == "win32":
            import ctypes
            # Without its own name, Windows shows the Python icon in the taskbar.
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BeRightBack")
        self.window = ctk.CTk(fg_color=PAGE)
        self.window.title("Be Right Back")
        x, y, shrink = placement(work_area(self.window),
                                 ctk.ScalingTracker.get_window_dpi_scaling(self.window))
        if shrink < 1:
            ctk.set_widget_scaling(shrink)
            ctk.set_window_scaling(shrink)
        self.window.geometry(f"{WIDTH}x{HEIGHT}+{x}+{y}")
        self.window.minsize(WIDTH, 560)
        self.window.resizable(False, True)
        if sys.platform == "win32":
            self.window.iconbitmap(str(Path(__file__).parent.parent / "icon.ico"))
        self.window.protocol("WM_DELETE_WINDOW", self._close_pressed)
        self.window.report_callback_exception = lambda *error: log.error(
            "Error in the window", exc_info=error)

        self.tray = make_tray(lambda: self._results.put(self.show_window),
                              lambda: self._results.put(self.arm),
                              lambda: self._results.put(self.quit))
        threading.Thread(target=shortcuts.replace_old_ones, daemon=True).start()
        if needs_setup(cfg):
            self.show(Welcome(self, self._setup_camera))
        else:
            self._start_station()
            self.show_home()
            if arm:
                self.arm()
            if hidden and self.tray.running:
                self.window.withdraw()

    def run(self) -> None:
        self.window.after(TICK_MS, self._tick)
        self.window.mainloop()

    # --- the clockwork ---------------------------------------------------------------

    @property
    def status(self) -> Status:
        return self.station.status if self.station else Status()

    def _tick(self) -> None:
        try:
            self.step()
        except Exception:
            log.exception("Error in the window; carrying on")
        if self.window.winfo_exists():
            self.window.after(TICK_MS, self._tick)

    def step(self) -> None:
        if time.monotonic() >= self._next_clean_up:
            gc.collect()
            self._next_clean_up = time.monotonic() + CLEAN_UP_SECONDS
        while not self._results.empty():
            self._results.get_nowait()()
            if self._closed:
                return
        if self._show_request.take():
            self.show_window()
        state = self.status.state
        if state != self._last_state:
            self._last_state = state
            self.tray.set(state)
            # The PIN field must be right there when the owner unlocks Windows.
            self.window.attributes("-topmost", state == "armed")
            if state != "off":
                if not isinstance(self.page, Home):
                    self.show_home()
                self.show_window()
        if self.page:
            self.page.tick()

    def in_background(self, work: Callable, then: Callable) -> None:
        """Runs work() in a thread, then then(error, result) in the window's own thread."""
        def run():
            error = result = None
            try:
                result = work()
            except Exception as problem:
                error = problem
            self._results.put(lambda: then(error, result))

        threading.Thread(target=run, daemon=True).start()

    # --- what the buttons do ---------------------------------------------------------

    def arm(self) -> None:
        if self.station:
            self.station.arm()
        else:
            self.show_window()

    def cancel(self) -> None:
        self.station.cancel()

    def open_pictures(self) -> None:
        folder = load_config(self.path).media_dir
        folder.mkdir(parents=True, exist_ok=True)
        open_outside(folder)

    # --- pages -----------------------------------------------------------------------

    def show(self, page: Page) -> None:
        if self.page:
            self.page.close()
        self.page = page
        page.pack(fill="both", expand=True)

    def show_home(self) -> None:
        self.show(Home(self))

    def show_settings(self) -> None:
        if self.status.state == "off":
            self.show(Settings(self))

    def _setup_camera(self) -> None:
        self.show(CameraStep(self, on_done=self._setup_pin, progress="Step 1 of 3",
                             next_words="Next",
                             on_back=lambda: self.show(Welcome(self, self._setup_camera))))

    def _setup_pin(self) -> None:
        self.show(PinStep(self, on_done=self._setup_phone, progress="Step 2 of 3",
                          next_words="Next", on_back=self._setup_camera))

    def _setup_phone(self) -> None:
        def skip():
            save_value(self.path, "alerts.service", "none")
            ready()

        def ready():
            self.show(Ready(self, self._reopen))

        self.show(PhoneStep(self, on_done=ready, on_skip=skip, progress="Step 3 of 3",
                            next_words="Next", on_back=self._setup_pin))

    def _change(self, step: type[Step]) -> None:
        """Opens one setup page. The station pauses, so that nothing arms in the middle of it."""
        if self.status.state != "off":
            return
        self._stop_station()

        self.show(step(self, on_done=self._reopen, on_back=self._reopen))

    def change_camera(self) -> None:
        self._change(CameraStep)

    def change_pin(self) -> None:
        self._change(PinStep)

    def connect_phone(self) -> None:
        self._change(PhoneStep)

    # --- the station -----------------------------------------------------------------

    def _start_station(self) -> None:
        self.station = self._make_station(load_config(self.path))

    def _stop_station(self) -> None:
        if self.station:
            # Closing can wait for the network, so the window does not wait for it.
            threading.Thread(target=self.station.close, args=(False,), daemon=True).start()
            self.station = None

    def _reopen(self) -> None:
        self._start_station()
        self.show_home()

    # --- the window ------------------------------------------------------------------

    _closed = False

    def show_window(self) -> None:
        self.window.deiconify()
        self.window.lift()
        self.window.focus_force()

    def _close_pressed(self) -> None:
        if self.status.state != "off":
            return
        if self.station is None or not self.tray.running:
            self.quit()
            return
        self.window.withdraw()
        if not self._told_about_tray:
            self._told_about_tray = True
            self.tray.notify("Still running next to the clock, so you can arm from your phone. "
                             "Right-click the shield to quit.")

    def quit(self) -> None:
        if self.status.state != "off":
            return
        self._closed = True
        self.window.withdraw()
        if self.page:
            self.page.close()
            self.page = None
        self.tray.close()
        if self.station:
            self.station.close()
        self.window.destroy()
