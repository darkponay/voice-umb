"""The config page (administrators only): the host's common login, CSRF, the header, the menus. What every application does
alike (who may see a page, Logout, the inactivity box, how a page looks) is tested with the library, in voice-apps; here,
that UMB uses it."""

import dataclasses
import re

import pytest
from starlette.testclient import TestClient
from voiceapps_client import COOKIE
from voiceapps_client.reading import read
from voiceapps_client.testing import APPS, PUBLISHER, FakeVoiceApps
from voiceapps_client.web import SMALL_BODY

from tests.test_cli import EXAMPLE
from voiceumb import config
from voiceumb.server import State, create_app
from voiceumb.store import Store
from voiceumb.web.views import AdminViews

SITE = "https://testserver"
BASE = f"{SITE}/ui"
ORIGIN = {"Origin": SITE}
LOGIN = f"{SITE}/?app=voice-umb"  # the host's login page, UMB chosen
PERSON = {"Accept": "text/html"}  # a browser that opens a page: a refusal is one too; for a program, a line of text


def make_state(tmp_path, socket=True, fake=None):
    """UMB's state, from the example file: its database in `tmp_path`, listening on the socket (Apache's way in) or on
    TCP; its config page at BASE."""
    cfg = config.load(EXAMPLE)
    cfg = dataclasses.replace(cfg, web=dataclasses.replace(
        cfg.web, listen_socket="/run/voice-umb/http.sock" if socket else "", admin_base_url=BASE))
    fake = fake or FakeVoiceApps("voice-umb")
    return State(cfg, store=Store(tmp_path / "db"), apps=fake.client())


def browser(app, fake):
    """A browser behind Apache's HTTPS site; login() gives it a session of `fake`."""
    client = TestClient(app, base_url=SITE, headers={"X-Voice-Umb-Https": "1"}, follow_redirects=False)
    client.fake = fake
    return client


@pytest.fixture
def web(tmp_path):
    """(the browser, the state, the stand-in for voice-apps, the views)"""
    fake = FakeVoiceApps("voice-umb")
    state = make_state(tmp_path, fake=fake)
    admin = AdminViews(state)
    yield browser(create_app(state, run_jobs=False, admin=admin), fake), state, fake, admin
    state.store.close()


def login(client, user="bjones", name="Bob Jones", **more):
    """Somebody logs in on the host's login page, and lands on UMB's home page."""
    if COOKIE in client.cookies:
        client.cookies.delete(COOKIE)
    client.cookies.set(COOKIE, client.fake.log_in(user, name, **more), domain="testserver.local", path="/")
    return client.get("/ui/about")


def csrf_of(admin):
    (session,) = admin.apps._sessions.values()
    return session.csrf


# ----- who gets in -----------------------------------------------------------------------------


def test_plain_http_is_refused(web):
    client, *_ = web
    login(client)
    for path in ("/ui/", "/ui", "/ui/about", "/ui/help/", "/ui/help/login", "/ui/go", "/ui/session"):
        assert client.get(path, headers={"X-Voice-Umb-Https": ""}).status_code == 403, path


def test_https_header_is_trusted_only_from_the_socket_or_a_proxy(tmp_path):
    state = make_state(tmp_path, socket=False)
    app = create_app(state, run_jobs=False, admin=AdminViews(state))
    headers = {"X-Voice-Umb-Https": "1"}
    outsider = TestClient(app, base_url=SITE, client=("192.0.2.9", 5000), follow_redirects=False)
    assert outsider.get("/ui/about", headers=headers).status_code == 403
    proxy = TestClient(app, base_url=SITE, client=("127.0.0.1", 5000), follow_redirects=False)
    assert proxy.get("/ui/about", headers=headers).headers["location"] == LOGIN
    state.store.close()


def test_the_login_is_the_hosts(web):
    client, _, fake, _ = web
    for path in ("/ui/", "/ui", "/ui/login"):  # /ui/login: a bookmark of the login page of version 0.1
        response = client.get(path)
        assert response.status_code == 303 and response.headers["location"] == f"{BASE}/about", path
        assert response.headers["cache-control"] == "no-store"
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    for path in ("/ui/about", "/ui/help/", "/ui/help/login"):
        response = client.get(path)
        assert response.status_code == 303 and response.headers["location"] == LOGIN, path
    home = login(client)
    assert home.status_code == 200 and read(home).root.first(class_="cuesHeaderTextBold").text == "bjones"
    assert "frame-ancestors 'none'" in home.headers["content-security-policy"]
    assert home.headers["cache-control"] == "no-store"
    # No page asks for a password of CUCM, and nothing of the login is UMB's.
    assert 'type="password"' not in home.text and client.post("/ui/login", headers=ORIGIN).status_code == 405
    # Logged out in another application of the host: here too, at the next click.
    fake.logins.clear()
    assert client.get("/ui/about").headers["location"] == f"{LOGIN}&expired=1"


