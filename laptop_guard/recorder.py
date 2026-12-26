"""Snapshots, clips and the automatic deletion of old media.

Pictures are held in memory only. Nothing reaches the disk unless a trigger fires.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import cv2

log = logging.getLogger(__name__)

# Clean-up only ever touches files whose names match this.
OWN_FILE = re.compile(r"^\d{8}-\d{6}-\d{3}_[a-z_]+\.(jpg|mp4)$")


def to_jpeg(frame, quality: int = 85) -> bytes:
    ok, data = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ValueError("could not encode the picture")
    return data.tobytes()


def file_stem(kind: str, when: float) -> str:
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(when)) + f"-{int(when * 1000) % 1000:03d}_{kind}"


def delete_old_media(folder: Path, keep_days: float, now: float | None = None) -> int:
    limit = (time.time() if now is None else now) - keep_days * 86400
    deleted = 0
    for path in folder.glob("*") if folder.is_dir() else ():
        try:
            if OWN_FILE.match(path.name) and path.stat().st_mtime < limit:
                path.unlink()
                deleted += 1
        except OSError as error:
            log.warning("Could not delete %s: %s", path.name, error)
    if deleted:
        log.info("Deleted %d media files older than %g days", deleted, keep_days)
    return deleted


@dataclass
class _Clip:
    path: Path
    ends: float
    frames: list


class Recorder:
    def __init__(self, folder: Path, clip_seconds: float):
        self.folder = folder
        self.half = clip_seconds / 2
        self._recent: deque = deque()
        self._open: list[_Clip] = []
        self._writers: list[threading.Thread] = []

    def add(self, when: float, frame) -> None:
        """`when` is monotonic time."""
        self._recent.append((when, frame))
        while when - self._recent[0][0] > self.half:
            self._recent.popleft()
        for clip in self._open:
            if when <= clip.ends:
                clip.frames.append((when, frame))

    def record(self, kind: str, now: float, wall: float) -> bytes | None:
        """Saves a snapshot and starts a clip. Returns the snapshot as JPEG."""
        recent = [item for item in self._recent if now - item[0] <= self.half]
        stem = file_stem(kind, wall)
        # Opened even without pictures: the camera may come back within the clip's time.
        self._open.append(_Clip(self.folder / f"{stem}.mp4", now + self.half, recent))
        if not recent:
            return None
        jpeg = to_jpeg(recent[-1][1])
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            (self.folder / f"{stem}.jpg").write_bytes(jpeg)
        except OSError:
            log.exception("Could not save the snapshot")
        return jpeg

    def tick(self, now: float) -> None:
        """Writes out clips whose time is up, in the background so detection does not pause."""
        done = [clip for clip in self._open if now > clip.ends]
        self._open = [clip for clip in self._open if now <= clip.ends]
        self._writers = [t for t in self._writers if t.is_alive()]
        for clip in done:
            thread = threading.Thread(target=self._write, args=(clip,), name="clip-writer")
            thread.start()
            self._writers.append(thread)

    def finish(self) -> None:
        """Writes clips that are still open, then forgets every picture."""
        self.tick(float("inf"))
        for thread in self._writers:
            thread.join(10)
        self._recent.clear()

    @staticmethod
    def _write(clip: _Clip) -> None:
        if len(clip.frames) < 2:
            return
        try:
            clip.path.parent.mkdir(parents=True, exist_ok=True)
            height, width = clip.frames[0][1].shape[:2]
            # Use the rate really achieved, so the clip plays back in real time.
            seconds = clip.frames[-1][0] - clip.frames[0][0]
            fps = min(max((len(clip.frames) - 1) / seconds, 1), 30) if seconds > 0 else 5
            writer = cv2.VideoWriter(str(clip.path), cv2.VideoWriter_fourcc(*"mp4v"), fps,
                                     (width, height))
            if not writer.isOpened():
                log.error("Could not create the clip %s", clip.path)
                return
            for _, frame in clip.frames:
                # A reconnected camera may deliver a different size.
                if frame.shape[:2] != (height, width):
                    frame = cv2.resize(frame, (width, height))
                writer.write(frame)
            writer.release()
            log.info("Saved clip %s", clip.path.name)
        except Exception:
            log.exception("Could not save the clip")
