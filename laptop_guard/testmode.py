"""Live camera window with everything needed to tune the thresholds."""
from __future__ import annotations

import time

import cv2

from .camera import Camera
from .config import Config, ConfigError, load_config
from .looking import LookJudge, LookTracker, Person, is_looking
from .motion import MotionDetector
from .vision import FaceAnalyzer

GREY, YELLOW, ORANGE = (170, 170, 170), (0, 210, 255), (0, 140, 255)
RED, WHITE = (60, 60, 255), (255, 255, 255)
WINDOW = "Be Right Back test mode"


def _text(image, text, x, y, color=WHITE, scale=0.5):
    cv2.putText(image, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 3, cv2.LINE_AA)
    cv2.putText(image, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, color, 1, cv2.LINE_AA)


def draw(frame, people: list[Person], cfg: Config, message: str = "", view: str = "",
         triggered: bool = False, looked: float = 0):
    det = cfg.detection
    image = frame.copy()
    height = image.shape[0]
    for person in people:
        face = person.face
        looking = is_looking(person, det)
        color = (RED if triggered else ORANGE) if looking else YELLOW if person.facing else GREY
        cv2.rectangle(image, (face.x, face.y), (face.x + face.w, face.y + face.h), color, 2)
        if looking:
            state = "TRIGGER" if triggered else "glance"
        elif person.facing:
            state = "facing"
        elif face.width_ratio < det.min_face_width:
            state = "too far"
        elif face.yaw is None:
            state = "no angle"
        else:
            state = "looking away"
        angles = "yaw -- pitch --" if face.yaw is None else (
            f"yaw {face.yaw:+.0f} pitch {face.pitch:+.0f}")
        lines = [f"{state} {person.looked_for:.1f}s", angles, f"width {face.width_ratio:.3f}"]
        # Below the box when there is room, otherwise inside it.
        top = face.y + face.h + 16
        if top + 34 > height:
            top = max(face.y + 16, 16)
        for row, line in enumerate(lines):
            _text(image, line, max(face.x, 2), top + 17 * row, color)
    _text(image, "TRIGGERED" if triggered else "watching", 8, 24, RED if triggered else WHITE, 0.7)
    _text(image, f"limits: yaw {det.max_yaw_deg:g}  pitch {det.max_pitch_deg:g}  "
                 f"width {det.min_face_width:g}  time {det.look_seconds:g}s  looked {looked:.1f} of {det.stay_seconds:g}s", 8, 44, scale=0.42)
    if view:
        _text(image, f"laptop: {view}", 8, 64, RED if view == "MOVED" else WHITE, 0.42)
    _text(image, message or "R = reload config.yaml   Q = quit", 8, height - 10, scale=0.42)
    return image


def run(cfg: Config) -> None:
    camera, analyzer, tracker = Camera(cfg.camera), FaceAnalyzer(cfg.detection), LookTracker()
    judge = LookJudge()
    motion, moved_until = MotionDetector(cfg.motion), 0.0
    camera.start()
    started = last_time = time.monotonic()
    message, message_until = "", 0.0
    shown = False
    print("Test mode. Click the window, then press R to reload config.yaml or Q to quit.")
    try:
        while True:
            latest = camera.latest()
            if latest and latest[0] != last_time:
                last_time, frame = latest
                # Measure every face, even distant ones, so all the numbers are visible.
                faces = analyzer.analyze(frame, cfg.detection, min_width=0)
                people = tracker.update(faces, last_time, cfg.detection)
                verdict = judge.update(people, last_time, cfg.detection)
                triggered = judge.alerted is not None
                if verdict == "glance":
                    print(time.strftime("%H:%M:%S"), "look started, no alert yet")
                if verdict == "alert":
                    print(time.strftime("%H:%M:%S"), "looking trigger")
                if motion.update(frame, last_time):
                    print(time.strftime("%H:%M:%S"), "moved trigger")
                    moved_until = time.monotonic() + 2
                view = "MOVED" if time.monotonic() < moved_until else motion.state
                if time.monotonic() > message_until:
                    message = ""
                cv2.imshow(WINDOW, draw(frame, people, cfg, message, view, triggered,
                                        judge.total))
                shown = True
            elif not shown and time.monotonic() - started > 15:
                print("No picture from the camera. Close other camera apps, and check "
                      "Settings > Privacy & security > Camera.")
                return
            key = cv2.waitKey(20) & 0xFF
            if key in (ord("q"), 27):
                return
            if key == ord("r"):
                try:
                    new = load_config(cfg.path)
                    cfg.detection, cfg.motion = new.detection, new.motion
                    motion.cfg = new.motion
                    message = "config.yaml reloaded"
                except ConfigError as error:
                    message = f"config error: {error}"[:80]
                    print(error)
                message_until = time.monotonic() + 2
            if shown and cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                return
    finally:
        camera.stop()
        analyzer.close()
        cv2.destroyAllWindows()
