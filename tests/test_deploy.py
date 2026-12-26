"""The installer (deploy/install.sh), the bootstrap file it writes (config.example.toml), the
systemd unit, the two Apache snippets and the product file (the shared login): PDM's
checks, and the voice-apps contract (voice-apps' docs/developers/contract.md, level 8):
voice-apps owns every Debian package, Apache, its modules, the host's two sites and CUCM's images;
UMB's installer requires it, installs no package, takes the sites' name and the host's from it
(voice-apps-update --site, --host), checks the host before any change, adds only its own snippets (in
the sites' folders, which it checks) and its product file, restarts Apache only after a change
and a passed configtest, and says at the end whether the shared login answers."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import pytest
from voiceapps_client import COOKIE, pages

from voiceumb import config as config_mod
from voiceumb.config import BOOTSTRAP

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy"
INSTALL = DEPLOY / "install.sh"
# The bootstrap file's example (as tests.test_cli's EXAMPLE, without importing the command line).
EXAMPLE = ROOT / "config.example.toml"
UNIT = DEPLOY / "systemd" / "voice-umb.service"
PORT_80 = DEPLOY / "apache" / "voice-umb.conf"
PORT_443 = DEPLOY / "apache" / "voice-umb-ssl.conf"
PRODUCT = DEPLOY / "voice-apps" / "voice-umb.toml"
# README.md and docs/, the Docker bridge's own documents (docs/bridge/) included.
DOCUMENTS = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
WEB = ROOT / "src" / "voiceumb" / "web"
# What voice-apps provides at each level in /var/www/voice-apps/cucm/ (its docs/developers/contract.md, "CUCM's
# images"; its bin/voice-apps-update, CUCM_IMAGES): levels 2 (PRC's preset), 3 (the Debian packages), 4 and 5
# (the presets of CLM and STM), 6 (the shared login) and 7 (the pages' common parts) add no
# image, 8 those of the pages' kit. A page that needs another image needs the voice-apps level that adds it:
# add that level's names here, and raise VOICE_APPS_LEVEL in deploy/install.sh.
LEVEL_1_IMAGES = frozenset({
    "HeaderBegLTR.gif", "HeaderMidLTR.gif", "HeaderEndLTR.gif", "ciscoLogo12pxMargin.gif", "down-arrow.gif",
    "menuItemBg.gif", "toolbarGradient.gif", "Save24.gif", "RowDelete24.gif", "Delete24.gif", "New24.gif",
    "Back24.gif", "Information24.gif", "Warning24.gif", "Stop24.gif", "About24.gif", "required.gif",
    "SortAscending16.gif", "RowSelectAll24.gif", "Unlock24.gif", "Play24.gif", "masthead.jpg",
    "directory_number.gif", "favicon.ico", "ciscologo.gif",
})
LEVEL_8_IMAGES = LEVEL_1_IMAGES | {
    "Next24.gif", "Copy24.gif", "Reset24.gif", "Restart24.gif", "appconf24.gif", "RowClearAll24.gif",
    "ResetFacDefaults24T.gif", "Refresh24.gif", "Submit24.gif", "Deploy24T.gif", "SortDescending16.gif",
    "FirstOn.gif", "PrevOn.gif", "NextOn.gif", "LastOn.gif", "wait.gif", "Add16T.gif", "Subtract16T.gif",
}
VOICE_APPS_IMAGES = {**{level: LEVEL_1_IMAGES for level in range(1, 8)}, 8: LEVEL_8_IMAGES}
BASH = shutil.which("bash")
needs_bash = pytest.mark.skipif(BASH is None, reason="no bash here")


# ----- the bootstrap file and the installer -----------------------------------------------


def bootstrap_part(host: str = "svc.example.net") -> str:
    """What deploy/install.sh writes: config.example.toml, for this host."""
    return EXAMPLE.read_text(encoding="utf-8").replace("svc.example.net", host)


def test_the_installers_bootstrap_file_has_only_bootstrap_settings(tmp_path):
    data = tomllib.loads(bootstrap_part())
    keys = {f"{section}.{name}" for section, values in data.items() for name in values}
    assert keys == {"database.path", "web.listen_socket", "web.listen_host", "web.listen_port", "web.trusted_proxies",
                    "web.admin_base_url"}
    assert keys <= set(BOOTSTRAP)
    path = tmp_path / "config.toml"
    path.write_text(bootstrap_part("voice.example.test"), encoding="utf-8")
    cfg = config_mod.load(path)
    assert cfg.web.admin_base_url == "https://voice.example.test/umb"
    assert cfg.database.path.as_posix() == "/var/lib/voice-umb/voice-umb.db"
    assert cfg.notes == ()


def test_the_example_holds_the_bootstrap_settings_only():
    data = tomllib.loads(EXAMPLE.read_text(encoding="utf-8"))
    assert {f"{s}.{n}" for s, values in data.items() for n in values} == set(BOOTSTRAP)
    assert "Fallbacks" not in EXAMPLE.read_text(encoding="utf-8")


def test_the_installer_writes_the_whole_example():
    script = INSTALL.read_text(encoding="utf-8")
    assert 'sed "s/svc\\.example\\.net/$HOST/g" "$CODE/config.example.toml"' in script
    assert "MARKER" not in script and "Fallbacks" not in script
    assert "\r\n" not in script and script.startswith("#!/usr/bin/env bash\n")
    assert "set -euo pipefail" in script and "--dry-run" in script
    assert "setup-code" not in script and "runuser -u voice-umb" in script
    # No secret file at any point: nothing creates a secrets folder or writes a password.
    # (the only other mentions: the local files a test checkout may hold, never copied)
    copied = script.replace("--exclude=./secrets", "").replace("config.toml, secrets/, a voice-umb.db", "")
    assert "secrets" not in copied
    assert "ask-password" not in script and "cucm_password" not in script and "cuc_password" not in script


@needs_bash
def test_the_installer_is_valid_bash():
    result = subprocess.run([BASH, "-n", INSTALL.name], cwd=INSTALL.parent, capture_output=True,
                            text=True, timeout=60)
    assert result.returncode == 0, result.stderr


@needs_bash
def test_the_installers_help_is_its_whole_header_comment():
    """usage() prints the header comment: from its second line up to its first blank line."""
    lines = INSTALL.read_text(encoding="utf-8").split("\n")
    end = next(n for n, line in enumerate(lines) if not line.startswith("#"))  # the 1-based last header line
    assert lines[end] == ""  # the header ends on a blank line, where usage()'s sed range stops
    assert "    sed -n '2,/^$/s/^# \\{0,1\\}//p' \"$0\"   # the comment above, up to its first blank line" in lines
    result = subprocess.run([BASH, INSTALL.name, "--help"], cwd=INSTALL.parent, stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stdout.split("\n")[:-1] == [re.sub(r"^# ?", "", line) for line in lines[1:end]]
    assert result.stdout.startswith("Install or update UMB on Debian 13, on a host set up by voice-apps.")


def test_the_systemd_unit():
    unit = UNIT.read_text(encoding="utf-8")
    assert "StateDirectoryMode=0700" in unit and "LoadCredential" not in unit  # no secret given to the service
    after = re.search(r"^After=(.*)$", unit, re.M).group(1).split()
    assert "voice-apps.service" in after and "Requires=" not in unit  # UMB starts without it
    assert "RestartForceExitStatus" not in unit  # no setting needs a restart
    # A hook in progress may finish; on the host it shares with PDM, UMB yields first.
    assert "\nTimeoutStopSec=30\n" in unit and re.search(r"^MemoryMax=\d+M$", unit, re.M)


def test_the_bootstrap_file_the_unit_the_snippets_and_the_installer_agree_on_the_socket():
    socket = tomllib.loads(EXAMPLE.read_text(encoding="utf-8"))["web"]["listen_socket"]
    assert socket == "/run/voice-umb/http.sock"
    unit = UNIT.read_text(encoding="utf-8")
    assert "\nRuntimeDirectory=voice-umb\n" in unit and "\nUser=voice-umb\nGroup=voice-umb\n" in unit
    assert "\nExecStart=/opt/voice-umb/venv/bin/voice-umb --config /etc/voice-umb/config.toml serve\n" in unit
    for path in (PORT_80, PORT_443):
        sockets = re.findall(r'^ProxyPass +\S+ "unix:([^|"]+)\|', path.read_text(encoding="utf-8"), re.M)
        assert sockets and set(sockets) == {socket}, path.name
    assert f"\nSOCKET={socket}\n" in INSTALL.read_text(encoding="utf-8")


def test_the_login_cookie_is_let_through_to_voice_umb_only_over_https():
    """voice-apps' site takes the login's cookie away from every request, except where an application says it uses it:
    in UMB's HTTPS snippet, for its pages, and nowhere else."""
    ssl = PORT_443.read_text(encoding="utf-8")
    block = re.search(r"^<Location /umb/>\n(.*?)^</Location>\n", ssl, re.M | re.S).group(1)
    assert 'SetEnvIf Request_URI "^" voice_apps_login' in block and ssl.count("voice_apps_login") == 1
    assert "__Host-" not in ssl  # UMB has no cookie of its own


