"""The config page (HTTPS, behind Apache), for the host's administrators only.

    GET  /ui/, /ui, /ui/login     Cisco UMB's own address (web.admin_base_url): to About, through the host's login page
    POST /ui/logout               out of every application of the host
    GET  /ui/about                “About” (Help menu, header): the page after login, as CUCM's home
    GET  /ui/help/, /ui/help/<topic>   the online help: Contents, and one topic (“This Page”)
                                  (web/onlinehelp.py)
    GET  /ui/session              the inactivity box: seconds left before the session ends (not a use of it)
    POST /ui/session/keepalive    the box's “Continue”: the session counts as used now
    GET  /ui/static/cisco-umb.css
    GET  /ui/static/idle.js       the inactivity box's script, the pages' only one

The login is the host's, one for all its applications: cisco-apps' service checks the passwords with CUCM, knows who is
an administrator and keeps the sessions; Cisco UMB asks it at every request, through ciscoapps_client. What is the same in
every application is there too (ciscoapps_client.web, CommonPages): the header and its "Navigation" menu, the checks of
each page (_guard), Logout, the inactivity box, the security headers.

CUCM's images, <web.admin_base_url>/static/cucm/<file>, are not served here: Apache serves them from
cisco-apps' folder (deploy/apache/cisco-umb-ssl.conf; web/theme.py lists the ones the pages use).

The pages copy the look and the navigation of CUCM's administration pages
(header, menu bar, title bar, toolbar, Status box): the menus open with CSS only. The one script,
static/idle.js, is CUCM's inactivity box (“Your Session is about to expire.”), allowed by its exact
address; every page works without it.

Apache maps web.admin_base_url (e.g. https://host/umb/) to /ui/ and adds
"X-Cisco-Umb-Https: 1"; requests without it are refused, so these pages are
never served over plain HTTP.

Every form posts the session's token for Cisco UMB, and the browser's Origin must be this site
(Sec-Fetch-Site, when sent, must say same-origin).
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from importlib import resources
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import jinja2
from ciscoapps_client.web import CommonPages, common_templates
from starlette.requests import Request
from starlette.responses import HTMLResponse, Response
from starlette.routing import Route

from ciscoumb.net import parse_ip
from ciscoumb.web.onlinehelp import HELP_PATH, HelpPages, long_date, topic_for

if TYPE_CHECKING:
    from ciscoapps_client import Session

    from ciscoumb.server import State

NAME = "Cisco Unified Messaging Bridge"
HTTPS_HEADER = "x-cisco-umb-https"


class AdminViews(CommonPages, HelpPages):
    def __init__(self, state: State) -> None:
        self.state = state
        self.set_up_common(state.apps, state.cfg.web.admin_base_url, name=NAME)
        self._env = jinja2.Environment(
            loader=jinja2.ChoiceLoader([jinja2.PackageLoader("ciscoumb.web", "templates"), common_templates()]),
            autoescape=True,
            undefined=jinja2.StrictUndefined,
        )
        self._env.filters["long_when"] = self._long_when
        self._css = resources.files("ciscoumb.web").joinpath("static/cisco-umb.css").read_bytes()
        # In the stylesheet's URL: browsers keep it an hour, a new version must not wait for that.
        self._css_url = f"{self.base}/static/cisco-umb.css?v={hashlib.sha256(self._css).hexdigest()[:12]}"

    def routes(self) -> list[Route]:
        return [
            *self.common_routes(),
            Route("/ui/about", self.about),
            Route(f"/ui{HELP_PATH}", self.redirect_help),
            Route(f"/ui{HELP_PATH}/", self.help_contents),
            Route(f"/ui{HELP_PATH}/{{topic}}", self.help_topic),
            Route("/ui/static/cisco-umb.css", self.css),
        ]

    # ----- request checks -----------------------------------------------

    def _https(self, request: Request) -> bool:
        """True if Apache's HTTPS site sent the request. Only Apache (and the
        cisco-umb group) can reach the Unix socket; over TCP, only trusted proxies."""
        if request.headers.get(HTTPS_HEADER) != "1":
            return False
        if self.state.cfg.web.listen_socket:
            return True
        peer = parse_ip(request.client.host) if request.client else None
        return peer is not None and peer in self.state.cfg.web.trusted_proxies

    @property
    def _tz(self) -> ZoneInfo | None:
        """The pages' time zone, cisco-apps' (None: the server's)."""
        zone = self.state.shared.timezone
        return ZoneInfo(zone) if zone else None

    def _long_when(self, iso: str | None) -> str:
        """A stored time as CUCM's home page writes “last logged in … on”: "Tuesday, November
        24, 2026 2:10 AM CET" (long_date), in the pages' time zone."""
        local = self._local(iso)
        if local is None:
            return str(iso or "")
        return long_date(*local)

    def _local(self, iso: str | None) -> tuple[datetime, str] | None:
        """A stored time (ISO, UTC) in the pages' time zone, with the zone's short name (else its offset)."""
        if not iso:
            return None
        try:
            moment = datetime.fromisoformat(str(iso))
        except ValueError:
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        try:
            local = moment.astimezone(self._tz)
        except (OverflowError, ValueError, OSError):  # a time the zone's shift takes out of the calendar
            return None
        zone = local.strftime("%Z")
        if not zone or " " in zone or len(zone) > 6:  # e.g. Windows' "Paris, Madrid": the offset instead
            offset = local.strftime("%z")
            zone = f"UTC{offset[:3]}:{offset[3:]}"
        return local, zone

    # ----- pages ----------------------------------------------------------

    def _render(self, template: str, session: Session, status: int = 200, **context) -> Response:
        flash, session.flash = session.flash, []
        # “Help > This Page”: the page's help topic (web/onlinehelp.py), unless it gives its own.
        context.setdefault("help_topic", topic_for(template))
        html = self._env.get_template(template).render(
            **self.common_context(session), css=self._css_url, flash=flash, **context)
        return HTMLResponse(html, status_code=status, headers=self._headers)

    async def css(self, request: Request) -> Response:
        return Response(self._css, media_type="text/css", headers={"Cache-Control": "max-age=3600"})
