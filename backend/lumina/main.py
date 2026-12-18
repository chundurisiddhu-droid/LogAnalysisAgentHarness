"""The LUMINA API application. Also serves the built web app when LUMINA_WEB_DIR is set."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from lumina import __version__, admin_auth, migrate
from lumina.api import admin, public
from lumina.config import Settings, get_settings
from lumina.db import get_sessionmaker
from lumina.errors import LuminaError

log = logging.getLogger("lumina")


def _start_up(settings: Settings) -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    if settings.migrate_on_start:
        migrate.upgrade(settings.database_url)
    with get_sessionmaker()() as db:
        try:
            if admin_auth.ensure_initial_password(db, settings.admin_password):
                log.warning("LUMINA Admin password set from LUMINA_ADMIN_PASSWORD.")
        except admin_auth.PasswordTooShort as exc:
            db.rollback()
            log.error("LUMINA_ADMIN_PASSWORD was not used: %s", exc)
        if not admin_auth.password_is_set(db):
            log.warning(
                "No LUMINA Admin password is set. Run `lumina set-admin-password` on the server."
            )


def _mount_web(app: FastAPI, web_dir: Path) -> None:
    """Serve the single-page app: real files as they are, every other path gets index.html."""
    index = web_dir / "index.html"
    if (web_dir / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=web_dir / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False, response_model=None)
    def spa(path: str) -> Response:
        if path.startswith("api/"):
            return JSONResponse({"detail": "Not found."}, status_code=404)
        candidate = (web_dir / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(web_dir.resolve()):
            return FileResponse(candidate)
        return FileResponse(index)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        _start_up(settings)
        yield

    app = FastAPI(title="LUMINA API", version=__version__, lifespan=lifespan)

    @app.exception_handler(LuminaError)
    async def lumina_error(_: Request, exc: LuminaError) -> JSONResponse:
        return JSONResponse({"detail": exc.message}, status_code=exc.status_code)

    app.include_router(public.router)
    app.include_router(admin.router)

    if settings.web_dir and (settings.web_dir / "index.html").is_file():
        _mount_web(app, settings.web_dir)
    return app


app = create_app()