def test_the_hook_and_cuni_never_get_the_login_cookie_nor_need_it():
    """Unity Connection and Stalwart call UMB on port 80, without any administrator's login: their snippet neither
    asks for the cookie, nor sets or edits one, nor sends them to the login page."""
    text = PORT_80.read_text(encoding="utf-8")
    for word in ("voice_apps_login", COOKIE, "Cookie", "Auth", "/?app="):
        assert word not in text, word
    for path in ("/umb/hook/", "/umb/cuni"):
        block = re.search(rf"^<Location {path}>\n(.*?)^</Location>\n", text, re.M | re.S).group(1)
        assert "\n    Require all granted\n" in block, path


def test_the_docker_bridge_runs_with_python_alone(tmp_path):
    """The bridge (src/voiceumb/bridge/) is copied into its image without any library (Dockerfile), voice-apps' included:
    it must start without them. -S: no site-packages; -E: no PYTHONPATH."""
    assert "pip" not in (ROOT / "Dockerfile").read_text(encoding="utf-8")
    modules = sorted(f"voiceumb.bridge.{path.stem}" for path in (ROOT / "src/voiceumb/bridge").glob("*.py")
                     if path.stem not in ("__init__", "__main__"))
    code = (f"import sys; sys.path.insert(0, {str(ROOT / 'src')!r})\n"
            f"import {', '.join(modules)}\n"
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('voiceapps_client', 'httpx', 'starlette')))")
    result = subprocess.run([sys.executable, "-S", "-E", "-B", "-c", code], cwd=tmp_path, capture_output=True, text=True,
                            timeout=60)
    assert result.returncode == 0 and result.stdout.strip() == "[]", result.stderr


# ----- the voice-apps contract ----------------------------------------------------------


def function(script: str, name: str) -> str:
    """The body of the installer's shell function NAME."""
    found = re.search(rf"^{name}\(\) \{{\n(.*?)^\}}\n", script, re.M | re.S)
    assert found, name
    return found.group(1)


def test_the_installer_requires_voice_apps_first_and_checks_the_login_last():
    script = INSTALL.read_text(encoding="utf-8")
    lines = script.split("\n")
    assert "VOICE_APPS=/usr/local/sbin/voice-apps-update" in lines and "VOICE_APPS_LEVEL=8" in lines
    assert "APPS=/etc/voice-apps.d" in lines
    assert any(line.startswith("PRODUCT=$APPS/voice-umb.toml ") for line in lines)
    # The sites' name and the host's are voice-apps' own: never worked out here, never written in
    # (the one exception: a dry run without voice-apps takes the host's first label).
    assert any(line.startswith('SITE="" ') for line in lines)
    assert sorted(set(re.findall(r"\bSITE=(\S+)", script))) == ['""', '$("$VOICE_APPS"', "${HOST%%.*}"]
    voice_apps = function(script, "voice_apps")
    assert 'SITE=$("$VOICE_APPS" --site 2>/dev/null || true)' in voice_apps
    assert 'APPS_HOST=$(lower "$("$VOICE_APPS" --host 2>/dev/null || true)")' in voice_apps
    assert '"$VOICE_APPS" --require "$VOICE_APPS_LEVEL"' in voice_apps
    shared_login = function(script, "shared_login")
    assert '    place voice-apps/voice-umb.toml "$PRODUCT"\n    if ! run "$VOICE_APPS"; then\n' in shared_login
    steps = [line.strip() for line in function(script, "main").splitlines()]
    order = ["check_system", "voice_apps", "find_code", "find_host", "system_user", "copy_code",
             "python_env", "state_dir", "bootstrap_file", "service", "apache", "shared_login", "check_login"]
    assert [step for step in steps if re.fullmatch(r"[a-z_]+", step)] == order


def test_the_wheel_is_built_without_an_earlier_builds_files():
    """pip builds in $SRC and in voice-apps' library, whose build/ setuptools reuses and never empties: a module
    deleted upstream would stay in the wheel. python_env removes both just before; the library first, from its
    folder."""
    lines = function(INSTALL.read_text(encoding="utf-8"), "python_env").splitlines()
    pip = [i for i, line in enumerate(lines) if line.startswith('    run "$VENV/bin/pip" install ')]
    assert [lines[i].rsplit(" ", 1)[1] for i in pip] == ['"$VOICE_APPS_CLIENT"', '"$SRC"'] and pip[1] == pip[0] + 1
    assert lines.index('    run rm -rf "$SRC/build" "$VOICE_APPS_CLIENT/build"') < pip[0]


def test_the_library_is_never_asked_of_a_package_index():
    """voice-apps' library is on no index: a package of its name there would be someone else's."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    wanted = [*project["dependencies"], *(d for extra in project.get("optional-dependencies", {}).values() for d in extra)]
    assert wanted and not any("voice" in d.lower() for d in wanted)


def test_the_installer_says_how_to_run_it_as_root():
    """As docs/develop.md, "Install by hand", runs it: bash $0, as root, works whether or not the file is executable (a copy or a
    checkout may have lost its mode); "sudo $0" would not, and sudo may not be set up for the admin."""
    check_system = function(INSTALL.read_text(encoding="utf-8"), "check_system")
    assert ('die "run as root (su - or sudo -i first, then bash $0), or with --dry-run to see the steps"'
            in check_system)
    assert "sudo $0" not in check_system


def test_the_bootstrap_file_has_no_host_logic_left():
    """The host is find_host()'s, checked before anything is changed: bootstrap_file only uses it."""
    body = function(INSTALL.read_text(encoding="utf-8"), "bootstrap_file")
    assert "admin_base_url" not in body and "found" not in body
    assert '"$HOST"' in body


def test_the_installer_leaves_apache_and_the_hosts_sites_to_voice_apps():
    script = INSTALL.read_text(encoding="utf-8")
    for word in ("a2enmod", "a2ensite", "a2dissite", "sites-available", "sites-enabled", "ssl-cert", "PACKAGES"):
        assert word not in script, word
    # No Debian package at all, git included: voice-apps installs them (level 3).
    for word in ("apt-get", "apt ", "dpkg", "packages()"):
        assert word not in script, word
    # Never the host's two site files, never voice-apps' folder: the only .conf files it names are
    # UMB's two snippets.
    assert "$SITE.conf" not in script and "$SITE-ssl.conf" not in script
    assert set(re.findall(r"[\w$-]+\.conf\b", script)) == {"voice-umb.conf", "voice-umb-ssl.conf"}
    assert not re.search(r"install -d[^\n]*(\$APPS|voice-apps\.d)", script)
    # It writes UMB's two snippets and its product file, and nothing else of Apache's or voice-apps'.
    assert re.findall(r"^ *place (\S+) (\S+)$", script, re.M) == [
        ("apache/voice-umb.conf", '"$APACHE/$SITE.d/voice-umb.conf"'),
        ("apache/voice-umb-ssl.conf", '"$APACHE/$SITE-ssl.d/voice-umb-ssl.conf"'),
        ("voice-apps/voice-umb.toml", '"$PRODUCT"'),
    ]
    assert sorted(path.name for path in (DEPLOY / "apache").iterdir()) == ["voice-umb-ssl.conf", "voice-umb.conf"]


