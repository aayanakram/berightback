import time

import cv2
import numpy as np
import pytest

import laptop_guard.camera as module
from laptop_guard.camera import Camera
from laptop_guard.config import CameraConfig


class FakeCapture:
    """A camera that can be unplugged."""
    plugged = True

    def __init__(self, *_):
        pass

    def isOpened(self):
        return FakeCapture.plugged

    def set(self, *_):
        return True

    def get(self, *_):
        return 30

    def read(self):
        return FakeCapture.plugged, np.zeros((4, 4, 3), np.uint8)

    def grab(self):
        time.sleep(0.01)
        return FakeCapture.plugged

    def retrieve(self):
        return self.read()

    def release(self):
        pass

    def getBackendName(self):
        return "FAKE"


@pytest.fixture
def camera(monkeypatch):
    monkeypatch.setattr(module.cv2, "VideoCapture", FakeCapture)
    monkeypatch.setattr(module, "RETRY_SECONDS", 0.05)
    FakeCapture.plugged = True
    camera = Camera(CameraConfig(process_fps=20))
    camera.start()
    yield camera
    camera.stop()


def newest(camera):
    latest = camera.latest()
    return latest[0] if latest else 0


def test_reconnects_after_being_unplugged(camera):
    time.sleep(0.2)
    assert newest(camera) > 0
    FakeCapture.plugged = False
    time.sleep(0.3)
    assert camera.seconds_without_picture(0) > 0.15
    FakeCapture.plugged = True
    time.sleep(0.3)
    assert camera.seconds_without_picture(0) < 0.15


def test_delivers_about_the_requested_rate(camera):
    time.sleep(0.2)
    seen, end = set(), time.monotonic() + 1
    while time.monotonic() < end:
        seen.add(newest(camera))
        time.sleep(0.005)
    assert 15 <= len(seen) <= 22


def test_replaces_a_thread_that_hangs(camera, monkeypatch):
    time.sleep(0.1)
    monkeypatch.setattr(FakeCapture, "grab", lambda self: time.sleep(2) or False)
    time.sleep(0.1)
    before = camera._generation
    camera._last_progress = time.monotonic() - 60
    camera.latest()
    assert camera._generation == before + 1


def test_video_file_loops(tmp_path):
    path = str(tmp_path / "v.mp4")
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), 30, (64, 48))
    for _ in range(6):
        writer.write(np.zeros((48, 64, 3), np.uint8))
    writer.release()
    camera = Camera(CameraConfig(source=path, process_fps=30))
    camera.start()
    time.sleep(1)
    assert camera.seconds_without_picture(0) < 0.3
    camera.stop()


def test_placeholder_is_told_apart_from_a_live_picture(camera, monkeypatch):
    time.sleep(0.2)
    assert camera.is_frozen(0.4)
    noise = lambda self: (True, np.random.randint(0, 255, (4, 4, 3), np.uint8))
    monkeypatch.setattr(FakeCapture, "retrieve", noise)
    time.sleep(0.1)
    assert not camera.is_frozen(0.4)
