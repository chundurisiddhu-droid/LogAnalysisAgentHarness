"""The LUMINA API application. Also serves the built web app."""

import logging
import mimetypes
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES, GZipMiddleware
from starlette.requests import ClientDisconnect
from starlette.routing import Route

from lumina import __version__, db, jobs, logs, migrate, releases
from lumina.api import (
    access,
    admin,
    agentsetup,
    feedback,
    fta,
    good_runs,
    graphs,
    health,
    intake,
    investigations,
    log_view,
    logins,
    mcp_keys,
    people,
    public,
    report_layouts,
    reports,
    runs,
    sign_in,
    skills,
    source_code,
    storage,
)
from lumina.config import Settings, get_settings
from lumina.errors import Invalid, LuminaError, NoAccess
from lumina.harness import turns
from lumina.home import ensure_layout
from lumina.identity import caller
from lumina.mcp import server as mcp_server
from lumina.services import deletion, documents, graph_updates, skill_chats
from lumina.services import health as health_service
from lumina.services import logins as login_service

log = logging.getLogger("lumina")

DOWNLOAD = "application/octet-stream"  # a file to save, sent as it is


class _Running:
    """What the app starts and must stop again."""

    def __init__(
        self,
        heartbeat: releases.Heartbeat,
        workers: list[jobs.Workers],
        agents: turns.TurnWorkers,
        watcher: graph_updates.Watcher,
        looks: health_service.Watcher,
    ) -> None:
        self.heartbeat, self.workers, self.agents = heartbeat, workers, agents
        self.watcher, self.looks = watcher, looks

    def stop(self) -> None:
        self.looks.stop()
        self.watcher.stop()
        self.agents.stop()
        for workers in self.workers:
            workers.stop()
        self.heartbeat.stop()


def _start_up(settings: Settings) -> _Running:
    """Prepare the central folder and database, then announce this release."""
    ensure_layout(settings.home)
    sessions = db.get_sessionmaker()

    # 1. Never touch the data while another release is still running on it.
    releases.guard(settings)

    # 2. Bring the schema up to date (backup first), or refuse if a newer release changed it.
    if settings.migrate_on_start:
        saved = migrate.bring_up_to_date(
            settings.database_url, settings.home, allow_newer=settings.allow_newer_schema
        )
        if saved:
            log.info("Database schema updated. Backup from before the change: %s", saved)
    state = migrate.status(settings.database_url)
    migrate.check_not_newer(state, allow_newer=settings.allow_newer_schema)
    if state.current is None or (state.known and not state.up_to_date):
        raise RuntimeError(
            f"The database is at schema {state.current or '(empty)'}, this release needs "
            f"{state.head}. Run `lumina migrate` (it makes a backup first)."
        )

    # 3. Record the release, make the first login, start the heartbeat.
    with sessions() as session:
        releases.record_start(session, state.current)
        try:
            if login_service.ensure_first(session, settings.admin_password):
                log.info(
                    "Login %s made for LUMINA Admin, with LUMINA_ADMIN_PASSWORD.",
                    login_service.FIRST_ID,
                )
        except Invalid as exc:
            session.rollback()
            log.error("LUMINA_ADMIN_PASSWORD was not used: %s", exc)
        if not login_service.an_admin_exists(session):
            log.warning(
                "Nobody can sign in to LUMINA Admin yet. Run `lumina set-admin-password` on the "
                "server."
            )
    heartbeat = releases.Heartbeat(sessions, settings.heartbeat_seconds)
    heartbeat.start()

    # 4. Background jobs: queue again what was running when LUMINA last stopped.
    requeued = jobs.recover(sessions, settings)
    with sessions() as session:
        skill_chats.recover(session)
    if requeued:
        log.warning("%s background jobs were interrupted and are queued again.", requeued)
    skills = (skill_chats.JOB, documents.JOB)
    builders = skill_chats.WORKERS if settings.job_workers else 0
    workers = [
        jobs.Workers(sessions, settings, settings.job_workers, without=skills),
        jobs.Workers(sessions, settings, builders, only=skills),
    ]
    for some in workers:
        some.start()

    # Finish a delete that a stop cut off.
    deletion.purge_trash(settings)

    # 5. Agent turns: continue the ones a stop cut off, then start the agent workers.
    with sessions() as session:
        resumed = turns.recover(session)
    if resumed:
        log.warning("%s agent turns were interrupted and continue.", resumed)
    agents = turns.TurnWorkers(sessions, settings, settings.agent_workers)
    agents.start()

    # 6. Look for new code graphs every few minutes, if LUMINA Admin has switched that on.
    watcher = graph_updates.Watcher(sessions, settings)
    watcher.start()

    # 7. Look at every part of LUMINA every few minutes, for the Health page.
    looks = health_service.Watcher(sessions, settings)
    looks.start()
    log.info("LUMINA %s started. Central folder: %s", __version__, settings.home.resolve())
    return _Running(heartbeat, workers, agents, watcher, looks)


