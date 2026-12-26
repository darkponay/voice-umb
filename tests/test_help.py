"""The About page (the page after login) and the online help: Help > Contents, This Page (each page's own topic) and About."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from ciscoapps_client.reading import read
from ciscoapps_client.testing import IDLE_SECONDS, MAX_SECONDS
from ciscoapps_client.web import WARNING_SECONDS

from ciscoumb.web import views
from ciscoumb.web.views import AdminViews
from tests.test_web import BASE, LOGIN, login, web  # noqa: F401 - pytest fixture

HELP = Path(views.__file__).parent / "templates" / "help"
TOPICS = AdminViews.help.topics


# ----- About: the page after login --------------------------------------------------------------


def home(page) -> dict[str, object]:
    """The parts of the About page, as CUCM's home page has them: the band with its facts, the login, what the application
    is."""
    content = page.root.first("main")
    band = content.first("div", class_="homeband")
    login_line = next(n for n in content.all("div") if n.text.startswith("User "))
    return {
        "band": band.text,
        "facts": [band.first(class_="cuesLoginProductName").text, *(n.text for n in band.all(class_="cuesLoginVersionInfo"))],
        "login": login_line.text,
        "notice": [p.text for p in content.first("div", class_="home-notice").all("p")],
    }


def test_login_lands_on_about_as_cucms_home_page(web, monkeypatch):  # noqa: F811
    client, *_ = web
    monkeypatch.setattr(views, "version", lambda: "9.8.7")
    monkeypatch.setattr(views, "system", lambda: "Debian GNU/Linux 13 (trixie)")
    monkeypatch.setattr(views.socket, "gethostname", lambda: "svc1")
    monkeypatch.setattr(views.platform, "python_version", lambda: "3.13.5")
    about = login(client)
    assert client.get("/ui/").headers["location"] == f"{BASE}/about"  # Cisco UMB's own address
    page = read(about)
    assert about.status_code == 200 and page.tab == "Cisco Unified Messaging Bridge"
    # CUCM's title bar, empty; no toolbar, no Related Links, and a Status box only with a message.
    assert (page.title, page.toolbar, page.bottom, page.related, page.status) == ("", [], [], [], [])
    parts = home(page)
    assert parts["facts"] == [  # no CUCM, Unity Connection or Stalwart line: Cisco UMB reads none of them yet
        "Cisco Unified Messaging Bridge", "System version: 9.8.7",
        "Installation: Debian GNU/Linux 13 (trixie), Python 3.13.5, server svc1"]
    assert "Unity Connection" not in parts["band"] and "Stalwart" not in parts["band"]
    # CUCM shows the login before this one: there is none yet.
    assert parts["login"] == "User bjones has no earlier login to this server on record."
    # The first two: the same as on cisco-apps' login page (its preset, share/products/cisco-umb.toml).
    assert parts["notice"] == [
        "Cisco UMB synchronizes voice messages between Cisco Unity Connection and the users' Stalwart mailboxes.",
        "Not a Cisco product. The Cisco images come from the CUCM publisher.",
        "For information about Cisco UMB please see its Online Help."]
    assert [(a.attrs["href"], a.attrs["target"]) for a in page.root.first("main").all("a", href=True)] == [
        (f"{BASE}/help/", "HelpSystem")]
    login(client, previous_login=("2026-11-20T08:00:00+00:00", "192.0.2.7"))
    # As CUCM writes it: "User axluser last logged in to this cluster on Monday, January 5, 2026 9:10 AM CET, ..."
    again = home(read(client.get("/ui/about")))
    assert re.fullmatch(r"User bjones last logged in to this server on Friday, November 20, 2026 \d{1,2}:00 [AP]M "
                        r"\S+, from 192\.0\.2\.7 using HTTPS", again["login"])


def test_a_message_kept_in_the_session_shows_once_on_about(web):  # noqa: F811
    client, _, _, admin = web
    login(client)
    (session,) = admin.apps._sessions.values()
    session.flash.append(("warning", "To be read."))
    assert read(client.get("/ui/about")).status == [("warning", "To be read.")]
    assert read(client.get("/ui/about")).status == []


def test_far_dates_never_break_a_page(web):  # noqa: F811
    client, _, fake, admin = web
    fake.timezone = "Europe/Paris"  # past year 9999 there, east of UTC
    never = "9999-12-31T23:59:59+00:00"  # a certificate "valid until" with no end (RFC 5280)
    assert f"on {never}, from" in login(client, previous_login=(never, "192.0.2.7")).text  # shown as stored, no 500
    assert admin.long_when("2026-11-24T01:10:00+00:00") == "Tuesday, November 24, 2026 2:10 AM CET"


def test_about_needs_a_session(web):  # noqa: F811
    client, *_ = web
    assert client.get("/ui/about").headers["location"] == LOGIN


# ----- the online help ---------------------------------------------------------------------------


def test_contents_lists_every_topic_by_menu_in_its_own_window(web):  # noqa: F811
    client, *_ = web
    assert client.get("/ui/help/").headers["location"] == LOGIN  # a session, as every page
    login(client)
    assert client.get("/ui/help").headers["location"] == f"{BASE}/help/"
    page = read(client.get("/ui/help/"))
    assert page.status_code == 200 and page.tab == "Contents - Cisco UMB Administration Online Help"
    assert page.root.first("h1").text == "Cisco UMB Administration Online Help"
    assert page.menus == {} and page.root.all("script") == []  # a window of its own
    # CUCM's order: About this Guide, the overview, then one part per menu; the troubleshooting last.
    assert [(s.title, [t.id for t in s.topics]) for s in AdminViews.help.sections] == [
        ("About this Guide", ["about-guide"]),
        ("Cisco UMB Administration Overview", ["overview", "login", "about"]),
        ("Troubleshooting", ["troubleshooting"])]
    every = [(f"{BASE}/help/{topic.id}", topic.title) for topic in TOPICS.values()]
    for part in (page.root.first("nav", class_="help-toc").first("ul"), page.root.first("main")):
        assert [(a.attrs["href"], a.text) for a in part.all("a")] == every


@pytest.mark.parametrize("topic", sorted(TOPICS))
def test_each_topic_has_its_page_with_the_contents_on_its_left(web, topic):  # noqa: F811
    client, *_ = web
    login(client)
    page = read(client.get(f"/ui/help/{topic}"))
    assert page.status_code == 200
    assert page.tab == f"{TOPICS[topic].title} - Cisco UMB Administration Online Help"
    assert [a.attrs["href"] for a in page.root.all("a", aria_current="page")] == [f"{BASE}/help/{topic}"]
    main = page.root.first("main", class_="help-topic")
    assert [h.text for h in main.all("h2")] == [TOPICS[topic].title]
    links = [a.attrs["href"] for a in main.all("a", href=True)]
    for linked in links:
        ours, theirs = linked.removeprefix(f"{BASE}/help/"), linked.removeprefix("https://testserver/cisco-apps/help/")
        # A topic links only to topics that exist, and to those of cisco-apps' help.
        assert ours in TOPICS or theirs in ("", "login", "administrators", "cucm-settings"), (topic, linked)


def test_every_topic_is_a_template_of_help():
    """help/<topic>.html, one per topic (English only: no folder per language), and nothing else: the pages themselves have no
    template here."""
    assert sorted(p.name for p in HELP.iterdir()) == sorted(f"{t}.html" for t in TOPICS)
    assert list(HELP.parent.iterdir()) == [HELP]


def test_the_login_topic_tells_the_common_logins_own_times(web):  # noqa: F811
    """The session's times are cisco-apps' (ciscoapps_client.testing answers with them), the box's the library's."""
    client, *_ = web
    login(client)
    main = read(client.get("/ui/help/login")).root.first("main").text
    assert (f"after {IDLE_SECONDS // 60} minutes without a request in any application, and after "
            f"{MAX_SECONDS // 3600} hours in all") in main
    assert f"a box appears {WARNING_SECONDS // 60} minutes before the end" in main


@pytest.mark.parametrize("path", [
    "/ui/help/nope", "/ui/help/en", "/ui/help/..%2Fabout.html", "/ui/help/about.html", "/ui/help/%2E%2E",
    "/ui/help/en%2Fabout", "/ui/help/en/about", "/ui/help/en/login", "/ui/help/ABOUT",
    # templates outside help/ (the library's) and cisco-apps' topics are never topics
    "/ui/help/help", "/ui/help/page", "/ui/help/administrators", "/ui/help/ciscoapps%2Fpage",
    "/ui/help/..%2Fciscoapps%2Fpage", "/ui/help/help%2Fabout", "/ui/help/%2E%2E%2Flogin",
])
def test_an_unknown_topic_is_404_never_a_file(web, path):  # noqa: F811
    client, *_ = web
    login(client)
    response = client.get(path)
    assert response.status_code == 404
    if "/" not in path.removeprefix("/ui/help/").replace("%2F", "/"):  # else no route at all: a plain 404
        assert [h.text for h in read(response).root.first("main").all("h2")] == ["Topic Not Found"]


# ----- “Help > This Page” on every page --------------------------------------------------------

# GET routes that are not pages with the menu bar.
NOT_PAGES = {"/ui", "/ui/", "/ui/login", "/ui/session", "/ui/go", "/ui/static/ciscoapps.css", "/ui/static/ciscoapps.js",
             "/ui/static/idle.js", "/ui/help", "/ui/help/", "/ui/help/{topic}"}


def test_every_page_opens_its_own_help_topic(web):  # noqa: F811
    client, _, _, admin = web
    login(client)
    seen = {}
    for route in admin.routes():
        if "GET" not in (route.methods or ()) or route.path in NOT_PAGES:
            continue
        response = client.get(route.path)
        assert response.status_code == 200, route.path
        topic = dict(read(response).menus["Help"])["This Page"].removeprefix(f"{BASE}/help/")
        assert topic in TOPICS, (route.path, topic)  # the page's own topic, not just the contents
        assert client.get(f"/ui/help/{topic}").status_code == 200, (route.path, topic)
        seen[route.path] = topic
    assert seen == {"/ui/about": "about"}
