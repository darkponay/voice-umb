"""A fresh install's whole life, from the installer's bootstrap file to an administrator on the config page.

1. deploy/install.sh writes the bootstrap file (config.example.toml, for the host); there is no database yet;
2. serve() starts: the time zone and CUCM come from voice-apps (a stand-in here), nobody typed anything for UMB;
3. a page sends to the host's login page; logged in there, the administrator lands on "About", reads the help, and leaves;
4. "voice-umb check", the installer's last step, says the login answers; "voice-umb settings" lists the file's settings;
5. started again while voice-apps does not run: the pages say so, the settings voice-apps last gave are there.

serve() itself builds the service (uvicorn.Server is replaced by one that serves the app through a TestClient, as Apache
would send it: /umb/ to /ui/, with X-Voice-Umb-Https). Nothing reaches the network."""

from __future__ import annotations

import html
import logging
import os
import re
import stat
import time
from datetime import date
from pathlib import Path

import uvicorn
from starlette.testclient import TestClient
from voiceapps_client import COOKIE
from voiceapps_client.reading import read
from voiceapps_client.testing import PUBLISHER, FakeVoiceApps

from voiceumb import cli
from voiceumb import server as server_module

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "deploy" / "install.sh"
EXAMPLE = ROOT / "config.example.toml"
HOST = "svc.example.test"  # install.sh --host svc.example.test
SITE = f"https://{HOST}"  # what the browser opens
BASE = f"{SITE}/umb"  # web.admin_base_url, as the installer writes it
LOGIN = f"{SITE}/?app=voice-umb"
SOCKET = "/run/voice-umb/http.sock"
ORIGIN = {"Origin": SITE}
APACHE = {"X-Voice-Umb-Https": "1", "X-Forwarded-For": "192.0.2.10"}  # what Apache's HTTPS site adds


def installers_bootstrap(tmp_path: Path) -> tuple[Path, Path]:
    """The bootstrap file as install.sh's bootstrap_file() writes it for HOST: its first line, then config.example.toml,
    with svc.example.net replaced by the host. Only the database's path is moved, from /var/lib/voice-umb (the folder
    state_dir() makes, 0700) to one here. Returns the file and the database's path (not created)."""
    script = INSTALL.read_text(encoding="utf-8")
    # What this function does is what these lines of install.sh do.
    assert r'''printf '# Written by deploy/install.sh on %s for %s.\n' "$(date +%Y-%m-%d)" "$HOST"''' in script
    assert r'''sed "s/svc\.example\.net/$HOST/g" "$CODE/config.example.toml"''' in script
    assert 'install -d -m 700 -o voice-umb -g voice-umb "$STATE"' in script and "STATE=/var/lib/voice-umb" in script
    text = f"# Written by deploy/install.sh on {date.today():%Y-%m-%d} for {HOST}.\n"
    text += EXAMPLE.read_text(encoding="utf-8").replace("svc.example.net", HOST)
    state = tmp_path / "var-lib-voice-umb"
    state.mkdir()
    if os.name == "posix":
        state.chmod(0o700)
    database = state / "voice-umb.db"
    written = 'path = "/var/lib/voice-umb/voice-umb.db"'
    assert text.count(written) == 1
    text = text.replace(written, f'path = "{database.as_posix()}"')
    assert f'admin_base_url = "{BASE}"' in text and f'listen_socket = "{SOCKET}"' in text
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    return path, database


def served(monkeypatch, during):
    """uvicorn.Server as serve() uses it, without a socket: run() calls during(the browser), the service's job running."""
    class Server:
        def __init__(self, config):
            self.config = config

        def run(self):
            assert self.config.uds == SOCKET  # where Apache's ProxyPass sends
            with TestClient(self.config.app, base_url=SITE, headers=APACHE, follow_redirects=False) as client:
                during(client)

    monkeypatch.setattr(uvicorn, "Server", Server)


def ready(client) -> dict:
    """/health, once the service has asked voice-apps for its settings (its job)."""
    for _ in range(500):
        response = client.get("/health")
        if response.json()["login (voice-apps)"] != "not asked yet":
            break
        time.sleep(0.01)
    return response.json()


