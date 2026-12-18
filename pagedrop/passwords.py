"""Optional per-page passwords.

A page with a password asks for it before serving any of its files, to anyone not logged in to the admin. The
passwords live in /data/state/passwords.json ({name: password}, a 600 file). They are kept as typed, not hashed,
because they are meant to be shared: the admin page shows them so they can be copied again. A page missing from the
file has no password, so pages made before this feature stay open as they were.

Unlocking a page sets a cookie that holds an HMAC of the page name and its current password: changing or removing
the password makes every cookie of that page worthless at once.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import threading

from .config import Config, write_private

MAX_LENGTH = 200


class PasswordError(Exception):
    pass


def check_password(value: str) -> str:
    value = (value or "").strip()
    if len(value) > MAX_LENGTH:
        raise PasswordError(f"Mot de passe trop long ({MAX_LENGTH} caractères max).")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise PasswordError("Le mot de passe contient un caractère invalide.")
    return value


class Passwords:
    def __init__(self, config: Config):
        self.config = config
        self.file = config.state / "passwords.json"
        self._lock = threading.Lock()
        self._items = self._load()

    def _load(self) -> dict[str, str]:
        try:
            raw = json.loads(self.file.read_text(encoding="utf-8"))
            return {str(k): str(v) for k, v in raw.items() if v}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, AttributeError) as error:
            # refuse to start rather than silently open pages that had a password
            raise RuntimeError(f"{self.file} is unreadable ({error}): fix or delete it.") from None

    def _save(self) -> None:
        write_private(self.file, json.dumps(self._items, ensure_ascii=False, sort_keys=True))

    def get(self, name: str) -> str | None:
        with self._lock:
            return self._items.get(name)

    def set(self, name: str, password: str) -> None:
        """Set the page's password; an empty one removes it."""
        password = check_password(password)
        with self._lock:
            if password:
                self._items[name] = password
            elif self._items.pop(name, None) is None:
                return
            self._save()

    def rename(self, name: str, new_name: str) -> None:
        with self._lock:
            if name in self._items:
                self._items[new_name] = self._items.pop(name)
                self._save()

    def forget(self, name: str) -> None:
        self.set(name, "")

    def token(self, name: str) -> str | None:
        """The cookie value that unlocks the page, or None when it has no password."""
        password = self.get(name)
        if not password:
            return None
        message = b"pagedrop-page\0" + name.encode() + b"\0" + password.encode()
        return hmac.new(self.config.secret, message, hashlib.sha256).hexdigest()

    def check(self, name: str, password: str) -> bool:
        current = self.get(name)
        return bool(current) and hmac.compare_digest(current.encode(), (password or "").strip().encode())

    def unlocked(self, name: str, cookie: str | None) -> bool:
        expected = self.token(name)
        return expected is None or (bool(cookie) and hmac.compare_digest(expected, cookie))


def cookie_name(name: str, secure: bool) -> str:
    return ("__Host-" if secure else "") + "pagedrop_page_" + name