def test_an_administrator_no_more_loses_access_at_the_next_click(web):
    client, _, fake, _ = web
    login(client)
    fake.not_admin.add("bjones")
    assert client.get("/ui/about").headers["location"] == f"{LOGIN}&ended=1"


def test_while_voice_apps_does_not_answer_the_pages_say_so(web):
    client, _, fake, _ = web
    login(client)
    fake.down = True
    response = client.get("/ui/about")
    assert response.status_code == 503 and "common login of this server does not answer" in response.text
    assert "common login of this server does not answer" in refusal(client.get("/ui/about", headers=PERSON), 503)[1]
    assert client.get("/health").json()["ready"] is False
    fake.down = False
    assert client.get("/ui/about").status_code == 200 and client.get("/health").status_code == 200


def test_the_login_the_wizard_and_the_settings_of_version_0_1_are_gone(web):
    client, *_ = web
    login(client)
    for path in ("/ui/admins", "/ui/setup", "/ui/settings/cucm", "/ui/settings/access"):
        assert client.get(path).status_code == 404, path


def test_go_opens_no_other_page_than_about(web):
    """Related Links: UMB's pages have none yet. A name that is not theirs, or an address, leads nowhere else."""
    client, *_ = web
    for name in ("", "?to=ccmadmin", "?to=/help/", "?to=https://evil.example/"):
        assert client.get(f"/ui/go{name}").headers["location"] == f"{BASE}/about", name


def test_forms_need_csrf_and_same_origin(web):
    client, _, fake, admin = web
    login(client)
    csrf = csrf_of(admin)
    for data, headers in (({}, ORIGIN), ({"csrf": "nope"}, ORIGIN), ({"csrf": "é"}, ORIGIN),
                          ({"csrf": csrf}, {"Origin": "https://evil.example"}), ({"csrf": csrf}, {}),
                          ({"csrf": csrf}, {**ORIGIN, "Sec-Fetch-Site": "cross-site"})):
        assert client.post("/ui/logout", data=data, headers=headers).status_code == 403, (data, headers)
    (session,) = fake.logins.values()  # still logged in
    uses = session.uses
    for headers in (ORIGIN, {**ORIGIN, "X-CSRF-Token": "nope"}, {"X-CSRF-Token": csrf},
                    {"Origin": "https://evil.example", "X-CSRF-Token": csrf}):
        assert client.post("/ui/session/keepalive", headers=headers).status_code == 403, headers
    assert session.uses == uses


def test_too_large_forms_are_refused(web):
    client, *_ = web
    login(client)
    for path in ("/ui/logout", "/ui/session/keepalive"):
        response = client.post(path, content=b"x" * (SMALL_BODY + 1), headers={
            **ORIGIN, "Content-Type": "application/x-www-form-urlencoded"})
        assert response.status_code == 413, path


def test_logout_ends_the_session_everywhere(web):
    client, _, fake, admin = web
    login(client)
    response = client.post("/ui/logout", data={"csrf": csrf_of(admin)}, headers=ORIGIN)
    assert response.status_code == 303 and response.headers["location"] == LOGIN and not fake.logins
    assert "clear-site-data" not in response.headers  # it would clear every site of the domain
    assert client.get("/ui/about").headers["location"].startswith(LOGIN)


def test_the_files_of_the_pages_are_at_voice_umbs_address(web):
    """The style sheet and the scripts of the kit, named with their version: a new one is not hidden by the browser's copy.
    CUCM's favicon, at UMB's address like its other images."""
    client, *_ = web
    root = read(login(client)).root
    (sheet,) = [n.attrs["href"] for n in root.all("link", rel="stylesheet")]
    scripts = [n.attrs["src"] for n in root.all("script")]
    assert sheet.startswith(f"{BASE}/static/voiceapps.css?v=")
    assert sorted(s.split("?")[0] for s in scripts) == [f"{BASE}/static/idle.js", f"{BASE}/static/voiceapps.js"]
    for address in (sheet, *scripts):
        assert client.get(address.removeprefix(SITE)).status_code == 200, address
    assert root.first("link", rel="icon").attrs["href"] == f"{BASE}/static/cucm/favicon.ico"
    assert client.get("/ui/static/voice-umb.css").status_code == 404  # its own sheet, before the kit


