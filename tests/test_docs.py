"""The documents say what the code does: its settings, commands, messages and files, word for word. (Their layout, the same in
every application: tests/test_docs_layout.py. The installation from the link: tests/test_deploy.py.)"""

from __future__ import annotations

import json
import re
import time
import tomllib
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from voiceapps_client import pages as common_pages
from voiceapps_client import web as common_web
from voiceapps_client.testing import FakeVoiceApps

from tests.test_deploy import OWN_FILES, OWN_FOLDERS
from voiceumb import __version__, cli, config
from voiceumb.bridge.config import load_config
from voiceumb.config import BOOTSTRAP, OBSOLETE_SECTIONS, OLD_SETTINGS, ConfigError
from voiceumb.server import State, create_app
from voiceumb.store import Store

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "src" / "voiceumb" / "bridge"


def document(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def section(name: str, title: str) -> str:
    """From the heading `title` (its text begins so) to the next one of its level or above."""
    text = document(name)
    found = re.search(rf"^(#+) {re.escape(title)}.*$", text, re.M)
    assert found, (name, title)
    rest = text[found.end():]
    end = re.search(rf"^#{{1,{len(found[1])}}} ", re.sub(r"^ *```.*?^ *```$", lambda m: " " * len(m[0]), rest,
                                                       flags=re.M | re.S), re.M)
    return rest[: end.start()] if end else rest


def first_cells(text: str) -> list[str]:
    return [line.split(" | ")[0].removeprefix("| ") for line in text.split("\n") if line.startswith("| ")][1:]


def test_the_configuration_file_has_a_row_per_setting_with_its_installed_value():
    text = section("docs/reference.md", "Configuration file")
    assert [cell.strip("`") for cell in first_cells(text)] == list(BOOTSTRAP)
    installed = tomllib.loads(document("config.example.toml"))
    for key in BOOTSTRAP:
        name, setting = key.split(".")
        value = installed[name][setting]
        shown = ", ".join(f"`{v}`" for v in (value if isinstance(value, list) else [value]))
        assert f"| `{key}` | {shown} | " in text, key
    # What is Voice Apps' is ignored there, and named to the administrator.
    assert ("- A setting of Voice Apps written in this file is ignored: `voice-umb check` and `voice-umb settings` name "
            "it.\n") in text
    for key in OLD_SETTINGS:
        notes = config.parse({"web": {key.removeprefix("web."): "x"}}, Path("config.toml")).notes
        assert len(notes) == 1 and key in notes[0] and "ignored" in notes[0], key
    for name in OBSOLETE_SECTIONS:
        notes = config.parse({name: {}}, Path("config.toml")).notes
        assert len(notes) == 1 and f"[{name}]" in notes[0] and "ignored" in notes[0], name


def test_the_bridges_settings_are_the_ones_it_reads():
    text = section("docs/reference.md", "The bridge's settings")
    told = {name for cell in first_cells(text) for name in re.findall(r"`(\w+)`", cell)}
    code = (BRIDGE / "config.py").read_text(encoding="utf-8")
    read = set(re.findall(r'\(env, "(\w+)"|env\.get\("(\w+)"', code))
    names = {a or b for a, b in read}
    # The files of the passwords, which compose.yml names; and what never changes inside the container.
    secret = {"CUC_PASSWORD", "STALWART_API_KEY", "HOOK_TOKEN", "CUNI_SECRET"}
    inside = {"DB_PATH", "LISTEN_HOST", "LISTEN_PORT"}
    assert told == names - secret - inside | {"BRIDGE_UID", "BRIDGE_GID", "LISTEN_ADDRESS"}
    for name in secret:
        file = re.search(rf"{name}_FILE: /secrets/(\w+)", document("compose.yml"))[1]
        assert f"`{file}`" in text, name
    # The defaults told are the code's.
    default = load_config({"CUC_URL": "https://cuc.example.net", "CUC_USER": "svc-bridge", "CUC_PASSWORD": "x",
                           "STALWART_URL": "https://mail.example.net", "STALWART_API_KEY": "x",
                           "VOICEMAIL_ADDRESS": "voicemail@example.net"})
    for name in ("LANGUAGE", "AUDIO_FORMAT", "DECOY_PRIVATE", "POLL_SECONDS", "CUC_POLL_SECONDS", "USER_REFRESH_SECONDS",
                 "MISSING_PASSES", "LOG_LEVEL"):
        assert f"| `{name}` | `{str(getattr(default, name.lower())).replace('True', 'true')}` |" in text, name
    assert (default.cuni_renew_hours, default.cuni_lifetime_hours) == (24, 168) and "| `24`, `168` |" in text


def test_every_command_is_told():
    subcommands = next(a for a in cli._parser()._actions if a.dest == "command").choices
    told = first_cells(section("docs/use.md", "Commands"))
    assert sorted(told) == sorted(f"`voice-umb {name}`" for name in subcommands)


def test_the_checks_answer_as_told(tmp_path, capsys, monkeypatch):
    path = tmp_path / "config.toml"
    path.write_text(document("config.example.toml").replace("/var/lib/voice-umb", tmp_path.as_posix()), encoding="utf-8")
    fake = FakeVoiceApps("voice-umb", timezone="Europe/Paris")
    fake.set_cucm(publisher="cucm-pub.example.net")
    monkeypatch.setattr(cli, "VoiceApps", lambda key: fake.client())
    assert cli.main(["-c", str(path), "check"]) == 0
    out = capsys.readouterr().out
    login = next(line for line in out.split("\n") if line.startswith("Login"))
    told = section("docs/setup.md", "Check that it works")
    assert f"   {login}\n" in told and re.sub(r"\S+:", "/var/lib/voice-umb/voice-umb.db:", next(
        line for line in out.split("\n") if line.startswith("Database"))) in told
    assert f'"System version: {__version__}"' in told
    assert f"Unified Messaging Bridge {__version__} is installed and running." in section("docs/setup.md", "Install")

    state = State(config.load(path), store=Store(tmp_path / "health.db"), apps=fake.client())
    with TestClient(create_app(state)) as client:
        for _ in range(500):  # once the service has asked voice-apps for its settings
            if (answer := client.get("/health")).json()["ready"]:
                break
            time.sleep(0.01)
        assert f"`{json.dumps(answer.json(), separators=(',', ':'))}`" in section("docs/troubleshoot.md", "First checks")


@pytest.mark.parametrize("said, data", [
    ("unknown setting(s) in [web]: ", {"web": {"listen_sockt": ""}}),
    ("unknown section or setting at top level: ", {"wbe": {}}),
    ("web.admin_base_url must be an https:// address such as ", {"web": {"admin_base_url": "http://svc.example.net/umb"}}),
])
def test_the_configurations_errors_are_the_ones_told(said, data):
    with pytest.raises(ConfigError) as error:
        config.parse(data, Path("config.toml"))
    assert str(error.value).startswith(said)
    assert f"`{said}...`" in section("docs/troubleshoot.md", "The service does not start")


def test_the_other_messages_told_are_in_the_code():
    text = document("docs/troubleshoot.md")
    code = "\n".join(p.read_text(encoding="utf-8") for p in [*(ROOT / "src").rglob("*.py"), ROOT / "deploy" / "install.sh"])
    code += "".join(Path(module.__file__).read_text(encoding="utf-8") for module in (common_web, common_pages))
    code += (Path(common_web.__file__).parent / "__init__.py").read_text(encoding="utf-8")
    for message in (
        "configuration file not found: ", "invalid TOML: ", "cannot open the database ", "cannot create the database folder ",
        "was created by a newer version of UMB", "run voice-umb as the owner of ",
        "The common login of this server does not answer", "HTTPS only.", "Form refused (wrong origin).",
        "Form refused (expired page).", "This page is not available now.", "The requested page does not exist.",
        "An error has occurred", "refused a keep-alive for ", "config page enabled at ",
        "voice-apps' settings: CUCM publisher ", "voice-apps does not answer on ", "voice-apps answers again on ",
        "voice-apps is not installed", "UMB did not start", "Apache refused UMB's snippets: they were taken back",
        "Apache refuses its configuration (not UMB's snippets: unchanged)", "a ServerAlias of theirs must name ",
        "the shared login does not answer UMB", "UMB is installed for ",
        "voice-apps-update failed (above)", "cannot read ",
        "sync failed for ", "mailboxes of ", " could not be read: ", "import of message ", "sync of message ",
        "configuration error: ", "user refresh failed: ", " has no Stalwart account yet", " has no inbox or trash folder",
        " is gone, look ", " could not be restored yet", "CUNI subscribe failed, polling only: ", "voice message failed: ",
    ):
        assert message in code, message
        assert message.strip() in text, message


def test_every_refusal_of_email_to_voicemail_is_told():
    text = section("docs/troubleshoot.md", "The errors of email to voicemail")
    code = (BRIDGE / "hook.py").read_text(encoding="utf-8")
    refusals = re.findall(r'(?:HookFailure|_reject)\(\s*\d{3}, f?"([^"]+)"', code)
    refusals += re.findall(r'"status": \d{3}, "message": "([^"]+)"', (BRIDGE / "web.py").read_text(encoding="utf-8"))
    assert len(refusals) == 10
    values = {"{MAX_WAV_BYTES >> 20}": "30", "{MAX_MINUTES}": "10", "{extension}": "...", "{err}": "...",
              "{', '.join(sent)}": "..."}
    for refusal in refusals:
        for name, value in values.items():
            refusal = refusal.replace(name, value)
        assert f'"{refusal}"' in text, refusal


def test_the_uninstall_removes_everything_the_installer_writes():
    commands = re.search(r"```bash\n(.*?)```", section("docs/setup.md", "Uninstall"), re.S)[1]
    removed = {word.replace("$site", "svc") for line in commands.split("\n") if line.startswith("rm ")
               for word in line.split("#")[0].split()[2:]}
    assert {*OWN_FILES, *OWN_FOLDERS} <= removed
    assert "gpasswd -d www-data voice-umb" in commands and "userdel voice-umb" in commands
    assert commands.index("voice-umb.toml") < commands.index("\nvoice-apps-update ")
    # And the reference tells where each of them is.
    files = section("docs/reference.md", "Files and folders")
    for path in OWN_FILES:
        assert f"`{path}`" in files, path


def test_no_document_names_what_does_not_exist_yet_as_a_phase():
    for path in [ROOT / "README.md", *(ROOT / "docs").rglob("*.md")]:
        assert not re.search(r"\bphases? \d", path.read_text(encoding="utf-8"), re.I), path.name
