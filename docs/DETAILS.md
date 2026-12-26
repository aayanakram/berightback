# Be Right Back in detail

The [README](../README.md) covers normal use. This page is for tuning, limits and development.

The settings are in `config.yaml`: in `%LOCALAPPDATA%\Be Right Back` with the installer, or in the
main folder when you run from source. The app's Settings page opens it.

## Arm when your phone leaves

The app can arm by itself when your phone goes out of Bluetooth range.

1. Pair the phone with Windows: Settings > Bluetooth & devices > Add device.
2. In Settings, switch on "Arm when my phone leaves". Hold the phone close.

It arms once the phone has given no answer for `arm.away_seconds` and nobody has used the laptop in
that time. The usual countdown follows, and touching the laptop during it cancels. Your phone gets the
usual message with a Disarm button.

- Bluetooth often reaches 10 metres or more, so it does not arm while you are just a few tables away.
- It never disarms by itself, because a phone in range does not prove that you are at the laptop.
- After you disarm, it arms again only once the phone has been in range and left again.
- Turning Bluetooth off on the phone counts as leaving. If the laptop's own Bluetooth stops working,
  you get a message, because then it cannot tell.

## Tune the "looking" trigger

A face turned to the laptop for `look_seconds` is a look. You get one alert when looks add up to
`stay_seconds`, and then no more until nobody has looked for `visit_gap_seconds`. If the looking goes
on, you get a reminder every `repeat_seconds`. Shorter looks are only written to the log. No faces are
remembered, so someone new who looks within the gap does not cause a second alert; touching or moving
the laptop always does. The camera view shows how much looking has added up.

In Settings, open "See what the camera detects". Change the `detection` values in `config.yaml`, and press R in the window.

- Someone passing by triggers it: raise `look_seconds`, or lower `max_yaw_deg`.
- People too far away trigger it: raise `min_face_width` to a little above the width shown on them.
- A real look is missed: lower `min_face_width`, or raise the angles.
- Looking at the screen shows a pitch far from 0: put the opposite number in `pitch_offset_deg`.

Yaw is left and right, pitch is up and down (positive means looking down). Both are measured
relative to the camera, so 0 and 0 mean "facing the laptop" anywhere in the picture.

## Carry-off detection

The guard remembers the background it sees and alerts when the whole view shifts. People moving in
front of the camera do not count. If a bumped table alerts you, raise `motion.min_shift`; if a move
is missed, lower it. The camera view shows the state as "laptop: still" or "laptop: MOVED".

- It needs some detail in view. Arming warns you if the view is too plain or dark.
- Turn off Automatic framing in Windows Studio Effects (Settings > Bluetooth & devices > Cameras),
  because it shifts the picture by itself.

## USB devices

You get an alert when a USB device is plugged in or removed. The change must last about a second, so
a device that is gone again at once is missed. Bluetooth devices do not count.

## Silence alarm (ntfy only)

While armed, the laptop keeps a "Laptop went silent" alert waiting on the ntfy server and postpones
it every 2 minutes. If the laptop is shut, asleep, switched off or offline, the alert reaches your
phone 5 minutes after the last sign of life. Longer Wi-Fi drops cause a false alert.

ntfy.sh allows 250 messages a day for each internet address, which is about 8 hours of guarding.
Everyone on a shared network counts together. For a limit of your own, create a free account on
ntfy.sh, make an access token there, and put it in `alerts.ntfy.access_token` in `config.yaml`.

## Sleep and the lid

A sleeping laptop cannot watch or send anything.

- **Idle sleep:** the guard asks Windows to stay awake. On battery, laptops with Modern Standby may
  ignore this 5 minutes after their sleep timeout. Before guarding on battery, set
  Settings > System > Power > Screen, sleep & hibernate timeouts to Never for battery.
- **Dark lock screen:** Windows turns the display off after 60 seconds on the lock screen, and some
  laptops then sleep. If the app reports that the camera gave no picture while you were away, raise that limit to an hour in an
  administrator PowerShell:

      powercfg /setacvalueindex SCHEME_CURRENT SUB_VIDEO VIDEOCONLOCK 3600
      powercfg /setdcvalueindex SCHEME_CURRENT SUB_VIDEO VIDEOCONLOCK 3600
      powercfg /setactive SCHEME_CURRENT

- **Lid:** closing it normally sends Windows to sleep, and no program can prevent that. The guard
  sends a text alert in the last moment, which may not always get out. To keep guarding with the lid
  closed, set "When I close the lid" to "Do nothing" in Control Panel > Power Options. Change it
  back before you put the laptop in a bag, because it will not sleep there and can overheat.

## Limits

- Without a network, alerts wait and are retried for 30 minutes. Only the silence alarm still reaches
  you.
- The alarm uses the current Windows volume. Unmute before arming if you switch it on.

## Why these versions

MediaPipe releases after 0.10.21 send usage metrics to Google with no way to turn that off
(<https://github.com/google-ai-edge/mediapipe/issues/6291>). Version 0.10.21 needs Python 3.12 or
older. It is used through its Face Detector and Face Landmarker interfaces; the latter is the current
form of Face Mesh.

## Run from source

Windows, with Python 3.12, in PowerShell in the main folder:

    py -3.12 -m venv .venv
    .venv\Scripts\python -m pip install -r requirements.txt
    .venv\Scripts\pythonw BeRightBack.pyw

Commands for tuning and troubleshooting, after `.venv\Scripts\python -m laptop_guard`:

| Command | What it does |
|---|---|
| (none) | Opens the app. `--hidden` starts it with only the tray icon. |
| `arm` | Opens the app and arms. |
| `test` | Camera window with face boxes, angles and trigger state. R reloads `config.yaml`, Q quits. |
| `check` | Checks the camera, sensors and phone. `--lock` also tests the camera behind the lock screen. |
| `selftest` | Checks that no part of the app is missing. |
| `cleanup` | Deletes old pictures and clips. |

Only one copy runs at a time. A second start brings the first to the front, or arms it.

## Ubuntu 24.04

The code is there (`laptop_guard/system/linux.py`), but it has not been tried on a real Ubuntu laptop.
Install `python3-tk python3.12-venv libegl1 libgles2 alsa-utils` first, then run from source with
`.venv/bin/python BeRightBack.pyw`. The keyboard shortcut does not work under Wayland.

## Development

Tests: `python -m pip install pytest`, then `python -m pytest` (on Linux without a screen:
`xvfb-run python -m pytest`).

GitHub Actions tests every push on Windows, builds `BeRightBackSetup.exe`, installs it and starts it.
The installer is attached to each run. Pushing a tag such as `v2.1.1` prepares a draft release; set the
same number in `laptop_guard/__init__.py` first.

| File | Job |
|---|---|
| `ui/app.py`, `ui/home.py` | The window, and its main page |
| `ui/setup.py`, `ui/preview.py`, `ui/settings.py` | First start, camera search, settings |
| `station.py` | Standby, arming, PIN; everything between the window and the guard |
| `guard.py` | Combines all sensors into triggers, alerts and recordings |
| `camera.py`, `vision.py`, `looking.py`, `motion.py` | Reads the webcam; finds faces; decides who is looking; notices movement |
| `notify/`, `watchdog.py` | ntfy and Telegram; the silence alarm |
| `leaving.py` | Arms when the phone leaves Bluetooth range |
| `tray.py`, `shortcuts.py`, `instance.py` | Tray icon; shortcuts and Windows start; one copy at a time |
| `system/` | Windows and Linux specifics |
| `packaging/` | PyInstaller and Inno Setup files for the installer |
