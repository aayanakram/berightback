from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass, replace
from typing import Callable, Protocol

import requests

log = logging.getLogger(__name__)

GIVE_UP_SECONDS = 1800  # keep trying this long while the network is down


class Rejected(Exception):
    """The service refused the message, so sending the same thing again will not help."""


@dataclass(frozen=True)
class Alert:
    title: str
    text: str
    jpeg: bytes | None = None
    token: str | None = None  # when given, the alert gets a button carrying it
    action: str = "disarm"    # what that button does: disarm or arm
    quiet: bool = False       # normal instead of urgent priority
    offer_picture: bool = False  # adds a "Picture now" button
    replaces: str = ""        # name of a scheduled alert that this one takes the place of

    @property
    def buttons(self) -> list[tuple[str, str]]:
        """(label, command) of every button."""
        if not self.token:
            return []
        buttons = [(self.action.title(), f"{self.action} {self.token}")]
        if self.offer_picture:
            buttons.append(("Picture now", f"picture {self.token}"))
        return buttons


class Service(Protocol):
    def send(self, alert: Alert, timeout: float) -> None: ...

    def listen(self, on_message: Callable[[str], None], stop: threading.Event) -> None:
        """Calls on_message with each "<action> <token>" text until stop is set."""


class PhoneLink:
    """Listens for button presses. Whoever is in charge at the moment sets `handler`."""

    def __init__(self, service: Service):
        self.handler: Callable[[str], None] | None = None
        self._stop = threading.Event()
        threading.Thread(target=service.listen, args=(self._dispatch, self._stop),
                         name="phone", daemon=True).start()

    def _dispatch(self, message: str) -> None:
        if handler := self.handler:
            handler(message)

    def close(self) -> None:
        self.handler = None
        self._stop.set()


def check(response: requests.Response) -> None:
    code = response.status_code
    if 400 <= code < 500 and code not in (408, 429):
        raise Rejected(f"HTTP {code}: {response.text[:200]}")
    if code >= 300:
        raise requests.HTTPError(f"HTTP {code}")


def describe(error: Exception) -> str:
    """Network errors can contain the full address, which holds the bot token or topic."""
    return str(error) if isinstance(error, Rejected) else type(error).__name__


class Notifier:
    """Sends alerts in the background and retries while the network is down."""

    def __init__(self, service: Service | None, retry_delay: float = 2):
        self.service = service
        self.retry_delay = retry_delay
        self._queue: queue.Queue = queue.Queue()
        self._closing = threading.Event()
        self._thread = threading.Thread(target=self._run, name="notifier", daemon=True)
        self._thread.start()

    def send(self, alert: Alert) -> None:
        if self.service:
            self._queue.put((time.monotonic(), alert))

    def send_urgent(self, alert: Alert) -> threading.Event:
        """One quick text-only attempt that skips the queue, for when the laptop is about to
        sleep. Falls back to the queue. The returned event is set once the attempt is over."""
        done = threading.Event()

        def attempt():
            try:
                self.service.send(replace(alert, jpeg=None), timeout=3)
                log.info("Urgent alert sent: %s", alert.title)
            except Exception as error:
                log.warning("Urgent alert failed (%s); queued", describe(error))
                self.send(alert)
            finally:
                done.set()

        if self.service:
            threading.Thread(target=attempt, name="urgent-alert", daemon=True).start()
        else:
            done.set()
        return done

    def close(self, wait: float = 8) -> None:
        """Gives queued alerts a last chance to go out."""
        self._closing.set()
        self._queue.put(None)
        self._thread.join(wait)

    def _run(self) -> None:
        while (item := self._queue.get()) is not None:
            queued, alert = item
            delay = self.retry_delay
            while True:
                try:
                    self.service.send(alert, timeout=15)
                    log.info("Alert sent: %s%s", alert.title,
                             " (with picture)" if alert.jpeg else "")
                    break
                except Rejected as error:
                    log.error("Alert refused: %s", error)
                    if alert.jpeg is None:
                        break
                    alert = replace(alert, jpeg=None)  # The picture may be the problem; the text still matters.
                except Exception as error:
                    if self._closing.is_set() or time.monotonic() - queued > GIVE_UP_SECONDS:
                        log.error("Gave up sending an alert: %s", alert.title)
                        break
                    log.warning("Could not send the alert (%s); retrying in %.0f s",
                                describe(error), delay)
                    self._closing.wait(delay)
                    delay = min(delay * 2, 30)


def listen_forever(poll: Callable[[], None], stop: threading.Event) -> None:
    """Runs poll() again and again, and waits longer after each failure."""
    delay = 1
    while not stop.is_set():
        try:
            poll()
            delay = 1
        except Exception as error:
            log.warning("Phone commands unavailable (%s); retrying", describe(error))
            stop.wait(delay)
            delay = min(delay * 2, 30)
