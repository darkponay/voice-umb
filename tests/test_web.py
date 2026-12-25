"""The config page (administrators only): the host's common login, CSRF, the header, the menus. What every application does
alike (who may see a page, Logout, the inactivity box) is tested with the library, in cisco-apps; here, that Cisco UMB uses
it."""

import dataclasses
import html
import re

import pytest
from ciscoapps_client import COOKIE
from ciscoapps_client.testing import APPS, PUBLISHER, FakeCiscoApps
from ciscoapps_client.web import SMALL_BODY
from starlette.testclient import TestClient

from ciscoumb import config
from ciscoumb.server import State, create_app
from ciscoumb.store import Store
from ciscoumb.web.views import AdminViews
from tests.test_cli import EXAMPLE

SITE = "https://testserver"
BASE = f"{SITE}/ui"
ORIGIN = {"Origin": SITE}
LOGIN = f"{SITE}/?app=cisco-umb"  # the host's login page, Cisco UMB chosen


def make_state(tmp_path, socket=True, fake=None):
    """Cisco UMB's state, from the example file: its database in `tmp_path`, listening on the socket (Apache's way in) or on
    TCP; its config page at BASE."""
    cfg = config.load(EXAMPLE)
    cfg = dataclasses.replace(cfg, web=dataclasses.replace(
        cfg.web, listen_socket="/run/cisco-umb/http.sock" if socket else "", admin_base_url=BASE))
    fake = fake or FakeCiscoApps("cisco-umb")
    return State(cfg, store=Store(tmp_path / "db"), apps=fake.client())


def browser(app, fake):
    """A browser behind Apache's HTTPS site; login() gives it a session of `fake`."""
    client = TestClient(app, base_url=SITE, headers={"X-Cisco-Umb-Https": "1"}, follow_redirects=False)
    client.fake = fake
    return client


@pytest.fixture
def web(tmp_path):
    """(the browser, the state, the stand-in for cisco-apps, the views)"""
    fake = FakeCiscoApps("cisco-umb")
    state = make_state(tmp_path, fake=fake)
    admin = AdminViews(state)
    yield browser(create_app(state, run_jobs=False, admin=admin), fake), state, fake, admin
    state.store.close()


def login(client, user="bjones", name="Bob Jones", **more):
    """Somebody logs in on the host's login page, and lands on Cisco UMB's home page."""
    if COOKIE in client.cookies:
        client.cookies.delete(COOKIE)
    client.cookies.set(COOKIE, client.fake.log_in(user, name, **more), domain="testserver.local", path="/")
    return client.get("/ui/about")


def csrf_of(admin):
    (session,) = admin.apps._sessions.values()
    return session.csrf


IDLE_SCRIPT_TAG = re.compile(r'<script src="https://testserver/ui/static/idle\.js\?v=[0-9a-f]{12}" defer></script>')


def no_inline_script(text):
    """The CSP allows one script, the inactivity box's, by its address: a page holds no other script, and nothing inline."""
    return "<script" not in IDLE_SCRIPT_TAG.sub("", text, count=1)


def page(client, path):
    """A page's status and text, unescaped, with its white space as one space (as it reads)."""
    response = client.get(path)
    return response.status_code, re.sub(r"\s+", " ", html.unescape(response.text))


def menu_of(text):
    return text[text.index('<nav class="menubar"'): text.index("</nav>")]


# ----- who gets in -----------------------------------------------------------------------------


def test_plain_http_is_refused(web):
    client, *_ = web
    login(client)
    for path in ("/ui/", "/ui", "/ui/about", "/ui/help/", "/ui/session"):
        assert client.get(path, headers={"X-Cisco-Umb-Https": ""}).status_code == 403, path


def test_https_header_is_trusted_only_from_the_socket_or_a_proxy(tmp_path):
    state = make_state(tmp_path, socket=False)
    app = create_app(state, run_jobs=False, admin=AdminViews(state))
    headers = {"X-Cisco-Umb-Https": "1"}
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
    assert home.status_code == 200 and "<b>Bob Jones</b>" in home.text
    assert "frame-ancestors 'none'" in home.headers["content-security-policy"]
    assert home.headers["cache-control"] == "no-store"
    # No page asks for a password of CUCM, and nothing of the login is Cisco UMB's.
    assert 'type="password"' not in home.text and client.post("/ui/login", headers=ORIGIN).status_code == 405
    # Logged out in another application of the host: here too, at the next click.
    fake.logins.clear()
    assert client.get("/ui/about").headers["location"] == f"{LOGIN}&expired=1"


def test_an_administrator_no_more_loses_access_at_the_next_click(web):
    client, _, fake, _ = web
    login(client)
    fake.not_admin.add("bjones")
    assert client.get("/ui/about").headers["location"] == f"{LOGIN}&ended=1"


