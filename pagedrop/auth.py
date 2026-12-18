"""Login, sessions and the brute-force throttle.

The users are the htpasswd file's. It is read again whenever it changes, so adding a user or changing a password
needs no restart. Sessions are random tokens kept server side (only their SHA-256 is written to
/data/state/sessions.json), so logout really revokes one. Each session carries a fingerprint of its user's htpasswd
line: changing that password, or removing the user, closes their sessions. A session lives PAGEDROP_SESSION_DAYS from
the login, never extended.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import time
from dataclasses import dataclass

from . import htpasswd
from .config import Config, write_private

COOKIE = "pagedrop_session"
# Over https the cookie carries the __Host- prefix: the browser then only accepts it Secure, for this exact host and
# path /, so a sibling subdomain (another app on the same domain) cannot plant or overwrite it.
SECURE_COOKIE = "__Host-" + COOKIE
MAX_SESSIONS = 50
# a valid bcrypt hash, checked against when the user does not exist, so the answer takes as long either way
_DUMMY = "$2b$10$nbqYcw6mgb8UNMx6.E43pu8TT1Ap.D5/R7MQ20Mor6MQ4Wpc7MgFy"


class Users:
    def __init__(self, config: Config):
        self.config = config
        self._lock = threading.Lock()
        self._stamp: tuple | None = None
        self._entries: dict[str, str] = {}

    def entries(self) -> dict[str, str]:
        file = self.config.htpasswd
        try:
            info = file.stat()
            stamp = (info.st_mtime_ns, info.st_size, info.st_ino)
        except OSError:
            return {}
        with self._lock:
            if stamp != self._stamp:
                try:
                    self._entries = htpasswd.read(file)
                except htpasswd.HtpasswdError as error:
                    print(f"pagedrop: {error}; nobody can log in until it is fixed", flush=True)
                    self._entries = {}
                self._stamp = stamp
            return self._entries

    def check(self, user: str, password: str) -> bool:
        hashed = self.entries().get(user)
        ok = htpasswd.verify(password, hashed or _DUMMY)
        return hashed is not None and ok

    def fingerprint(self, user: str) -> str | None:
        hashed = self.entries().get(user)
        if hashed is None:
            return None
        message = b"pagedrop-credentials\0" + user.encode() + b"\0" + hashed.encode()
        return hmac.new(self.config.secret, message, hashlib.sha256).hexdigest()


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_token(config: Config, session_token: str) -> str:
    return hmac.new(config.secret, b"pagedrop-csrf\0" + session_token.encode(), hashlib.sha256).hexdigest()


def check_csrf(config: Config, session_token: str, value: str) -> bool:
    return hmac.compare_digest(csrf_token(config, session_token), value or "")


@dataclass
class Session:
    user: str
    created: float
    expires: float
    fingerprint: str


class Sessions:
    def __init__(self, config: Config, users: Users, clock=time.time):
        self.config = config
        self.users = users
        self.clock = clock
        self.file = config.state / "sessions.json"
        self._lock = threading.Lock()
        self._items = self._load()

    def _load(self) -> dict[str, Session]:
        try:
            raw = json.loads(self.file.read_text(encoding="utf-8"))
            now = self.clock()
            return {k: Session(v["user"], v["created"], v["expires"], v["fingerprint"])
                    for k, v in raw.items() if v["expires"] > now}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            print(f"pagedrop: {self.file} ignored ({error}); every session is closed", flush=True)
            return {}

    def _save(self) -> None:
        write_private(self.file, json.dumps({k: s.__dict__ for k, s in self._items.items()}))

    def create(self, user: str) -> str:
        token = secrets.token_urlsafe(32)
        now = self.clock()
        session = Session(user, now, now + self.config.session_days * 86400, self.users.fingerprint(user) or "")
        with self._lock:
            self._items = {k: s for k, s in self._items.items() if s.expires > now}
            while len(self._items) >= MAX_SESSIONS:
                del self._items[min(self._items, key=lambda k: self._items[k].created)]
            self._items[_hash(token)] = session
            self._save()
        return token

    def get(self, token: str | None) -> Session | None:
        if not token or len(token) > 200:
            return None
        with self._lock:
            session = self._items.get(_hash(token))
        if session is None or session.expires <= self.clock():
            return None
        current = self.users.fingerprint(session.user)
        if current is None or not hmac.compare_digest(session.fingerprint, current):
            return None
        return session

    def revoke(self, token: str | None) -> None:
        if not token:
            return
        with self._lock:
            if self._items.pop(_hash(token), None) is not None:
                self._save()


class Throttle:
    """5 failed logins from one address lock that address for 15 minutes; 30 failures in all within 15 minutes lock
    the login for everyone for that long (someone spreading the attempts over many addresses)."""

    PER_CLIENT, GLOBAL, WINDOW = 5, 30, 15 * 60

    def __init__(self, clock=time.time):
        self.clock = clock
        self._lock = threading.Lock()
        self._failures: dict[str, list[float]] = {}

    def _prune(self) -> None:
        limit = self.clock() - self.WINDOW
        for key in list(self._failures):
            kept = [t for t in self._failures[key] if t > limit]
            if kept:
                self._failures[key] = kept
            else:
                del self._failures[key]

    def blocked(self, client: str) -> bool:
        with self._lock:
            self._prune()
            total = sum(len(v) for v in self._failures.values())
            return len(self._failures.get(client, ())) >= self.PER_CLIENT or total >= self.GLOBAL

    def failed(self, client: str) -> None:
        with self._lock:
            self._failures.setdefault(client, []).append(self.clock())

    def succeeded(self, client: str) -> None:
        with self._lock:
            self._failures.pop(client, None)