def test_apache_is_restarted_only_after_a_change_and_a_passed_configtest():
    script = INSTALL.read_text(encoding="utf-8")
    apache = function(script, "apache")
    assert script.count("systemctl restart apache2") == 1 and "reload apache2" not in script
    unchanged = apache.index('if [ "$CHANGED" = 0 ] && [ "$GROUP_CHANGED" = 0 ]; then')
    configtest = apache.index("if ! run apache2ctl configtest; then")
    back = apache.index("        take_back\n")
    restart = apache.index("    run systemctl restart apache2")
    assert unchanged < configtest < back < restart
    assert 'die "Apache refused UMB\'s snippets: they were taken back, Apache was not restarted"' in apache


# The installer's functions run for real (bash), with these stand-ins: each logs its call to $CALLS.
# apache2ctl exits with the next code of $CONFIGTEST (0 once they are used up); id gives www-data's
# groups ($WWW_GROUPS); voice-apps-update gives its level ($FAKE_LEVEL), its sites' name ($FAKE_SITE)
# and its host ($FAKE_HOST), and opens the login to the products (exit $FAKE_UPDATE).
STAND_INS = {
    "apache2ctl": 'echo "apache2ctl $*" >> "$CALLS"\n'
                  'n=$(grep -c "^apache2ctl" "$CALLS")\n'
                  'code=$(printf "%s\\n" $CONFIGTEST | sed -n "${n}p")\n'
                  'exit "${code:-0}"\n',
    "systemctl": 'echo "systemctl $*" >> "$CALLS"\n',
    "usermod": 'echo "usermod $*" >> "$CALLS"\n',
    "voice-apps-update": 'echo "voice-apps-update $*" >> "$CALLS"\n'
                         'level=${FAKE_LEVEL:-8}\n'
                         'case "${1:-}" in\n'
                         '    --version) echo "voice-apps 1.1.0 (level $level)" ;;\n'
                         '    --require) [ "$2" -le "$level" ] ;;\n'
                         '    --site) echo "${FAKE_SITE-voice}" ;;\n'
                         '    --host) echo "${FAKE_HOST-voice.example.test}" ;;\n'
                         '    "") exit "${FAKE_UPDATE:-0}" ;;\n'
                         '    *) exit 2 ;;\n'
                         'esac\n',
    "id": '[ "$1" = -nG ] && echo "$WWW_GROUPS"\n',
}
# voice-apps' sites and host for the tests: not the example's (svc, svc.example.net), so that the
# snippets are seen to be written for them.
SITE = "voice"
HOST = "voice.example.test"
SITE_80 = f"apache/{SITE}.d/voice-umb.conf"
SITE_443 = f"apache/{SITE}-ssl.d/voice-umb-ssl.conf"


def host(tmp_path: Path, *, folders: bool = True) -> Path:
    """A host where voice-apps is installed, under tmp_path: the two sites' .d folders (unless not
    FOLDERS), its own folder, and the stand-ins."""
    for folder in ("bin", "apps", *((f"apache/{SITE}.d", f"apache/{SITE}-ssl.d") if folders else ())):
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
    for name, body in STAND_INS.items():
        (tmp_path / "bin" / name).write_text("#!/bin/sh\n" + body, encoding="utf-8")
        (tmp_path / "bin" / name).chmod(0o755)
    return tmp_path


def installer(tmp_path: Path, commands: str, *, www_groups: str = "www-data", configtest: str = "",
              folders: bool = True, **env: str) -> tuple[subprocess.CompletedProcess, list[str]]:
    """Runs COMMANDS in bash with deploy/install.sh's settings and functions (not its main), for
    HOST and SITE, on the host of host(tmp_path, folders=FOLDERS) (its own files under etc/ there);
    and the calls the stand-ins logged. ENV: the stand-ins' settings (FAKE_...)."""
    host(tmp_path, folders=folders)
    script = INSTALL.read_text(encoding="utf-8")
    assert script.endswith("\nmain\n")
    functions = tmp_path / "install-functions.sh"
    functions.write_text(script[: -len("main\n")], encoding="utf-8")
    calls = tmp_path / "calls"
    calls.write_text("", encoding="utf-8")
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
           "TMPDIR": str(tmp_path), "CALLS": str(calls), "WWW_GROUPS": www_groups, "CONFIGTEST": configtest,
           "T": str(tmp_path), "FUNCTIONS": str(functions), "REPO": str(ROOT), **env}
    setup = ('source "$FUNCTIONS"\nAPACHE=$T/apache APPS=$T/apps PRODUCT=$T/apps/voice-umb.toml '
             'VOICE_APPS=$T/bin/voice-apps-update ETC=$T/etc CONFIG=$T/etc/config.toml\n'
             'VOICE_APPS_CLIENT=$T/client CHECK_PAUSE=0\n'
             f'CODE=$REPO HOST={HOST} SITE={SITE}\n')
    result = subprocess.run([BASH, "-c", setup + commands], cwd=tmp_path, env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, timeout=60)
    return result, [line.strip() for line in calls.read_text(encoding="utf-8").splitlines()]


def placed(text: str, host: str = HOST, site: str = SITE) -> str:
    """What place() writes from a file of deploy/: the example host svc.example.net becomes the host,
    and the sites' name svc (a word: svc.d/, svc-ssl.d...) the name of voice-apps' sites. The host is
    held aside meanwhile, since it holds the sites' name."""
    held = text.replace("svc.example.net", "\0")
    return re.sub(r"\bsvc\b", site, held).replace("\0", host)


def for_host(path: Path) -> str:
    """A file of deploy/ as place() writes it for HOST and SITE."""
    return placed(path.read_text(encoding="utf-8"))


def test_place_writes_the_snippets_for_voice_apps_host_and_sites():
    script = INSTALL.read_text(encoding="utf-8")
    # What placed() does is what these lines of install.sh do.
    assert "\nEXAMPLE_HOST_RE='svc\\.example\\.net' " in script and "\nEXAMPLE_SITE_RE='\\bsvc\\b' " in script
    assert ('    sed -e "s/$EXAMPLE_HOST_RE/\\n/g" -e "s/$EXAMPLE_SITE_RE/$SITE/g" -e "s/\\n/$HOST/g" "$file" > "$new"'
            in function(script, "place"))
    port_80, port_443 = for_host(PORT_80), for_host(PORT_443)
    assert f"/etc/apache2/{SITE}.d/voice-umb.conf" in port_80 and f"http://{HOST}/umb/cuni" in port_80
    assert f'"https://{HOST}/umb$1"' in port_80
    assert f"/etc/apache2/{SITE}-ssl.d/voice-umb-ssl.conf" in port_443 and f"https://{HOST}/umb" in port_443
    for text in (port_80, port_443):
        assert not re.search(r"\bsvc\b|example\.net", text), text
        assert set(re.findall(r"https?://([^/\s\"']+)", text)) == {HOST, "voice-umb", "localhost"}, text
    # Every host the snippets name is the example's (or the backend's, voice-umb, or localhost in a
    # comment), and every IP address a documentation one: a real host's is never written there.
    for path in (PORT_80, PORT_443):
        text = path.read_text(encoding="utf-8")
        assert set(re.findall(r"https?://([^/\s\"']+)", text)) == {"svc.example.net", "voice-umb", "localhost"}
        for address in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text):
            assert address.startswith(("192.0.2.", "198.51.100.", "203.0.113.", "127.")), (path.name, address)


