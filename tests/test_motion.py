"""Pans a window over a large picture to simulate a camera that is moved."""
import cv2
import numpy as np
import pytest

from laptop_guard.config import MotionConfig
from laptop_guard.motion import MotionDetector

RNG = np.random.default_rng(1)


def room():
    """A made-up room: large flat areas with objects of different sizes."""
    rng = np.random.default_rng(5)
    image = np.full((1400, 2400, 3), 150, np.uint8)
    for _ in range(260):
        x, y = rng.integers(0, 2300), rng.integers(0, 1300)
        w, h = rng.integers(20, 220, 2)
        color = tuple(int(c) for c in rng.integers(30, 230, 3))
        if rng.random() < 0.7:
            cv2.rectangle(image, (x, y), (x + w, y + h), color, -1)
        else:
            cv2.circle(image, (x, y), int(w // 2), color, -1)
    return cv2.GaussianBlur(image, (5, 5), 0)


ROOM = room()


def view(x=800, y=400, angle=0.0, light=1.0, blur=0):
    turn = cv2.getRotationMatrix2D((x + 320, y + 240), angle, 1)
    turn[:, 2] -= (x, y)
    picture = cv2.warpAffine(ROOM, turn, (640, 480))
    if blur:
        picture = cv2.blur(picture, (blur, 1))
    noise = RNG.normal(0, 4, picture.shape)
    return np.clip(picture * light + noise, 0, 255).astype(np.uint8)


def person(picture, x, width):
    """A plain body with a patterned shirt covering part of the view."""
    left, right = max(0, x), min(640, x + width)
    if right > left:
        picture[60:480, left:right] = (60, 40, 90)
        for y in range(80, 480, 40):
            for stripe in range(x, x + width, 40):
                if left <= stripe < right - 15:
                    picture[y:y + 18, stripe:stripe + 15] = (200, 210, 190)
    return picture


def triggers(pictures):
    detector, hits = MotionDetector(MotionConfig()), []
    for i, picture in enumerate(pictures):
        if detector.update(picture, 100 + i / 5):
            hits.append(i)
    return hits


STILL = 15


def still():
    return [view() for _ in range(STILL)]


def test_still_laptop_does_not_trigger():
    assert triggers([view() for _ in range(200)]) == []


@pytest.mark.parametrize("width", [150, 300, 420])
def test_people_walking_past_do_not_trigger(width):
    walk = [person(view(), x, width) for x in range(-width, 640, 60)]
    assert triggers(still() + walk + still() + walk[::-1] + still()) == []


def test_person_standing_in_front_does_not_trigger():
    stand = [person(view(), 180 + i % 3 * 8, 350) for i in range(60)]
    assert triggers(still() + stand + still()) == []


def test_light_changes_do_not_trigger():
    fade = [view(light=1 - i / 60) for i in range(30)]
    dark = [view(light=0.02) for _ in range(60)]
    assert triggers(still() + fade + [view(light=0.5)] * 10 + dark + still()) == []


def test_table_bump_does_not_trigger():
    bump = [view(x=800 + d) for d in (12, -9, 5, -3)]
    assert triggers(still() + bump + still()) == []


def test_turning_the_laptop_triggers_once_and_quickly():
    turn = [view(x=800 + 25 * i) for i in range(1, 9)]
    hits = triggers(still() + turn + [view(x=1000)] * 40)
    assert 1 <= len(hits) <= 2 and hits[0] - STILL <= 8


@pytest.mark.parametrize("step,blur", [(60, 0), (140, 25), (240, 45)])
def test_carrying_the_laptop_off_triggers(step, blur):
    carry = [view(x=800 + (step * i) % 900, y=400 + (step // 2 * i) % 500, angle=5 * i, blur=blur)
             for i in range(1, 30)]
    hits = triggers(still() + carry)
    assert hits and hits[0] - STILL <= 20


def test_lifting_and_setting_down_elsewhere_triggers():
    lift = [view(y=400 - 60 * i, angle=4 * i) for i in range(1, 5)]
    assert triggers(still() + lift + [view(x=1500, y=700)] * 25)


@pytest.mark.parametrize("grain", [3, 12, 40])
def test_plain_or_dark_grainy_view_never_triggers_and_is_reported(grain):
    detector = MotionDetector(MotionConfig())
    for i in range(60):
        noise = np.clip(RNG.normal(100, grain, (480, 640, 3)), 0, 255).astype(np.uint8)
        assert not detector.update(noise, i / 5)
    assert not detector.usable
