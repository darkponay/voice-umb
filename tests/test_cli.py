"""The command line: cisco-umb settings (the bootstrap file's, and where the others are set), cisco-umb check (the common
login and the database), and the service's start."""

import argparse
import asyncio
import dataclasses
import logging
import os
import re
import sqlite3
from pathlib import Path

import pytest
import uvicorn
from ciscoapps_client.testing import PUBLISHER, FakeCiscoApps

from ciscoumb import cli, config
from ciscoumb import server as server_module
from ciscoumb.config import BOOTSTRAP

EXAMPLE = Path(__file__).resolve().parents[1] / "config.example.toml"
URL = "https://svc.example.test/umb"


class FakeContext(cli.Context):
    """The commands' context, with a stand-in for cisco-apps (`fake`)."""

    def __init__(self, cfg, fake=None):
        super().__init__(cfg)
        self.fake = fake or FakeCiscoApps("cisco-umb")
        self._apps = self.fake.client()


def make(tmp_path):
    cfg = config.load(EXAMPLE)
    cfg = dataclasses.replace(cfg, database=config.DatabaseConfig(tmp_path / "db"))
    return cfg, FakeContext(cfg)


def run(func, cfg, ctx, **kw):
    async def go():
        try:
            return await func(cfg, argparse.Namespace(**kw), ctx)
        finally:
            await ctx.aclose()

    return asyncio.run(go())


def config_file(tmp_path, web="", extra=""):
    """A bootstrap file as the installer writes it, with `web` more in its [web] section, and `extra` at its end."""
    path = tmp_path / "config.toml"
    path.write_text(f"""[database]
path = "{(tmp_path / 'cisco-umb.db').as_posix()}"
[web]
listen_socket = ""
admin_base_url = "{URL}"
{web}{extra}""", encoding="utf-8")
    return path


def main(capsys, *argv):
    status = cli.main(list(argv))
    out, err = capsys.readouterr()
    return status, out, err


# A file of version 0.1 that sets what cisco-apps sets now.
OLD_WEB = 'timezone = "Europe/Paris"\nlogin_domain = "example.net"\n'
OLD_CUCM = '[cucm]\npublisher = "old-pub.example.test"\n'


def test_main_reports_config_errors(tmp_path, capsys):
    bad = tmp_path / "c.toml"
    bad.write_text('[web]\nadmin_base_url = "http://svc.example.net/umb"\n', encoding="utf-8")
    assert cli.main(["-c", str(bad), "check"]) == 2
    assert "web.admin_base_url must be an https:// address" in capsys.readouterr().err


def test_a_database_that_cannot_be_used_is_an_error_not_a_traceback(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "CiscoApps", lambda key: FakeCiscoApps(key).client())
    path = config_file(tmp_path)
    (tmp_path / "cisco-umb.db").write_text("not a database, " * 100, encoding="utf-8")
    status, _, err = main(capsys, "-c", str(path), "check")
    assert status == 2 and err.startswith("error: ") and "database" in err


def test_the_commands_are_the_ones_the_help_lists():
    parser = cli._parser()
    for name, func in (("settings", cli.cmd_settings), ("check", cli.cmd_check), ("serve", None)):
        assert f"cisco-umb {name}" in cli.__doc__ and parser.parse_args([name]).func is func
    for gone in ("setup-code", "admins"):  # the login, the setup and the administrators are cisco-apps'
        assert gone not in cli.__doc__
        with pytest.raises(SystemExit):
            parser.parse_args([gone])


def test_the_help_never_cuts_the_commands_name(monkeypatch):
    monkeypatch.setenv("COLUMNS", "60")
    text = cli._parser().format_help()
    assert not re.search(r"cisco-\n", text) and "‑" not in text and "/etc/cisco-umb/config.toml" in text


# ----- cisco-umb settings ------------------------------------------------------------------


def test_settings_lists_the_files_settings_and_says_where_the_others_are(tmp_path, capsys):
    path = config_file(tmp_path)
    status, out, err = main(capsys, "-c", str(path), "settings")
    assert status == 0 and not err and "WARNING" not in out
    assert out.startswith(f"Configuration file  {path}\n")
    lines = dict(re.findall(r"^  ([a-z_]+\.[a-z_]+) +(.*)$", out, re.M))
    assert list(lines) == list(BOOTSTRAP)
    assert lines["web.admin_base_url"] == f'"{URL}"' and lines["web.listen_socket"] == '""'
    assert lines["web.listen_port"] == "8086" and lines["web.trusted_proxies"] == '["127.0.0.1", "::1"]'
    assert out.rstrip().endswith("the time zone: cisco-apps (Navigation > Cisco Apps Administration).")
    assert not (tmp_path / "cisco-umb.db").exists()  # the file alone is read, nothing created


def test_settings_and_check_name_what_the_file_still_sets(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "CiscoApps", lambda key: FakeCiscoApps(key).client())
    path = config_file(tmp_path, OLD_WEB, OLD_CUCM)
    for command in ("settings", "check"):
        status, out, err = main(capsys, "-c", str(path), command)
        assert status == 0 and not err and out.count("WARNING: ") == 3, command
        for name in ("a [cucm] section", "web.timezone = Europe/Paris", "web.login_domain = example.net"):
            assert re.search(rf"WARNING: config\.toml still (has|sets) {re.escape(name)}: ignored", out), (command, name)
        assert "old-pub.example.test" not in out  # not read at all