@needs_bash
def test_a_first_install_places_the_snippets_and_the_product_file_and_restarts_apache_once(tmp_path):
    result, calls = installer(tmp_path, "apache; shared_login")
    assert result.returncode == 0, result.stderr
    assert calls == ["usermod -aG voice-umb www-data", "apache2ctl configtest", "systemctl restart apache2",
                     "voice-apps-update"]
    assert (tmp_path / SITE_80).read_text(encoding="utf-8") == for_host(PORT_80)
    assert f'"https://{HOST}/umb$1"' in for_host(PORT_80)
    assert (tmp_path / SITE_443).read_text(encoding="utf-8") == for_host(PORT_443)
    assert (tmp_path / "apps/voice-umb.toml").read_bytes() == PRODUCT.read_bytes()
    if os.name == "posix":
        for path in (SITE_80, SITE_443, "apps/voice-umb.toml"):
            assert (tmp_path / path).stat().st_mode & 0o777 == 0o644, path
    # Again, www-data now in the group: nothing changed, Apache is left alone; voice-apps-update runs all the same.
    result, calls = installer(tmp_path, "apache; shared_login", www_groups="www-data voice-umb")
    assert result.returncode == 0, result.stderr
    assert calls == ["voice-apps-update"]
    assert "Apache: nothing changed, not restarted" in result.stdout
    assert f"{tmp_path}/{SITE_80}: unchanged" in result.stdout  # as bash names it: $T/apache/...


@needs_bash
def test_apache_needs_the_folders_of_voice_apps_sites(tmp_path):
    """The snippets go in the folders voice-apps made for its sites: without them, nothing is written
    (a dry run says so and goes on)."""
    result, calls = installer(tmp_path, "apache; echo not reached", folders=False)
    assert result.returncode == 1 and "not reached" not in result.stdout and calls == []
    assert f"error: {tmp_path}/apache/{SITE}.d is not there: voice-apps makes it (its deploy/install.sh)" in (
        result.stderr)
    result, calls = installer(tmp_path, "DRY_RUN=1; apache; echo reached", folders=False)
    assert result.returncode == 0 and result.stdout.endswith("reached\n"), result.stderr
    for folder in (f"{SITE}.d", f"{SITE}-ssl.d"):
        assert (f"WARNING: {tmp_path}/apache/{folder} is not there (voice-apps makes it): without --dry-run, it "
                "stops here") in result.stderr
    assert calls == [] and not (tmp_path / SITE_80).exists()


@needs_bash
def test_a_failed_voice_apps_update_is_a_warning(tmp_path):
    """The product file is written; a voice-apps-update that fails does not stop UMB's install."""
    result, calls = installer(tmp_path, "shared_login; echo DONE", FAKE_UPDATE="1")
    assert result.returncode == 0 and "DONE" in result.stdout, result.stderr
    assert calls == ["voice-apps-update"]
    assert ("WARNING: voice-apps-update failed (above): nobody may be able to log in to UMB yet; run "
            f"{tmp_path}/bin/voice-apps-update once fixed") in result.stderr
    assert (tmp_path / "apps/voice-umb.toml").read_bytes() == PRODUCT.read_bytes()


@needs_bash
def test_a_file_of_version_0_1_is_shown_and_replaced_unless_told(tmp_path):
    """The shared login needs the new snippet and product file: replaced, each kept as .bak, without a terminal too. The
    admin may say no, and is warned."""
    host(tmp_path)
    old = "# UMB's file of version 0.1\n"
    (tmp_path / SITE_80).write_text(for_host(PORT_80), encoding="utf-8")
    for path in (SITE_443, "apps/voice-umb.toml"):
        (tmp_path / path).write_text(old, encoding="utf-8")
    result, calls = installer(tmp_path, "ask() { return 1; }; apache; shared_login", www_groups="www-data voice-umb")
    assert result.returncode == 0 and calls == ["voice-apps-update"], result.stderr
    for path in (SITE_443, "apps/voice-umb.toml"):
        assert (tmp_path / path).read_text(encoding="utf-8") == old
        assert (f"WARNING: {tmp_path}/{path}: kept as it is; UMB's login may not work with it") in result.stderr
    result, calls = installer(tmp_path, "apache; shared_login", www_groups="www-data voice-umb")
    assert result.returncode == 0 and "WARNING" not in result.stderr, result.stderr
    assert calls == ["apache2ctl configtest", "systemctl restart apache2", "voice-apps-update"]
    assert (tmp_path / SITE_443).read_text(encoding="utf-8") == for_host(PORT_443)
    assert (tmp_path / "apps/voice-umb.toml").read_bytes() == PRODUCT.read_bytes()
    for path in (SITE_443, "apps/voice-umb.toml"):
        assert f"{tmp_path}/{path} differs from UMB's version:" in result.stdout
        assert f"Replace {tmp_path}/{path} (kept as {tmp_path}/{path}.bak)? [Y/n] -> y" in result.stdout
        assert (tmp_path / f"{path}.bak").read_text(encoding="utf-8") == old
    assert "      +shared_login = true\n" in result.stdout


@needs_bash
def test_the_last_step_tells_whether_the_login_answers(tmp_path):
    result, _ = installer(tmp_path, "DRY_RUN=1 VENV=/venv CONFIG=/etc/config.toml; check_login")
    assert result.returncode == 0, result.stderr
    assert "would run: runuser -u voice-umb -- /venv/bin/voice-umb -c /etc/config.toml check\n" in result.stdout
    # The service of voice-apps opens UMB's socket after its update: a few tries.
    third = 'runuser() { echo x >> "$CALLS"; [ "$(wc -l < "$CALLS")" -ge 3 ] || { echo "no answer"; return 1; }; }\n'
    result, calls = installer(tmp_path, third + "check_login; echo DONE")
    assert result.returncode == 0 and "it answers" in result.stdout and "DONE" in result.stdout, result.stderr
    assert len(calls) == 3 and "WARNING" not in result.stderr
    result, _ = installer(tmp_path, 'runuser() { echo "Login does not answer"; return 1; }\ncheck_login; echo DONE')
    assert result.returncode == 0 and "DONE" in result.stdout and "    Login does not answer" in result.stdout
    assert "WARNING: the shared login does not answer UMB (above): systemctl status voice-apps" in result.stderr


@needs_bash
def test_snippets_apache_refuses_are_taken_back_and_apache_is_not_restarted(tmp_path):
    """On a host UMB shares, a failed configtest never leaves its snippets in place: the one it
    replaced comes back from its .bak, the new one is removed (an older .bak beside it stays one),
    and Apache keeps running as it was."""
    host(tmp_path)
    earlier = "# UMB's snippet of an earlier version\n"
    (tmp_path / SITE_80).write_text(earlier, encoding="utf-8")
    stale = tmp_path / f"{SITE_443}.bak"
    stale.write_text("# a copy of long ago\n", encoding="utf-8")
    # Apache refuses the result, then takes it without them.
    result, calls = installer(tmp_path, "apache; echo not reached",
                              www_groups="www-data voice-umb", configtest="1 0")
    assert result.returncode == 1 and "not reached" not in result.stdout
    assert "error: Apache refused UMB's snippets: they were taken back, Apache was not restarted" in result.stderr
    assert calls == ["apache2ctl configtest", "apache2ctl configtest"]
    assert (tmp_path / SITE_80).read_text(encoding="utf-8") == earlier
    assert not (tmp_path / SITE_443).exists()
    assert stale.read_text(encoding="utf-8") == "# a copy of long ago\n"


