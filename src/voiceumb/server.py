"""The running service: the config page, served over HTTP.

Background job:
- settings: what voice-apps shares with the applications of this host. The last ones are kept in the database, for a
            start without voice-apps. (The pages' time zone comes with each session.)
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from typing import TYPE_CHECKING

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from voiceapps_client import Settings, VoiceApps

from voiceumb.config import Config
from voiceumb.store import Store

if TYPE_CHECKING:
    from voiceumb.web.views import AdminViews

log = logging.getLogger(__name__)

APP = "voice-umb"  # its name for voice-apps: its product file, system user and service


def kept_settings(store: Store) -> Settings:
    """What voice-apps last gave; before its first answer, or not readable any more: nothing."""
    text = store.shared_settings()
    try:
        return Settings.load(text) if text else Settings()
    except (ValueError, TypeError, AttributeError) as exc:
        log.warning("voice-apps' settings kept in the database are not readable (%s): asked again", exc)
        return Settings()


class State:
    def __init__(self, cfg: Config, *, store: Store, apps: VoiceApps) -> None:
        self.cfg = cfg
        self.store = store
        self.apps = apps
        self.shared = kept_settings(store)

    async def take_settings(self, settings: Settings) -> None:
        """voice-apps' settings, at the start and each time they change."""
        self.shared = settings
        await asyncio.to_thread(self.store.keep_shared_settings, settings.dump())
        log.info("voice-apps' settings: CUCM publisher %s, time zone %s", settings.publisher or "not set yet",
                 settings.timezone or "the server's")

    async def run(self) -> None:
        """Run the job until cancelled."""
        await self.apps.watch(self.take_settings, self.shared if self.shared.ready else None)

    async def aclose(self) -> None:
        await self.apps.aclose()
        await asyncio.to_thread(self.store.close)

    def health(self) -> dict[str, object]:
        """Ready: the pages can be opened."""
        answering = self.apps.answering
        return {
            "ready": answering is True,
            "login (voice-apps)": "not asked yet" if answering is None else "answers" if answering else "does not answer",
        }


def create_app(state: State, *, run_jobs: bool = True, admin: AdminViews | None = None) -> Starlette:
    """/health and, when `admin` is given, the config page (/ui/)."""
    admin_routes = admin.routes() if admin is not None else []

    async def health(request: Request) -> JSONResponse:
        info = state.health()
        return JSONResponse(info, status_code=200 if info["ready"] else 503)

    @asynccontextmanager
    async def lifespan(app: Starlette):
        task = asyncio.create_task(state.run()) if run_jobs else None
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            await state.aclose()

    # Starlette's own answers (404, 405, ...), and those to an error of the program: a page of the config page, with its
    # security headers.
    errors = {HTTPException: admin.http_error, Exception: admin.server_error} if admin is not None else None
    app = Starlette(routes=[*admin_routes, Route("/health", health)], lifespan=lifespan, exception_handlers=errors)
    # No "add/remove the trailing slash" redirects: behind Apache they would point
    # browsers to the backend's own address (http://voice-umb/..., Apache's name for it).
    app.router.redirect_slashes = False
    return app
