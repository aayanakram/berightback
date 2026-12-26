"""Clicks through the real window. Skipped where there is no screen (use xvfb-run on Linux)."""
import gc
import sys
import time
import tkinter

import customtkinter as ctk
import cv2
import numpy as np
import pytest
from conftest import ROOT
from fakes import FakeService, FakeSystem

import laptop_guard.station as station_module
import laptop_guard.ui.setup as pages
from laptop_guard.config import create_if_missing, load_config, save_value
from laptop_guard.pin import hash_pin, verify_pin
from laptop_guard.ui import app as app_module
from laptop_guard.ui.home import Home, hotkey_name
from laptop_guard.ui.settings import Settings
from laptop_guard.ui.setup import CameraStep, PhoneStep, PinStep, Ready


class FakeTray:
    running = True

    def __init__(self, *_):
        self.states, self.notes = [], []

    def set(self, state):
        self.states.append(state)

    def notify(self, message):
        self.notes.append(message)

    def close(self):
        pass


class Driver:
    def __init__(self, path, **more):
        self.app = app_module.App(path, make_tray=FakeTray, **more)

    @property
    def page(self):
        return self.app.page

    def until(self, condition, seconds=30):
        end = time.monotonic() + seconds
        while not condition():
            assert time.monotonic() < end, f"{self.page} {self.app.status}"
            self.app.step()
            self.app.window.update()
            time.sleep(0.01)

    def find(self, words, root=None):
        for child in (root or self.page).winfo_children():
            if isinstance(child, ctk.CTkButton) and child.cget("text") == words:
                return child
            if found := self.find(words, child):
                return found
        return None

    def click(self, words):
        found = self.find(words)
        assert found is not None and found.cget("state") != "disabled", words
        found.invoke()


@pytest.fixture(scope="module")
def screen():
    try:
        ctk.CTk().destroy()
    except tkinter.TclError as error:
        if sys.platform == "win32":
            raise  # Windows always has one, so a skip would hide a real problem
        pytest.skip(f"no screen: {error}")


def open_app(path, **more):
    """Windows now and then cannot read Tk's own start-up file when one process opens many windows
    in a row, as these tests do. The app opens only one. Any other error counts."""
    for attempt in range(3):
        try:
            return Driver(path, **more)
        except tkinter.TclError as error:
            if "init.tcl" not in str(error) or attempt == 2:
                raise
            time.sleep(0.5)


@pytest.fixture
def drive(screen, tmp_path, monkeypatch):
    service, system, drivers = FakeService(), FakeSystem(), []
    path = tmp_path / "config.yaml"
    create_if_missing(path)
    save_value(path, "arm.hotkey", "")
    save_value(path, "camera.source", str(tmp_path / "face.avi"))
    monkeypatch.setattr(station_module, "make_service",
                        lambda cfg: None if cfg.alerts.service == "none" else service)
    monkeypatch.setattr(station_module, "get_system", lambda: system)
    monkeypatch.setattr(pages, "Ntfy", lambda *_: service)
    monkeypatch.setattr(app_module.shortcuts, "replace_old_ones", lambda: None)
    monkeypatch.setattr(app_module.shortcuts, "available", lambda: False)

    def start(ready=False, **more):
        if ready:
            save_value(path, "arm.pin_hash", hash_pin("2468"))
            save_value(path, "alerts.ntfy.topic", "guard-old")
        driver = open_app(path, **more)
        driver.service, driver.system, driver.path = service, system, path
        drivers.append(driver)
        return driver

    yield start
    for driver in drivers:
        if not driver.app._closed:
            if driver.app.status.state == "armed":
                driver.app.station._guard.disarm("test")
            driver.until(lambda: driver.app.status.state == "off")
            driver.app.quit()
    gc.enable()


def film(path):
    """A video with a face and some noise, like a real camera."""
    face = cv2.resize(cv2.imread(str(ROOT / "tests" / "face.png")), (400, 400))
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 15, (640, 480))
    noise = np.random.default_rng(1)
    for _ in range(30):
        frame = np.full((480, 640, 3), 90, np.uint8)
        frame[40:440, 120:520] = face
        frame = np.clip(frame.astype(int) + noise.integers(-6, 7, frame.shape), 0, 255)
        writer.write(frame.astype(np.uint8))
    writer.release()


def test_from_the_first_start_to_an_armed_laptop_and_back(drive, tmp_path):
    film(tmp_path / "face.avi")
    d = drive()
    assert d.app.station is None
    d.click("Set up")
    assert isinstance(d.page, CameraStep) and d.page.next.cget("state") == "disabled"
    d.until(lambda: "Your face is found" in d.page.message.cget("text"))
    d.click("Next")

    assert isinstance(d.page, PinStep)
    first, second = d.page.entries
    first.insert(0, "2468")
    second.insert(0, "9")
    d.page._typed()
    assert "different" in d.page.message.cget("text") and d.page.next.cget("state") == "disabled"
    second.delete(0, "end")
    second.insert(0, "2468")
    d.page._typed()
    d.click("Next")

    assert isinstance(d.page, PhoneStep)
    topic = d.page.topic
    d.click("Send test message")
    d.until(lambda: d.service.alerts and d.find("Send again"))
    assert d.page.next.cget("state") == "disabled"
    d.service.commands.put(d.service.alerts[0].buttons[0][1])
    d.until(lambda: d.page.next.cget("state") == "normal")
    d.click("Next")
    assert isinstance(d.page, Ready)
    d.click("Finish")
    cfg = load_config(d.path)
    assert verify_pin("2468", cfg.arm.pin_hash) and cfg.alerts.ntfy.topic == topic

    d.click("Arm")
    d.until(lambda: d.app.status.state == "armed")
    assert d.system.locked and d.find("Arm") is None and d.find("Settings") is None
    d.app._close_pressed()
    d.app.quit()
    assert d.app.window.winfo_exists() and d.app.status.state == "armed"
    # Runs in the guard's own thread, so it proves that the window does not hold that thread up.
    d.until(lambda: any(alert.jpeg for alert in d.service.alerts))
    for digit in "2468":
        d.click(digit)
    d.click("OK")
    d.until(lambda: d.app.status.state == "off" and d.find("Open pictures"))
    assert d.app.tray.states == ["arming", "armed", "off"]


