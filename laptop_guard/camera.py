"""Reads the webcam in the background and reconnects when it drops out."""
from __future__ import annotations

import logging
import os
import sys
import threading
import time

# Must be set before OpenCV loads: without it Windows can take many seconds to open a camera.
os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")
import cv2  # noqa: E402

from .config import CameraConfig  # noqa: E402

log = logging.getLogger(__name__)

BACKENDS = {"dshow": cv2.CAP_DSHOW, "msmf": cv2.CAP_MSMF, "v4l2": cv2.CAP_V4L2}
RETRY_SECONDS = 2
FROZEN = ("the camera shows a still image instead of a live picture. Check the camera key or privacy "
          "switch, or choose another camera in Settings")


class Camera:
    """latest() returns (time, frame) of the newest picture, or None while there is none.

    A driver can hang inside a read when a camera is unplugged. Each connection therefore has
    its own thread, and a thread that stops delivering is abandoned and replaced.
    """

    def __init__(self, cfg: CameraConfig):
        self.cfg = cfg
        self._lock = threading.Lock()
        self._latest = None
        self._generation = 0
        self._running = False
        self._last_progress = 0.0

    def start(self) -> None:
        self._running = True
        self._launch()

    def stop(self) -> None:
        self._running = False

    def _launch(self) -> None:
        self._generation += 1
        self._last_progress = time.monotonic()
        threading.Thread(target=self._run, args=(self._generation,),
                         name=f"camera-{self._generation}", daemon=True).start()

    def latest(self):
        now = time.monotonic()
        # Opening a camera can take a while on Windows, so allow well over the "lost" time.
        if self._running and now - self._last_progress > max(20, 3 * self.cfg.lost_after_seconds):
            log.warning("Camera thread is stuck; starting a new one")
            self._launch()
        with self._lock:
            return self._latest

    def is_frozen(self, seconds: float = 1.5) -> bool:
        """True if the picture does not change at all. A real webcam always has some noise, so
        this means a virtual camera's placeholder, a blocked camera or a stuck driver."""
        first = self.latest()
        end = time.monotonic() + seconds
        newest = first
        while first and time.monotonic() < end:
            newest = self.latest()
            if newest[1].shape != first[1].shape or (newest[1] != first[1]).any():
                return False
            time.sleep(0.1)
        return bool(first) and newest[0] != first[0]

    def seconds_without_picture(self, since: float) -> float:
        """Time since the last picture, or since `since` if that is later."""
        with self._lock:
            last = self._latest[0] if self._latest else 0
        return time.monotonic() - max(last, since)

    def _active(self, generation: int) -> bool:
        return self._running and generation == self._generation

    def open_capture(self):
        source = self.cfg.source
        if isinstance(source, str):
            options = [cv2.CAP_ANY]
        elif self.cfg.backend != "auto":
            options = [BACKENDS[self.cfg.backend]]
        elif sys.platform == "win32":
            options = [cv2.CAP_DSHOW, cv2.CAP_MSMF]
        else:
            options = [cv2.CAP_V4L2, cv2.CAP_ANY]
        for backend in options:
            capture = cv2.VideoCapture(source, backend)
            if capture.isOpened():
                if not isinstance(source, str):
                    capture.set(cv2.CAP_PROP_FRAME_WIDTH, self.cfg.width)
                    capture.set(cv2.CAP_PROP_FRAME_HEIGHT, self.cfg.height)
                    capture.set(cv2.CAP_PROP_FPS, 15)
                if capture.read()[0]:
                    return capture
            capture.release()
        return None

    def _run(self, generation: int) -> None:
        failed_before = False
        while self._active(generation):
            capture = None
            try:
                capture = self.open_capture()
                if capture is None:
                    if not failed_before:
                        log.warning("Cannot open camera %r; retrying every %s s",
                                    self.cfg.source, RETRY_SECONDS)
                    failed_before = True
                elif self._active(generation):
                    log.info("Camera connected (%s)", capture.getBackendName())
                    failed_before = False
                    self._read_loop(capture, generation)
                    if self._active(generation):
                        log.warning("Camera stopped delivering pictures; reconnecting")
            except Exception:
                log.exception("Camera error; reconnecting")
            finally:
                if capture is not None:
                    capture.release()
            if self._active(generation):
                self._last_progress = time.monotonic()
                time.sleep(RETRY_SECONDS)

    def _read_loop(self, capture, generation: int) -> None:
        is_file = isinstance(self.cfg.source, str)
        interval = 1 / self.cfg.process_fps
        file_step = 1 / (capture.get(cv2.CAP_PROP_FPS) or 30) if is_file else 0
        next_decode = 0.0
        while self._active(generation):
            if not capture.grab():
                if not is_file or not capture.set(cv2.CAP_PROP_POS_FRAMES, 0) or not capture.grab():
                    return
            now = time.monotonic()
            # Every picture is taken from the driver so none is stale; only some are decoded.
            if now >= next_decode:
                ok, frame = capture.retrieve()
                if not ok:
                    return
                with self._lock:
                    if generation == self._generation:
                        self._latest = (now, frame)
                next_decode = max(next_decode + interval, now)
            if generation == self._generation:
                self._last_progress = now
            if is_file:
                time.sleep(file_step)
