"""Starts the app. Everything else on the command line is for tuning and troubleshooting."""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import sys
import threading
from pathlib import Path

from . import __version__
from .config import Config, ConfigError, create_if_missing, default_path, load_config
from .instance import Request, claim

log = logging.getLogger("laptop_guard")


def start_logging(cfg: Config) -> None:
    cfg.log_file.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(cfg.log_file, maxBytes=1_000_000,
                                                   backupCount=5, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    threading.excepthook = lambda args: log.error(
        "Thread %s crashed", args.thread.name if args.thread else "?",
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


def open_app(cfg: Config, arm: bool = False, hidden: bool = False) -> int:
    """Opens the app. If it is running already, that one comes to the front, or arms."""
    folder = cfg.log_file.parent
    running = claim(folder / "running.lock")
    if running is None:
        Request(folder, "arm" if arm else "show").make()
        return 0
    with running:
        from .ui.app import App
        App(cfg.path, arm=arm, hidden=hidden).run()
    return 0


def selftest(cfg: Config) -> int:
    """Loads everything that the packaged app needs. The installer build runs this."""
    try:
        import numpy as np
        from pynput import keyboard  # noqa: F401

        from .system import get_system
        from .ui import app  # noqa: F401
        from .ui.parts import qr
        from .vision import FaceAnalyzer
        analyzer = FaceAnalyzer(cfg.detection)
        analyzer.analyze(np.zeros((480, 640, 3), np.uint8), cfg.detection)
        analyzer.close()
        qr("test")
        get_system().last_input()
    except Exception:
        log.exception("Self-test failed")
        return 1
    log.info("Self-test passed")
    return 0


def _show_error(message: str) -> None:
    print(message)
    if sys.stdout is None or not sys.stdout.isatty():  # started without a console
        try:
            from tkinter import Tk, messagebox
            Tk().withdraw()
            messagebox.showerror("Be Right Back", message)
        except Exception:
            log.exception("Could not show the message: %s", message)


def main() -> int:
    parser = argparse.ArgumentParser(prog="laptop_guard",
                                     description="Watches an unattended laptop. "
                                                 "Without a command, it opens the app.")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--config", type=Path, default=default_path(), help="path of config.yaml")
    parser.add_argument("--hidden", action="store_true", help="open with only the tray icon")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("arm", help="open the app and arm right away")
    commands.add_parser("listen", help="same as no command; used by shortcuts of older versions")
    commands.add_parser("test", help="show the camera with face boxes, angles and trigger state")
    checker = commands.add_parser("check", help="check the camera, sensors and phone alerts")
    checker.add_argument("--lock", type=int, nargs="?", const=100, default=0, metavar="SECONDS",
                         help="also check what works on the lock screen (default 100 s)")
    commands.add_parser("selftest", help="check that no part of the app is missing")
    commands.add_parser("cleanup", help="delete media older than storage.keep_days")
    args = parser.parse_args()
    if getattr(args, "lock", 0) and args.lock < 30:
        parser.error("--lock needs at least 30 seconds")
    try:
        create_if_missing(args.config)
        cfg = load_config(args.config)
        start_logging(cfg)
        if args.command == "test":
            from .testmode import run
            run(cfg)
            return 0
        if args.command == "check":
            from .check import run
            from .system import get_system
            return run(cfg, get_system(), args.lock)
        if args.command == "selftest":
            return selftest(cfg)
        if args.command == "cleanup":
            from .recorder import delete_old_media
            print(f"Deleted {delete_old_media(cfg.media_dir, cfg.storage.keep_days)} old files.")
            return 0
        return open_app(cfg, arm=args.command == "arm", hidden=args.hidden)
    except KeyboardInterrupt:
        return 130
    except ConfigError as error:
        _show_error(f"There is a mistake in {args.config}:\n\n{error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
