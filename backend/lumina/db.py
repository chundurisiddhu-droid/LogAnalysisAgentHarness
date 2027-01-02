"""Database engine and sessions."""

import time
from collections.abc import Iterator
from typing import Any

import anyio
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from lumina.config import get_settings

# Connections that stay open, and how many more there can be at busy times.
KEPT_CONNECTIONS, MORE_CONNECTIONS = 5, 10
CONNECTIONS = KEPT_CONNECTIONS + MORE_CONNECTIONS


class Base(DeclarativeBase):
    pass


_engine: Engine | None = None
_sessions: sessionmaker[Session] | None = None


def init(database_url: str) -> None:
    """Point LUMINA at a database. Called by the app factory; safe to call again."""
    global _engine, _sessions
    if _engine is not None and _engine.url.render_as_string(hide_password=False) == database_url:
        return
    if _engine is not None:
        _engine.dispose()
    _engine = create_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=KEPT_CONNECTIONS,
        max_overflow=MORE_CONNECTIONS,
    )
    _measure(_engine)
    _sessions = sessionmaker(bind=_engine, expire_on_commit=False)


def _measure(engine: Engine) -> None:
    """Count every query and how long it took, for the Health page."""
    from lumina.meter import DATABASE, meter  # noqa: PLC0415  (its table needs Base from here)

    def before(*args: Any) -> None:
        args[4]._lumina_started = time.monotonic()

    def after(*args: Any) -> None:
        meter.add(DATABASE, (time.monotonic() - args[4]._lumina_started) * 1000)

    def broke(context: Any) -> None:
        # A row that exists already is part of the work; a query without an answer isn't.
        started = getattr(context.execution_context, "_lumina_started", None)
        if started is not None and isinstance(context.sqlalchemy_exception, OperationalError):
            meter.add(DATABASE, (time.monotonic() - started) * 1000, failed=True)

    event.listen(engine, "before_cursor_execute", before)
    event.listen(engine, "after_cursor_execute", after)
    event.listen(engine, "handle_error", broke)
    pool: Any = engine.pool
    event.listen(pool, "checkout", lambda *_: meter.connections(pool.checkedout()))


def get_engine() -> Engine:
    if _engine is None:
        init(get_settings().database_url)
    assert _engine is not None
    return _engine


def get_sessionmaker() -> sessionmaker[Session]:
    if _sessions is None:
        init(get_settings().database_url)
    assert _sessions is not None
    return _sessions


async def let_go(db: Session) -> None:
    """Give the connection back while bytes come in, which can take minutes on a slow line. There
    are only a few connections, and without one nobody gets an answer. What was read stays."""
    await anyio.to_thread.run_sync(db.commit)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, committed by the route."""
    db = get_sessionmaker()()
    try:
        yield db
    finally:
        db.close()
