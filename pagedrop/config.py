"""Configuration, read once from the environment.

Everything the app keeps lives under PAGEDROP_DATA (the /data volume):

    /data/sites/public/<name>/...    pages anyone can open at /public/<name>/
    /data/sites/private/<name>/...   pages that need the admin login, at /private/<name>/
    /data/state/secret               random key (CSRF tokens, session fingerprints), created on first start
    /data/state/sessions.json        open sessions (only SHA-256 hashes of their tokens)
    /data/tmp/                       uploads being unpacked, renamed into sites/ once complete

The login is an Apache htpasswd file (PAGEDROP_HTPASSWD, /auth/htpasswd by default), as in the other apps.
"""
from __future__ import annotations

import ipaddress
import os
import secrets
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import htpasswd


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    htpasswd: Path
    data: Path
    secret: bytes
    session_days: int = 30
    max_upload_mb: int = 200
    cookie_secure: str = "auto"  # auto: Secure when the request came over https (the tunnel says so)
    trust_proxy: bool = True
    sandbox_public: bool = False
    trusted_proxies: tuple = field(default_factory=tuple)
    title: str = "PageDrop"

    @property
    def sites(self) -> Path:
        return self.data / "sites"

    @property
    def state(self) -> Path:
        return self.data / "state"

    @property
    def tmp(self) -> Path:
        return self.data / "tmp"


def write_private(file: Path, text: str) -> None:
    """Atomic write of a 600 file: a crash never leaves half a file behind."""
    tmp = file.with_name(f".{file.name}.{uuid.uuid4().hex}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, file)


def _secret(env: dict, state: Path) -> bytes:
    if env.get("PAGEDROP_SESSION_SECRET"):
        return env["PAGEDROP_SESSION_SECRET"].encode()
    file = state / "secret"
    try:
        return bytes.fromhex(file.read_text().strip())
    except FileNotFoundError:
        value = secrets.token_bytes(32)
        write_private(file, value.hex())
        return value
    except ValueError:
        raise ConfigError(f"{file} is unreadable: delete it, it is made again (every session is closed).") from None


def _int(env: dict, name: str, default: int, low: int, high: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a whole number.") from None
    if not low <= value <= high:
        raise ConfigError(f"{name} must be between {low} and {high}.")
    return value


def _bool(env: dict, name: str, default: bool) -> bool:
    raw = env.get(name, "").strip().lower()
    if not raw:
        return default
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise ConfigError(f"{name} must be true or false.")


def _networks(env: dict) -> tuple:
    out = []
    for item in env.get("PAGEDROP_TRUSTED_PROXIES", "").replace(";", ",").split(","):
        if item.strip():
            try:
                out.append(ipaddress.ip_network(item.strip(), strict=False))
            except ValueError:
                raise ConfigError(f"PAGEDROP_TRUSTED_PROXIES: {item.strip()} is not an address or a network.") from None
    return tuple(out)


def from_env(env: dict | None = None) -> Config:
    env = dict(os.environ if env is None else env)
    file = Path(env.get("PAGEDROP_HTPASSWD", "/auth/htpasswd"))
    if not file.is_file():
        raise ConfigError(f"{file} is missing: make it with htpasswd -B (see .env.example).")
    try:
        htpasswd.read(file)
    except htpasswd.HtpasswdError as error:
        raise ConfigError(str(error)) from None

    secure = env.get("PAGEDROP_COOKIE_SECURE", "auto").strip().lower() or "auto"
    if secure not in ("auto", "true", "false"):
        raise ConfigError("PAGEDROP_COOKIE_SECURE must be auto, true or false.")

    data = Path(env.get("PAGEDROP_DATA", "/data"))
    for folder in (data / "sites" / "public", data / "sites" / "private", data / "state", data / "tmp"):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise ConfigError(f"Cannot create {folder} ({error.strerror}): check the /data volume and the "
                              "container's user (PUID/PGID).") from None
    for folder in (data / "sites" / "public", data / "sites" / "private", data / "state", data / "tmp"):
        if not os.access(folder, os.W_OK):
            raise ConfigError(f"{folder} is not writable by the container's user (PUID/PGID).")

    return Config(
        htpasswd=file,
        data=data,
        secret=_secret(env, data / "state"),
        session_days=_int(env, "PAGEDROP_SESSION_DAYS", 30, 1, 365),
        max_upload_mb=_int(env, "PAGEDROP_MAX_UPLOAD_MB", 200, 1, 4096),
        cookie_secure=secure,
        trust_proxy=_bool(env, "PAGEDROP_TRUST_PROXY", True),
        sandbox_public=_bool(env, "PAGEDROP_SANDBOX_PUBLIC", False),
        trusted_proxies=_networks(env),
        title=env.get("PAGEDROP_TITLE", "").strip() or "PageDrop",
    )
