"""Load and validate the configuration: the TOML file.

The file holds only what Cisco UMB needs before its database and pages exist (BOOTSTRAP: the
database, where the service listens, the config page's own address); the installer writes
it. The login, the administrators, CUCM's settings and the time zone are cisco-apps', the same for
every application of the host: a file that still sets them is accepted, they are ignored and reported
(Config.notes). Passwords and keys are never in the file. Unknown or misspelled settings are
errors, so a typo never falls back to a default silently.
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ciscoumb.net import IPAddress, parse_ip

DEFAULT_PATH = Path("/etc/cisco-umb/config.toml")

SECTIONS = ("web", "database")
SHARED = "set on Cisco Apps Administration, for every application of this server"
# Sections of older versions: accepted, ignored, and reported (Config.notes).
OBSOLETE_SECTIONS: dict[str, str] = {
    "cucm": f"config.toml still has a [cucm] section: ignored, CUCM's settings are {SHARED}. Remove it from config.toml.",
}
BOOTSTRAP = (
    "database.path", "web.listen_socket", "web.listen_host", "web.listen_port", "web.trusted_proxies",
    "web.admin_base_url",
)
# Settings of older versions: accepted, ignored, and reported (Config.notes; {value}: what the file sets).
OLD_SETTINGS: dict[str, str] = {
    f"web.{name}": f"config.toml still sets web.{name} = {{value}}: ignored, it is {SHARED}. Remove it from config.toml."
    for name in ("timezone", "admin_groups", "admin_users", "admin_refresh_seconds")
}
OLD_SETTINGS["web.login_domain"] = (
    "config.toml still sets web.login_domain = {value}: ignored, the login page takes the full CUCM user ID. Remove it "
    "from config.toml.")

_MISSING = object()


class ConfigError(Exception):
    """The configuration file is missing, unreadable or invalid."""


@dataclass(frozen=True)
class WebConfig:
    listen_host: str
    listen_port: int
    listen_socket: str  # Unix socket path; when set, it replaces listen_host/listen_port
    trusted_proxies: frozenset[IPAddress]  # over TCP: where Apache connects from
    # The administrators' config page, e.g. https://svc.example.net/umb (empty = no config page).
    admin_base_url: str = ""


@dataclass(frozen=True)
class DatabaseConfig:
    path: Path


@dataclass(frozen=True)
class Config:
    path: Path
    web: WebConfig
    database: DatabaseConfig
    notes: tuple[str, ...] = ()  # worth telling an administrator (an obsolete section, a setting ignored...)


class _Section:
    """Typed access to one [section] of the file, with clear error messages."""

    def __init__(self, data: dict[str, Any], name: str) -> None:
        raw = data.get(name, {})
        if not isinstance(raw, dict):
            raise ConfigError(f"[{name}] must be a table")
        self._data = raw
        self._name = name
        self._used: set[str] = set()

    def _get(self, key: str, default: Any) -> Any:
        self._used.add(key)
        if key in self._data:
            return self._data[key]
        if default is _MISSING:
            raise ConfigError(f"missing setting {self._name}.{key}")
        return default

    def unknown_keys(self) -> list[str]:
        return sorted(set(self._data) - self._used)

    def str(self, key: str, default: Any = _MISSING) -> str:
        value = self._get(key, default)
        if not isinstance(value, str):
            raise ConfigError(f"{self._name}.{key} must be a string")
        return value.strip()

    def int(self, key: str, default: Any = _MISSING, *, minimum: int = 0) -> int:
        value = self._get(key, default)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"{self._name}.{key} must be an integer")
        if value < minimum:
            raise ConfigError(f"{self._name}.{key} must be at least {minimum}")
        return value

    def bool(self, key: str, default: Any = _MISSING) -> bool:
        value = self._get(key, default)
        if not isinstance(value, bool):
            raise ConfigError(f"{self._name}.{key} must be true or false")
        return value

    def str_list(self, key: str, default: Any = _MISSING) -> tuple[str, ...]:
        value = self._get(key, default)
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ConfigError(f"{self._name}.{key} must be a list of strings")
        return tuple(v.strip() for v in value if v.strip())

    def choice(self, key: str, choices: tuple[str, ...], default: Any = _MISSING) -> str:
        value = self.str(key, default)
        if value not in choices:
            raise ConfigError(f"{self._name}.{key} must be one of: {', '.join(choices)}")
        return value


_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$"
)


def _admin_url(url: str) -> None:
    """https://, an ASCII host name or IP (browsers send IDN hosts in punycode),
    a valid port, no user name, query or fragment."""
    message = (
        "web.admin_base_url must be an https:// address such as https://host.example.net/umb "
        "(the login's cookie is never sent over plain HTTP)"
    )
    if not re.match(r"^https://[^/?#\s@]+(/[^?#\s]*)?$", url):
        raise ConfigError(message)
    parts = urlsplit(url)
    try:
        parts.port  # noqa: B018 - raises ValueError for a bad port
    except ValueError:
        raise ConfigError(f"{message}: bad port") from None
    host = parts.hostname or ""
    if not host or not host.isascii():
        raise ConfigError(f"{message}; write an international host name in its xn-- (punycode) form")
    if parse_ip(host) is None and not _HOSTNAME_RE.match(host):
        raise ConfigError(message)


def _web(web: _Section) -> WebConfig:
    host = web.str("listen_host", "127.0.0.1")
    if parse_ip(host) is None:
        raise ConfigError("web.listen_host must be an IP address (normally 127.0.0.1, behind Apache)")
    proxies = []
    for value in web.str_list("trusted_proxies", ["127.0.0.1", "::1"]):
        ip = parse_ip(value)
        if ip is None:
            raise ConfigError(f"web.trusted_proxies: not an IP address: {value!r}")
        proxies.append(ip)
    port = web.int("listen_port", 8086, minimum=1)
    if port > 65535:
        raise ConfigError("web.listen_port must be at most 65535")
    socket_path = web.str("listen_socket", "")
    if socket_path and not socket_path.startswith("/"):
        raise ConfigError("web.listen_socket must be an absolute path, e.g. /run/cisco-umb/http.sock")
    admin_url = web.str("admin_base_url", "").rstrip("/")
    if admin_url:
        _admin_url(admin_url)
    return WebConfig(
        listen_host=host,
        listen_port=port,
        listen_socket=socket_path,
        trusted_proxies=frozenset(proxies),
        admin_base_url=admin_url,
    )


def default_path() -> Path:
    return Path(os.environ.get("CISCO_UMB_CONFIG", DEFAULT_PATH))


def load(path: str | Path | None = None) -> Config:
    """Read and validate the configuration file."""
    path = Path(path) if path else default_path()
    try:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
    except FileNotFoundError:
        raise ConfigError(f"configuration file not found: {path}") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: invalid TOML: {exc}") from None
    except UnicodeDecodeError:
        raise ConfigError(f"{path}: not UTF-8 text") from None
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc.strerror or exc}") from None
    return parse(data, path)


def _shown(value: Any) -> str:
    """An ignored value, for a note: as it is if it is printable text, else escaped."""
    return value if isinstance(value, str) and value.isprintable() else repr(value)


def _without_old_settings(data: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """The file's settings less the ones of older versions (OLD_SETTINGS: known keys only, a misspelled one
    stays an error), and the notes on these."""
    kept = {name: dict(value) if isinstance(value, dict) else value for name, value in data.items()}
    notes = []
    for key, note in OLD_SETTINGS.items():
        section, name = key.split(".", 1)
        if isinstance(kept.get(section), dict) and name in kept[section]:
            notes.append(note.format(value=_shown(kept[section].pop(name))))
    return kept, notes


def parse(data: dict[str, Any], path: Path) -> Config:
    data, ignored = _without_old_settings(data)
    unknown = sorted(set(data) - set(SECTIONS) - set(OBSOLETE_SECTIONS))
    if unknown:
        raise ConfigError(f"unknown section or setting at top level: {', '.join(unknown)}")
    web = _Section(data, "web")
    database = _Section(data, "database")

    cfg = Config(
        path=path,
        web=_web(web),
        database=DatabaseConfig(path=Path(database.str("path", "/var/lib/cisco-umb/cisco-umb.db"))),
        notes=(*(note for name, note in OBSOLETE_SECTIONS.items() if name in data), *ignored),
    )

    for section in (web, database):
        extra = section.unknown_keys()
        if extra:
            raise ConfigError(f"unknown setting(s) in [{section._name}]: {', '.join(extra)}")
    return cfg
