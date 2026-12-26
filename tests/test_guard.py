import time
from pathlib import Path

import cv2
import numpy as np
import pytest
from fakes import FakeCamera, FakeService, FakeSystem

from laptop_guard.config import Config
from laptop_guard.guard import Guard
from laptop_guard.pin import hash_pin, valid_new_pin, verify_pin


@pytest.fixture
def make(tmp_path):
    guards = []

    def build(change=lambda cfg: None):
        cfg = Config(path=tmp_path / "config.yaml")
        cfg.arm.input_settle_seconds = 0
        cfg.triggers.moved = False  # has its own test
        change(cfg)
        guard = Guard(cfg, FakeSystem(), FakeService())
        guard.camera = FakeCamera()
        assert guard.camera.latest() is None
        guard.camera.now = time.monotonic()
        assert guard.prepare() is None
        # Tests call step() themselves instead of starting the thread.
        guard._armed_at = time.monotonic() - 1
        guard._on_charger = guard.system.on_charger()
        guard.system.start_power_events(guard._on_power)
        guard.step(time.monotonic())
        guards.append(guard)
        return guard

    yield build
    for guard in guards:
        guard.close()


def texts(guard, count, seconds=2):
    end = time.monotonic() + seconds
    while len(guard.service.alerts) < count and time.monotonic() < end:
        time.sleep(0.01)
    time.sleep(0.05)
    return [alert.text for alert in guard.service.alerts]


def test_nothing_happens_when_nothing_happens(make):
    guard = make()
    for _ in range(5):
        guard.step(time.monotonic())
    assert texts(guard, 1, 0.1) == []


def test_unplugging_the_charger_alerts_once_with_picture_and_button(make):
    guard = make()
    guard.system.charger = False
    guard.step(time.monotonic())
    guard.step(time.monotonic())
    assert len(texts(guard, 1)) == 1
    alert = guard.service.alerts[0]
    assert "Charger unplugged" in alert.text and alert.jpeg and alert.token == guard.token
    guard.system.charger = True
    guard.step(time.monotonic())
    guard.system.charger = False
    guard.step(time.monotonic())
    assert len(texts(guard, 2)) == 2


def test_laptop_without_battery_is_fine(make):
    guard = make()
    guard.system.charger = None
    guard.step(time.monotonic())
    assert texts(guard, 1, 0.1) == []


def test_input_alerts_and_then_respects_the_cooldown(make):
    guard = make()
    now = time.monotonic()
    for i in range(1, 6):
        guard.system.input_time += 1
        guard.step(now + i)
    assert len(texts(guard, 1)) == 1
    guard.system.input_time += 1
    guard.step(now + 62)
    assert len(texts(guard, 2)) == 2


def test_input_while_settling_is_ignored(make):
    guard = make(lambda cfg: setattr(cfg.arm, "input_settle_seconds", 3))
    guard.system.input_time += 1
    guard.step(time.monotonic())
    guard.step(guard._armed_at + 4)
    assert texts(guard, 1, 0.1) == []
    guard.system.input_time += 1
    guard.step(guard._armed_at + 5)
    assert len(texts(guard, 1)) == 1


def test_sleep_sends_text_at_once_then_the_picture(make):
    guard = make()
    guard.system.callback("sleep")
    assert guard.service.alerts[0].jpeg is None and "sleep" in guard.service.alerts[0].text
    guard.step(time.monotonic())
    assert len(texts(guard, 2)) == 2 and guard.service.alerts[1].jpeg


def test_disabled_triggers_stay_silent(make):
    def change(cfg):
        cfg.triggers.lid = cfg.triggers.charger = False

    guard = make(change)
    guard.system.callback("lid")
    guard.system.charger = False
    guard.step(time.monotonic())
    assert texts(guard, 1, 0.1) == []