def test_settings_values_never_reach_the_terminal_as_control_characters(tmp_path):
    cfg = config.load(config_file(tmp_path))
    odd = dataclasses.replace(cfg, web=dataclasses.replace(cfg.web, listen_socket="/x\x1b]0;title\x07\x9b2J"))
    text = cli.setting_text(odd, "web.listen_socket")
    assert not any(c in text for c in "\x1b\x07\x9b") and "\\u001b" in text and "\\x9b" in text


# ----- cisco-umb check -----------------------------------------------------


def test_check_says_whether_the_common_login_answers(tmp_path, capsys):
    cfg, ctx = make(tmp_path)
    ctx.fake.timezone = "Europe/Paris"
    assert run(cli.cmd_check, cfg, ctx) == 0
    out = capsys.readouterr().out
    assert ("Login          cisco-apps answers on /run/cisco-apps.d/cisco-umb/apps.sock: CUCM publisher "
            f"{PUBLISHER}, time zone Europe/Paris\n") in out
    assert f"Database       {tmp_path / 'db'}: OK\n" in out

    cfg, ctx = make(tmp_path)
    ctx.fake.set_cucm(publisher="")  # cisco-apps' own setup is not done yet
    assert run(cli.cmd_check, cfg, ctx) == 0
    assert "CUCM publisher not set up yet, time zone the server's" in capsys.readouterr().out


def test_check_fails_when_cisco_apps_does_not_answer(tmp_path, capsys):
    cfg, ctx = make(tmp_path)
    ctx.fake.down = True
    assert run(cli.cmd_check, cfg, ctx) == 1
    out = capsys.readouterr().out
    assert "does not answer on /run/cisco-apps.d/cisco-umb/apps.sock: nobody can log in (systemctl status cisco-apps)" in out
    assert "Database " in out  # the rest is checked all the same


# ----- cisco-umb serve -----------------------------------------------------


def served(monkeypatch):
    """What serve() builds, without a server: {"config": uvicorn's, "state", "admin"}."""
    built = {}

    class Server:
        def __init__(self, uvicorn_config):
            built["config"] = uvicorn_config

        def run(self):
            pass

    def create_app(state, *, admin=None):
        built["state"], built["admin"] = state, admin
        return object()

    monkeypatch.setattr(server_module, "create_app", create_app)
    monkeypatch.setattr(uvicorn, "Server", Server)
    return built


def test_serve_builds_the_pages_and_says_what_the_file_still_sets(tmp_path, monkeypatch, caplog):
    built = served(monkeypatch)
    path = config_file(tmp_path, OLD_WEB, OLD_CUCM)
    try:
        with caplog.at_level(logging.WARNING):
            assert cli.serve(cli.load_config(path)) == 0
    finally:
        asyncio.run(built["state"].aclose())
    assert built["state"].apps.key == "cisco-umb" and built["admin"].base == URL
    assert (built["config"].host, built["config"].port) == ("127.0.0.1", 8086) and built["config"].uds is None
    assert "config.toml still has a [cucm] section: ignored" in caplog.text
    assert "config.toml still sets web.timezone" in caplog.text and "config.toml still sets web.login_domain" in caplog.text


def test_serve_without_a_public_address_has_no_config_page(tmp_path, monkeypatch):
    built = served(monkeypatch)
    path = config_file(tmp_path)
    path.write_text(path.read_text(encoding="utf-8").replace(URL, ""), encoding="utf-8")
    try:
        assert cli.serve(cli.load_config(path)) == 0
    finally:
        asyncio.run(built["state"].aclose())
    assert built["admin"] is None


def test_refuse_root_only_for_a_database_of_another_user(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    owned = tmp_path / "db"
    owned.mkdir()

    class Stat:
        st_uid = 1001

    real_stat = Path.stat
    monkeypatch.setattr(Path, "stat", lambda self, *a, **k: Stat() if self == owned else real_stat(self, *a, **k))
    with pytest.raises(config.ConfigError, match="not as root"):
        cli.refuse_root(owned / "cisco-umb.db")
    cli.refuse_root(tmp_path / "missing" / "cisco-umb.db")  # not there yet: nothing to spoil
    # Every command, before it opens anything.
    path = tmp_path / "c.toml"
    path.write_text(f'[database]\npath = "{(owned / "cisco-umb.db").as_posix()}"\n', encoding="utf-8")
    for command in ("settings", "check", "serve"):
        status, _, err = main(capsys, "-c", str(path), command)
        assert status == 2 and "sudo -u cisco-umb cisco-umb" in err, command
    assert list(owned.iterdir()) == []


def test_a_database_error_is_reported(tmp_path, monkeypatch, capsys):
    def broken(path):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(cli, "load_config", broken)
    status, _, err = main(capsys, "check")
    assert status == 2 and err == "error: database disk I/O error\n"