@needs_bash
def test_www_datas_new_group_alone_restarts_apache_after_its_configtest(tmp_path):
    host(tmp_path)
    (tmp_path / SITE_80).write_text(for_host(PORT_80), encoding="utf-8")
    (tmp_path / SITE_443).write_text(for_host(PORT_443), encoding="utf-8")
    result, calls = installer(tmp_path, "apache")
    assert result.returncode == 0, result.stderr
    assert calls == ["usermod -aG voice-umb www-data", "apache2ctl configtest", "systemctl restart apache2"]
    # An Apache that refuses its configuration for another reason: nothing to take back, no restart.
    result, calls = installer(tmp_path, "apache", configtest="1")
    assert result.returncode == 1
    assert "error: Apache refuses its configuration (not UMB's snippets: unchanged)" in result.stderr
    assert "Apache was not restarted" in result.stderr
    assert calls == ["usermod -aG voice-umb www-data", "apache2ctl configtest"]
    assert (tmp_path / SITE_80).read_text(encoding="utf-8") == for_host(PORT_80)
    assert (tmp_path / SITE_443).read_text(encoding="utf-8") == for_host(PORT_443)


# ----- voice-apps, and the host's name: checked before anything is changed ---------------------------


@needs_bash
def test_without_voice_apps_the_installer_stops_before_any_change(tmp_path):
    result, _ = installer(tmp_path, "VOICE_APPS=$T/none; voice_apps; echo SITE=$SITE")
    assert result.returncode == 1 and "SITE=" not in result.stdout
    assert result.stderr.strip().endswith('error: voice-apps is not installed: install or upgrade voice-apps to '
                                          'level 8 (its docs/setup.md, "Install", "Upgrade")')
    # A dry run says so and goes on: the sites are then taken as the host's first label (find_host).
    result, _ = installer(tmp_path, 'VOICE_APPS=$T/none DRY_RUN=1 SITE=""; voice_apps; echo "SITE=$SITE."')
    assert result.returncode == 0, result.stderr
    assert f"WARNING: {tmp_path}/none is not there: install or upgrade voice-apps to level 8" in result.stderr
    assert "without --dry-run: it stops here" in result.stdout and "SITE=." in result.stdout


@needs_bash
def test_an_older_voice_apps_must_be_upgraded_first(tmp_path):
    """Before level 8, no library with the pages' kit: the installer stops before any change."""
    for level in ("3", "7"):
        result, calls = installer(tmp_path, "voice_apps; echo SITE=$SITE", FAKE_LEVEL=level)
        assert result.returncode == 1 and "SITE=" not in result.stdout, level
        assert result.stderr.strip().endswith(
            f"error: UMB needs voice-apps level 8 or later, not voice-apps 1.1.0 (level {level}): install or "
            'upgrade voice-apps to level 8 (its docs/setup.md, "Install", "Upgrade")'), level
        assert calls == ["voice-apps-update --version", "voice-apps-update --require 8"], level
    result, _ = installer(tmp_path, 'DRY_RUN=1 SITE=""; voice_apps; echo "SITE=$SITE."', FAKE_LEVEL="7")
    assert result.returncode == 0, result.stderr
    assert "WARNING: UMB needs voice-apps level 8 or later, not voice-apps 1.1.0 (level 7)" in result.stderr
    assert "without --dry-run: it stops here" in result.stdout and f"SITE={SITE}." in result.stdout


@needs_bash
def test_the_sites_name_and_the_host_come_from_voice_apps(tmp_path):
    result, calls = installer(tmp_path, 'SITE=""; voice_apps; echo "SITE=$SITE APPS_HOST=$APPS_HOST."',
                              FAKE_SITE="uc-svc", FAKE_HOST="UC-SVC.Example.ORG", FAKE_LEVEL="9")
    assert result.returncode == 0, result.stderr
    assert "SITE=uc-svc APPS_HOST=uc-svc.example.org." in result.stdout
    assert "voice-apps 1.1.0 (level 9): installed" in result.stdout  # a later level does too
    assert "its sites: uc-svc (port 80) and uc-svc-ssl (port 443), for uc-svc.example.org" in result.stdout
    assert "voice-apps-update --require 8" in calls and "voice-apps-update" not in calls  # nothing updated yet
    for bad in ("", "Bad Site", "svc/../x", "-svc"):
        result, _ = installer(tmp_path, 'SITE=""; voice_apps; echo SITE=$SITE', FAKE_SITE=bad)
        assert result.returncode == 1 and "SITE=" not in result.stdout, bad
        assert "voice-apps-update --site names no site" in result.stderr, bad


def find(tmp_path: Path, given: str = "", *, dry_run: str = "0", **env: str):
    """voice_apps, then find_host, for --host GIVEN."""
    return installer(tmp_path, f'HOST={shlex.quote(given)} SITE="" DRY_RUN={dry_run}; voice_apps; find_host; '
                               'echo "HOST=$HOST SITE=$SITE."', **env)[0]


def bootstrap(tmp_path: Path, url: str) -> str:
    """An earlier install's bootstrap file, its web.admin_base_url set to URL; its text."""
    text = bootstrap_part().replace("https://svc.example.net/umb", url)
    assert f'admin_base_url = "{url}"' in text
    (tmp_path / "etc").mkdir(exist_ok=True)
    (tmp_path / "etc" / "config.toml").write_bytes(text.encode("utf-8"))
    return text


@needs_bash
def test_the_host_is_the_bootstrap_files_once_installed_in_lower_case(tmp_path):
    kept = bootstrap(tmp_path, "https://Voice.Example.TEST/umb")
    for given in ("", HOST, "VOICE.example.test"):
        result = find(tmp_path, given)
        assert result.returncode == 0, (given, result.stderr)
        assert f"HOST={HOST} SITE={SITE}." in result.stdout, given
        assert f"{HOST} (web.admin_base_url in {tmp_path}/etc/config.toml)" in result.stdout
        assert "WARNING" not in result.stderr
    # Another name is refused, before any change: Apache's snippets would no longer match the config page.
    result = find(tmp_path, "Other.Example.TEST")
    assert result.returncode == 1 and "HOST=" not in result.stdout
    assert (f"error: UMB is installed for {HOST} (web.admin_base_url in {tmp_path}/etc/config.toml), "
            "not other.example.test: to move it, edit web.admin_base_url there first") in result.stderr
    assert find(tmp_path, "other.example.test", dry_run="1").returncode == 1  # a dry run too
    assert (tmp_path / "etc" / "config.toml").read_text(encoding="utf-8") == kept


@needs_bash
def test_a_new_install_takes_host_or_voice_apps_host_in_lower_case(tmp_path):
    result = find(tmp_path)  # no bootstrap file, no --host: voice-apps' host, without asking
    assert result.returncode == 0, result.stderr
    assert f"HOST={HOST} SITE={SITE}." in result.stdout and "WARNING" not in result.stderr
    assert f"https://{HOST}/umb/ (the config page; http://{HOST}/umb/ redirects there)" in result.stdout
    assert f"http://{HOST}/umb/hook/<service> and http://{HOST}/umb/cuni (Stalwart, Unity Connection)" in result.stdout
    # Another name than voice-apps' host: its sites must answer for it too (a ServerAlias): a warning only.
    result = find(tmp_path, "Voicemail.Example.ORG")
    assert result.returncode == 0, result.stderr
    assert f"HOST=voicemail.example.org SITE={SITE}." in result.stdout
    assert (f"WARNING: voice-apps' sites {SITE} and {SITE}-ssl are for {HOST}, UMB's addresses for "
            "voicemail.example.org: a ServerAlias of theirs must name voicemail.example.org") in result.stderr


