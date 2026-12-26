"""Notices when the laptop itself is moved, by watching the whole camera view shift.

A person moving in front of the camera changes part of the picture while the background stays
where it was. When the laptop moves, the background moves as one.
"""
from __future__ import annotations

from collections import deque

import cv2
import numpy as np

from .config import MotionConfig

WIDTH = 320            # pictures are shrunk to this width first
MIN_POINTS = 20        # with fewer distinct points in view, nothing can be said
BACKGROUND = 0.12      # this part of the old view still in place means the laptop is still
LOST_SECONDS = 2.0     # the old view must be gone this long after a movement
REFRESH_SECONDS = 30   # a still view is remembered afresh this often, to follow the light


class MotionDetector:
    def __init__(self, cfg: MotionConfig):
        self.cfg = cfg
        self.state = "starting"   # for test mode: starting, too plain, still, unsure, moved
        self._reference: np.ndarray | None = None
        self._points = np.empty((0, 1, 2), np.float32)
        self._reference_time = 0.0
        self._confirmed = False
        self._previous: np.ndarray | None = None
        self._shifted: deque = deque(maxlen=3)
        self._jumps = 0           # pictures that share nothing with the one before
        self._lost_since: float | None = None

    @property
    def usable(self) -> bool:
        return self._confirmed

    def update(self, frame: np.ndarray, now: float) -> bool:
        """Returns True once for each time the laptop is moved."""
        size = (WIDTH, round(frame.shape[0] * WIDTH / frame.shape[1]))
        gray = cv2.cvtColor(cv2.resize(frame, size, interpolation=cv2.INTER_AREA),
                            cv2.COLOR_BGR2GRAY)
        previous, self._previous = self._previous, gray
        if self._reference is None or previous is None or previous.shape != gray.shape:
            self._remember(gray, now)
            return False
        in_place, shift = _compare(self._reference, gray, self._points)
        if not self._confirmed:
            # Grain in a dark or plain picture also looks like detail, but does not last. Only
            # trust a view whose points are found again in the next picture.
            if in_place > 0.5:
                self._confirmed = True
            else:
                self.state = "too plain"
                self._remember(gray, now)
                return False

        shifted = shift is not None and shift > self.cfg.min_shift
        self._shifted.append(shifted)
        if in_place > BACKGROUND and not shifted:
            self.state, self._lost_since, self._jumps = "still", None, 0
            if in_place > 0.7 and now - self._reference_time > REFRESH_SECONDS:
                self._remember(gray, now)
                self._confirmed = True
            return False

        if self._lost_since is None:
            self._lost_since = now
        # A person stepping in front of the camera hides the background once. A camera on the
        # move shows something different in picture after picture.
        points = _points(previous)
        if (len(points) >= MIN_POINTS and len(_points(gray)) >= MIN_POINTS
                and _compare(previous, gray, points)[0] < BACKGROUND):
            self._jumps += 1
        lost_for = now - self._lost_since
        if sum(self._shifted) == 3 or (lost_for >= LOST_SECONDS and self._jumps >= 3):
            self._remember(gray, now)  # from now on, compare with the new position
            self.state = "moved"
            return True
        if lost_for > 10:
            # The view changed without the laptop moving, for example because lights went off.
            self._remember(gray, now)
        self.state = "unsure"
        return False

    def _remember(self, gray: np.ndarray, now: float) -> None:
        self._reference, self._reference_time = gray, now
        self._points = _points(gray)
        self._confirmed = False
        self._shifted.clear()
        self._lost_since, self._jumps = None, 0


def _points(gray: np.ndarray) -> np.ndarray:
    # Spread over a grid, so that one detailed object cannot supply all the points.
    height, width = gray.shape
    found = []
    for top in range(0, height, height // 3 + 1):
        for left in range(0, width, width // 4 + 1):
            part = gray[top:top + height // 3 + 1, left:left + width // 4 + 1]
            points = cv2.goodFeaturesToTrack(part, 10, 0.05, 6)
            if points is not None and part.std() > 4:
                found.append(points + np.float32([left, top]))
    return np.concatenate(found) if found else np.empty((0, 1, 2), np.float32)


def _compare(old: np.ndarray, new: np.ndarray, points: np.ndarray) -> tuple[float, float | None]:
    """Returns the part of the points that stayed exactly where they were, and how far the view
    moved as a whole (as a part of its width), or None if it did not move as one."""
    if len(points) < MIN_POINTS:
        return 0.0, None
    # Follow each point to the new picture and back, and keep those that return to their start.
    options = {"winSize": (15, 15), "maxLevel": 4}
    there, ok, _ = cv2.calcOpticalFlowPyrLK(old, new, points, None, **options)
    back, ok_back, _ = cv2.calcOpticalFlowPyrLK(new, old, there, None, **options)
    error = np.linalg.norm(back - points, axis=2).ravel()
    good = (ok.ravel() == 1) & (ok_back.ravel() == 1) & (error < 1)
    start, end = points[good], there[good]
    distance = np.linalg.norm(end - start, axis=2).ravel()
    in_place = float((distance < 2).sum()) / len(points)
    if len(start) < max(MIN_POINTS // 2, 0.3 * len(points)):
        return in_place, None
    matrix, inliers = cv2.estimateAffinePartial2D(start, end, ransacReprojThreshold=2)
    if matrix is None or inliers.mean() < 0.6 or not 0.5 < np.hypot(*matrix[:, 0]) < 2:
        return in_place, None
    return in_place, float(np.median(distance[inliers.ravel() == 1])) / WIDTH
