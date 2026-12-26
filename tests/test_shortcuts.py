import sys
import types
from pathlib import Path

import pytest

import laptop_guard.shortcuts as module


@pytest.fixture
def registry(monkeypatch, tmp_path):
    """Plays the Windows registry, with the desktop in tmp_path."""
    values = {"Desktop": str(tmp_path)}

    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

    def query(_key, name):
        if name not in values:
            raise FileNotFoundError
        return values[name], 1

    def delete(_key, name):
        if name not in values:
            raise FileNotFoundError
        del values[name]

    monkeypatch.setitem(sys.modules, "winreg", types.SimpleNamespace(
        HKEY_CURRENT_USER=0, REG_SZ=1, OpenKey=lambda *_: Key(), CreateKey=lambda *_: Key(),
        QueryValueEx=query, DeleteValue=delete,
        SetValueEx=lambda _key, name, _zero, _kind, value: values.update({name: value})))
    return values


@pytest.fixture
def powershell(monkeypatch):
    calls = []

    def run(command, env, **_):
        calls.append(env)
        Path(env["GUARD_LINK"]).touch()
        return module.subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(module.subprocess, "run", run)
    return calls


def test_start_with_windows_switches_on_and_off(registry):
    assert not module.starts_with_windows()
    module.set_startup(True)
    assert module.starts_with_windows()
    assert registry["Be Right Back"].endswith("BeRightBack.pyw --hidden")
    module.set_startup(False)
    module.set_startup(False)
    assert not module.starts_with_windows()


def test_paths_with_spaces_are_quoted(registry, monkeypatch):
    monkeypatch.setattr(module, "command", lambda: [r"C:\My Apps\Be Right Back.exe"])
    module.set_startup(True)
    assert registry["Be Right Back"] == r'"C:\My Apps\Be Right Back.exe" --hidden'


def test_old_shortcuts_are_replaced(registry, powershell, monkeypatch, tmp_path):
    monkeypatch.setattr(module, "available", lambda: True)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    startup = tmp_path / "Microsoft/Windows/Start Menu/Programs/Startup"
    startup.mkdir(parents=True)
    old = [startup / module.OLD_STARTUP, *(tmp_path / name for name in module.OLD_DESKTOP)]
    for link in old:
        link.touch()
    module.replace_old_ones()
    assert not any(link.exists() for link in old)
    assert (tmp_path / "Be Right Back.lnk").exists() and module.starts_with_windows()
    module.replace_old_ones()
    assert len(powershell) == 1


def test_nothing_is_added_where_there_was_nothing(registry, powershell, monkeypatch, tmp_path):
    monkeypatch.setattr(module, "available", lambda: True)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    module.replace_old_ones()
    assert not powershell and not module.starts_with_windows()


def test_the_started_file_and_the_icon_exist():
    assert (module.ROOT / "BeRightBack.pyw").exists()
    assert Path(module.__file__).with_name("icon.ico").exists()