def test_while_cisco_apps_does_not_answer_the_pages_say_so(web):
    client, _, fake, _ = web
    login(client)
    fake.down = True
    response = client.get("/ui/about")
    assert response.status_code == 503 and "common login of this server does not answer" in response.text
    assert client.get("/health").json()["ready"] is False
    fake.down = False
    assert client.get("/ui/about").status_code == 200 and client.get("/health").status_code == 200


def test_the_login_the_wizard_and_the_settings_of_version_0_1_are_gone(web):
    client, *_ = web
    login(client)
    for path in ("/ui/admins", "/ui/setup", "/ui/settings/cucm", "/ui/settings/access", "/ui/go?to=ccmadmin"):
        assert client.get(path).status_code == 404, path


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


def test_css_is_served(web):
    client, *_ = web
    response = client.get("/ui/static/cisco-umb.css")
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/css")
    # Pages name the stylesheet with its version: a new one is not hidden by the browser's copy.
    text = login(client).text
    href = text.split('rel="stylesheet" href="', 1)[1].split('"', 1)[0]
    assert href.startswith(f"{BASE}/static/cisco-umb.css?v=") and len(href.rsplit("=", 1)[1]) == 12
    assert client.get(href.removeprefix(SITE)).content == response.content
    # CUCM's favicon, at Cisco UMB's address like its other images.
    assert f'<link rel="icon" href="{BASE}/static/cucm/favicon.ico">' in text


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


def test_the_hook_and_cuni_never_meet_the_login(web, monkeypatch):
    """What port 80 passes on (deploy/apache/cisco-umb.conf): Unity Connection and Stalwart log in nowhere and follow no
    redirect. Their pages come with a later phase; until then the service answers 404, as version 0.1, and neither asks
    cisco-apps who it is nor sends to the login page."""
    client, _, _, admin = web

    async def asked(*args, **kwargs):
        raise AssertionError("cisco-apps was asked")

    monkeypatch.setattr(admin.apps, "session", asked)
    for path in ("/cuni", "/hook/example"):
        response = client.post(path, content=b"{}", headers={"X-Cisco-Umb-Https": ""})  # port 80: no marker
        assert response.status_code == 404 and "location" not in response.headers, path
        assert "set-cookie" not in response.headers, path


# ----- CUCM look: theme images, navigation, header, menus, toolbar ------------------------------


def test_cisco_umb_serves_no_cucm_image_apache_does(web):
    """The pages name CUCM's images under <web.admin_base_url>/static/cucm/, which Apache serves from
    cisco-apps' folder (deploy/apache/cisco-umb-ssl.conf): Cisco UMB itself has no such route, and
    never asks CUCM for them."""
    client, _, _, admin = web
    login(client)
    for path in ("/ui/static/cucm/Save24.gif", "/ui/static/cucm/favicon.ico", "/ui/static/cucm/ciscologo.gif"):
        assert client.get(path).status_code == 404, path
    assert not [route.path for route in admin.routes() if "/cucm/{" in route.path and "static" in route.path]


def test_the_navigation_menu_is_the_one_of_every_application(web):
    """The applications of the host, Cisco Apps Administration, then CUCM's; "Go" asks cisco-apps."""
    client, *_ = web
    home = login(client)
    _, text = page(client, "/ui/about")
    assert '<div class="hdr-title" role="heading" aria-level="1">Cisco Unified Messaging Bridge</div>' in text
    assert '<div class="hdr-subtitle">For Cisco Unified Communications Solutions</div>' in text
    assert f'<form method="get" action="{SITE}/cisco-apps/go" class="hdr-jump">' in text
    jump = text[text.index('<select id="appNav" name="to">'):]
    jump = jump[:jump.index("</select>")]
    assert re.findall(r'<option value="([\w-]+)"[^>]*>([^<]+)</option>', jump) == [(a["key"], a["name"]) for a in APPS]
    assert re.findall(r'<option value="([\w-]+)" selected>', jump) == ["cisco-umb"]
    # Browsers check the menu's form redirect against form-action: CUCM's origin, and only it, is allowed.
    assert f"form-action 'self' https://{PUBLISHER}:8443;" in home.headers["content-security-policy"]
    user = text[text.index('<div class="hdr-user">'):text.index("</header>")]
    assert re.findall(r"<b>([^<]+)</b>|>(About|Logout)<", user) == [("Bob Jones", ""), ("", "About"), ("", "Logout")]