def test_camera_loss_alerts_once_and_other_sensors_keep_working(make):
    guard = make(lambda cfg: setattr(cfg.camera, "lost_after_seconds", 0.05))
    time.sleep(0.1)
    guard.step(time.monotonic())
    guard.step(time.monotonic())
    guard.system.charger = False
    guard.step(time.monotonic())
    got = texts(guard, 2)
    assert len(got) == 2 and "Camera lost" in got[0] and "Charger" in got[1]


def show_face(guard, start, seconds):
    head = cv2.imread(str(Path(__file__).parent / "face.png"))[40:240, 120:320]
    guard.camera.frame = np.full((480, 640, 3), 90, np.uint8)
    guard.camera.frame[140:340, 220:420] = head
    for i in range(1, round(seconds * 5) + 1):
        guard.camera.now = start + i / 5
        guard.step(start + i / 5)


def test_one_glance_is_silent_but_staying_alerts(make):
    guard = make()
    now = time.monotonic()
    show_face(guard, now, 4)
    assert texts(guard, 1, 0.1) == []
    show_face(guard, now + 4, 2)
    assert ["looking" in t for t in texts(guard, 1)] == [True]


def test_picture_now(make):
    guard = make()
    guard.service.commands.put("picture wrong")
    guard.service.commands.put(f"picture {guard.token}")
    guard.service.commands.put(f"picture {guard.token}")
    time.sleep(0.2)
    guard.camera.now = now = time.monotonic()
    guard.step(now)
    assert texts(guard, 2, 0.3)[0].startswith("Taken at") and len(guard.service.alerts) == 1
    alert = guard.service.alerts[0]
    assert alert.jpeg and alert.quiet and "Picture now" in dict(alert.buttons)
    assert not list(guard.cfg.media_dir.glob("*"))  # nothing is kept on the laptop
    assert not guard.disarmed.is_set()
    guard.report("picture")
    guard.step(now + 10)  # the last picture is 10 s old by now
    assert "no picture" in texts(guard, 2)[-1] and guard.service.alerts[-1].jpeg is None


def test_no_picture_button_in_text_only_mode(make):
    guard = make(lambda cfg: setattr(cfg.alerts, "send_snapshot", False))
    guard.service.commands.put(f"picture {guard.token}")
    time.sleep(0.2)
    guard.step(time.monotonic())
    assert texts(guard, 1, 0.1) == []
    guard.system.charger = False
    guard.step(time.monotonic())
    texts(guard, 1)
    assert list(dict(guard.service.alerts[0].buttons)) == ["Disarm"]


def test_usb_changes_alert(make):
    guard = make()
    now = time.monotonic()

    def later(devices, seconds):
        guard.system.usb = frozenset(devices)
        guard.step(now + seconds)

    later({"camera", "stick"}, 2)
    assert texts(guard, 1, 0.1) == []  # must be seen twice
    later({"camera", "stick"}, 4)
    assert "plugged in" in texts(guard, 1)[-1]
    later({"camera"}, 6)
    later({"camera", "stick"}, 8)      # a device that only restarted
    later({"camera", "stick"}, 10)
    assert len(texts(guard, 2, 0.1)) == 1
    later({"camera"}, 12)
    later({"camera"}, 14)
    assert "removed" in texts(guard, 2)[-1]
    guard.system.usb = None
    guard.step(now + 16)
    guard.step(now + 18)
    assert len(texts(guard, 3, 0.1)) == 2


def test_usb_devices_returning_after_sleep_are_no_alert_but_new_ones_are(make):
    guard = make()
    guard.system.callback("resume")
    now = time.monotonic()
    for devices, seconds in ((set(), 2), (set(), 4), ({"camera", "stick"}, 16),
                             ({"camera", "stick"}, 18)):
        guard.system.usb = frozenset(devices)
        guard.step(now + seconds)
    got = texts(guard, 2)
    assert len(got) == 2 and "woke up" in got[0] and "plugged in" in got[1]


