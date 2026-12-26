"""The config page (HTTPS, behind Apache), for the host's administrators only.

    GET  /ui/, /ui, /ui/login     Cisco UMB's own address (web.admin_base_url): to About, through the host's login page
    POST /ui/logout               out of every application of the host
    GET  /ui/about                “About” (Help menu, header): the page after login, as CUCM's home
    GET  /ui/help/, /ui/help/<topic>   the online help: Contents, and one topic (“This Page”)
    GET  /ui/session              the inactivity box: seconds left before the session ends (not a use of it)
    POST /ui/session/keepalive    the box's “Continue”: the session counts as used now
    GET  /ui/go                   Related Links; no page has any yet: to About
    GET  /ui/static/ciscoapps.css, ciscoapps.js, idle.js   the pages' style sheet and scripts

The login is the host's, one for all its applications: cisco-apps' service checks the passwords with CUCM, knows who is
an administrator and keeps the sessions; Cisco UMB asks it at every request, through ciscoapps_client. What is the same in
every application is there too: who may see a page (_guard), Logout, the inactivity box and the security headers
(ciscoapps_client.web, CommonPages); how a page looks and works, as CUCM's, with the online help, the style sheet and the
scripts (ciscoapps_client.pages, PageKit). This file gives the data; the topics of the help are in templates/help/.

CUCM's images, <web.admin_base_url>/static/cucm/<file>, are not served here: Apache serves them from cisco-apps' folder
(deploy/apache/cisco-umb-ssl.conf).

Apache maps web.admin_base_url (e.g. https://host/umb/) to /ui/ and adds
"X-Cisco-Umb-Https: 1"; requests without it are refused, so these pages are
never served over plain HTTP.

Every form posts the session's token for Cisco UMB, and the browser's Origin must be this site
(Sec-Fetch-Site, when sent, must say same-origin).
"""

from __future__ import annotations

import importlib.metadata
import platform
import socket
from typing import TYPE_CHECKING

import jinja2
from ciscoapps_client.onlinehelp import Help, Section, Topic
from ciscoapps_client.pages import PageKit
from ciscoapps_client.web import CommonPages
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

import ciscoumb
from ciscoumb.net import parse_ip

if TYPE_CHECKING:
    from ciscoumb.server import State

NAME = "Cisco Unified Messaging Bridge"
# What it is, word for word as on cisco-apps' login page (its preset, share/products/cisco-umb.toml).
NOTICE = "Cisco UMB synchronizes voice messages between Cisco Unity Connection and the users' Stalwart mailboxes."
HTTPS_HEADER = "x-cisco-umb-https"


def version() -> str:
    """Cisco UMB's version, as installed (else the package's own)."""
    try:
        return importlib.metadata.version("cisco-umb")
    except importlib.metadata.PackageNotFoundError:
        return ciscoumb.__version__


def system() -> str:
    """The operating system Cisco UMB runs on ("Debian GNU/Linux 13 (trixie)"), for the About
    page's “Installation”, where CUCM's says what it is installed on."""
    try:
        name = platform.freedesktop_os_release().get("PRETTY_NAME")
    except OSError:
        name = None
    return name or f"{platform.system()} {platform.release()}".strip()


class AdminViews(PageKit, CommonPages):
    """Help is the only menu (PageKit adds it): the menus of Unity Connection's and the mail servers' settings come with
    their pages. CUCM's settings, the administrators and the time zone are on Cisco Apps Administration (“Navigation”),
    the same for every application."""

    # The table of contents, as CUCM's help orders it: the guide, the overview, then (for the pages to come) one part per
    # menu with a topic per page. The troubleshooting last, as in every application.
    help = Help("Cisco UMB Administration Online Help", (
        Section("About this Guide", (Topic("about-guide", "About this Guide"),)),
        Section("Cisco UMB Administration Overview", (
            Topic("overview", "Cisco UMB Administration Overview"),
            Topic("login", "Login and Sessions"),
            Topic("about", "About Page"),
        )),
        Section("Troubleshooting", (Topic("troubleshooting", "Troubleshooting"),)),
    ))

    def __init__(self, state: State) -> None:
        self.state = state
        self.set_up_common(state.apps, state.cfg.web.admin_base_url, name=NAME)
        self.set_up_pages(jinja2.PackageLoader("ciscoumb.web"))

    def routes(self) -> list[Route]:
        return [*self.common_routes(), *self.page_routes(), Route("/ui/about", self.about)]

    def _https(self, request: Request) -> bool:
        """True if Apache's HTTPS site sent the request. Only Apache (and the
        cisco-umb group) can reach the Unix socket; over TCP, only trusted proxies."""
        if request.headers.get(HTTPS_HEADER) != "1":
            return False
        if self.state.cfg.web.listen_socket:
            return True
        peer = parse_ip(request.client.host) if request.client else None
        return peer is not None and peer in self.state.cfg.web.trusted_proxies

    async def about(self, request: Request) -> Response:
        """The page after login, as CUCM's showHome.do: the version, what Cisco UMB is installed
        on, and the administrator's previous login."""
        session, refused = await self._guard(request, post=False)
        if refused is not None:
            return refused
        return self.page("ciscoapps/about.html", session, topic="about", short_name="Cisco UMB", about=[NOTICE], facts=[
            f"System version: {version()}",
            f"Installation: {system()}, Python {platform.python_version()}, server {socket.gethostname()}",
        ])
