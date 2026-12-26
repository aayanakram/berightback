import threading
import time

import pytest
import requests
from fakes import FakeService, FakeWeb

from laptop_guard.config import Config, ConfigError
from laptop_guard.notify import Alert, Notifier, describe, make_service
from laptop_guard.notify.base import Rejected
from laptop_guard.notify.ntfy import Ntfy
from laptop_guard.notify.telegram import Telegram


@pytest.fixture
def web():
    server = FakeWeb()
    yield server
    server.close()


def wait_for(condition, seconds=3):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


def test_ntfy_sends_picture_text_and_disarm_button(web):
    Ntfy(web.url, "t1").send(Alert("Laptop alert", "Lid closed", b"JPEG", "abc"), 3)
    method, path, headers, body = web.requests[0]
    assert (method, path, body) == ("PUT", "/t1", b"JPEG")
    assert headers["Message"] == "Lid closed" and headers["Priority"] == "urgent"
    assert headers["Filename"] == "snapshot.jpg"
    assert headers["Actions"] == (f"http, Disarm, {web.url}/t1-control, method=POST, "
                                  "body=disarm abc, clear=true")


def test_ntfy_text_only(web):
    Ntfy(web.url, "t1").send(Alert("Laptop alert", "Lid closed", quiet=True), 3)
    _, _, headers, body = web.requests[0]
    assert body == b"Lid closed" and "Actions" not in headers and "Priority" not in headers


def test_ntfy_receives_commands(web):
    got, stop = [], threading.Event()
    threading.Thread(target=Ntfy(web.url, "t1").listen, args=(got.append, stop),
                     daemon=True).start()
    web.stream.put({"event": "open"})
    web.stream.put({"event": "message", "id": "1", "message": "disarm abc"})
    wait_for(lambda: got == ["disarm abc"])
    stop.set()


def test_telegram_sends_picture_with_button(web, monkeypatch):
    bot = Telegram("TOKEN", "42")
    bot.api = web.url
    bot.send(Alert("Laptop alert", "Lid closed", b"JPEG", "abc"), 3)
    _, path, _, body = web.requests[0]
    assert path == "/sendPhoto"
    assert b"JPEG" in body and b"Lid closed" in body and b"disarm abc" in body


def test_telegram_button_fits_the_64_byte_limit():
    from laptop_guard.guard import secrets
    assert len(f"disarm {secrets.token_hex(16)}") <= 64


def test_telegram_obeys_only_its_own_chat(web):
    def press(update_id, chat):
        return {"update_id": update_id, "callback_query": {
            "id": "q", "data": f"from {chat}", "message": {"chat": {"id": chat}}}}

    web.replies.append((200, {"result": [press(1, 666), press(2, 42)]}))
    bot, got, stop = Telegram("TOKEN", "42"), [], threading.Event()
    bot.api = web.url

    def on_message(text):
        got.append(text)
        stop.set()

    bot.listen(on_message, stop)
    assert got == ["from 42"]


def test_notifier_retries_until_the_network_is_back():
    service = FakeService()
    service.fail = requests.ConnectionError()
    notifier = Notifier(service, retry_delay=0.02)
    notifier.send(Alert("a", "b"))
    time.sleep(0.1)
    assert service.alerts == []
    service.fail = None
    wait_for(lambda: len(service.alerts) == 1)
    notifier.close()


def test_refused_picture_is_sent_again_as_text(web):
    web.replies.append((413, {}))
    notifier = Notifier(Ntfy(web.url, "t1"), retry_delay=0.02)
    notifier.send(Alert("Laptop alert", "Lid closed", b"JPEG"))
    wait_for(lambda: len(web.requests) == 2)
    assert web.requests[1][3] == b"Lid closed"
    notifier.close()


def test_urgent_alert_goes_out_while_the_queue_is_stuck():
    service = FakeService()
    service.fail = requests.ConnectionError()
    notifier = Notifier(service, retry_delay=5)
    notifier.send(Alert("stuck", ""))
    time.sleep(0.05)
    service.fail = None
    assert notifier.send_urgent(Alert("urgent", "")).wait(1)
    assert [a.title for a in service.alerts] == ["urgent"]
    notifier.close(0.1)


def test_closing_offline_does_not_hang():
    service = FakeService()
    service.fail = requests.ConnectionError()
    notifier = Notifier(service, retry_delay=30)
    notifier.send(Alert("a", "b"))
    time.sleep(0.05)
    started = time.monotonic()
    notifier.close()
    assert time.monotonic() - started < 2


def test_errors_do_not_reveal_the_bot_token():
    try:
        requests.get("http://127.0.0.1:1/botSECRET/x", timeout=1)
    except requests.RequestException as error:
        assert "SECRET" not in describe(error)
    assert "HTTP 401" in describe(Rejected("HTTP 401"))


def test_missing_credentials_are_reported():
    cfg = Config()
    with pytest.raises(ConfigError, match="no phone"):
        make_service(cfg)
    cfg.alerts.service = "telegram"
    with pytest.raises(ConfigError, match="bot_token"):
        make_service(cfg)
    cfg.alerts.service = "none"
    assert make_service(cfg) is None


def test_picture_button(web, monkeypatch):
    alert = Alert("Laptop alert", "Lid closed", token="abc", offer_picture=True)
    Ntfy(web.url, "t1").send(alert, 3)
    assert web.requests[0][2]["Actions"] == (
        f"http, Disarm, {web.url}/t1-control, method=POST, body=disarm abc, clear=true; "
        f"http, Picture now, {web.url}/t1-control, method=POST, body=picture abc")
    bot = Telegram("TOKEN", "42")
    bot.api = web.url
    bot.send(alert, 3)
    assert b"picture+abc" in web.requests[1][3] and b"disarm+abc" in web.requests[1][3]
