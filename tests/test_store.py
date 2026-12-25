import os
import sqlite3
import stat

import pytest

from ciscoumb.store import MIGRATIONS, Store, StoreError


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "cisco-umb.db")
    yield s
    s.close()


def test_a_new_database_has_the_tables_of_every_migration(store):
    """The generic tables only: the settings, the passwords, and what cisco-apps shares. Nothing of a login."""
    db = store._db
    assert db.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS) == 2
    tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
    assert {name: [r[1] for r in db.execute(f"PRAGMA table_info({name})")] for name in tables} == {
        "meta": ["key", "value"],
        "secret": ["name", "value", "set_at", "set_by"],
        "setting": ["key", "value", "set_at", "set_by"],
        "shared": ["id", "settings"],
    }
    assert store.data_version() == 0


def test_only_the_writes_the_service_reloads_bump_the_version(store):
    """Settings and passwords are read when needed: they never bump data_version (the running service reloads on it)."""
    store.set_settings({"cuc.host": "cuc.example.test"}, by="bjones", secrets={"cuc_password": "pw"})
    store.set_secret("cuc_password", "pw2")
    store.keep_shared_settings("{}")
    assert store.data_version() == 0
    with store._write():
        pass
    assert store.data_version() == 1


def test_the_store_keeps_settings_and_secrets_together(store):
    store.set_settings({"cuc.host": "a.example.test", "cuc.users": ["u1"]}, by="bjones", secrets={"cuc_password": "pw"})
    assert store.settings() == {"cuc.host": "a.example.test", "cuc.users": ["u1"]}
    assert store.secret("cuc_password") == "pw" and store.setting_info()["cuc.host"][1] == "bjones"
    assert store.secret_info("cuc_password")[1] == "bjones" and store.secret_info("other") is None
    store.set_settings({"cuc.host": None})  # back to the default
    assert "cuc.host" not in store.settings()
    with pytest.raises(StoreError):
        store.set_secret("cuc_password", "")


def test_a_setting_that_cannot_be_read_is_named(store):
    store.set_settings({"cuc.host": "a.example.test"})
    with store._write() as db:
        db.execute("UPDATE setting SET value = '{'")
    with pytest.raises(StoreError, match="setting cuc.host is not readable"):
        store.settings()


def test_the_shared_settings_are_one_row_replaced_each_time(store):
    assert store.shared_settings() is None
    store.keep_shared_settings('{"version": 1}')
    store.keep_shared_settings('{"version": 2}')
    assert store.shared_settings() == '{"version": 2}'


def test_a_database_of_version_0_1_keeps_everything_but_the_login(tmp_path):
    """Migration 2, on a database as Cisco UMB 0.1 left it: its login, its CUCM settings and its administrators go, with the
    password of its CUCM account; anything else stays."""
    path = tmp_path / "cisco-umb.db"
    db = sqlite3.connect(path)
    db.executescript(MIGRATIONS[0])
    db.execute("PRAGMA user_version = 1")
    at = "2026-12-01T00:00:00+00:00"
    db.executemany("INSERT INTO setting (key, value, set_at, set_by) VALUES (?, ?, ?, 'bjones')", [
        (key, value, at) for key, value in (
            ("cucm.publisher", '"cucm-pub.example.test"'), ("cucm.api_user", '"cisco-umb-api"'), ("cucm.ca_pem", '"pem"'),
            ("cucm.axl_version", '"15.0"'), ("web.login_domain", '"example.net"'), ("web.timezone", '"Europe/Paris"'),
            ("web.admin_groups", '["G"]'), ("web.admin_users", '["x"]'), ("web.admin_refresh_seconds", "120"),
            ("other.setting", "20"))])
    db.executemany("INSERT INTO secret (name, value, set_at, set_by) VALUES (?, ?, ?, 'bjones')",
                   [("cucm_password", "Axl-Pa55word!", at), ("other_password", "kept", at)])
    db.execute("INSERT INTO last_login (userid, at, address) VALUES ('bjones', ?, '192.0.2.7')", (at,))
    db.execute("INSERT INTO login_failure (userid, count, last_at) VALUES ('jdoe', 2, 1.0)")
    db.execute("INSERT INTO setup_code (id, digest, expires_at, tries_left) VALUES (1, 'x', 1.0, 5)")
    db.commit()
    db.close()
    s = Store(path)
    try:
        assert s.settings() == {"other.setting": 20}
        assert s.secret("cucm_password") is None and s.secret("other_password") == "kept"
        assert s.shared_settings() is None
        tables = {r["name"] for r in s._read("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert tables == {"meta", "secret", "setting", "shared"}
    finally:
        s.close()
    Store(path).close()  # once only


def test_reopen_keeps_data(tmp_path):
    path = tmp_path / "cisco-umb.db"
    s = Store(path)
    s.set_settings({"cuc.host": "cuc.example.test"}, secrets={"cuc_password": "pw"})
    s.close()
    s = Store(path)
    assert s.settings() == {"cuc.host": "cuc.example.test"} and s.secret("cuc_password") == "pw"
    s.close()


def test_failed_write_changes_nothing(store):
    store.set_settings({"cuc.host": "a.example.test"})
    with pytest.raises(StoreError, match="cannot be empty"):
        store.set_settings({"cuc.host": "b.example.test", "cuc.port": 443}, secrets={"cuc_password": ""})
    assert store.settings() == {"cuc.host": "a.example.test"} and store.secret("cuc_password") is None


def test_two_stores_on_one_new_file_migrate_once(tmp_path):
    a, b = Store(tmp_path / "x.db"), Store(tmp_path / "x.db")
    a.set_settings({"cuc.host": "cuc.example.test"})
    assert b.settings() == {"cuc.host": "cuc.example.test"}
    a.close()
    b.close()


def test_concurrent_first_opens(tmp_path):
    import threading

    errors = []

    def open_and_close(path):
        try:
            Store(path).close()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    for n in range(10):
        path = tmp_path / f"c{n}.db"
        threads = [threading.Thread(target=open_and_close, args=(path,)) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert errors == []


def test_database_folder_that_cannot_be_created(tmp_path):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("")
    with pytest.raises(StoreError, match="cannot create the database folder"):
        Store(blocker / "cisco-umb.db")


def test_the_database_is_readable_by_cisco_umb_only(tmp_path):
    path = tmp_path / "cisco-umb.db"
    Store(path).close()
    os.chmod(path, 0o644)
    s = Store(path)  # opened again: made private (it holds passwords)
    try:
        if os.name == "posix":
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
    finally:
        s.close()


def test_a_database_of_a_newer_version_is_refused_and_left_as_it_is(tmp_path):
    path = tmp_path / "cisco-umb.db"
    Store(path).close()
    db = sqlite3.connect(path)
    db.execute(f"PRAGMA user_version = {len(MIGRATIONS) + 1}")
    db.close()
    with pytest.raises(StoreError, match="created by a newer version of Cisco UMB"):
        Store(path)
    db = sqlite3.connect(path)
    try:
        assert db.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS) + 1
    finally:
        db.close()
