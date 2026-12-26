import threading
import time

import pytest
import requests
from fakes import FakeService, FakeWeb

import laptop_guard.watchdog as module
from laptop_guard.config import AlertConfig
from laptop_guard.notify import Alert, Notifier, PhoneLink
from laptop_guard.notify.ntfy import Ntfy


class FakeScheduler(FakeService):
    def __init__(self):
        super().__init__()
        self.scheduled = []

    def schedule(self, alert, name, seconds, timeout):
        if self.fail:
            raise self.fail
        self.scheduled.append((name, seconds))


@pytest.fixture
def running(monkeypatch):
    monkeypatch.setattr(module, "RETRY_SECONDS", 0.02)
    service = FakeScheduler()
    notifier = Notifier(service)
    dog = module.Watchdog(service, notifier,
                          AlertConfig(silence_minutes=0.3 / 60, checkin_minutes=0.05 / 60))
    yield service, dog
    dog.close()
    notifier.close()


def test_postpones_one_alert_again_and_again_until_closed(running):
    service, dog = running
    time.sleep(0.3)
    dog.close()
    count = len(service.scheduled)
    assert count >= 3 and len({name for name, _ in service.scheduled}) == 1
    time.sleep(0.15)
    assert len(service.scheduled) == count
    assert service.scheduled[0][0] == dog.name


def test_says_so_when_it_is_back_after_a_silence(running):
    service, _ = running
    time.sleep(0.1)
    service.fail = requests.ConnectionError()
    time.sleep(0.5)
    service.fail = None
    time.sleep(0.2)
    assert [a.title for a in service.alerts] == ["Laptop is back online"]


def test_short_dropout_is_not_mentioned(running):
    service, _ = running
    service.fail = requests.ConnectionError()
    time.sleep(0.1)
    service.fail = None
    time.sleep(0.2)
    assert service.alerts == []


def test_ntfy_schedule_and_replace_requests():
    web = FakeWeb()
    ntfy = Ntfy(web.url, "t1", "secret")
    ntfy.schedule(Alert("Laptop went silent", "x"), "silence-1", 300, 3)
    ntfy.send(Alert("Be Right Back is off", "x", replaces="silence-1"), 3)
    (_, path, headers, _), (_, path2, headers2, _) = web.requests
    assert path == "/t1" and headers["X-Sequence-ID"] == "silence-1" and headers["In"] == "300s"
    assert path2 == "/t1" and headers2["X-Sequence-ID"] == "silence-1" and "In" not in headers2
    assert headers["Authorization"] == headers2["Authorization"] == "Bearer secret"
    web.close()


def test_phone_link_passes_presses_to_whoever_is_in_charge():
    service, first, second = FakeService(), [], []
    link = PhoneLink(service)
    link.handler = first.append
    service.commands.put("a")
    time.sleep(0.1)
    link.handler = second.append
    service.commands.put("b")
    time.sleep(0.1)
    link.close()
    assert (first, second) == (["a"], ["b"]) and threading.active_count() < 10
