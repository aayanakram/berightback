"""The desktop shortcut and "Start with Windows". The installer makes its own desktop shortcut, so
that part is for people who run the app from its source folder."""
from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

log = logging.getLogger(__name__)

NAME = "Be Right Back"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
ROOT = Path(__file__).resolve().parent.parent
OLD_DESKTOP = ("Arm laptop guard.lnk", "Laptop guard standby.lnk")  # made by versions before 2.0
OLD_STARTUP = "Laptop guard standby.lnk"

# Values come in through the environment, so no path needs quoting inside the script.
SCRIPT = """
$ErrorActionPreference = 'Stop'
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($env:GUARD_LINK)
$link.TargetPath = $env:GUARD_TARGET
$link.Arguments = $env:GUARD_ARGUMENTS
$link.WorkingDirectory = $env:GUARD_FOLDER
$link.IconLocation = $env:GUARD_ICON
$link.Save()
"""


def available() -> bool:
    return sys.platform == "win32"


def installed() -> bool:
    return bool(getattr(sys, "frozen", False))


def command() -> list[str]:
    """What starts the app without a console window."""
    if installed():
        return [sys.executable]
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")
    return [str(windowless if windowless.exists() else python), str(ROOT / "BeRightBack.pyw")]


def desktop() -> Path:
    import winreg
    key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
        return Path(os.path.expandvars(winreg.QueryValueEx(handle, "Desktop")[0]))


def add_to_desktop(folder: Path | None = None) -> bool:
    folder = folder or desktop()
    target, *rest = command()
    environment = {**os.environ, "GUARD_LINK": str(folder / f"{NAME}.lnk"), "GUARD_TARGET": target,
                   "GUARD_ARGUMENTS": subprocess.list2cmdline(rest), "GUARD_FOLDER": str(ROOT),
                   "GUARD_ICON": str(Path(__file__).with_name("icon.ico"))}
    result = subprocess.run(["powershell", "-NoProfile", "-Command", SCRIPT],
                            env=environment, capture_output=True, text=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        log.error("Could not create the shortcut: %s", result.stderr.strip())
    return result.returncode == 0


def starts_with_windows() -> bool:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as handle:
            winreg.QueryValueEx(handle, NAME)
        return True
    except OSError:
        return False


def set_startup(on: bool) -> None:
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as handle:
        if on:
            line = subprocess.list2cmdline([*command(), "--hidden"])
            winreg.SetValueEx(handle, NAME, 0, winreg.REG_SZ, line)
        else:
            try:
                winreg.DeleteValue(handle, NAME)
            except FileNotFoundError:
                pass
    log.info("Start with Windows: %s", "on" if on else "off")


def replace_old_ones() -> None:
    """Versions before 2.0 left shortcuts that open a console window. Swaps them for the new kind."""
    if not available() or installed():
        return
    try:
        startup = (Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup"
                   / OLD_STARTUP)
        if startup.exists():
            set_startup(True)
            startup.unlink()
        folder = desktop()
        old = [folder / name for name in OLD_DESKTOP if (folder / name).exists()]
        if old and add_to_desktop(folder):
            for link in old:
                link.unlink()
            log.info("Replaced the old desktop shortcuts")
    except OSError:
        log.exception("Could not replace the old shortcuts")