@needs_bash
def test_a_host_name_that_cannot_be_used_is_refused(tmp_path):
    for bad in ("voice", "voice_1.example.test", "voice.example.test.", "-voice.example.test",
                "voice.example.test/umb", "voice.example.test&x"):
        result = find(tmp_path, bad)
        assert result.returncode == 1 and "HOST=" not in result.stdout, bad
        assert "error: not a full host name: '" in result.stderr, bad
    bootstrap(tmp_path, "https://voice_1.example.test/umb")  # the bootstrap file's is checked too
    result = find(tmp_path)
    assert result.returncode == 1 and "not a full host name: 'voice_1.example.test'" in result.stderr


@needs_bash
def test_a_dry_run_without_voice_apps_takes_the_hosts_first_label_as_the_sites_name(tmp_path):
    result, _ = installer(tmp_path, 'VOICE_APPS=$T/none HOST=UMB.Example.Org SITE="" DRY_RUN=1; voice_apps; '
                                    'find_host; echo "HOST=$HOST SITE=$SITE."')
    assert result.returncode == 0, result.stderr
    assert "HOST=umb.example.org SITE=umb." in result.stdout
    assert "voice-apps' sites taken as umb and umb-ssl (the host's first label) for this dry run" in result.stdout


@needs_bash
def test_the_host_name_is_never_asked_and_the_installer_stops_without_one(tmp_path):
    """--host, else voice-apps' host: neither gives one, a clear stop before any change (a dry run too)."""
    stop = "error: no host name: voice-apps-update --host gives none; give one with --host, e.g. --host svc.example.net"
    for dry_run in ("0", "1"):
        result = find(tmp_path, dry_run=dry_run, FAKE_HOST="")
        assert result.returncode == 1 and "HOST=" not in result.stdout, dry_run
        assert result.stderr.strip().endswith(stop), dry_run
    result, _ = installer(tmp_path, 'VOICE_APPS=$T/none HOST="" SITE="" DRY_RUN=1; voice_apps; find_host; echo "HOST=$HOST"')
    assert result.returncode == 1 and "HOST=" not in result.stdout and result.stderr.strip().endswith(stop)
    result = find(tmp_path, "Svc.Example.Net", FAKE_HOST="")
    assert result.returncode == 0 and "HOST=svc.example.net " in result.stdout, result.stderr
    # Nor is it at a terminal: the only question the script reads an answer to is ask()'s, yes or no.
    code = [line.strip() for line in INSTALL.read_text(encoding="utf-8").split("\n") if not line.lstrip().startswith("#")]
    assert [line for line in code if line.startswith("read ")] == [
        'read -r -p "$question [$hint] " answer || answer=""']
    assert not any("hostname" in line for line in code)


@needs_bash
def test_a_dry_run_goes_on_past_an_earlier_installs_git_clone(tmp_path):
    """A dry run says what each step would do: a git clone in /opt/voice-umb/src does not stop it.
    Without --dry-run (and without a terminal), the default answer stops before anything is copied."""
    (tmp_path / "opt" / "src" / ".git").mkdir(parents=True)
    code = "PREFIX=$T/opt SRC=$T/opt/src CHECKOUT=$REPO FROM=copy\n"
    result, _ = installer(tmp_path, code + "DRY_RUN=1; copy_code; echo reached")
    assert result.returncode == 0, result.stderr
    assert "is a git clone (an earlier install)" in result.stderr
    assert "without --dry-run: asks whether to replace it" in result.stdout
    assert "would copy" in result.stdout and result.stdout.endswith("reached\n")
    assert not (tmp_path / "opt" / "src.new").exists()
    result, _ = installer(tmp_path, code + "copy_code; echo not reached")
    assert result.returncode == 1 and "not reached" not in result.stdout
    assert "error: stopped: update that clone" in result.stderr
    assert not (tmp_path / "opt" / "src.new").exists() and (tmp_path / "opt" / "src" / ".git").is_dir()


def test_the_documents_install_and_upgrade_from_voice_apps_administration():
    """The repository's link, pasted in Software Upgrades > Install/Upgrade: voice-apps fetches the code and installs
    it, and gives the host's name, the login, the administrators, CUCM's settings and the time zone."""
    setup = (ROOT / "docs" / "setup.md").read_text(encoding="utf-8")
    link = "https://github.com/darkponay/voice-umb"
    # The installer's default, run alone.
    assert f'REPO_URL="{link}.git"' in INSTALL.read_text(encoding="utf-8").split("\n")
    before = setup[setup.index("\n## Before you begin\n"):setup.index("\n## Install\n")]
    assert "https://github.com/darkponay/voice-apps, version 1.3.0 or later" in before
    install = setup[setup.index("\n## Install\n"):setup.index("\n## First setup\n")]
    assert f"\n   `{link}`\n" in install
    upgrade = setup[setup.index("\n## Upgrade\n"):setup.index("\n## Uninstall\n")]
    for part in (install, upgrade):
        assert "**Software Upgrades > Install/Upgrade**" in part and f"`voice-apps-install {link}`" in part
    # By hand: for who works on it.
    assert "`bash deploy/install.sh`" in (ROOT / "docs" / "develop.md").read_text(encoding="utf-8")
    # Nothing to copy, to fetch or to install by hand.
    for path in DOCUMENTS:
        text = path.read_text(encoding="utf-8")
        for absent in ("git clone", "git -C", " archive ", "ssh ", "apt-get", "/home/", "setup code"):
            assert absent not in text, (path.name, absent)


@needs_bash
def test_run_from_its_own_folder_the_installer_uses_the_code_where_it_is(tmp_path):
    """/opt/voice-umb/src/deploy/install.sh run again by hand: the code is never copied onto itself (a clone would
    lose its .git), however its path is written."""
    (tmp_path / "opt" / "src" / ".git").mkdir(parents=True)
    for checkout in ("$T/opt/src", "$T/opt/./src"):
        result, _ = installer(tmp_path, f"PREFIX=$T/opt SRC=$T/opt/src CHECKOUT={checkout} FROM=copy\n"
                                        "copy_code; echo reached")
        assert result.returncode == 0 and result.stdout.endswith("reached\n"), result.stderr
        assert f"running from {tmp_path}/opt/src: the code is already there" in result.stdout
        assert "would run" not in result.stdout
    assert (tmp_path / "opt" / "src" / ".git").is_dir() and not (tmp_path / "opt" / "src.new").exists()


@needs_bash
def test_a_clone_never_replaces_an_earlier_installs_copy(tmp_path):
    """Run alone, the installer clones into /opt/voice-umb/src: an earlier install's copy there stops
    it (a dry run says so and goes on), with what to do."""
    (tmp_path / "opt" / "src").mkdir(parents=True)
    code = "PREFIX=$T/opt SRC=$T/opt/src FROM=clone\n"
    result, _ = installer(tmp_path, code + "copy_code; echo not reached")
    assert result.returncode == 1 and "not reached" not in result.stdout
    assert (f"error: {tmp_path}/opt/src is there but is not a git clone: run {tmp_path}/opt/src/deploy/install.sh "
            "instead") in result.stderr
    result, _ = installer(tmp_path, code + "DRY_RUN=1; copy_code; echo reached")
    assert result.returncode == 0 and result.stdout.endswith("reached\n"), result.stderr
    assert f"WARNING: {tmp_path}/opt/src is there but is not a git clone" in result.stderr
    assert f"without --dry-run: it stops here (run {tmp_path}/opt/src/deploy/install.sh instead)" in result.stdout
    assert "would run" not in result.stdout


# ----- the dry run, on this host ------------------------------------------------------------

GIVEN_HOST = "svc.example.net"  # the dry run's --host: the example host of deploy/apache/*.conf
# What a first install writes, and only that: UMB's own folders, its command's link and its
# unit; its two snippets in the sites' .d folders and its product file (voice-apps' contract). The
# sites are the example's here (svc, svc-ssl): see sites_here() for another host.
OWN_FOLDERS = ("/opt/voice-umb", "/etc/voice-umb", "/var/lib/voice-umb")
OWN_FILES = ("/usr/local/bin/voice-umb", "/etc/systemd/system/voice-umb.service",
             "/etc/apache2/svc.d/voice-umb.conf", "/etc/apache2/svc-ssl.d/voice-umb-ssl.conf",
             "/etc/voice-apps.d/voice-umb.toml")