def test_an_existing_user_goes_straight_to_the_main_page(drive):
    d = drive(ready=True)
    assert isinstance(d.page, Home) and d.app.station
    d.app._close_pressed()
    assert d.app.window.state() == "withdrawn" and len(d.app.tray.notes) == 1
    app_module.Request(d.path.parent / "logs", "show").path.parent.mkdir(exist_ok=True)
    app_module.Request(d.path.parent / "logs", "show").make()
    d.app.step()
    assert d.app.window.state() == "normal"


def test_hidden_start_opens_no_window(drive):
    assert drive(ready=True, hidden=True).app.window.state() == "withdrawn"


def test_settings_are_saved(drive):
    d = drive(ready=True)
    save_value(d.path, "arm.countdown_seconds", 7)
    d.click("Settings")
    assert isinstance(d.page, Settings)
    menus, switches = [], []

    def collect(root):
        for child in root.winfo_children():
            menus.extend([child] if isinstance(child, ctk.CTkOptionMenu) else [])
            switches.extend([child] if isinstance(child, ctk.CTkSwitch) else [])
            collect(child)

    collect(d.page)
    assert menus[0].get() == "Custom (7)"
    for menu in menus:
        menu._command(menu.cget("values")[0])
    for switch in switches:
        if switch is not d.page.leaving:
            switch.toggle()
    cfg = load_config(d.path)
    assert cfg.arm.countdown_seconds == 3 and cfg.detection.stay_seconds == 2
    assert cfg.alarm.enabled and not cfg.alerts.send_snapshot
    assert not (cfg.triggers.looking or cfg.triggers.lid or cfg.triggers.sleep or cfg.triggers.usb)
    assert cfg.triggers.camera_lost and cfg.triggers.wrong_pin


def test_a_new_phone_replaces_the_old_one_only_after_it_answered(drive):
    d = drive(ready=True)
    d.app.connect_phone()
    assert d.app.station is None and load_config(d.path).alerts.ntfy.topic == "guard-old"
    d.click("Back")
    assert d.app.station and load_config(d.path).alerts.ntfy.topic == "guard-old"


def test_a_failed_test_message_is_explained(drive):
    d = drive(ready=True)
    d.app.connect_phone()
    d.service.fail = OSError("offline")
    d.click("Send test message")
    d.until(lambda: "could not be sent" in d.page.message.cget("text"))
    assert d.page.next.cget("state") == "disabled"


def test_arming_from_elsewhere_brings_back_the_main_page(drive, tmp_path):
    d = drive(ready=True)  # there is no camera, so the arming fails
    save_value(d.path, "camera.source", str(tmp_path / "missing.avi"))
    d.click("Settings")
    d.app.station.arm()
    d.until(lambda: isinstance(d.page, Home) and d.app.status.step == "Starting the camera", 5)
    d.app.cancel()
    d.until(lambda: d.app.status.state == "off", 3)  # it does not wait for the camera
    assert not d.app.status.problem


def test_topics_are_easy_to_type_and_never_repeat():
    topics = {pages.new_topic() for _ in range(200)}
    assert len(topics) == 200
    assert all(len(topic) == 18 and not set(topic[4:]) & set("ilo01") for topic in topics)


def test_hotkey_name():
    assert hotkey_name("<ctrl>+<alt>+g") == "Ctrl+Alt+G"


@pytest.mark.parametrize("area, scaling", [
    ((0, 0, 1024, 728), 1), ((0, 0, 1366, 728), 1), ((0, 0, 1920, 1032), 1.25),
    ((0, 0, 1920, 1020), 1.5), ((0, 0, 1920, 1008), 1.75), ((0, 0, 1366, 708), 1.25),
    ((0, 0, 1280, 680), 1), ((72, 0, 1366, 600), 1), ((0, 48, 1920, 1080), 1.5)])
def test_the_whole_window_is_visible_on_every_screen(area, scaling):
    x, y, shrink = app_module.placement(area, scaling)
    width = app_module.WIDTH * scaling * shrink
    height = (app_module.HEIGHT + app_module.TITLE_BAR) * scaling * shrink
    assert area[0] <= x and x + width <= area[2] + 1
    assert area[1] <= y and y + height <= area[3] + 1
    assert 0.8 < shrink <= 1


def test_a_normal_screen_does_not_make_the_window_smaller():
    assert app_module.placement((0, 0, 1024, 728), 1)[2] == 1
    assert app_module.placement((0, 0, 1920, 1020), 1.5)[2] == 1
