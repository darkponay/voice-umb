"""SQLite storage: what cisco-apps last shared, and the settings and passwords set on the config page.

No page sets any yet: Unity Connection's and the mail servers' come with their pages. The settings are
kept as JSON; passwords and keys are kept as they are: the database is Cisco UMB's alone (0600), and they
are never shown, logged or printed. Who may use the config page is not kept here: cisco-apps knows.

The writes that the running service must notice bump a counter (data_version), so that it sees
the changes made by the command line or the config page without a restart.
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Each entry upgrades the schema by one version (PRAGMA user_version). Entries are only appended, never edited.
MIGRATIONS = [
    """
    CREATE TABLE meta (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
    INSERT INTO meta (key, value) VALUES ('data_version', 0);

    -- The settings set on the config page (config.PAGE_SETTINGS).
    CREATE TABLE setting (
        key    TEXT PRIMARY KEY,  -- "section.name", e.g. "cucm.publisher"
        value  TEXT NOT NULL,     -- JSON, as TOML would give it
        set_at TEXT NOT NULL,
        set_by TEXT
    );
    -- Passwords and keys, as they are: the database is Cisco UMB's alone (0600). Never shown,
    -- logged or printed.
    CREATE TABLE secret (
        name   TEXT PRIMARY KEY,  -- e.g. cucm_password
        value  TEXT NOT NULL,
        set_at TEXT NOT NULL,
        set_by TEXT               -- who set it (config page user, or "... (command line)")
    );
    -- The one-time code that opens the setup wizard (cisco-umb setup-code): only its digest.
    CREATE TABLE setup_code (
        id         INTEGER PRIMARY KEY CHECK (id = 1),  -- one code at a time
        digest     TEXT NOT NULL,                       -- sha256 of the code
        expires_at REAL NOT NULL,                       -- time.time()
        tries_left INTEGER NOT NULL                     -- not used (wrong codes are limited per address)
    );
    -- The config page's failed logins that CUCM saw (an admin account, its password sent), so
    -- that a restart does not clear the count that keeps CUCM from locking it.
    CREATE TABLE login_failure (
        userid  TEXT PRIMARY KEY,  -- an admin's CUCM user ID, casefolded, or "cuc:<account>" for
                                   -- the Unity Connection tests (valid_userid refuses ":")
        count   INTEGER NOT NULL,  -- failures in the current streak (sessions.LoginThrottle)
        last_at REAL NOT NULL      -- the last one, time.time()
    );
    -- Each admin's last successful login on the config page: the About page shows the one
    -- before the current session, as CUCM's "User ... last logged in to this cluster on ...".
    CREATE TABLE last_login (
        userid  TEXT PRIMARY KEY,  -- an admin's CUCM user ID, casefolded
        at      TEXT NOT NULL,     -- ISO, UTC
        address TEXT NOT NULL      -- the client's address, as Cisco UMB saw it
    );
    """,
    """
    -- The login, the administrators, CUCM's settings and the time zone are cisco-apps', shared by the applications
    -- of the host. Cisco UMB's own ones go, with the password of its CUCM account.
    DELETE FROM setting WHERE key LIKE 'cucm.%' OR key IN ('web.login_domain', 'web.timezone', 'web.admin_groups',
                                                           'web.admin_users', 'web.admin_refresh_seconds');
    DELETE FROM secret WHERE name = 'cucm_password';
    DROP TABLE setup_code;
    DROP TABLE login_failure;
    DROP TABLE last_login;
    -- What cisco-apps last gave (ciscoapps_client.Settings.dump): Cisco UMB starts with it when cisco-apps does not
    -- answer.
    CREATE TABLE shared (
        id       INTEGER PRIMARY KEY CHECK (id = 1),
        settings TEXT NOT NULL
    );
    """,
]


class StoreError(Exception):
    pass


class Store:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        if str(path) != ":memory:":
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise StoreError(f"cannot create the database folder {self.path.parent}: {exc.strerror}") from None
        try:
            self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        except sqlite3.Error as exc:
            raise StoreError(f"cannot open the database {path}: {exc}") from None
        self._lock = threading.Lock()
        self._db.row_factory = sqlite3.Row
        try:
            self._db.execute("PRAGMA foreign_keys = ON")
            self._db.execute("PRAGMA busy_timeout = 5000")
            if str(path) != ":memory:":
                self._enable_wal()
                self._protect()
            self._migrate()
        except BaseException:
            self._db.close()
            raise

    def _enable_wal(self) -> None:
        """Switch to WAL. Two processes opening a new database at once may find it
        locked for a moment (the busy timeout does not cover this pragma): retry."""
        for attempt in range(20):
            try:
                self._db.execute("PRAGMA journal_mode = WAL")
                return
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc) or attempt == 19:
                    raise StoreError(f"cannot open the database {self.path}: {exc}") from None
                time.sleep(0.1)

    def _protect(self) -> None:
        """The database holds passwords (the secret table): readable by its owner only, as
        its -wal and -shm files (SQLite creates those with the database's permissions)."""
        for suffix in ("", "-wal", "-shm"):
            path = self.path.with_name(self.path.name + suffix)
            with contextlib.suppress(OSError):  # not ours (another user's), or gone: left as it is
                if path.exists() and (path.stat().st_mode & 0o077):
                    os.chmod(path, 0o600)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _migrate(self) -> None:
        """Bring the schema up to date, in one transaction that another process cannot interleave."""
        with self._lock:
            try:
                self._db.execute("BEGIN IMMEDIATE")
                version = self._db.execute("PRAGMA user_version").fetchone()[0]
                if version > len(MIGRATIONS):
                    raise StoreError(f"{self.path} was created by a newer version of Cisco UMB")
                for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
                    if callable(script):  # a migration that needs Python
                        script(self._db)
                    else:
                        for statement in _statements(script):
                            self._db.execute(statement)
                    self._db.execute(f"PRAGMA user_version = {number}")
                self._db.execute("COMMIT")
            except BaseException:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise

    @contextmanager
    def _write(self, bump: bool = True) -> Iterator[sqlite3.Connection]:
        """A write transaction that also bumps data_version (the running service reloads what
        changed), unless `bump` is False (nothing the running service reloads changes)."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
                if bump:
                    self._db.execute("UPDATE meta SET value = value + 1 WHERE key = 'data_version'")
                self._db.execute("COMMIT")
            except BaseException:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise

    def _read(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def data_version(self) -> int:
        return self._read("SELECT value FROM meta WHERE key = 'data_version'")[0][0]

    # ----- the configuration set on the config page ---------------------

    def settings(self) -> dict[str, Any]:
        """The settings set on the config page: {"section.name": value}."""
        out = {}
        for r in self._read("SELECT key, value FROM setting"):
            try:
                out[r["key"]] = json.loads(r["value"])
            except ValueError:
                raise StoreError(f"setting {r['key']} is not readable: set it again on the config page") from None
        return out

    def setting_info(self) -> dict[str, tuple[str, str | None]]:
        """When and by whom each setting was set on the config page."""
        return {r["key"]: (r["set_at"], r["set_by"]) for r in self._read("SELECT key, set_at, set_by FROM setting")}

    def set_settings(self, values: Mapping[str, Any], by: str | None = None,
                     secrets: Mapping[str, str] | None = None) -> None:
        """Set settings (None: unset, back to the default) and secrets,
        all in one transaction. The caller has validated them (config.parse)."""
        now = _now()
        with self._write(bump=False) as db:
            for key, value in values.items():
                if value is None:
                    db.execute("DELETE FROM setting WHERE key = ?", (key,))
                else:
                    db.execute(
                        "INSERT INTO setting (key, value, set_at, set_by) VALUES (?, ?, ?, ?) ON CONFLICT (key) "
                        "DO UPDATE SET value = excluded.value, set_at = excluded.set_at, set_by = excluded.set_by",
                        (key, json.dumps(value), now, by),
                    )
            for name, secret in (secrets or {}).items():
                if not secret:
                    raise StoreError(f"secret {name} cannot be empty")
                db.execute(
                    "INSERT INTO secret (name, value, set_at, set_by) VALUES (?, ?, ?, ?) ON CONFLICT (name) DO UPDATE "
                    "SET value = excluded.value, set_at = excluded.set_at, set_by = excluded.set_by",
                    (name, secret, now, by),
                )

    def secret(self, name: str) -> str | None:
        """A secret's value (None when it was never set). Never log or show it."""
        rows = self._read("SELECT value FROM secret WHERE name = ?", (name,))
        return rows[0]["value"] if rows else None

    def secret_info(self, name: str) -> tuple[str, str | None] | None:
        """When and by whom a secret was set, without its value."""
        rows = self._read("SELECT set_at, set_by FROM secret WHERE name = ?", (name,))
        return (rows[0]["set_at"], rows[0]["set_by"]) if rows else None

    def set_secret(self, name: str, value: str, by: str | None = None) -> None:
        if not value:
            raise StoreError(f"secret {name} cannot be empty")
        with self._write(bump=False) as db:
            db.execute(
                "INSERT INTO secret (name, value, set_at, set_by) VALUES (?, ?, ?, ?) ON CONFLICT (name) DO UPDATE "
                "SET value = excluded.value, set_at = excluded.set_at, set_by = excluded.set_by",
                (name, value, _now(), by),
            )

    # ----- what cisco-apps shares with the applications of the host -----

    def shared_settings(self) -> str | None:
        """What cisco-apps last gave, as keep_shared_settings() took it; None before its first answer."""
        rows = self._read("SELECT settings FROM shared WHERE id = 1")
        return rows[0]["settings"] if rows else None

    def keep_shared_settings(self, text: str) -> None:
        with self._write(bump=False) as db:
            db.execute("INSERT INTO shared (id, settings) VALUES (1, ?) "
                       "ON CONFLICT (id) DO UPDATE SET settings = excluded.settings", (text,))


def _statements(script: str) -> list[str]:
    """Split a schema script into statements (executescript would commit our transaction)."""
    statements, current = [], ""
    for line in script.splitlines(keepends=True):
        current += line
        if sqlite3.complete_statement(current):
            if current.strip():
                statements.append(current.strip())
            current = ""
    if current.strip():
        statements.append(current.strip())
    return statements


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
