import shutil
import threading
import time

import pytest

import laptop_guard.leaving as module
from conftest import ROOT
from fakes import FakeSystem
from laptop_guard.config import ConfigError, load_config
from laptop_guard.leaving import Departure, PhoneWatch, switch_off, switch_on

PHONE = "01:23:45:67:89:AB"


def fires(results, idle_since=0.0, step=10, departure=None):
    departure = departure or Departure(30)
    return [i * step for i, near in enumerate(results)
            if departure.update(near, idle_since, 100 + i * step)]


def test_arms_once_after_the_phone_has_been_gone_for_a_while():
    assert fires([True] * 3 + [False] * 20) == [60]


def test_short_gaps_and_unknown_results_do_not_arm():
    assert fires([True, False, False, True, False, False] * 5) == []
    assert fires([True] + [None] * 20) == []


def test_phone_that_was_never_there_does_not_arm():
    assert fires([False] * 20) == []


def test_somebody_using_the_laptop_postpones_it():
    assert fires([True] + [False] * 20, idle_since=200) == [130]


def test_arms_again_only_after_the_phone_came_back():
    assert fires([True] + [False] * 10 + [True] + [False] * 10) == [40, 150]


def test_misses_from_before_a_sleep_do_not_count():
    departure = Departure(30)
    assert fires([True, False, False], departure=departure) == []
    assert not departure.update(False, 0, 5000)
    assert not departure.update(False, 0, 5010)


@pytest.mark.parametrize("code,near", [(10060, False), (10064, True), (10101, True),
                                       (10050, None), (10051, None), (10047, None)])
def test_windows_error_codes(monkeypatch, code, near):
    class Socket:
        def __init__(self, *_):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def connect(self, _):
            error = OSError()
            error.winerror = code
            raise error

    monkeypatch.setattr(module.socket, "socket", Socket)
    assert module.knock(PHONE) == (near, code)


def test_watch_fires_and_waits_while_paused(monkeypatch):
    monkeypatch.setattr(module, "NEAR_PAUSE", 0.01)
    monkeypatch.setattr(module, "AWAY_PAUSE", 0.01)
    monkeypatch.setattr(module, "BLIND_SECONDS", 0.05)
    state, left, blind = [True], threading.Event(), []
    watch = PhoneWatch(FakeSystem(), PHONE, 0.1, left.set, lambda: blind.append(1),
                       lambda _: (state[0], 0))
    time.sleep(0.1)
    state[0] = False
    assert left.wait(2)
    left.clear()
    assert not left.wait(0.3)      # stays quiet until resumed and seen near again
    watch.resume()
    assert not left.wait(0.3)
    watch.resume(still_away=True)
    assert left.wait(2)
    state[0] = None
    watch.resume()
    time.sleep(0.3)
    assert blind == [1]
    watch.close()


def test_switching_on_picks_the_phone_that_answers(tmp_path):
    path, system = tmp_path / "config.yaml", FakeSystem()
    shutil.copy(ROOT / "laptop_guard" / "default_config.yaml", path)
    system.paired_phones = lambda: {PHONE: "iPhone", "00:00:00:00:00:01": "Old phone"}
    address, message = switch_on(system, path, lambda a: (a == PHONE, 0))
    assert address == PHONE == load_config(path).arm.bluetooth_phone and "iPhone" in message
    switch_off(path)
    assert load_config(path).arm.bluetooth_phone == ""
    assert switch_on(system, path, lambda a: (False, 0))[0] == ""
    assert switch_on(system, path, lambda a: (True, 0))[0] == ""
    system.paired_phones = dict
    assert "Pair it" in switch_on(system, path)[1]
    assert load_config(path).arm.bluetooth_phone == ""


def test_bad_address_is_reported(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("arm: {bluetooth_phone: iPhone}")
    with pytest.raises(ConfigError, match="bluetooth_phone"):
        load_config(path)
