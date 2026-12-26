"""Decides whether somebody is looking at the laptop, as opposed to walking past."""
from __future__ import annotations

import math
from dataclasses import dataclass

from .config import DetectionConfig
from .vision import Face


@dataclass
class Person:
    face: Face
    last_seen: float
    look_started: float | None = None
    last_look: float = 0.0
    facing: bool = False

    @property
    def looked_for(self) -> float:
        return 0.0 if self.look_started is None else self.last_look - self.look_started


def is_facing(face: Face, cfg: DetectionConfig) -> bool:
    return (face.yaw is not None and face.width_ratio >= cfg.min_face_width
            and abs(face.yaw) <= cfg.max_yaw_deg and abs(face.pitch) <= cfg.max_pitch_deg)


class LookTracker:
    """Times each person separately, so two people glancing in turn do not add up to one look."""

    def __init__(self):
        self.people: list[Person] = []

    def update(self, faces: list[Face], now: float, cfg: DetectionConfig) -> list[Person]:
        """Returns the people currently on screen, one for each face, in the same order."""
        # A tracked person must outlive the tolerated gap, or the gap could never apply.
        keep = max(1.0, cfg.gap_seconds)
        free = [p for p in self.people if now - p.last_seen <= keep]
        visible = []
        for face in faces:
            person = self._closest(face, free)
            if person is None:
                person = Person(face, now)
            else:
                free.remove(person)
            person.face, person.last_seen = face, now
            person.facing = is_facing(face, cfg)
            if person.look_started is not None and now - person.last_look > cfg.gap_seconds:
                person.look_started = None
            if person.facing:
                if person.look_started is None:
                    person.look_started = now
                person.last_look = now
            visible.append(person)
        self.people = visible + free
        return visible

    @staticmethod
    def _closest(face: Face, people: list[Person]) -> Person | None:
        def distance(person: Person) -> float:
            other = person.face
            return math.hypot(face.x + face.w / 2 - other.x - other.w / 2,
                              face.y + face.h / 2 - other.y - other.h / 2)

        best = min(people, key=distance, default=None)
        if best is None or distance(best) > 1.2 * max(face.w, best.face.w):
            return None
        return best


def is_looking(person: Person, cfg: DetectionConfig) -> bool:
    return person.facing and person.looked_for > cfg.look_seconds


class LookJudge:
    """Sends one alert per visit, not one per look.

    A visit goes on until nobody has looked for `visit_gap_seconds`. It earns an alert once its
    looks add up to `stay_seconds`, and a reminder every `repeat_seconds` while the looks go on.
    No faces are remembered, so people who look shortly after each other share one visit.
    """

    def __init__(self):
        self.total = 0.0        # seconds of looking in this visit
        self.alerted: float | None = None
        self._last_look = float("-inf")

    def update(self, people: list[Person], now: float, cfg: DetectionConfig) -> str | None:
        """Returns "alert", "glance" (at the start of a visit) or None."""
        if now - self._last_look > cfg.visit_gap_seconds:
            self.total, self.alerted = 0.0, None
        looks = [person.looked_for for person in people if is_looking(person, cfg)]
        if not looks:
            return None
        first = self.total == 0
        # The time since the last look, but only as much of it as was really spent looking.
        self.total += min(now - self._last_look, max(looks))
        self._last_look = now
        # The margin absorbs rounding in the picture times.
        if self.total >= cfg.stay_seconds - 0.01 and (
                self.alerted is None or now - self.alerted >= cfg.repeat_seconds):
            self.alerted = now
            return "alert"
        return "glance" if first else None
