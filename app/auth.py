"""Sign-in for reviewers.

HTTP Basic, so page previews and downloads work without extra code. Serve it over HTTPS.
Add a user:  python -m app.auth NAME      (prints a line for APP_USERS)
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import secrets
import threading
import time

from . import config

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
MAX_FAILURES = 10
WINDOW = 15 * 60
MAX_TRACKED = 10_000

_cache_key = secrets.token_bytes(32)
_verified: dict[str, bytes] = {}
_failures: dict[str, list[float]] = {}
_lock = threading.Lock()


def _derive(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    return f"{salt.hex()}.{_derive(password, salt).hex()}"


def load_users(value: str) -> dict[str, str]:
    """Parse "name:salt.hash,name2:salt.hash"."""
    users = {}
    for entry in filter(None, (e.strip() for e in value.split(","))):
        name, _, stored = entry.partition(":")
        salt, _, digest = stored.partition(".")
        try:
            valid = name and len(bytes.fromhex(salt)) >= 16 and len(bytes.fromhex(digest)) == 64
        except ValueError:
            valid = False
        if not valid:
            raise RuntimeError("APP_USERS is malformed. Create entries with: python -m app.auth NAME")
        users[name] = stored
    return users


def check_config() -> None:
    """Refuse to start wide open by accident."""
    if not load_users(config.APP_USERS) and not config.ALLOW_ANONYMOUS:
        raise RuntimeError(
            "No users are configured. Set APP_USERS (python -m app.auth NAME), or set"
            " ALLOW_ANONYMOUS=1 for a demo on your own computer."
        )


def _matches(name: str, password: str, stored: str | None) -> bool:
    # The slow hash runs once per user and password; later requests compare a keyed digest
    quick = hmac.digest(_cache_key, f"{stored}\0{password}".encode(), "sha256")
    if stored and hmac.compare_digest(_verified.get(name, b""), quick):
        return True
    salt, _, digest = (stored or f"{'00' * 16}.{'00' * 64}").partition(".")
    ok = hmac.compare_digest(_derive(password, bytes.fromhex(salt)), bytes.fromhex(digest))
    if ok and stored:
        _verified[name] = quick
        return True
    return False


def _recent(key: str) -> list[float]:
    cutoff = time.monotonic() - WINDOW
    return [t for t in _failures.get(key, []) if t > cutoff]


class TooManyFailures(Exception):
    pass


def authenticate(header: str | None, client: str) -> str | None:
    """Return the user's name, or None when the credentials are missing or wrong."""
    users = load_users(config.APP_USERS)
    if not users:
        return "demo" if config.ALLOW_ANONYMOUS else None
    scheme, _, encoded = (header or "").partition(" ")
    if scheme.lower() != "basic":
        return None
    try:
        name, _, password = base64.b64decode(encoded, validate=True).decode().partition(":")
    except (binascii.Error, UnicodeDecodeError):
        return None

    key = f"{client}|{name[:100]}"
    with _lock:
        if len(_recent(key)) >= MAX_FAILURES:
            raise TooManyFailures
    if _matches(name, password, users.get(name)):
        with _lock:
            _failures.pop(key, None)
        return name
    with _lock:
        if len(_failures) >= MAX_TRACKED:
            _failures.clear()
        _failures[key] = [*_recent(key), time.monotonic()]
    return None


def cross_site(method: str, headers) -> bool:
    """Browsers attach Basic credentials to other sites' forms too, so refuse those writes."""
    return method not in SAFE_METHODS and headers.get("sec-fetch-site") in (
        "cross-site",
        "same-site",
    )


if __name__ == "__main__":
    import getpass
    import sys

    if len(sys.argv) != 2 or not sys.argv[1] or set(sys.argv[1]) & set(":,"):
        raise SystemExit("Usage: python -m app.auth NAME   (no ':' or ',' in NAME)")
    entered = getpass.getpass("Password: ")
    if len(entered) < 12:
        raise SystemExit("Use at least 12 characters.")
    if entered != getpass.getpass("Again: "):
        raise SystemExit("The passwords differ.")
    print(f"{sys.argv[1]}:{hash_password(entered)}")