def test_admin_url_must_be_https(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text('[web]\nadmin_base_url = "http://h/umb"\n', encoding="utf-8")
    with pytest.raises(config.ConfigError, match="https"):
        config.load(path)
    assert config.load(EXAMPLE).web.admin_base_url == "https://svc.example.net/umb"


def test_admin_url_checks():
    config._admin_url("https://svc.example.net/umb")
    config._admin_url("https://svc.example.net:8443")
    for bad in ("https://host:99999/x", "https://host:abc", "https://exemple-é.fr", "https://user@host/x"):
        with pytest.raises(config.ConfigError):
            config._admin_url(bad)


def test_what_starlette_answers_itself_has_the_security_headers_too(web):
    client, *_ = web
    login(client)
    # Never a redirect to the backend's address.
    for path in ("/ui/nothing", "/ui/about/", "/ui/static/other.css", "/nothing"):
        response = client.get(path)
        assert response.status_code == 404 and response.text == "Not Found", path
        assert response.headers["x-content-type-options"] == "nosniff", path
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"], path
        assert response.headers["cache-control"] == "no-store", path
    response = client.get("/ui/session/keepalive")
    assert response.status_code == 405 and response.headers["allow"] == "POST"
    assert response.headers["x-frame-options"] == "DENY"


def refusal(response, status):
    """The page of a refusal, as a person reads it: (its heading, what it says)."""
    assert response.status_code == status and "frame-ancestors 'none'" in response.headers["content-security-policy"]
    page = read(response)
    assert page.menus == {} and page.link("click here") == f"{BASE}/about"
    part = page.root.first("div", class_="refused")
    return part.first("h2").text, " ".join(p.text for p in part.all("p"))


def test_a_person_gets_a_page_for_a_refusal(web, monkeypatch):
    client, _, fake, admin = web
    login(client)
    back = "Please click here to return to the main page."
    for path in ("/ui/nothing", "/nothing"):
        assert refusal(client.get(path, headers=PERSON), 404) == ("The requested page does not exist.", back)
    denied = "Access to the requested resource has been denied."
    assert refusal(client.post("/ui/logout", data={"csrf": "nope"}, headers={**ORIGIN, **PERSON}), 403) == (
        denied, f"Form refused (expired page). {back}")
    # An error of the program: nothing of it is told.
    monkeypatch.setattr("voiceumb.web.views.system", lambda: 1 / 0)
    quiet = TestClient(create_app(admin.state, run_jobs=False, admin=admin), base_url=SITE, follow_redirects=False,
                       headers={"X-Voice-Umb-Https": "1"}, cookies={COOKIE: fake.log_in()}, raise_server_exceptions=False)
    assert refusal(quiet.get("/ui/about", headers=PERSON), 500) == ("An error has occurred", back)
    assert quiet.get("/ui/about").text == "An error has occurred"


def test_the_hook_and_cuni_never_meet_the_login(web, monkeypatch):
    """What port 80 passes on (deploy/apache/voice-umb.conf): Unity Connection and Stalwart log in nowhere and follow no
    redirect. Their pages come with a later phase; until then the service answers 404, as version 0.1, and neither asks
    voice-apps who it is nor sends to the login page."""
    client, _, _, admin = web

    async def asked(*args, **kwargs):
        raise AssertionError("voice-apps was asked")

    monkeypatch.setattr(admin.apps, "session", asked)
    for path in ("/cuni", "/hook/example"):
        response = client.post(path, content=b"{}", headers={"X-Voice-Umb-Https": ""})  # port 80: no marker
        assert response.status_code == 404 and "location" not in response.headers, path
        assert "set-cookie" not in response.headers, path


# ----- the frame of the pages: images, navigation, header, menus --------------------------------


def test_voice_umb_serves_no_cucm_image_apache_does(web):
    """The pages name CUCM's images under <web.admin_base_url>/static/cucm/, which Apache serves from
    voice-apps' folder (deploy/apache/voice-umb-ssl.conf): UMB itself has no such route, and
    never asks CUCM for them."""
    client, _, _, admin = web
    login(client)
    for path in ("/ui/static/cucm/Save24.gif", "/ui/static/cucm/favicon.ico", "/ui/static/cucm/ciscologo.gif"):
        assert client.get(path).status_code == 404, path
    assert not [route.path for route in admin.routes() if "/cucm/{" in route.path and "static" in route.path]


def test_the_navigation_menu_is_the_one_of_every_application(web):
    """The applications of the host, Voice Apps Administration, then CUCM's; "Go" asks voice-apps."""
    client, *_ = web
    home = login(client)
    header = read(home).root.first("header")
    assert header.first(class_="cuesHeaderTitleLogo").text == "Unified Messaging Bridge"
    jump = header.first("form", id="navJump")
    assert (jump.attrs["method"], jump.attrs["action"]) == ("get", f"{SITE}/voice-apps/go")
    assert [(o.attrs["value"], o.text) for o in jump.all("option")] == [(a["key"], a["name"]) for a in APPS]
    assert [o.attrs["value"] for o in jump.all("option", selected=True)] == ["voice-umb"]
    # Browsers check the menu's form redirect against form-action: CUCM's origin, and only it, is allowed.
    assert f"form-action 'self' https://{PUBLISHER}:8443;" in home.headers["content-security-policy"]


def test_the_only_menu_is_help(web):
    """CUCM's order: Help last; each item a noun that opens its page. UMB sets nothing on its pages yet: the login,
    CUCM, the administrators and the time zone are on Voice Apps Administration."""
    client, *_ = web
    page = read(login(client))
    assert page.menus == {"Help": [
        ("Contents", f"{BASE}/help/"),
        ("This Page", f"{BASE}/help/about"),
        ("About", f"{BASE}/about"),
    ]}
    # Contents and This Page open the help's own window.
    assert [a.text for a in page.root.first("ul", id="udm").all("a", target="HelpSystem")] == ["Contents", "This Page"]


def test_pages_have_no_inline_style_nor_script(web):
    """The Content-Security-Policy (style-src 'self') would block inline styles, and allows the two scripts of the library
    only, by their addresses."""
    client, *_ = web
    response = login(client)
    policy = response.headers["content-security-policy"]
    assert f"script-src {BASE}/static/idle.js {BASE}/static/voiceapps.js;" in policy and "style-src 'self';" in policy
    for path in ("/ui/about", "/ui/help/", "/ui/help/overview"):
        root = read(client.get(path)).root
        assert not [n for n in root.all() if "style" in n.attrs or any(name.startswith("on") for name in n.attrs)], path
        assert root.all("style") == [] and all(n.attrs.get("src") and not n.text for n in root.all("script")), path


def test_the_inactivity_box_is_on_every_page(web):
    client, _, fake, admin = web
    box = read(login(client)).root.first("div", id="timeoutWarningDialog")
    assert (box.attrs["data-session"], box.attrs["data-keepalive"]) == (f"{BASE}/session", f"{BASE}/session/keepalive")
    (session,) = fake.logins.values()
    session.idle_left = 100
    uses = session.uses
    assert client.get("/ui/session").json() == {"idle_left": 100, "max_left": 28800} and session.uses == uses  # only asks
    kept = client.post("/ui/session/keepalive", headers={**ORIGIN, "X-CSRF-Token": csrf_of(admin)})
    assert kept.json()["idle_left"] == 1800 and session.uses == uses + 1


def test_times_are_shown_with_the_time_zone_of_voice_apps(web):
    client, _, fake, admin = web
    fake.timezone = "Europe/Paris"
    before = ("2026-11-19T16:30:05+00:00", "192.0.2.7")
    assert "on Thursday, November 19, 2026 5:30 PM CET, from 192.0.2.7" in login(client, previous_login=before).text
    assert admin.long_when("2026-11-19T16:30:05") == "Thursday, November 19, 2026 5:30 PM CET"  # stored without zone = UTC
    assert admin.long_when(None) == "" and admin.long_when("garbage") == "garbage"
    fake.timezone = "Asia/Tokyo"  # changed there: no restart
    assert "on Friday, November 20, 2026 1:30 AM JST, from 192.0.2.7" in client.get("/ui/about").text
    fake.timezone = ""  # the server's own
    assert "2026" in client.get("/ui/about").text and admin._zone() is None


def test_the_pages_carry_voice_umbs_names_only(web):
    """The names of UMB: outside "Navigation", no page names another application, its paths or its marker."""
    client, *_ = web
    login(client)
    for path in ("/ui/about", "/ui/help/", "/ui/help/overview", "/ui/help/login"):
        text = client.get(path).text
        if '<select id="appNav"' in text:  # not in the help's window
            before, menu = text.split('<select id="appNav"', 1)
            text = before + menu.split("</select>", 1)[1]
        for other in ("Phone Directories", "voice-pdm", "/pdm", "Pdm-Https", "RisPort", "Phone Remote", "voice-prc", "/prc",
                      "Certificate Lifecycle", "voice-clm", "/clm", "SIP Trunk", "voice-stm", "/stm"):
            assert other not in text, (path, other)
        assert not re.search(r"\b(PDM|PRC|CLM|STM)\b", text), path  # whole words: a token may hold these letters
