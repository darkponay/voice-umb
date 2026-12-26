"""The running service: cisco-apps' settings (the time zone; the last ones kept for a start without cisco-apps), its health,
and its stop."""

from __future__ import annotations

import asyncio
import logging
import sqlite3

import pytest
from ciscoapps_client import Settings, Unavailable
from ciscoapps_client.testing import PUBLISHER, FakeCiscoApps
from starlette.testclient import TestClient

from ciscoumb import config
from ciscoumb.server import State, create_app, kept_settings
from ciscoumb.store import Store
from tests.test_cli import config_file


@pytest.fixture
def fake():
    return FakeCiscoApps("cisco-umb", timezone="Europe/Paris")


@pytest.fixture
def state(tmp_path, fake):
    state = State(config.load(config_file(tmp_path)), store=Store(tmp_path / "cisco-umb.db"), apps=fake.client())
    yield state
    state.store.close()


async def until(condition):
    async with asyncio.timeout(10):
        while not condition():
            await asyncio.sleep(0.01)


def running(state, work):
    """`work`, an async function, while the service's job runs."""
    async def go():
        job = asyncio.create_task(state.run())
        try:
            await work()
        finally:
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)

    asyncio.run(go())


def test_the_time_zone_is_cisco_apps_and_a_change_needs_no_restart(state, fake):
    """(The pages take the time zone from the session: tests/test_web.py, test_times_are_shown_with_the_time_zone...)"""
    assert state.shared.timezone == ""  # not answered yet

    async def work():
        await until(lambda: state.shared.ready)
        assert state.shared.timezone == "Europe/Paris" and state.shared.publisher == PUBLISHER
        fake.timezone, fake.version = "Asia/Tokyo", fake.version + 1
        await state.apps.session(fake.log_in())  # a page is opened: the change is noticed at once
        await until(lambda: state.shared.timezone == "Asia/Tokyo")

    running(state, work)


def test_a_start_without_cisco_apps_takes_the_settings_it_last_gave(state, fake, caplog):
    asyncio.run(state.take_settings(Settings(version=4, publisher=PUBLISHER, timezone="Europe/Paris")))
    fake.down = True
    again = State(state.cfg, store=state.store, apps=fake.client())
    assert again.shared.timezone == "Europe/Paris" and again.shared.publisher == PUBLISHER
    assert again.shared.password == ""  # Cisco UMB has no right to it
    with caplog.at_level(logging.WARNING):
        state.store.keep_shared_settings("{not json")  # changed by hand: asked again, no failed start
        assert kept_settings(state.store) == Settings()
    assert "asked again" in caplog.text


def test_the_health_is_the_logins(state, fake):
    assert state.health() == {"ready": False, "login (cisco-apps)": "not asked yet"}

    async def work():
        await until(lambda: state.health()["ready"])
        assert state.health() == {"ready": True, "login (cisco-apps)": "answers"}
        fake.down = True
        with pytest.raises(Unavailable, match="does not answer"):
            await state.apps.settings()
        assert state.health() == {"ready": False, "login (cisco-apps)": "does not answer"}

    running(state, work)


def test_health_needs_no_login_and_tells_nothing_of_cucm(state, fake):
    """For the installer and a monitoring tool on the server: Apache does not publish it."""
    client = TestClient(create_app(state, run_jobs=False))  # no config page: /health alone
    response = client.get("/health")
    assert response.status_code == 503 and response.json() == {"ready": False, "login (cisco-apps)": "not asked yet"}
    asyncio.run(state.apps.settings())
    assert client.get("/health").status_code == 200 and PUBLISHER not in client.get("/health").text


def test_the_job_runs_with_the_service_and_the_stop_closes_everything(tmp_path, fake):
    state = State(config.load(config_file(tmp_path)), store=Store(tmp_path / "cisco-umb.db"), apps=fake.client())

    async def go():
        app = create_app(state)
        async with app.router.lifespan_context(app):
            await until(lambda: state.shared.ready)

    asyncio.run(go())
    with pytest.raises(sqlite3.ProgrammingError):  # closed
        state.store.settings()
    again = Store(tmp_path / "cisco-umb.db")
    assert kept_settings(again).timezone == "Europe/Paris"
    again.close()
