"""Tells the phone when the laptop goes silent.

A laptop that is shut, asleep or offline cannot send anything. So while it is armed it keeps an
alert waiting on the ntfy server and keeps postponing it. When the laptop falls silent, nobody
postpones the alert any more and the server delivers it.
"""
from __future__ import annotations

import logging
import secrets
import threading
import time

from .config import AlertConfig
from .notify import Alert, Notifier, describe

log = logging.getLogger(__name__)

RETRY_SECONDS = 15


class Watchdog:
    def __init__(self, service, notifier: Notifier, cfg: AlertConfig):
        self.service, self.notifier = service, notifier
        self.silence, self.checkin = cfg.silence_minutes * 60, cfg.checkin_minutes * 60
        self.name = f"silence-{secrets.token_hex(6)}"
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="watchdog", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        # Wall-clock time, because other clocks may stand still while the laptop sleeps.
        last_success, warned = time.time(), False
        while not self._stop.is_set():
            alert = Alert("Laptop went silent",
                          f"No sign of life since {time.strftime('%H:%M:%S')}. It may be shut, "
                          "asleep, switched off or offline.")
            try:
                self.service.schedule(alert, self.name, self.silence, timeout=10)
            except Exception as error:
                if not warned:
                    log.warning("Check-in failed (%s); retrying", describe(error))
                warned = True
                self._stop.wait(min(RETRY_SECONDS, self.checkin))
                continue
            if time.time() - last_success > self.silence and not self._stop.is_set():
                log.info("Back online after %.0f minutes", (time.time() - last_success) / 60)
                self.notifier.send(Alert("Laptop is back online", "It is armed and watching again.",
                                         quiet=True))
            last_success, warned = time.time(), False
            self._stop.wait(self.checkin)

    def close(self) -> None:
        """Stops postponing. The caller must then send an alert with `replaces=name`, which takes
        the waiting one off the server. (Deleting it instead shows as a blank message on iPhones.)
        """
        self._stop.set()
        self._thread.join(12)  # a check-in under way must not land after the replacement
