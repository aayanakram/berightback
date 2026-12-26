import re
import shutil

import pytest
import yaml
from conftest import ROOT

from laptop_guard.config import (Config, ConfigError, create_if_missing, load_config, needs_setup,
                                 save_value)


DEFAULTS = ROOT / "laptop_guard" / "default_config.yaml"


def write(tmp_path, text):
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_shipped_config_loads_and_equals_the_built_in_defaults():
    cfg = load_config(DEFAULTS)
    default = Config(path=cfg.path)
    assert cfg == default


@pytest.mark.parametrize("text,message", [
    ("detection: {max_yaw: 25}", "unknown setting"),
    ("detection: {max_yaw_deg: wide}", "wrong type"),
    ("triggers: {looking: 1}", "wrong type"),
    ("alerts: {service: email}", "alerts.service"),
    ("camera: {process_fps: 0}", "process_fps"),
    ("alarm: {triggers: [looking, sneezing]}", "sneezing"),
    ("detection: [1, 2]", "group of settings"),
    ("a: b: c", "not valid YAML"),
])
def test_mistakes_give_a_clear_error(tmp_path, text, message):
    with pytest.raises(ConfigError, match=re.escape(message)):
        load_config(write(tmp_path, text))


def test_missing_file_is_reported(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.yaml")


def test_empty_file_means_defaults(tmp_path):
    assert load_config(write(tmp_path, "")).detection.max_yaw_deg == 25


def test_save_value_changes_one_line_and_keeps_comments(tmp_path):
    path = tmp_path / "config.yaml"
    shutil.copy(DEFAULTS, path)
    before = path.read_text(encoding="utf-8").splitlines()
    save_value(path, "arm.pin_hash", "ab$cd")
    after = path.read_text(encoding="utf-8").splitlines()
    changed = [(a, b) for a, b in zip(before, after) if a != b]
    assert len(before) == len(after) and len(changed) == 1 and "# written by" in changed[0][1]
    assert yaml.safe_load(path.read_text(encoding="utf-8"))["arm"]["pin_hash"] == "ab$cd"


def test_save_value_writes_a_camera_number_as_a_number(tmp_path):
    path = tmp_path / "config.yaml"
    shutil.copy(DEFAULTS, path)
    save_value(path, "camera.source", 2)
    save_value(path, "camera.backend", "msmf")
    camera = load_config(path).camera
    assert (camera.source, camera.backend) == (2, "msmf")


@pytest.mark.parametrize("key,value", [
    ("alarm.enabled", True), ("triggers.input", False), ("detection.min_face_width", 0.15),
    ("alerts.telegram.chat_id", "123"), ("alerts.ntfy.topic", "guard-a"), ("storage.keep_days", 30),
    ("alarm.triggers", ["looking"]), ("camera.source", "C:\\my # clips\\a.mp4"),
])
def test_every_kind_of_setting_can_be_saved_twice(tmp_path, key, value):
    path = tmp_path / "config.yaml"
    create_if_missing(path)
    comments = path.read_text(encoding="utf-8").count("#")
    for _ in range(2):
        save_value(path, key, value)
    found = load_config(path)
    for name in key.split("."):
        found = getattr(found, name)
    assert found == value
    assert path.read_text(encoding="utf-8").count("#") == comments + str(value).count("#")


@pytest.mark.parametrize("text", ["", "arm:\n  countdown_seconds: 9\n", "alerts:\n  service: ntfy\n"
                                  "arm:\n  hotkey: x  # mine\nalarm:\n  enabled: false\n"])
def test_settings_missing_from_an_older_file_are_added(tmp_path, text):
    path = write(tmp_path, text)
    save_value(path, "arm.pin_hash", "a:b")
    save_value(path, "alerts.ntfy.topic", "t")
    cfg = load_config(path)
    assert (cfg.arm.pin_hash, cfg.alerts.ntfy.topic) == ("a:b", "t")
    assert set(yaml.safe_load(text) or {}) <= set(yaml.safe_load(path.read_text()))


def test_a_setting_that_cannot_be_saved_is_reported(tmp_path):
    with pytest.raises((ConfigError, yaml.YAMLError)):
        save_value(write(tmp_path, "arm: {hotkey: x}\n"), "arm.hotkey", "y")


def test_an_existing_file_is_never_replaced(tmp_path):
    path = write(tmp_path, "arm: {hotkey: mine}")
    create_if_missing(path)
    assert load_config(path).arm.hotkey == "mine"


def test_setup_is_needed_until_there_is_a_pin_and_a_phone():
    cfg = Config()
    assert needs_setup(cfg)
    cfg.arm.pin_hash = "x"
    assert needs_setup(cfg)
    cfg.alerts.service = "none"
    assert not needs_setup(cfg)
    cfg.alerts.service = "telegram"
    assert needs_setup(cfg)
    cfg.alerts.service, cfg.alerts.ntfy.topic = "ntfy", "t"
    assert not needs_setup(cfg)
