import math
from pathlib import Path

import cv2
import numpy as np
import pytest

from laptop_guard.config import DetectionConfig
from laptop_guard.vision import FaceAnalyzer, head_angles, search_areas

CFG = DetectionConfig()


@pytest.fixture(scope="module")
def analyzer():
    a = FaceAnalyzer(CFG)
    yield a
    a.close()


@pytest.fixture(scope="module")
def picture():
    return cv2.imread(str(Path(__file__).parent / "face.png"))


def rotation(yaw=0, pitch=0, roll=0):
    y, p, r = map(math.radians, (yaw, pitch, roll))
    ry = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])
    rx = np.array([[1, 0, 0], [0, math.cos(p), -math.sin(p)], [0, math.sin(p), math.cos(p)]])
    rz = np.array([[math.cos(r), -math.sin(r), 0], [math.sin(r), math.cos(r), 0], [0, 0, 1]])
    m = np.eye(4)
    m[:3, :3] = ry @ rx @ rz
    return m


@pytest.mark.parametrize("yaw,pitch,roll", [(0, 0, 0), (30, 0, 0), (-30, 10, 0), (20, -15, 40)])
def test_head_angles_match_a_known_rotation(yaw, pitch, roll):
    assert head_angles(rotation(yaw, pitch, roll)) == pytest.approx((yaw, pitch), abs=1e-6)


def test_finds_a_face_and_reads_it_as_facing(analyzer, picture):
    # The detector may also report background shapes; the face mesh must reject those.
    faces = [face for face in analyzer.analyze(picture, CFG) if face.yaw is not None]
    assert len(faces) == 1
    assert abs(faces[0].yaw) < 15 and abs(faces[0].pitch) < 20


def test_angle_is_the_same_at_the_edge_of_the_picture(analyzer, picture):
    head = picture[40:240, 120:320]
    angles = []
    for x in (0, 220, 440):
        frame = np.full((480, 640, 3), 90, np.uint8)
        frame[140:340, x:x + 200] = head
        face = analyzer.analyze(frame, CFG)[0]
        angles.append((face.yaw, face.pitch))
    assert np.ptp(angles, axis=0).max() < 6


def test_far_face_is_found_but_not_measured(analyzer, picture):
    small = cv2.resize(picture, (240, 240), interpolation=cv2.INTER_AREA)
    frame = np.full((480, 640, 3), 90, np.uint8)
    frame[100:340, 200:440] = small
    faces = analyzer.analyze(frame, CFG)
    assert len(faces) == 1 and faces[0].width_ratio < CFG.min_face_width
    assert faces[0].yaw is None
    assert analyzer.analyze(frame, CFG, min_width=0)[0].yaw is not None


def test_empty_picture_has_no_faces(analyzer):
    assert analyzer.analyze(np.zeros((480, 640, 3), np.uint8), CFG) == []


@pytest.mark.parametrize("width,height", [(640, 480), (1280, 720), (480, 640), (320, 240)])
def test_search_areas_cover_the_whole_picture(width, height):
    covered = np.zeros((height, width), bool)
    for left, top, size in search_areas(width, height):
        assert left + size <= width and top + size <= height
        covered[top:top + size, left:left + size] = True
    assert covered.all()


def test_two_people_are_two_faces(analyzer, picture):
    head = picture[40:240, 120:320]
    frame = np.full((480, 640, 3), 90, np.uint8)
    frame[140:340, 40:240] = head
    frame[140:340, 380:580] = head
    assert len(analyzer.analyze(frame, CFG)) == 2
