"""Command line.

    voice-umb settings                   the bootstrap file's settings (/etc/voice-umb/config.toml), and where the others
                                         are set
    voice-umb check                      test the host's common login (voice-apps) and the database
    voice-umb serve                      the service

The login, the administrators, CUCM's settings and the time zone are voice-apps' ("voice-apps check" tests them).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any

from voiceapps_client import Unavailable, VoiceApps

from voiceumb import config as config_mod
from voiceumb.config import BOOTSTRAP, Config, ConfigError
from voiceumb.server import APP
from voiceumb.store import Store, StoreError

log = logging.getLogger("voiceumb")


# ----- the configuration ----------------------------------------------------


def _printable(text: str) -> str:
    """A value for the terminal: control characters as escapes, never sent as they are."""
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in text)


def setting_text(cfg: Config, key: str) -> str:
    """A setting's effective value, in TOML syntax."""
    section, name = key.split(".", 1)
    value = getattr(getattr(cfg, section), name)

    def toml(value: Any) -> str:
        if isinstance(value, int):
            return str(value)
        if isinstance(value, frozenset):
            return "[" + ", ".join(toml(v) for v in sorted(value, key=str)) + "]"
        return json.dumps(str(value), ensure_ascii=False)

    return _printable(toml(value))


def refuse_root(database: Path) -> None:
    """As root, refuse to open a database that belongs to another user (the voice-umb user):
    files root would leave next to it (its -wal and -shm) could stop the service. Run the
    command line as that user: sudo -u voice-umb voice-umb ..."""
    geteuid = getattr(os, "geteuid", None)
    if geteuid is None or geteuid() != 0:
        return
    try:
        owner = database.parent.stat().st_uid
    except OSError:
        return  # not there yet: nothing of the service's to spoil
    if owner != 0:
        raise ConfigError(f"run voice-umb as the owner of {database.parent} (sudo -u voice-umb voice-umb ...), not as "
                          "root")


def load_config(path: str | Path | None) -> Config:
    """The bootstrap file, for a user who may open its database."""
    cfg = config_mod.load(path)
    refuse_root(cfg.database.path)
    return cfg


class Context:
    """The storage and voice-apps, opened only when a command needs them."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self._apps: VoiceApps | None = None
        self._store: Store | None = None

    @property
    def apps(self) -> VoiceApps:
        if self._apps is None:
            self._apps = VoiceApps(APP)
        return self._apps

    @property
    def store(self) -> Store:
        if self._store is None:
            self._store = Store(self.cfg.database.path)
        return self._store

    async def aclose(self) -> None:
        if self._apps is not None:
            await self._apps.aclose()
        if self._store is not None:
            self._store.close()


# ----- the commands ---------------------------------------------------------


async def cmd_settings(cfg: Config, args: argparse.Namespace, ctx: Context) -> int:
    """The bootstrap file's settings, and where the others are set. Nothing is changed."""
    print(f"Configuration file  {cfg.path}")
    for note in cfg.notes:
        print(f"WARNING: {note}")
    print()
    print("In config.toml (UMB needs them before its database and pages exist; the installer writes them):")
    for key in BOOTSTRAP:
        print(f"  {key:<38} {setting_text(cfg, key)}")
    print()
    print("The administrators, CUCM's settings and the time zone: voice-apps (Navigation > Voice Apps Administration).")
    return 0


async def cmd_check(cfg: Config, args: argparse.Namespace, ctx: Context) -> int:
    """Test the host's common login (voice-apps) and the database; 1 when voice-apps does not answer."""
    print(f"Configuration  {cfg.path}")
    for note in cfg.notes:
        print(f"               WARNING: {note}")
    problem = None
    try:
        shared = await ctx.apps.settings()
    except Unavailable:
        problem = f"voice-apps does not answer on {ctx.apps.socket}: nobody can log in (systemctl status voice-apps)"
    if problem:
        print(f"Login          {problem}")
    else:
        zone = shared.timezone or "the server's"
        print(f"Login          voice-apps answers on {ctx.apps.socket}: CUCM publisher "
              f"{shared.publisher or 'not set up yet'}, time zone {zone}")
    print(f"Database       {ctx.store.path}: OK")
    return 1 if problem else 0


# ----- serve ----------------------------------------------------------------


def serve(cfg: Config) -> int:
    import uvicorn  # noqa: PLC0415 - not needed by the other commands

    from voiceumb.server import State, create_app  # noqa: PLC0415
    from voiceumb.web.views import AdminViews  # noqa: PLC0415

    for note in cfg.notes:
        log.warning("%s", note)
    state = State(cfg, store=Store(cfg.database.path), apps=VoiceApps(APP))
    admin = None
    if cfg.web.admin_base_url:
        admin = AdminViews(state)
        log.info("config page enabled at %s", cfg.web.admin_base_url)
    where = (
        {"uds": cfg.web.listen_socket}
        if cfg.web.listen_socket
        else {"host": cfg.web.listen_host, "port": cfg.web.listen_port}
    )
    uvicorn.Server(
        uvicorn.Config(
            create_app(state, admin=admin),
            **where,
            proxy_headers=False,  # nothing here uses the client's address
            server_header=False,
            timeout_keep_alive=75,
            timeout_graceful_shutdown=25,  # a request in progress finishes within the unit's TimeoutStopSec=30
            access_log=False,  # Apache logs requests; UMB logs refusals and errors
            log_config=None,
        )
    ).run()
    return 0


# ----- argument parsing -----------------------------------------------------

COMMAND = "voice-umb"


class _HelpFormatter(argparse.HelpFormatter):
    """argparse's own, except that wrapping a help text never cuts "voice-umb" (the command,
    its user, its paths) at its hyphen: it is wrapped as one word, with a non-breaking hyphen."""

    HELD = COMMAND.replace("-", "‑")

    def _split_lines(self, text: str, width: int) -> list[str]:
        lines = super()._split_lines(text.replace(COMMAND, self.HELD), width)
        return [line.replace(self.HELD, COMMAND) for line in lines]

    def _fill_text(self, text: str, width: int, indent: str) -> str:
        return super()._fill_text(text.replace(COMMAND, self.HELD), width, indent).replace(self.HELD, COMMAND)


class _Parser(argparse.ArgumentParser):
    """An ArgumentParser with _HelpFormatter; add_subparsers makes the subcommands' parsers
    of this class too."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("formatter_class", _HelpFormatter)
        super().__init__(*args, **kwargs)


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="voice-umb", description="UMB (Unified Messaging Bridge)")
    parser.add_argument("-c", "--config",
                        help="the bootstrap file (default: $VOICE_UMB_CONFIG or /etc/voice-umb/config.toml)")
    parser.add_argument("-v", "--verbose", action="store_true", help="show progress messages")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser(
        "settings", help="the bootstrap file's settings, and where the others are set"
    ).set_defaults(func=cmd_settings)
    sub.add_parser("check", help="test the host's common login and the database").set_defaults(func=cmd_check)
    sub.add_parser("serve", help="run the service").set_defaults(func=None)
    return parser


async def _run(cfg: Config, args: argparse.Namespace) -> int:
    ctx = Context(cfg)
    try:
        return await args.func(cfg, args, ctx)
    finally:
        await ctx.aclose()


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose or args.command == "serve" else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s" if args.command == "serve" else "%(levelname)s %(message)s",
    )
    # httpx logs every request URL at INFO; keep that out of normal output.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        cfg = load_config(args.config)
        if args.command == "serve":
            return serve(cfg)
        return asyncio.run(_run(cfg, args))
    except (ConfigError, StoreError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except sqlite3.Error as exc:
        print(f"error: database {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
