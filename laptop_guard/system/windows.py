from __future__ import annotations

import ctypes
import logging
import uuid
import winsound
from ctypes import wintypes

from .base import System

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
powrprof = ctypes.WinDLL("powrprof")
cfgmgr32 = ctypes.WinDLL("cfgmgr32")
bluetooth = ctypes.WinDLL("bthprops.cpl")

ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x1, 0x2
DEVICE_NOTIFY_CALLBACK = 2
PBT_APMSUSPEND, PBT_APMRESUMEAUTOMATIC, PBT_POWERSETTINGCHANGE = 0x4, 0x12, 0x8013
GUID_DEVINTERFACE_USB_DEVICE = uuid.UUID("a5dcbf10-6530-11d2-901f-00c04fb951ed")
MAJOR_CLASS_PHONE = 2
CR_SUCCESS, CR_BUFFER_SMALL = 0x0, 0x1A
CM_GET_DEVICE_INTERFACE_LIST_PRESENT = 0
GUID_LIDSWITCH_STATE_CHANGE = uuid.UUID("ba3e0f4d-b817-4094-a2d1-d56379e6a0f3")


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


class POWERBROADCAST_SETTING(ctypes.Structure):
    _fields_ = [("PowerSetting", ctypes.c_ubyte * 16), ("DataLength", wintypes.DWORD),
                ("Data", ctypes.c_ubyte * 4)]


class BLUETOOTH_DEVICE_SEARCH_PARAMS(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("fReturnAuthenticated", wintypes.BOOL),
                ("fReturnRemembered", wintypes.BOOL), ("fReturnUnknown", wintypes.BOOL),
                ("fReturnConnected", wintypes.BOOL), ("fIssueInquiry", wintypes.BOOL),
                ("cTimeoutMultiplier", ctypes.c_ubyte), ("hRadio", wintypes.HANDLE)]


class BLUETOOTH_DEVICE_INFO(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("Address", ctypes.c_ulonglong),
                ("ulClassofDevice", wintypes.ULONG), ("fConnected", wintypes.BOOL),
                ("fRemembered", wintypes.BOOL), ("fAuthenticated", wintypes.BOOL),
                ("stLastSeen", wintypes.WORD * 8), ("stLastUsed", wintypes.WORD * 8),
                ("szName", wintypes.WCHAR * 248)]


NotifyCallback = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG,
                                    ctypes.c_void_p)


class DEVICE_NOTIFY_SUBSCRIBE_PARAMETERS(ctypes.Structure):
    _fields_ = [("Callback", NotifyCallback), ("Context", ctypes.c_void_p)]


bluetooth.BluetoothFindFirstDevice.argtypes = [
    ctypes.POINTER(BLUETOOTH_DEVICE_SEARCH_PARAMS), ctypes.POINTER(BLUETOOTH_DEVICE_INFO)]
bluetooth.BluetoothFindFirstDevice.restype = wintypes.HANDLE
bluetooth.BluetoothFindNextDevice.argtypes = [
    wintypes.HANDLE, ctypes.POINTER(BLUETOOTH_DEVICE_INFO)]