def words(response) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", response.text)))


def test_a_fresh_install_from_the_installers_file_to_an_administrator_on_the_config_page(tmp_path, monkeypatch, capsys,
                                                                                         caplog):
    monkeypatch.delenv("VOICE_UMB_CONFIG", raising=False)
    caplog.set_level(logging.DEBUG)
    fake = FakeVoiceApps("voice-umb", timezone="Europe/Paris")
    monkeypatch.setattr(cli, "VoiceApps", lambda key: fake.client())  # where serve() and the commands make their client
    states = []
    real_create_app = server_module.create_app
    monkeypatch.setattr(server_module, "create_app", lambda state, **k: states.append(state) or real_create_app(state, **k))

    # ----- 1. the bootstrap file, and no database ----------------------------------------------
    config, database = installers_bootstrap(tmp_path)
    cfg = cli.load_config(config)
    assert not database.exists()  # load_config reads the file alone, creates nothing
    assert cfg.web.admin_base_url == BASE and cfg.web.listen_socket == SOCKET and cfg.database.path == database
    assert cfg.notes == ()

    # ----- 2 and 3. the service, and its pages ----------------------------------------------------
    cookies = []

    def first_day(client):
        assert ready(client) == {"ready": True, "login (voice-apps)": "answers"}
        if os.name == "posix":  # it keeps passwords: UMB's own user only
            assert stat.S_IMODE(database.stat().st_mode) == 0o600
        assert client.get("/ui/").headers["location"] == f"{BASE}/about"
        assert client.get("/ui/about").headers["location"] == LOGIN  # the host's login page
        cookies.append(fake.log_in("jdupont", "Jeanne Dupont", previous_login=("2026-12-01T08:00:00+00:00", "192.0.2.7")))
        client.cookies.set(COOKIE, cookies[0], domain=HOST, path="/")
        about = client.get("/ui/about")
        assert about.status_code == 200 and "Unified Messaging Bridge" in words(about)
        assert read(about).root.first(class_="cuesHeaderTextBold").text == "jdupont"
        assert "last logged in to this server on Tuesday, December 1, 2026 9:00 AM CET, from 192.0.2.7" in words(about)
        for path in ("/ui/help/", "/ui/help/overview", "/ui/help/login"):
            assert client.get(path).status_code == 200, path
        _method, address, fields = read(about).form("logoutForm")
        assert address == f"{BASE}/logout"
        assert client.post("/ui/logout", data=dict(fields), headers=ORIGIN).headers["location"] == LOGIN
        assert client.get("/ui/about").headers["location"].startswith(LOGIN) and not fake.logins

    served(monkeypatch, first_day)
    assert cli.serve(cfg) == 0

    # ----- 4. the commands --------------------------------------------------------------------
    assert cli.main(["-c", str(config), "check"]) == 0
    out = capsys.readouterr().out
    assert f"CUCM publisher {PUBLISHER}, time zone Europe/Paris" in out and f"Database       {database}: OK" in out
    assert cli.main(["-c", str(config), "settings"]) == 0
    out = capsys.readouterr().out
    assert f'"{BASE}"' in out and f'"{SOCKET}"' in out and "WARNING" not in out

    # ----- 5. started again, without voice-apps --------------------------------------------------
    fake.down = True

    def without_voice_apps(client):
        assert ready(client) == {"ready": False, "login (voice-apps)": "does not answer"}
        assert states[-1].shared.timezone == "Europe/Paris" and states[-1].shared.publisher == PUBLISHER
        client.cookies.set(COOKIE, cookies[0], domain=HOST, path="/")
        assert client.get("/ui/about").status_code == 503

    served(monkeypatch, without_voice_apps)
    assert cli.serve(cli.load_config(config)) == 0
    assert len(states) == 2 and cli.main(["-c", str(config), "check"]) == 1

    assert cookies[0] not in caplog.text + capsys.readouterr().out  # the login's cookie: never logged