APPS_UPDATE = "/usr/local/sbin/voice-apps-update"
APPS_CLIENT = "/opt/voice-apps/src/client"  # voice-apps' library, installed from its folder
# The commands of a first install, in their order ($TMP: the installer's own temporary folder;
# $CHECKOUT: the copy of the repository it runs from).
FIRST_INSTALL = [
    ["useradd", "--system", "--user-group", "--home-dir", "/var/lib/voice-umb", "--no-create-home",
     "--shell", "/usr/sbin/nologin", "voice-umb"],
    ["install", "-d", "-m", "755", "/opt/voice-umb"],
    ["rm", "-rf", "/opt/voice-umb/src.new"],
    ["install", "-d", "-m", "755", "/opt/voice-umb/src.new"],
    ["chmod", "-R", "u=rwX,go=rX", "/opt/voice-umb/src.new"],
    ["mv", "/opt/voice-umb/src.new", "/opt/voice-umb/src"],
    ["rm", "-rf", "/opt/voice-umb/src.old"],
    ["python3", "-m", "venv", "/opt/voice-umb/venv"],
    ["rm", "-rf", "/opt/voice-umb/src/build", f"{APPS_CLIENT}/build"],
    ["/opt/voice-umb/venv/bin/pip", "install", "--quiet", "--disable-pip-version-check", "--upgrade", APPS_CLIENT],
    ["/opt/voice-umb/venv/bin/pip", "install", "--quiet", "--disable-pip-version-check", "--upgrade",
     "/opt/voice-umb/src"],
    ["ln", "-sfn", "/opt/voice-umb/venv/bin/voice-umb", "/usr/local/bin/voice-umb"],
    ["install", "-d", "-m", "700", "-o", "voice-umb", "-g", "voice-umb", "/var/lib/voice-umb"],
    ["install", "-d", "-m", "755", "/etc/voice-umb"],
    ["install", "-m", "640", "-o", "root", "-g", "voice-umb", "$TMP/config.toml", "/etc/voice-umb/config.toml"],
    ["install", "-m", "644", "$CHECKOUT/deploy/systemd/voice-umb.service", "/etc/systemd/system/voice-umb.service"],
    ["systemctl", "daemon-reload"],
    ["systemctl", "enable", "voice-umb"],
    ["systemctl", "restart", "voice-umb"],
    ["usermod", "-aG", "voice-umb", "www-data"],
    ["install", "-m", "644", "$TMP/voice-umb.conf", "/etc/apache2/svc.d/voice-umb.conf"],
    ["install", "-m", "644", "$TMP/voice-umb-ssl.conf", "/etc/apache2/svc-ssl.d/voice-umb-ssl.conf"],
    ["apache2ctl", "configtest"],
    ["systemctl", "restart", "apache2"],
    ["install", "-m", "644", "$TMP/voice-umb.toml", "/etc/voice-apps.d/voice-umb.toml"],
    [APPS_UPDATE],
    ["runuser", "-u", "voice-umb", "--", "/opt/voice-umb/venv/bin/voice-umb", "-c", "/etc/voice-umb/config.toml",
     "check"],
]


def installed_here() -> list[str]:
    """What of UMB this host already has (its user, folders and files)."""
    import pwd

    try:
        found = [f"user {pwd.getpwnam('voice-umb').pw_name}"]
    except KeyError:
        found = []
    return found + [path for path in (*OWN_FOLDERS, *OWN_FILES) if os.path.lexists(path)]


def sites_here() -> str:
    """The name of voice-apps' sites on this host (voice-apps-update --site); without voice-apps, the
    one a dry run takes: the first label of the host it is given (GIVEN_HOST)."""
    if os.access(APPS_UPDATE, os.X_OK):
        return subprocess.run([APPS_UPDATE, "--site"], capture_output=True, text=True, timeout=30).stdout.strip()
    return GIVEN_HOST.split(".", 1)[0]


@needs_bash
@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="a dry run by a user who is not root")
def test_a_dry_run_on_this_host_changes_nothing_and_names_only_voice_umbs_paths(tmp_path):
    """bash deploy/install.sh --dry-run, for real, from this copy of the repository, by an unprivileged
    user: each step of a first install says what it would do, as the commands it would run, and no
    path but UMB's own, its two snippets, its product file, voice-apps' command and library (and the
    copy it runs from, and its temporary folder) is ever named. Its output is printed (pytest -rP)."""
    if installed_here():
        pytest.skip(f"UMB is installed here: {', '.join(installed_here())}")
    result = subprocess.run([BASH, str(INSTALL), "--dry-run", "--host", GIVEN_HOST], cwd=tmp_path,
                            env={**os.environ, "TMPDIR": str(tmp_path)}, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)
    print(result.stdout)
    assert result.returncode == 0
    assert list(tmp_path.iterdir()) == []  # its temporary folder is gone too
    lines = result.stdout.splitlines()
    temporary = re.compile(rf"^{re.escape(str(tmp_path))}/tmp\.\w+")
    checkout = str(ROOT)

    def named(arg: str) -> str:
        arg = temporary.sub("$TMP", arg)
        return "$CHECKOUT" + arg[len(checkout):] if arg == checkout or arg.startswith(checkout + "/") else arg

    def here(arg: str) -> str:  # in the folders of this host's sites
        return re.sub(r"^/etc/apache2/svc(?=(-ssl)?\.d/)", f"/etc/apache2/{sites_here()}", arg)

    own_files = tuple(here(path) for path in OWN_FILES)
    commands = [[named(arg) for arg in shlex.split(line.split("would run:", 1)[1])]
                for line in lines if line.startswith("    would run:")]
    assert commands == [[here(arg) for arg in command] for command in FIRST_INSTALL]
    if not os.access(APPS_UPDATE, os.X_OK):
        assert (f'WARNING: {APPS_UPDATE} is not there: install or upgrade voice-apps to level 8 (its docs/setup.md, '
                '"Install", "Upgrade")') in lines
        assert "    without --dry-run: it stops here" in lines
        assert "    voice-apps' sites taken as svc and svc-ssl (the host's first label) for this dry run" in lines
    assert f"    {own_files[2]}: written" in lines and f"    {own_files[3]}: written" in lines
    assert f"    {own_files[4]}: written" in lines
    assert f"    would copy {checkout} to /opt/voice-umb/src.new with tar" in lines
    # No other path: every absolute path of the output is one of these (the sites' folders: when they
    # are missing, a dry run says so).
    folders = tuple(path.rsplit("/", 1)[0] for path in own_files[2:4])
    allowed = (*own_files, *folders, APPS_UPDATE, APPS_CLIENT, f"{APPS_CLIENT}/build", "/usr/sbin/nologin")
    for line in lines:
        for path in re.findall(r"(?<![\w.:/~$-])/[^\s'\"(),;]*", line):
            path = named(path.rstrip(":."))
            assert (path in allowed or path.startswith(("$TMP", "$CHECKOUT"))
                    or any(path == f or path.startswith(f + "/") for f in OWN_FOLDERS)), (path, line)


# ----- the Apache snippets and the product file -------------------------------------------


def directives(path: Path) -> list[str]:
    """The snippet's lines without comments and blank lines, stripped."""
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def test_both_snippets_unset_voice_umbs_https_marker_before_any_other_directive():
    for path in (PORT_80, PORT_443):
        assert directives(path)[0] == "RequestHeader unset X-Voice-Umb-Https early", path.name
        assert "\r\n" not in path.read_text(encoding="utf-8"), path.name


