"""Finds a working camera and shows what it sees, so that nobody has to know camera numbers."""
from __future__ import annotations

import logging
import sys
import threading
import time

import cv2

from ..camera import Camera
from ..config import CameraConfig, Config
from ..vision import FaceAnalyzer

log = logging.getLogger(__name__)

HIGHEST = 5
STILL_SECONDS = 1.5   # a real camera always has some noise, so no change at all means no camera
FACE_EVERY = 0.25


class Preview:
    """`state` is searching, live or none. next() moves on to another camera."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.state, self.camera = "searching", None  # camera is a CameraConfig while live
        self.picture = None                          # RGB
        self.face_seen = self.black = self.saw_still = False
        self._next, self._stop = threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._run, name="preview", daemon=True)
        self._thread.start()

    def next(self) -> None:
        self.state = "searching"
        self._next.set()

    def close(self) -> None:
        self._stop.set()
        self._next.set()
        self._thread.join(5)  # the camera must be free before the guard opens it

    def candidates(self):
        size = self.cfg.camera.width, self.cfg.camera.height
        if isinstance(self.cfg.camera.source, str):
            return [[self.cfg.camera]]
        # Windows has two camera systems, which mostly show the same cameras. The second is only
        # worth a try when the first has none that works.
        systems = ["dshow", "msmf"] if sys.platform == "win32" else ["v4l2"]
        return [[CameraConfig(number, system, *size) for number in range(HIGHEST)]
                for system in systems]

    def _run(self) -> None:
        analyzer = None
        try:
            analyzer = FaceAnalyzer(self.cfg.detection)
            while not self._stop.is_set():
                found = False
                for group in self.candidates():
                    for camera in group:
                        self._next.clear()
                        if self._stop.is_set():
                            return
                        found = self._try(camera, analyzer) or found
                    if found:
                        break
                if not found:
                    self.state = "none"
                    self._next.wait()
        except Exception:
            log.exception("The camera preview stopped")
            self.state = "none"
        finally:
            if analyzer:
                analyzer.close()

    def _try(self, camera: CameraConfig, analyzer: FaceAnalyzer) -> bool:
        """Shows this camera until next() or close(). Returns False if it does not work."""
        capture = Camera(camera).open_capture()
        if capture is None:
            return False
        try:
            if self._is_still(capture):
                log.info("Camera %s (%s) shows a still image; skipped", camera.source,
                         camera.backend)
                self.saw_still = True
                return False
            next_face = 0.0
            while not self._next.is_set() and not self._stop.is_set():
                ok, frame = capture.read()
                if not ok:
                    if isinstance(camera.source, str) and capture.set(cv2.CAP_PROP_POS_FRAMES, 0):
                        continue
                    self.state = "searching"
                    return False
                now = time.monotonic()
                if now >= next_face:
                    next_face = now + FACE_EVERY
                    faces = analyzer.analyze(frame, self.cfg.detection)
                    self.face_seen, self.black = bool(faces), frame.mean() < 4
                for face in faces:
                    cv2.rectangle(frame, (face.x, face.y), (face.x + face.w, face.y + face.h),
                                  (90, 200, 60), 3)
                self.picture = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                self.camera, self.state = camera, "live"
                self._stop.wait(0.05)
            return True
        finally:
            capture.release()

    def _is_still(self, capture) -> bool:
        ok, first = capture.read()
        end = time.monotonic() + STILL_SECONDS
        while ok and time.monotonic() < end and not self._stop.is_set():
            ok, frame = capture.read()
            if ok and (frame.shape != first.shape or (frame != first).any()):
                return False
            time.sleep(0.05)
        return True
