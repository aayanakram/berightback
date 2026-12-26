"""Loads and validates config.yaml."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import threading
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import get_type_hints

import yaml

TRIGGERS = ("looking", "moved", "input", "charger", "lid", "sleep", "usb", "camera_lost",
            "wrong_pin")


class ConfigError(Exception):
    pass


@dataclass
class CameraConfig:
    source: int | str = 0
    backend: str = "auto"
    width: int = 640
    height: int = 480
    process_fps: float = 5
    lost_after_seconds: float = 5


@dataclass
class DetectionConfig:
    min_confidence: float = 0.5
    min_face_width: float = 0.08
    max_yaw_deg: float = 25
    max_pitch_deg: float = 25
    pitch_offset_deg: float = 0
    look_seconds: float = 1.5
    gap_seconds: float = 0.5
    stay_seconds: float = 5
    visit_gap_seconds: float = 30
    repeat_seconds: float = 300
    max_faces: int = 4


@dataclass
class MotionConfig:
    min_shift: float = 0.05


@dataclass
class TriggerConfig:
    looking: bool = True
    moved: bool = True
    input: bool = True
    charger: bool = True
    lid: bool = True
    sleep: bool = True
    usb: bool = True
    camera_lost: bool = True
    wrong_pin: bool = True


@dataclass
class ArmConfig:
    countdown_seconds: float = 3
    lock_screen: bool = True
    input_settle_seconds: float = 3
    keep_awake: bool = True
    hotkey: str = "<ctrl>+<alt>+g"
    bluetooth_phone: str = ""
    away_seconds: float = 15
    pin_hash: str = ""


@dataclass
class NtfyConfig:
    server: str = "https://ntfy.sh"
    topic: str = ""
    access_token: str = ""


@dataclass
class TelegramConfig:
    bot_token: str = ""
    chat_id: int | str = ""


@dataclass
class AlertConfig:
    service: str = "ntfy"
    send_snapshot: bool = True
    cooldown_seconds: float = 60
    silence_alert: bool = True
    silence_minutes: float = 5
    checkin_minutes: float = 2
    ntfy: NtfyConfig = field(default_factory=NtfyConfig)
    telegram: TelegramConfig = field(default_factory=TelegramConfig)


@dataclass
class AlarmConfig:
    enabled: bool = False
    delay_seconds: float = 10
    duration_seconds: float = 60
    triggers: list = field(default_factory=lambda: list(TRIGGERS))


@dataclass
class StorageConfig:
    media_dir: str = "media"
    log_file: str = "logs/guard.log"
    clip_seconds: float = 5
    keep_days: float = 7


@dataclass
class Config:
    camera: CameraConfig = field(default_factory=CameraConfig)
    detection: DetectionConfig = field(default_factory=DetectionConfig)
    motion: MotionConfig = field(default_factory=MotionConfig)
    triggers: TriggerConfig = field(default_factory=TriggerConfig)
    arm: ArmConfig = field(default_factory=ArmConfig)
    alerts: AlertConfig = field(default_factory=AlertConfig)
    alarm: AlarmConfig = field(default_factory=AlarmConfig)
    storage: StorageConfig = field(default_factory=StorageConfig)
    path: Path = Path("config.yaml")

    @property
    def media_dir(self) -> Path:
        return self.path.parent / self.storage.media_dir

    @property
    def log_file(self) -> Path:
        return self.path.parent / self.storage.log_file


def _accepts(kind, value) -> bool:
    is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind is bool:
        return isinstance(value, bool)
    if kind is float:
        return is_number
    if kind is int:
        return isinstance(value, int) and is_number
    if kind == int | str:
        return isinstance(value, str) or (isinstance(value, int) and is_number)
    return isinstance(value, kind)


def _build(cls, data, where: str):
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError(f"'{where}' must be a group of settings")
    known = {f.name for f in fields(cls)} - {"path"}
    unknown = set(data) - known
    if unknown:
        raise ConfigError(f"unknown setting in '{where}': {', '.join(sorted(map(str, unknown)))}")
    hints = get_type_hints(cls)
    values = {}
    for name, value in data.items():
        kind, label = hints[name], f"{where}.{name}"
        if is_dataclass(kind):
            values[name] = _build(kind, value, label)
        elif _accepts(kind, value):
            values[name] = value
        else:
            wanted = getattr(kind, "__name__", str(kind))
            raise ConfigError(f"'{label}' has the wrong type: {value!r} (expected {wanted})")
    return cls(**values)


def _validate(cfg: Config) -> None:
    def check(ok, message):
        if not ok:
            raise ConfigError(message)

    cam, det = cfg.camera, cfg.detection
    check(0 < cam.process_fps <= 30, "camera.process_fps must be above 0 and at most 30")
    check(cam.width > 0 and cam.height > 0, "camera width and height must be positive")
    check(cam.backend in ("auto", "dshow", "msmf", "v4l2"),
          "camera.backend must be auto, dshow, msmf or v4l2")
    check(cam.lost_after_seconds > 0, "camera.lost_after_seconds must be positive")
    check(0 < det.min_confidence <= 1, "detection.min_confidence must be between 0 and 1")
    check(0 <= det.min_face_width <= 1, "detection.min_face_width must be between 0 and 1")
    check(0 < det.max_yaw_deg <= 90 and 0 < det.max_pitch_deg <= 90,
          "detection.max_yaw_deg and max_pitch_deg must be between 0 and 90")
    check(det.max_faces >= 1, "detection.max_faces must be at least 1")
    check(0.01 <= cfg.motion.min_shift <= 0.5, "motion.min_shift must be between 0.01 and 0.5")
    check(cfg.alerts.service in ("ntfy", "telegram", "none"),
          "alerts.service must be ntfy, telegram or none")
    check(0.5 <= cfg.alerts.checkin_minutes < cfg.alerts.silence_minutes,
          "alerts.checkin_minutes must be at least 0.5 and below alerts.silence_minutes")
    check(cfg.storage.clip_seconds > 0, "storage.clip_seconds must be positive")
    check(cfg.storage.keep_days > 0, "storage.keep_days must be positive")
    for label, value in {
        "detection.look_seconds": det.look_seconds,
        "detection.gap_seconds": det.gap_seconds,
        "detection.stay_seconds": det.stay_seconds,
        "detection.visit_gap_seconds": det.visit_gap_seconds,
        "detection.repeat_seconds": det.repeat_seconds,
        "arm.countdown_seconds": cfg.arm.countdown_seconds,
        "arm.away_seconds": cfg.arm.away_seconds,
        "arm.input_settle_seconds": cfg.arm.input_settle_seconds,
        "alerts.cooldown_seconds": cfg.alerts.cooldown_seconds,
        "alarm.delay_seconds": cfg.alarm.delay_seconds,
        "alarm.duration_seconds": cfg.alarm.duration_seconds,
    }.items():
        check(value >= 0, f"{label} cannot be negative")
    check(not cfg.arm.bluetooth_phone
          or re.fullmatch(r"([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}", cfg.arm.bluetooth_phone),
          "arm.bluetooth_phone must look like 01:23:45:67:89:AB, or be empty")
    bad = set(map(str, cfg.alarm.triggers)) - set(TRIGGERS)
    check(not bad, f"unknown name in alarm.triggers: {', '.join(sorted(bad))}")


def load_config(path: str | Path) -> Config:
    path = Path(path).resolve()
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"config file not found: {path}") from None
    except yaml.YAMLError as error:
        raise ConfigError(f"{path.name} is not valid YAML: {error}") from None
    cfg = _build(Config, data, "config")
    cfg.path = path
    _validate(cfg)
    return cfg


_LINE = re.compile(r"^(\s*)([A-Za-z_]\w*):(\s*)(.*)$")
_VALUE = re.compile(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'|\[[^\]]*\]|[^\s#]*')
_saving = threading.Lock()


def save_value(path: Path, key: str, value: str | int | float | bool) -> None:
    """Replaces one value in the YAML file, such as "arm.pin_hash", and leaves the comments alone.
    A setting that the file does not have yet is added."""
    names, written = key.split("."), json.dumps(value)
    with _saving:
        lines = path.read_text(encoding="utf-8").splitlines()
        open_groups: list[tuple[int, str]] = []
        found, deepest, after = None, 0, len(lines)
        for number, line in enumerate(lines):
            if not (match := _LINE.match(line)):
                continue
            indent = len(match[1])
            open_groups = [group for group in open_groups if group[0] < indent] + [(indent, match[2])]
            here = [name for _, name in open_groups]
            if here == names:
                found = number
                rest = match[4][_VALUE.match(match[4]).end():]
                lines[number] = f"{match[1]}{match[2]}: {written}{rest}"
            elif here == names[:len(here)] and len(here) > deepest:
                deepest, after = len(here), number + 1
        if found is None:
            new = [f"{'  ' * depth}{name}:" for depth, name in enumerate(names) if depth >= deepest]
            new[-1] += f" {written}"
            lines[after:after] = new
        temporary = path.with_suffix(".tmp")
        temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
        temporary.replace(path)
    saved = yaml.safe_load(path.read_text(encoding="utf-8"))
    for name in names:
        saved = saved.get(name) if isinstance(saved, dict) else None
    if saved != value:
        raise ConfigError(f"could not save {key}; check {path.name}")


def default_path() -> Path:
    """Where the settings live. The installed app may not write next to its own files."""
    if getattr(sys, "frozen", False) and sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / "Be Right Back" / "config.yaml"
    if getattr(sys, "frozen", False):
        return Path.home() / ".config" / "be-right-back" / "config.yaml"
    return Path(__file__).resolve().parent.parent / "config.yaml"


def create_if_missing(path: Path) -> None:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(__file__).with_name("default_config.yaml"), path)


def needs_setup(cfg: Config) -> bool:
    alerts = cfg.alerts
    return (not cfg.arm.pin_hash or (alerts.service == "ntfy" and not alerts.ntfy.topic)
            or (alerts.service == "telegram"
                and not (alerts.telegram.bot_token and str(alerts.telegram.chat_id))))
