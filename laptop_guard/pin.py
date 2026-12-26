"""PIN storage. Only a salted hash is kept."""
from __future__ import annotations

import hashlib
import hmac
import secrets

ITERATIONS = 300_000


def hash_pin(pin: str) -> str:
    salt = secrets.token_hex(16)
    return f"{ITERATIONS}:{salt}:{_digest(pin, salt, ITERATIONS)}"


def verify_pin(pin: str, stored: str) -> bool:
    try:
        iterations, salt, digest = stored.split(":")
        return hmac.compare_digest(_digest(pin, salt, int(iterations)), digest)
    except ValueError:
        return False


def _digest(pin: str, salt: str, iterations: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), iterations).hex()


def valid_new_pin(pin: str) -> bool:
    return pin.isascii() and pin.isdigit() and 4 <= len(pin) <= 12
