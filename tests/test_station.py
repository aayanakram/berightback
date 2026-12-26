import threading
import time

import pytest
from fakes import FakeService, FakeSystem

import laptop_guard.station as module
from laptop_guard.config import create_if_missing, load_config, save_value
from laptop_guard.pin import hash_pin


class FakeGuard:
    """Only what the station uses, without a camera."""
    problem = None

    def __init__(self, cfg, system, service, phone):
        self.service, self.phone = service, phone
        self.disarmed, self.started, self.closed = threading.Event(), False, None
        self.warnings, self.events, self.reports, self.longest_gap = [], [(1.0, "x")], [], 0.0
        FakeGuard.last = self

    def prepare(self):
        return self.problem

    def announce(self, reason):
        self.reason = reason
        return True

    def start(self):
        self.started = True

    def disarm(self, how):
        self.disarmed.set()

    def report(self, kind):
        self.reports.append(kind)

    def close(self, farewell):
        self.closed = farewell
        if self.phone:
            self.phone.handler = None


@pytest.fixture
def make(tmp_path, monkeypatch):
    stations = []

    def build(countdown=0, problem=None, service=None):
        path = tmp_path / "config.yaml"
        create_if_missing(path)
        save_value(path, "arm.pin_hash", hash_pin("2468"))
        save_value(path, "arm.countdown_seconds", countdown)
        save_value(path, "arm.hotkey", "")
        (tmp_path / "logs").mkdir(exist_ok=True)
        service = service or FakeService()
        monkeypatch.setattr(module, "make_service", lambda cfg: service)
        monkeypatch.setattr(FakeGuard, "problem", problem)
        FakeGuard.last = None
        station = module.Station(load_config(path), FakeSystem(), FakeGuard)
        stations.append(station)
        return station

    yield build
    for station in stations:
        if FakeGuard.last:
            FakeGuard.last.disarmed.set()
        station.close()


def until(condition, seconds=5):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end
        time.sleep(0.01)


def armed(station):
    until(lambda: station.status.state == "armed")
    return FakeGuard.last


def test_arm_and_disarm_with_the_pin(make):
    station = make()
    station.arm()
    guard = armed(station)
    assert station.system.locked and guard.started
    assert "Wrong PIN" in station.enter_pin("1111")
    assert station.status.state == "armed"
    assert station.enter_pin("2468") == ""
    until(lambda: station.status.state == "off")
    assert station.status.report.events == ((1.0, "x"),)
    until(lambda: guard.closed)
    assert guard.closed.action == "arm"


def test_wrong_pins_are_reported_and_then_blocked(make):
    station = make()
    station.arm()
    guard = armed(station)
    for _ in range(5):
        answer = station.enter_pin("1111")
    assert guard.reports == ["wrong_pin"] and "Wait 30" in answer
    assert "Wait" in station.enter_pin("2468") and station.status.state == "armed"


def test_the_arm_button_on_the_phone_works_once(make):
    station = make()
    until(lambda: station.service.alerts)
    first = station.service.alerts[0].buttons[0][1]
    station.service.commands.put("arm wrong")
    station.service.commands.put(first)
    armed(station).disarm("phone")
    until(lambda: station.status.state == "off" and FakeGuard.last.closed)
    station.service.commands.put(first)
    time.sleep(0.5)
    assert station.status.state == "off"


def test_an_old_arm_button_brings_a_new_one_that_works(make):
    station = make()
    alerts = station.service.alerts
    until(lambda: len(alerts) == 1)
    station.service.commands.put("arm " + "0" * 32)
    station.service.commands.put("arm " + "0" * 32)  # tapped twice, answered once
    until(lambda: len(alerts) == 2)
    time.sleep(0.3)
    assert len(alerts) == 2 and station.status.state == "off"
    assert "Not armed" in alerts[1].title
    station.service.commands.put(alerts[1].buttons[0][1])
    armed(station)


def test_other_old_buttons_get_no_answer(make):
    station = make()
    until(lambda: len(station.service.alerts) == 1)
    for message in ("disarm old", "picture old", "hello", ""):
        station.service.commands.put(message)
    time.sleep(0.3)
    assert len(station.service.alerts) == 1 and station.status.state == "off"


def test_cancelling_the_countdown(make):
    station = make(countdown=20)
    station.arm()
    until(lambda: station.status.seconds_left)
    station.cancel()
    until(lambda: station.status.state == "off")
    assert not station.system.locked and not FakeGuard.last.started
    station.cancel()  # does nothing while off
    station.arm()
    until(lambda: station.status.seconds_left)


def test_cancelling_at_once_does_not_get_lost(make):
    station = make(countdown=20)
    station.arm()
    station.cancel()
    until(lambda: station.status.state == "off")
    assert not station.system.locked


def test_nothing_but_the_pin_or_the_phone_stops_it_once_armed(make):
    station = make()
    station.arm()
    armed(station)
    station.cancel()
    time.sleep(0.3)
    assert station.status.state == "armed"


def test_a_problem_is_shown_and_sent_to_the_phone(make):
    station = make(problem="the camera is gone")
    station.arm()
    until(lambda: station.status.problem)
    assert station.status == module.Status(problem="The camera is gone.")
    until(lambda: any("NOT arm" in alert.title for alert in station.service.alerts))
    assert not station.system.locked


def test_a_broken_config_file_does_not_end_the_station(make):
    station = make()
    good = station.path.read_text(encoding="utf-8")
    station.path.write_text("nonsense: 1")
    station.arm()
    until(lambda: "nonsense" in station.status.problem)
    station.path.write_text(good, encoding="utf-8")
    station.arm()
    armed(station)


def test_leaving_arms_unless_somebody_uses_the_laptop(make):
    station = make(countdown=20)
    station._phone_left()
    until(lambda: station.status.seconds_left)
    assert "out of range" in FakeGuard.last.reason
    station.system.input_time += 5
    until(lambda: station.status.state == "off")
    until(lambda: station.watch.departure.was_near)  # may fire again without the phone returning
    assert not station.system.locked


def test_a_second_start_of_the_app_can_arm(make):
    station = make()
    station._request.make()
    armed(station)


def test_arming_again_while_the_goodbye_is_still_on_its_way(make):
    station = make()
    station.arm()
    first = armed(station)
    waiting, slow = threading.Event(), first.close
    first.close = lambda farewell: (waiting.wait(5), slow(farewell))
    station.enter_pin("2468")
    until(lambda: station.status.state == "off")
    station.arm()
    assert station.status.state == "arming"
    waiting.set()
    assert armed(station) is not first
