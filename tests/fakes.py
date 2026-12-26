import json
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

from laptop_guard.system import System


class FakeSystem(System):
    def __init__(self):
        self.locked = False
        self.input_time = 100.0
        self.charger = True
        self.usb = frozenset({"camera"})
        self.callback = None
        self.awake = []
        self.sounds = []

    def lock(self):
        self.locked = True
        return True

    def last_input(self):
        return self.input_time

    def on_charger(self):
        return self.charger

    def usb_devices(self):
        return self.usb

    def start_power_events(self, callback):
        self.callback = callback

    def keep_awake(self, on):
        self.awake.append(on)

    def play_loop(self, wav):
        self.sounds.append("play")

    def stop_sound(self):
        self.sounds.append("stop")


class FakeService:
    """Records alerts. Set `fail` to an exception to simulate trouble."""

    def __init__(self):
        self.alerts, self.fail, self.commands = [], None, queue.Queue()

    def send(self, alert, timeout):
        if self.fail:
            raise self.fail
        self.alerts.append(alert)

    def listen(self, on_message, stop):
        while not stop.is_set():
            try:
                on_message(self.commands.get(timeout=0.02))
            except queue.Empty:
                pass


class FakeCamera:
    def __init__(self):
        self.now, self.frame = 0.0, np.zeros((480, 640, 3), np.uint8)

    def start(self):
        pass

    def stop(self):
        pass

    def latest(self):
        return (self.now, self.frame) if self.now else None

    def is_frozen(self):
        return False

    def seconds_without_picture(self, since):
        import time
        return time.monotonic() - max(self.now, since)


class FakeWeb:
    """A real HTTP server on this computer that plays ntfy and Telegram."""

    def __init__(self):
        self.requests, self.replies, self.stream = [], [], queue.Queue()
        web = self

        class Handler(BaseHTTPRequestHandler):
            def _handle(self):
                size = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(size)
                if self.path.split("?")[0].endswith("-control/json"):
                    self.send_response(200)
                    self.end_headers()
                    while (item := web.stream.get()) is not None:
                        self.wfile.write(json.dumps(item).encode() + b"\n")
                        self.wfile.flush()
                    return
                web.requests.append((self.command, self.path, dict(self.headers), body))
                code, reply = web.replies.pop(0) if web.replies else (200, {"result": []})
                data = json.dumps(reply).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_PUT = do_POST = do_DELETE = _handle

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.stream.put(None)
        self.server.shutdown()
