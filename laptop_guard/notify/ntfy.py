from __future__ import annotations

import json
import time

import requests

from .base import Alert, check, listen_forever


class Ntfy:
    """Alerts go to <topic>. The buttons post to <topic>-control."""

    def __init__(self, server: str, topic: str, access_token: str = ""):
        self.login = {"Authorization": f"Bearer {access_token}"} if access_token else {}
        self.alerts_url = f"{server.rstrip('/')}/{topic}"
        self.control_url = f"{self.alerts_url}-control"

    def send(self, alert, timeout, extra=None):
        headers = {"Title": alert.title, **self.login, **(extra or {})}
        if not alert.quiet:
            headers.update({"Priority": "urgent", "Tags": "rotating_light"})
        if alert.buttons:
            headers["Actions"] = "; ".join(
                # The notification stays after asking for a picture, and goes after the others.
                f"http, {label}, {self.control_url}, method=POST, body={command}"
                + ("" if command.startswith("picture") else ", clear=true")
                for label, command in alert.buttons)
        if alert.replaces:
            headers["X-Sequence-ID"] = alert.replaces
        if alert.jpeg:
            headers.update({"Filename": "snapshot.jpg", "Message": alert.text})
        check(requests.put(self.alerts_url, data=alert.jpeg or alert.text.encode(),
                           headers=headers, timeout=timeout))

    def schedule(self, alert: Alert, name: str, seconds: float, timeout: float) -> None:
        """Leaves an alert on the server for later. The same name replaces the earlier one."""
        self.send(alert, timeout, {"X-Sequence-ID": name, "In": f"{round(seconds)}s"})

    def listen(self, on_message, stop):
        since = str(int(time.time()))

        def poll():
            nonlocal since
            # ntfy sends a keepalive about every 45 s, so silence for 90 s means a dead link.
            with requests.get(f"{self.control_url}/json", params={"since": since}, stream=True,
                              headers=self.login, timeout=(10, 90)) as response:
                check(response)
                for line in response.iter_lines(chunk_size=1):
                    if stop.is_set():
                        return
                    message = json.loads(line) if line else {}
                    if message.get("event") == "message":
                        since = message["id"]
                        on_message(message.get("message", ""))
            stop.wait(1)

        listen_forever(poll, stop)