def test_the_only_menu_is_help(web):
    """CUCM's order: Help last; each item a noun that opens its page. Cisco UMB sets nothing on its pages yet: the login,
    CUCM, the administrators and the time zone are on Cisco Apps Administration."""
    client, *_ = web
    login(client)
    _, text = page(client, "/ui/about")
    menu = menu_of(text)
    assert re.findall(r'<span class="navbutton"[^>]*>(\w+)<', menu) == ["Help"]
    assert re.findall(r'<a href="([^"]+)"[^>]*>([^<]+)</a>', menu) == [
        (f"{BASE}/help/", "Contents"),
        (f"{BASE}/help/about", "This Page"),
        (f"{BASE}/about", "About"),
    ]
    assert menu.count('target="HelpSystem"') == 2


def test_pages_have_no_inline_style(web):
    """The Content-Security-Policy (style-src 'self') would block inline styles, and allows one
    script only, the inactivity box's, by its address."""
    client, *_ = web
    response = login(client)
    assert " style=" not in response.text and no_inline_script(response.text) and IDLE_SCRIPT_TAG.search(response.text)
    assert f"script-src {BASE}/static/idle.js;" in response.headers["content-security-policy"]
    assert client.get("/ui/static/idle.js").headers["content-type"].startswith("text/javascript")
    for path in ("/ui/help/", "/ui/help/overview"):
        text = client.get(path).text
        assert " style=" not in text and "<script" not in text, path


def test_the_inactivity_box_is_on_every_page(web):
    client, _, fake, admin = web
    text = login(client).text
    assert "timeoutWarningDialog" in text
    (session,) = fake.logins.values()
    session.idle_left = 100
    uses = session.uses
    assert client.get("/ui/session").json() == {"idle_left": 100, "max_left": 28800} and session.uses == uses  # only asks
    kept = client.post("/ui/session/keepalive", headers={**ORIGIN, "X-CSRF-Token": csrf_of(admin)})
    assert kept.json()["idle_left"] == 1800 and session.uses == uses + 1


def test_times_are_shown_with_the_time_zone_of_cisco_apps(web):
    _, state, _, admin = web
    state.shared = dataclasses.replace(state.shared, timezone="Europe/Paris")
    assert admin._long_when("2026-11-19T16:30:05+00:00") == "Thursday, November 19, 2026 5:30 PM CET"
    assert admin._long_when("2026-11-19T16:30:05") == "Thursday, November 19, 2026 5:30 PM CET"  # stored without zone = UTC
    assert admin._long_when(None) == "" and admin._long_when("garbage") == "garbage"
    state.shared = dataclasses.replace(state.shared, timezone="Asia/Tokyo")  # changed there: no restart
    assert admin._long_when("2026-11-19T16:30:05+00:00") == "Friday, November 20, 2026 1:30 AM JST"
    state.shared = dataclasses.replace(state.shared, timezone="")  # the server's own
    assert admin._tz is None and "2026" in admin._long_when("2026-11-19T16:30:05+00:00")


def test_the_grey_toolbar_is_shown_only_with_items(web):
    """As CUCM's: no empty toolbar under the title bar."""
    client, *_ = web
    assert 'class="toolbar"' not in login(client).text


def test_menu_titles_only_open_their_menu(web):
    """As in CUCM: clicking “Help” goes nowhere; the items do."""
    client, *_ = web
    text = login(client).text
    titles = re.findall(r'<(\w+) class="navbutton"([^>]*)>', text)
    assert [t[0] for t in titles] == ["span"]
    assert all("href" not in attrs and 'tabindex="0"' in attrs for _, attrs in titles)  # keyboard and taps still open it


def test_a_click_cannot_leave_a_menu_open(web):
    """Menus open while the mouse is over them, or for the keyboard (Tab): never just because a
    title was clicked or its text selected, which would leave two menus open."""
    client, *_ = web
    css = client.get("/ui/static/cisco-umb.css").text
    assert ":focus-within" not in re.sub(r"/\*.*?\*/", "", css, flags=re.S)  # in rules, not comments
    assert ".udm > li:hover > ul, .udm > li:has(:focus-visible) > ul { display: block; }" in css
    rule = css[css.index(".udm > li > .navbutton {") :]
    assert "user-select: none" in rule[: rule.index("}")]


def test_the_pages_carry_cisco_umbs_names_only(web):
    """The names of Cisco UMB: outside "Navigation", no page names another application, its paths or its marker."""
    client, *_ = web
    login(client)
    for path in ("/ui/about", "/ui/help/", "/ui/help/overview", "/ui/help/login"):
        text = re.sub(r'<select id="appNav".*?</select>', "", client.get(path).text, flags=re.S)
        for old in ("Cisco PDM", "Phone Directories", "cisco-pdm", "/pdm", "Pdm-Https", "RisPort", "Cisco PRC", "cisco-prc",
                    "/prc", "Cisco CLM", "cisco-clm", "/clm", "Cisco STM", "/stm"):
            assert old not in text, (path, old)