def test_text_only_mode_never_sends_a_picture(make):
    guard = make(lambda cfg: setattr(cfg.alerts, "send_snapshot", False))
    guard.system.charger = False
    guard.step(time.monotonic())
    guard.system.callback("lid")
    guard.step(time.monotonic())
    texts(guard, 2)
    assert len(guard.service.alerts) == 2 and not any(a.jpeg for a in guard.service.alerts)


def test_phone_needs_the_right_code(make):
    guard = make()
    guard.service.commands.put("disarm wrong")
    guard.service.commands.put("disarm")
    assert not guard.disarmed.wait(0.2)
    guard.service.commands.put(f"disarm {guard.token}")
    assert guard.disarmed.wait(1)


def test_no_alerts_after_disarming(make):
    guard = make()
    guard.disarm("test")
    guard.system.charger = False
    guard.step(time.monotonic())
    guard.system.callback("lid")
    assert texts(guard, 1, 0.1) == []


def alarm_on(delay):
    def change(cfg):
        cfg.alarm.enabled, cfg.alarm.delay_seconds = True, delay
    return change


def test_alarm_is_off_by_default_and_waits_for_its_delay(make):
    quiet, loud = make(), make(alarm_on(0.2))
    for guard in (quiet, loud):
        guard.system.charger = False
        guard.step(time.monotonic())
    assert loud.system.sounds == []
    time.sleep(0.4)
    assert quiet.system.sounds == [] and loud.system.sounds == ["play"]
    loud.disarm("test")
    assert loud.system.sounds == ["play", "stop"]


def test_disarming_in_time_prevents_the_alarm(make):
    guard = make(alarm_on(0.2))
    guard.system.charger = False
    guard.step(time.monotonic())
    guard.disarm("test")
    time.sleep(0.4)
    assert "play" not in guard.system.sounds


def test_pin():
    stored = hash_pin("4821")
    assert "4821" not in stored and stored != hash_pin("4821")
    assert verify_pin("4821", stored)
    assert not verify_pin("4822", stored) and not verify_pin("", stored)
    assert not verify_pin("4821", "") and not verify_pin("4821", "broken")
    assert valid_new_pin("0000") and not valid_new_pin("123") and not valid_new_pin("abcd")


def test_moving_the_laptop_alerts(make):
    from test_motion import view
    guard = make()
    guard.cfg.triggers.moved = True
    now = time.monotonic()
    pictures = [view()] * 8 + [view(x=800 + 25 * i) for i in range(1, 9)]
    for i, picture in enumerate(pictures):
        guard.camera.now, guard.camera.frame = now + i / 5, picture
        guard.step(now + i / 5)
    assert "being moved" in texts(guard, 1)[0]


def test_waking_up_is_reported_and_the_slow_camera_is_excused(make):
    guard = make(lambda cfg: setattr(cfg.camera, "lost_after_seconds", 0.05))
    guard.system.callback("sleep")
    guard.step(time.monotonic())
    time.sleep(0.1)
    guard.step(time.monotonic())
    guard.system.callback("resume")
    guard.step(time.monotonic())
    got = texts(guard, 3)
    assert not any("Camera lost" in t for t in got) and "woke up" in got[-1]
    guard.step(time.monotonic() + 16)
    assert "Camera lost" in texts(guard, 4)[-1]


def test_lid_and_sleep_together_send_one_picture(make):
    guard = make()
    guard.system.callback("lid")
    guard.system.callback("sleep")
    guard.step(time.monotonic())
    texts(guard, 3)
    assert [bool(a.jpeg) for a in guard.service.alerts] == [False, False, True]


def test_last_message_takes_the_place_of_the_silence_alert(make):
    from test_watchdog import FakeScheduler
    guard = make()
    guard.service = FakeScheduler()
    guard.notifier.service = guard.service
    guard.start()
    time.sleep(0.2)
    guard.disarm("test")
    guard.close()
    assert guard.service.alerts[-1].replaces == guard.service.scheduled[0][0]
