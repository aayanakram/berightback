import os
import subprocess
import sys

import pytest

from conftest import ROOT
from laptop_guard.instance import Request, claim
from laptop_guard.tray import Tray, draw


@pytest.fixture
def pystray(monkeypatch):
    monkeypatch.setenv("PYSTRAY_BACKEND", "dummy")
    for name in [n for n in sys.modules if n.startswith("pystray")]:
        monkeypatch.delitem(sys.modules, name)
    import pystray
    return pystray


def labels(tray):
    return [item.text for item in tray._icon.menu]


def test_menu_offers_only_to_open_while_armed(pystray):
    pressed = []
    tray = Tray(*(lambda name=name: pressed.append(name) for name in ("open", "arm", "quit")))
    assert labels(tray) == ["Be Right Back: off", "Open", "Arm", "Quit"]
    for item in list(tray._icon.menu)[1:]:
        item(tray._icon)
    assert pressed == ["open", "arm", "quit"]
    for state in ("arming", "armed"):
        tray.set(state)
        assert labels(tray) == [f"Be Right Back: {state}", "Open"]
    tray.close()


def test_missing_library_does_not_stop_the_guard(monkeypatch):
    monkeypatch.setitem(sys.modules, "pystray", None)
    tray = Tray(print, print, print)
    tray.set("armed")
    tray.notify("hello")
    assert not tray.running
    tray.close()


def test_every_state_looks_different():
    assert len({draw(state).tobytes() for state in ("off", "arming", "armed")}) == 3


def test_only_one_guard_at_a_time(tmp_path):
    path = tmp_path / "logs" / "running.lock"
    code = ("import sys; from pathlib import Path; from laptop_guard.instance import claim; "
            "sys.exit(0 if claim(Path(sys.argv[1])) else 7)")

    def other():
        return subprocess.run([sys.executable, "-c", code, str(path)], cwd=ROOT,
                              env=os.environ).returncode

    with claim(path):
        assert other() == 7
    assert other() == 0


def test_a_request_is_taken_once(tmp_path):
    request = Request(tmp_path, "arm")
    assert not request.take()
    request.make()
    assert Request(tmp_path, "arm").take() and not request.take()
    Request(tmp_path, "show").make()
    assert not request.take()
