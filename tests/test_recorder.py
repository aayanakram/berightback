import os
import time

import cv2
import numpy as np

from laptop_guard.recorder import Recorder, delete_old_media


def frame(value, size=(480, 640)):
    return np.full((*size, 3), value, np.uint8)


def clip_info(path):
    video = cv2.VideoCapture(str(path))
    fps = video.get(cv2.CAP_PROP_FPS)
    pictures = []
    while (item := video.read())[0]:
        pictures.append(round(float(item[1].mean())))
    return fps, pictures


def test_event_gives_a_snapshot_and_a_five_second_clip_around_it(tmp_path):
    recorder = Recorder(tmp_path, 5)
    for i in range(75):  # 15 s at 5 frames per second; the event is at 8 s
        now = i / 5
        recorder.add(now, frame(i * 3))
        if i == 40:
            jpeg = recorder.record("looking", now, time.time())
        recorder.tick(now)
    recorder.finish()
    assert abs(cv2.imdecode(np.frombuffer(jpeg, np.uint8), 1).mean() - 120) < 3
    files = sorted(p.suffix for p in tmp_path.iterdir())
    assert files == [".jpg", ".mp4"]
    fps, pictures = clip_info(next(tmp_path.glob("*.mp4")))
    assert abs(len(pictures) / fps - 5) < 0.4
    assert abs(pictures[0] - 28 * 3) < 6 and abs(pictures[-1] - 52 * 3) < 6


def test_nothing_is_saved_without_an_event(tmp_path):
    recorder = Recorder(tmp_path / "media", 5)
    for i in range(50):
        recorder.add(i / 5, frame(0))
        recorder.tick(i / 5)
    recorder.finish()
    assert not (tmp_path / "media").exists()


def test_event_without_any_picture_is_harmless(tmp_path):
    recorder = Recorder(tmp_path, 5)
    assert recorder.record("camera_lost", 10, time.time()) is None
    recorder.finish()
    assert list(tmp_path.iterdir()) == []


def test_stale_picture_is_not_passed_off_as_a_snapshot(tmp_path):
    recorder = Recorder(tmp_path, 5)
    recorder.add(1, frame(0))
    assert recorder.record("camera_lost", 60, time.time()) is None


def test_camera_size_change_during_a_clip(tmp_path):
    recorder = Recorder(tmp_path, 5)
    recorder.add(0, frame(10))
    recorder.record("lid", 0, time.time())
    recorder.add(0.2, frame(10, (240, 320)))
    recorder.finish()
    assert len(clip_info(next(tmp_path.glob("*.mp4")))[1]) == 2


def test_cleanup_deletes_only_our_own_old_files(tmp_path):
    names = {"20260101-120000-000_looking.jpg": 8, "20260101-120000-000_camera_lost.mp4": 8,
             "20260106-120000-000_lid.jpg": 6, "holiday.jpg": 400}
    for name, days in names.items():
        (tmp_path / name).write_bytes(b"x")
        os.utime(tmp_path / name, (time.time() - days * 86400,) * 2)
    assert delete_old_media(tmp_path, 7) == 2
    assert {p.name for p in tmp_path.iterdir()} == {"20260106-120000-000_lid.jpg", "holiday.jpg"}
    assert delete_old_media(tmp_path / "missing", 7) == 0