def test_only_the_https_snippet_says_a_request_came_over_https():
    assert [line for line in directives(PORT_80) if "X-Voice-Umb-Https" in line] == [
        "RequestHeader unset X-Voice-Umb-Https early"]
    conf = PORT_443.read_text(encoding="utf-8")
    location = re.search(r"^<Location /umb/>\n(.*?)^</Location>\n", conf, re.M | re.S)
    assert location and 'RequestHeader set X-Voice-Umb-Https "1"' in location.group(1)
    assert conf.count("RequestHeader set ") == 1
    assert "Pdm" not in conf + PORT_80.read_text(encoding="utf-8")  # PDM's marker is its own


def test_port_80_proxies_only_the_hook_and_cuni_and_sends_the_rest_to_https():
    lines = directives(PORT_80)
    assert [line.split()[1:3] for line in lines if line.startswith("ProxyPass ")] == [
        ["/umb/hook/", '"unix:/run/voice-umb/http.sock|http://voice-umb/hook/"'],
        ["/umb/cuni", '"unix:/run/voice-umb/http.sock|http://voice-umb/cuni"'],
    ]
    assert [line.split()[1:] for line in lines if line.startswith("ProxyPassReverse ")] == [
        ["/umb/hook/", "http://voice-umb/hook/"], ["/umb/cuni", "http://voice-umb/cuni"]]
    (redirect,) = [line for line in lines if line.startswith("RedirectMatch")]
    status, pattern, target = re.fullmatch(r'RedirectMatch (\d+) "([^"]+)" "([^"]+)"', redirect).groups()
    assert status == "301" and target == "https://svc.example.net/umb$1"
    redirected = re.compile(pattern)
    for path in ("/umb", "/umb/", "/umb/login", "/umb/about", "/umb/static/voiceapps.css", "/umb/hookx",
                 "/umb/hooks/a", "/umb/cunix", "/umb/x/hook/", "/umb/x/cuni"):
        assert redirected.search(path), path
    assert redirected.search("/umb/login").group(1) == "/login"  # the same path, over HTTPS
    for path in ("/umb/hook/", "/umb/hook/example", "/umb/hook", "/umb/cuni", "/umb/cuni/", "/umbx", "/pdm/", "/"):
        assert not redirected.search(path), path


def test_the_backend_has_a_host_name_of_its_own():
    # Apache shares one socket between ProxyPass lines whose URL after "unix:...|" is the same: with
    # another application of the host proxying to http://localhost/ too, one of them answers for both
    # (seen on a real host).
    for path in (PORT_80, PORT_443):
        for line in directives(path):
            if line.startswith(("ProxyPass ", "ProxyPassReverse ")) and "!" not in line.split()[2:3]:
                assert "//voice-umb/" in line and "localhost" not in line, line


def test_the_https_snippet_sends_umb_to_the_config_page():
    lines = directives(PORT_443)
    assert [line.split()[1:3] for line in lines if line.startswith("ProxyPass ")] == [
        ["/umb/static/cucm/", "!"], ["/umb/", '"unix:/run/voice-umb/http.sock|http://voice-umb/ui/"']]
    assert [line.split()[1:] for line in lines if line.startswith("ProxyPassReverse ")] == [
        ["/umb/", "http://voice-umb/ui/"]]
    assert 'RedirectMatch 301 "^/umb$" "/umb/"' in lines


def test_apache_serves_voice_apps_copy_of_cucms_images_where_the_pages_name_them():
    """voice-apps' docs/developers/contract.md, "CUCM's images": at UMB's own address,
    from voice-apps' folder, before UMB's ProxyPass (they never reach UMB)."""
    ssl = directives(PORT_443)
    alias = "Alias /umb/static/cucm/ /var/www/voice-apps/cucm/"
    assert ssl.count("ProxyPass /umb/static/cucm/ !") == 1 and ssl.count(alias) == 1
    proxy = next(i for i, line in enumerate(ssl) if re.match(r"ProxyPass +/umb/ ", line))
    assert ssl.index("ProxyPass /umb/static/cucm/ !") < proxy and ssl.index(alias) < proxy
    location = ssl[ssl.index("<Location /umb/static/cucm/>"):]
    location = location[:location.index("</Location>")]
    assert 'Header always set X-Content-Type-Options "nosniff"' in location
    assert 'Header set Cache-Control "max-age=86400"' in location
    # The pages name them next to the stylesheet (cucm/<file>) and under the config page's address: the
    # Alias's path, for the bootstrap file's web.admin_base_url.
    base = tomllib.loads(EXAMPLE.read_text(encoding="utf-8"))["web"]["admin_base_url"]
    assert urlsplit(base).path + "/static/cucm/" == "/umb/static/cucm/"
    assert urljoin(f"{base}/static/voiceapps.css?v=0123456789ab", "cucm/Save24.gif") == (
        "https://svc.example.net/umb/static/cucm/Save24.gif")
    assert "/umb/static/cucm/" not in directives(PORT_80)  # port 80 sends /umb/... to HTTPS


def test_no_variant_on_a_site_of_its_own_is_left():
    """UMB lives in voice-apps' sites only: no VirtualHost of its own to set up by hand."""
    for path in (PORT_80, PORT_443, INSTALL, *DOCUMENTS):
        text = path.read_text(encoding="utf-8")
        assert "site of its own" not in text and "name of its own" not in text, path.name
        assert "voicemail.example.net" not in text, path.name
    for path in (PORT_80, PORT_443):
        assert not [line for line in directives(path) if "VirtualHost" in line], path.name


def test_the_product_file_asks_for_the_shared_login_only():
    """voice-apps has UMB's preset (its share/products/voice-umb.toml: the name, the url and the
    notice). Any other key would be checked by voice-apps, and logo or favicon refused with a warning (the
    images are voice-apps' own)."""
    raw = PRODUCT.read_bytes()
    assert raw.endswith(b"\n") and b"\r" not in raw
    text = raw.decode("utf-8")
    assert tomllib.loads(text) == {"shared_login": True}
    assert "Written by UMB's deploy/install.sh" in text
    assert re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,62})\.toml", PRODUCT.name)  # voice-apps' FILE_RE


# ----- the pages' files: the library's, and CUCM's images, all of them voice-apps' -------------------------------


def test_the_look_of_the_pages_is_the_librarys_alone():
    """No style sheet, no script, no image and no page of its own: the topics of the online help, and Python."""
    ours = {path.relative_to(WEB).as_posix() for path in WEB.rglob("*")
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".py"}
    assert ours and all(re.fullmatch(r"templates/help/[a-z-]+\.html", name) for name in ours), sorted(ours)
    # An image is named by the library only: under static/cucm/, where Apache serves voice-apps' folder.
    for path in WEB.rglob("*"):
        if path.suffix in (".html", ".py"):
            text = path.read_text(encoding="utf-8")
            assert not re.search(r"[\w-]+\.(?:gif|jpe?g|png|ico|svg)\b", text), path.name


def test_the_package_holds_every_file_of_the_pages():
    """pip leaves out a file that pyproject.toml does not name: the server's pages would miss it, not these tests."""
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]["package-data"]
    assert list(data) == ["voiceumb.web"]
    held = {path for pattern in data["voiceumb.web"] for path in WEB.glob(pattern)}
    assert held == {path for path in WEB.rglob("*")
                    if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".py"}


def test_every_image_the_pages_use_is_one_voice_apps_provides_at_the_required_level():
    lines = INSTALL.read_text(encoding="utf-8").split("\n")
    level = int(next(line for line in lines if line.startswith("VOICE_APPS_LEVEL=")).split("=", 1)[1])
    used = pages.images()
    assert used <= VOICE_APPS_IMAGES[level], sorted(used - VOICE_APPS_IMAGES[level])
    assert not used <= VOICE_APPS_IMAGES[level - 1]  # a lower level would leave some of them missing
    assert len(VOICE_APPS_IMAGES[1]) == 25 and "ciscologo.gif" not in used  # the root page's: voice-apps'
