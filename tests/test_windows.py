"""Checks the lid and sleep logic. On other systems the Windows libraries are stand-ins."""
import ctypes
import importlib
import sys
from unittest.mock import MagicMock

import pytest


@pytest.fixture
def windows(monkeypatch):
    if sys.platform != "win32":
        monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: MagicMock(), raising=False)
        monkeypatch.setattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, raising=False)
        monkeypatch.setitem(sys.modules, "winsound", MagicMock())
        sys.modules.pop("laptop_guard.system.windows", None)
    yield importlib.import_module("laptop_guard.system.windows")
    if sys.platform != "win32":
        sys.modules.pop("laptop_guard.system.windows", None)


def test_lid_and_sleep_events(windows):
    system, events = windows.WindowsSystem(), []
    system._callback = events.append

    def lid(is_open, guid=windows.GUID_LIDSWITCH_STATE_CHANGE):
        setting = windows.POWERBROADCAST_SETTING()
        setting.PowerSetting[:] = guid.bytes_le
        setting.Data[0] = is_open
        # Goes through the real C callback, exactly as Windows would call it.
        address = ctypes.addressof(setting)
        assert system._native_callback(None, windows.PBT_POWERSETTINGCHANGE, address) == 0

    lid(1)                      # the state Windows reports on subscribing
    assert events == []
    lid(0)
    lid(0)
    assert events == ["lid"]
    lid(1)
    assert events == ["lid"]
    lid(0, windows.uuid.UUID(int=7))  # some other setting
    system._native_callback(None, windows.PBT_APMSUSPEND, None)
    system._native_callback(None, windows.PBT_APMRESUMEAUTOMATIC, None)
    assert events == ["lid", "sleep", "resume"]


def test_a_failing_callback_does_not_reach_windows(windows):
    system = windows.WindowsSystem()
    system._callback = MagicMock(side_effect=RuntimeError)
    assert system._native_callback(None, windows.PBT_APMSUSPEND, None) == 0


def test_usb_list(windows, monkeypatch):
    first = r"\\?\USB#VID_0781&PID_5581#1#{a5dcbf10}"
    names = first + "\0" + first.replace("0781", "046d") + "\0\0"
    api = MagicMock()

    def size(length, *_):
        length._obj.value = len(names)
        return 0

    def fill(_guid, _device, buffer, length, _flags):
        assert length == len(names)
        buffer[:] = names
        return 0

    api.CM_Get_Device_Interface_List_SizeW.side_effect = size
    api.CM_Get_Device_Interface_ListW.side_effect = fill
    monkeypatch.setattr(windows, "cfgmgr32", api)
    devices = windows.WindowsSystem().usb_devices()
    assert len(devices) == 2 and first in devices
    api.CM_Get_Device_Interface_ListW.side_effect = lambda *_: windows.CR_BUFFER_SMALL
    assert windows.WindowsSystem().usb_devices() is None


def test_paired_phones(windows, monkeypatch):
    devices = [(0x7A020C, 0x0123456789AB, "iPhone"), (0x240404, 1, "Headphones")]
    api = MagicMock()

    def fill(pointer):
        if not devices:
            return 0
        info = pointer._obj
        info.ulClassofDevice, info.Address, info.szName = devices.pop(0)
        return 1

    api.BluetoothFindFirstDevice.side_effect = lambda _search, device: fill(device)
    api.BluetoothFindNextDevice.side_effect = lambda _handle, device: fill(device)
    monkeypatch.setattr(windows, "bluetooth", api)
    assert windows.WindowsSystem().paired_phones() == {"01:23:45:67:89:AB": "iPhone"}
    assert windows.WindowsSystem().paired_phones() == {}
    if ctypes.sizeof(ctypes.c_wchar) == 2:
        assert ctypes.sizeof(windows.BLUETOOTH_DEVICE_INFO) == 560