def _mount_web(app: FastAPI, web_dir: Path) -> None:
    """Serve the single-page app: real files as they are, every other path gets index.html."""
    index = web_dir / "index.html"
    if (web_dir / "assets").is_dir():
        # The pictures of the guides. Python 3.12 knows this type only from the system's own list.
        mimetypes.add_type("image/webp", ".webp")
        app.mount("/assets", StaticFiles(directory=web_dir / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False, response_model=None)
    def spa(path: str) -> Response:
        if path.startswith(("api/", ".well-known/")):  # no OAuth here: MCP uses keys
            return JSONResponse({"detail": "Not found."}, status_code=404)
        candidate = (web_dir / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(web_dir.resolve()):
            return FileResponse(candidate)
        return FileResponse(index)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    db.init(settings.database_url)

    # The MCP server (phase 8) at /mcp, with the session manager the lifespan runs.
    mcp_endpoint, mcp_sessions = mcp_server.mount(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        running = _start_up(settings)
        try:
            async with mcp_sessions.run():
                yield
        finally:
            running.stop()

    app = FastAPI(title="LUMINA API", version=__version__, lifespan=lifespan)
    app.state.settings = settings

    @app.exception_handler(LuminaError)
    async def lumina_error(_: Request, exc: LuminaError) -> JSONResponse:
        body: dict[str, Any] = {"detail": exc.message}
        if isinstance(exc, NoAccess):
            body["no_access"] = exc.project
        return JSONResponse(body, status_code=exc.status_code)

    @app.exception_handler(ClientDisconnect)
    async def went_away(_: Request, __: ClientDisconnect) -> Response:
        """Someone closed the page in the middle of an upload: no fault of LUMINA, and nobody is
        there to read an answer."""
        return Response(status_code=499)

    @app.exception_handler(Exception)
    async def unexpected_error(_: Request, __: Exception) -> JSONResponse:
        # The web server logs the traceback, with the same request id.
        request_id = logs.current("request")
        return JSONResponse(
            {
                "detail": "Something went wrong in LUMINA. The server log has the details "
                f"under request {request_id}."
            },
            status_code=500,
            headers={logs.REQUEST_HEADER: request_id},
        )

    # The steps of an investigation and the web app's own files are megabytes of text. Compressed
    # they are a fraction of that, which decides how fast a page opens over a slow connection.
    # Left alone: the live steps, and files to save, which can be gigabytes.
    app.add_middleware(
        GZipMiddleware,
        minimum_size=1000,
        compresslevel=5,
        exclude_content_types=(*DEFAULT_EXCLUDED_CONTENT_TYPES, DOWNLOAD),
    )
    app.add_middleware(logs.RequestLog)

    app.router.routes.append(
        Route("/mcp", endpoint=mcp_endpoint, methods=["GET", "POST", "DELETE"])
    )
    # Open to whoever asks. Everything else asks identity.caller first; a new router goes
    # below, and tests/test_identity.py fails for a route that answers without it.
    app.include_router(public.open_router)
    app.include_router(admin.open_router)
    app.include_router(sign_in.open_router)
    app.include_router(logins.open_router)
    api = APIRouter(dependencies=[Depends(caller)])
    for module in (
        public,
        intake,
        investigations,
        log_view,
        good_runs,
        reports,
        runs,
        fta,
        graphs,
        source_code,
        agentsetup,
        skills,
        storage,
        health,
        report_layouts,
        feedback,
        admin,
        sign_in,
        logins,
        people,
        access,
        mcp_keys,
    ):
        api.include_router(module.router)
    app.include_router(api)

    web_dir = settings.resolved_web_dir()
    if web_dir:
        _mount_web(app, web_dir)
    return app


app = create_app()
