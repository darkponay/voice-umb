import dataclasses
from pathlib import Path

import pytest

from ciscoumb import config

EXAMPLE = Path(__file__).resolve().parents[1] / "config.example.toml"


def test_example_config_loads():
    cfg = config.load(EXAMPLE)
    assert cfg.notes == ()
    assert cfg.web.admin_base_url == "https://svc.example.net/umb"
    assert cfg.web.listen_socket == "/run/cisco-umb/http.sock" and cfg.web.listen_port == 8086
    assert str(cfg.database.path).replace("\\", "/") == "/var/lib/cisco-umb/cisco-umb.db"


def _load(tmp_path, text=""):
    """The bootstrap file `text`."""
    path = tmp_path / "c.toml"
    path.write_text(text, encoding="utf-8")
    return config.load(path)


def test_an_empty_file_gives_the_defaults(tmp_path):
    cfg = _load(tmp_path)
    assert cfg.notes == () and cfg.web.admin_base_url == "" and cfg.web.listen_socket == ""
    assert (cfg.web.listen_host, cfg.web.listen_port) == ("127.0.0.1", 8086)
    assert {str(ip) for ip in cfg.web.trusted_proxies} == {"127.0.0.1", "::1"}


def test_the_bootstrap_settings_are_the_ones_the_file_may_set(tmp_path):
    """BOOTSTRAP ("cisco-umb settings" lists it) names every setting of the configuration, and only them."""
    cfg = _load(tmp_path)
    assert set(config.BOOTSTRAP) == {f"{section}.{f.name}" for section in config.SECTIONS
                                     for f in dataclasses.fields(getattr(cfg, section))}


def test_bad_values(tmp_path):
    with pytest.raises(config.ConfigError, match="unknown setting.*listen_prt"):
        _load(tmp_path, '[web]\nlisten_prt = 1\n')  # typo must not fall back to the default
    with pytest.raises(config.ConfigError, match="unknown setting.*time_zone"):
        _load(tmp_path, '[web]\ntime_zone = "UTC"\n')  # nor a misspelled setting of version 0.1
    with pytest.raises(config.ConfigError, match="unknown section.*phones"):
        _load(tmp_path, '[phones]\nlanguage = "fr"\n')
    with pytest.raises(config.ConfigError, match="web.listen_port must be at most 65535"):
        _load(tmp_path, '[web]\nlisten_port = 80860\n')
    with pytest.raises(config.ConfigError, match="web.listen_port must be an integer"):
        _load(tmp_path, '[web]\nlisten_port = "8086"\n')
    with pytest.raises(config.ConfigError, match=r"\[web\] must be a table"):
        _load(tmp_path, 'web = 1\n')
    with pytest.raises(config.ConfigError, match="not found"):
        config.load(tmp_path / "missing.toml")
    bad = tmp_path / "latin1.toml"
    bad.write_bytes(b'[database]\npath = "/tmp/x.db"\n' + "# caf\xe9\n".encode("latin-1"))
    with pytest.raises(config.ConfigError, match="not UTF-8"):
        config.load(bad)


def test_trusted_proxies_are_normalized(tmp_path):
    cfg = _load(tmp_path, '[web]\ntrusted_proxies = ["::ffff:127.0.0.1", "fe80::1%eth0"]\n')
    assert {str(ip) for ip in cfg.web.trusted_proxies} == {"127.0.0.1", "fe80::1"}
    with pytest.raises(config.ConfigError, match="not an IP address"):
        _load(tmp_path, '[web]\ntrusted_proxies = ["apache"]\n')


def test_web_checks(tmp_path):
    cfg = _load(tmp_path, '[web]\nlisten_socket = "/run/cisco-umb/http.sock"\n')
    assert cfg.web.listen_socket == "/run/cisco-umb/http.sock"
    with pytest.raises(config.ConfigError, match="absolute path"):
        _load(tmp_path, '[web]\nlisten_socket = "http.sock"\n')


def test_what_cisco_apps_sets_now_is_ignored_in_the_file_and_said(tmp_path):
    """The settings of version 0.1 that every application shares now: the file does not stop the service. Their values are
    not checked either, and never reach a terminal as control characters."""
    cfg = _load(tmp_path, """[cucm]
publisher = "bad:8443"
anything = 1

[web]
admin_base_url = "https://svc.example.net/umb"
timezone = "Mars/Olympus\\u001b[2J"
admin_groups = ["G"]
admin_users = ["bjones"]
admin_refresh_seconds = 5
login_domain = "example.net"
""")
    assert cfg.web.admin_base_url == "https://svc.example.net/umb"  # a bootstrap setting: read
    where = "set on Cisco Apps Administration, for every application of this server"
    login_domain, others = [n for n in cfg.notes if "login_domain" in n], [n for n in cfg.notes if "login_domain" not in n]
    assert len(others) == 5 and all(where in note and "Remove it from config.toml." in note for note in others)
    assert any("[cucm] section: ignored" in note for note in others)
    for name in ("timezone", "admin_groups", "admin_users", "admin_refresh_seconds"):
        assert any(f"config.toml still sets web.{name} = " in note for note in others), name
    assert login_domain == ["config.toml still sets web.login_domain = example.net: ignored, the login page takes the full "
                            "CUCM user ID. Remove it from config.toml."]
    assert all(note.isprintable() for note in cfg.notes)


def test_the_sections_of_the_other_applications_are_unknown_ones(tmp_path):
    for text in ("[ad]\n", "[general]\n", "[phones]\n", "[[stalwart]]\n", "[adx]\n"):
        with pytest.raises(config.ConfigError, match="unknown section"):
            _load(tmp_path, text)


# An installed host's bootstrap file, as the installer writes it.
INSTALLED = """[database]
path = "/var/lib/cisco-umb/cisco-umb.db"

[web]
listen_socket = "/run/cisco-umb/http.sock"
listen_host = "127.0.0.1"
listen_port = 8086
trusted_proxies = ["127.0.0.1", "::1"]
admin_base_url = "https://svc.example.net/umb"
"""


def test_an_installed_hosts_bootstrap_file_loads_with_no_note(tmp_path):
    cfg = _load(tmp_path, INSTALLED)
    assert cfg.notes == () and cfg.web.listen_socket == "/run/cisco-umb/http.sock"
    assert cfg.web.admin_base_url == "https://svc.example.net/umb"
    assert str(cfg.database.path).replace("\\", "/") == "/var/lib/cisco-umb/cisco-umb.db"