bluetooth.BluetoothFindNextDevice.restype = wintypes.BOOL
bluetooth.BluetoothFindDeviceClose.argtypes = [wintypes.HANDLE]
user32.LockWorkStation.restype = wintypes.BOOL
user32.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
user32.GetLastInputInfo.restype = wintypes.BOOL
kernel32.SetThreadExecutionState.argtypes = [wintypes.DWORD]
kernel32.SetThreadExecutionState.restype = wintypes.DWORD
powrprof.PowerSettingRegisterNotification.argtypes = [
    ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
powrprof.PowerSettingRegisterNotification.restype = wintypes.DWORD
powrprof.PowerSettingUnregisterNotification.argtypes = [ctypes.c_void_p]
powrprof.PowerRegisterSuspendResumeNotification.argtypes = [
    wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
powrprof.PowerRegisterSuspendResumeNotification.restype = wintypes.DWORD
powrprof.PowerUnregisterSuspendResumeNotification.argtypes = [ctypes.c_void_p]
cfgmgr32.CM_Get_Device_Interface_List_SizeW.argtypes = [
    ctypes.POINTER(wintypes.ULONG), ctypes.c_void_p, wintypes.LPCWSTR, wintypes.ULONG]
cfgmgr32.CM_Get_Device_Interface_List_SizeW.restype = wintypes.DWORD
cfgmgr32.CM_Get_Device_Interface_ListW.argtypes = [
    ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.ULONG, wintypes.ULONG]
cfgmgr32.CM_Get_Device_Interface_ListW.restype = wintypes.DWORD


class WindowsSystem(System):
    def __init__(self):
        self._callback = None
        self._lid_open: bool | None = None
        self._lid_handle = ctypes.c_void_p()
        self._sleep_handle = ctypes.c_void_p()
        # Windows keeps pointers to these, so they must live as long as the subscriptions.
        self._native_callback = NotifyCallback(self._on_power)
        self._params = DEVICE_NOTIFY_SUBSCRIBE_PARAMETERS(self._native_callback, None)
        self._lid_guid = (ctypes.c_ubyte * 16)(*GUID_LIDSWITCH_STATE_CHANGE.bytes_le)

    def lock(self) -> bool:
        return bool(user32.LockWorkStation())

    def last_input(self) -> float | None:
        # This counter covers the whole Windows session. Keyboard hooks would not do, because
        # they receive nothing from the lock screen.
        info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
        return info.dwTime / 1000 if user32.GetLastInputInfo(ctypes.byref(info)) else None

    def usb_devices(self) -> frozenset[str] | None:
        guid = (ctypes.c_ubyte * 16)(*GUID_DEVINTERFACE_USB_DEVICE.bytes_le)
        size = wintypes.ULONG()
        for _ in range(3):  # The list can grow between the two calls.
            if cfgmgr32.CM_Get_Device_Interface_List_SizeW(
                    ctypes.byref(size), guid, None, CM_GET_DEVICE_INTERFACE_LIST_PRESENT):
                return None
            names = ctypes.create_unicode_buffer(max(size.value, 1))
            result = cfgmgr32.CM_Get_Device_Interface_ListW(
                guid, None, names, len(names), CM_GET_DEVICE_INTERFACE_LIST_PRESENT)
            if result == CR_SUCCESS:
                return frozenset(name for name in names[:].split("\0") if name)
            if result != CR_BUFFER_SMALL:
                return None
        return None

    def paired_phones(self) -> dict[str, str] | None:
        search = BLUETOOTH_DEVICE_SEARCH_PARAMS(
            dwSize=ctypes.sizeof(BLUETOOTH_DEVICE_SEARCH_PARAMS), fReturnAuthenticated=True)
        device = BLUETOOTH_DEVICE_INFO(dwSize=ctypes.sizeof(BLUETOOTH_DEVICE_INFO))
        phones = {}
        handle = bluetooth.BluetoothFindFirstDevice(ctypes.byref(search), ctypes.byref(device))
        more = bool(handle)
        while more:
            if device.ulClassofDevice >> 8 & 0x1F == MAJOR_CLASS_PHONE:
                digits = f"{device.Address:012X}"
                address = ":".join(digits[i:i + 2] for i in range(0, 12, 2))
                phones[address] = device.szName
            more = bluetooth.BluetoothFindNextDevice(handle, ctypes.byref(device))
        if handle:
            bluetooth.BluetoothFindDeviceClose(handle)
        return phones

    def start_power_events(self, callback) -> None:
        self._callback, self._lid_open = callback, None
        error = powrprof.PowerSettingRegisterNotification(
            self._lid_guid, DEVICE_NOTIFY_CALLBACK, ctypes.addressof(self._params),
            ctypes.byref(self._lid_handle))
        if error:
            log.warning("Lid events are unavailable (error %d)", error)
        error = powrprof.PowerRegisterSuspendResumeNotification(
            DEVICE_NOTIFY_CALLBACK, ctypes.addressof(self._params),
            ctypes.byref(self._sleep_handle))
        if error:
            log.warning("Sleep events are unavailable (error %d)", error)

    def stop_power_events(self) -> None:
        self._callback = None
        if self._lid_handle:
            powrprof.PowerSettingUnregisterNotification(self._lid_handle)
            self._lid_handle = ctypes.c_void_p()
        if self._sleep_handle:
            powrprof.PowerUnregisterSuspendResumeNotification(self._sleep_handle)
            self._sleep_handle = ctypes.c_void_p()

    def _on_power(self, _context, event, setting) -> int:
        try:
            callback = self._callback
            if callback is None:
                return 0
            if event == PBT_POWERSETTINGCHANGE and setting:
                data = ctypes.cast(setting, ctypes.POINTER(POWERBROADCAST_SETTING)).contents
                if bytes(data.PowerSetting) == GUID_LIDSWITCH_STATE_CHANGE.bytes_le:
                    is_open = data.Data[0] != 0
                    # Windows reports the current state once on subscribing; that is no event.
                    was_open, self._lid_open = self._lid_open, is_open
                    if was_open and not is_open:
                        callback("lid")
            elif event == PBT_APMSUSPEND:
                callback("sleep")
            elif event == PBT_APMRESUMEAUTOMATIC:
                callback("resume")
        except Exception:
            log.exception("Power event failed")
        return 0

    def keep_awake(self, on: bool) -> None:
        # The display flag matters: laptops with Modern Standby sleep once the display is off.
        flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED if on else 0)
        if not kernel32.SetThreadExecutionState(flags):
            log.warning("Windows refused the request to stay awake")

    def play_loop(self, wav) -> None:
        winsound.PlaySound(str(wav), winsound.SND_FILENAME | winsound.SND_ASYNC
                           | winsound.SND_LOOP | winsound.SND_NODEFAULT)

    def stop_sound(self) -> None:
        winsound.PlaySound(None, 0)
