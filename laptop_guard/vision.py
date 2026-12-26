"""Finds faces and estimates where each head points. Everything runs on this computer."""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

from .config import DetectionConfig

MODELS = Path(__file__).parent / "models"
CROP_SCALE = 2.0  # Face Landmarker wants some surroundings, so crop wider than the face box.


@dataclass
class Face:
    x: int
    y: int
    w: int
    h: int
    width_ratio: float          # face box width / picture width
    score: float
    yaw: float | None = None    # degrees; 0 = facing the camera; None = angle not measurable
    pitch: float | None = None  # degrees; positive = looking down


def head_angles(matrix: np.ndarray) -> tuple[float, float]:
    """Yaw and pitch of the direction the nose points in, so head roll does not matter."""
    x, y, z = matrix[:3, 2] / np.linalg.norm(matrix[:3, 2])
    return math.degrees(math.atan2(x, z)), math.degrees(math.atan2(-y, math.hypot(x, z)))


def search_areas(width: int, height: int) -> list[tuple[int, int, int]]:
    """Overlapping squares (left, top, size) covering the picture.

    The detector shrinks its input to 128 pixels, so in a whole picture it misses faces beyond
    roughly one metre. Searching smaller squares as well about doubles that distance.
    """
    size = min(width, height * 2 // 3)

    def starts(length: int) -> list[int]:
        steps = math.ceil((length - size) / (size / 2))
        return [round(i * (length - size) / steps) for i in range(steps + 1)] if steps else [0]

    return [(left, top, size) for top in starts(height) for left in starts(width)]


def same_face(a: Face, b: Face) -> bool:
    overlap_w = min(a.x + a.w, b.x + b.w) - max(a.x, b.x)
    overlap_h = min(a.y + a.h, b.y + b.h) - max(a.y, b.y)
    if overlap_w <= 0 or overlap_h <= 0:
        return False
    return overlap_w * overlap_h > 0.4 * min(a.w * a.h, b.w * b.h)


def _options(name: str) -> BaseOptions:
    # Pass bytes: MediaPipe on Windows mishandles some model paths.
    return BaseOptions(model_asset_buffer=(MODELS / name).read_bytes())


def _image(rgb: np.ndarray) -> mp.Image:
    return mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))


class FaceAnalyzer:
    def __init__(self, cfg: DetectionConfig):
        self._detector = vision.FaceDetector.create_from_options(vision.FaceDetectorOptions(
            base_options=_options("blaze_face_short_range.tflite"),
            min_detection_confidence=cfg.min_confidence))
        self._mesh = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
            base_options=_options("face_landmarker.task"),
            num_faces=1, output_facial_transformation_matrixes=True))

    def close(self) -> None:
        self._detector.close()
        self._mesh.close()

    def analyze(self, frame: np.ndarray, cfg: DetectionConfig,
                min_width: float | None = None) -> list[Face]:
        """Nearest faces first. The head angle is only worked out for faces that are close
        enough to matter, which keeps CPU use low."""
        min_width = cfg.min_face_width if min_width is None else min_width
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        faces = self._find(rgb, cfg.min_confidence)
        for face in faces[:cfg.max_faces]:
            if face.width_ratio >= min_width:
                self._measure(rgb, face, cfg.pitch_offset_deg)
        return faces

    def _find(self, rgb: np.ndarray, min_confidence: float) -> list[Face]:
        height, width = rgb.shape[:2]
        parts = [(0, 0, rgb)]
        for left, top, size in search_areas(width, height):
            parts.append((left, top, rgb[top:top + size, left:left + size]))
        found = []
        for left, top, part in parts:
            for detection in self._detector.detect(_image(part)).detections:
                box, score = detection.bounding_box, detection.categories[0].score
                if score >= min_confidence and box.width > 0:
                    found.append(Face(left + box.origin_x, top + box.origin_y, box.width,
                                      box.height, box.width / width, score))
        # The same face can turn up in several parts. Keep the box the detector is surest of.
        found.sort(key=lambda face: face.score, reverse=True)
        faces: list[Face] = []
        for face in found:
            if not any(same_face(face, kept) for kept in faces):
                faces.append(face)
        return sorted(faces, key=lambda face: face.width_ratio, reverse=True)

    def _measure(self, rgb: np.ndarray, face: Face, pitch_offset: float) -> None:
        # Cropping around the face measures the angle relative to the line from the camera to
        # that person, so someone at the edge of the picture is judged the same as in the middle.
        half = int(max(face.w, face.h) * CROP_SCALE / 2)
        cx, cy = face.x + face.w // 2, face.y + face.h // 2
        height, width = rgb.shape[:2]
        left, top, right, bottom = cx - half, cy - half, cx + half, cy + half
        crop = rgb[max(top, 0):min(bottom, height), max(left, 0):min(right, width)]
        if crop.size == 0:
            return
        crop = cv2.copyMakeBorder(crop, max(-top, 0), max(bottom - height, 0),
                                  max(-left, 0), max(right - width, 0), cv2.BORDER_CONSTANT)
        result = self._mesh.detect(_image(crop))
        if result.facial_transformation_matrixes:
            yaw, pitch = head_angles(np.asarray(result.facial_transformation_matrixes[0]))
            face.yaw, face.pitch = yaw, pitch + pitch_offset
