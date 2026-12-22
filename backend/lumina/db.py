"""Database engine and sessions."""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from lumina.config import get_settings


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
    _engine = create_engine(database_url, pool_pre_ping=True)
    _sessions = sessionmaker(bind=_engine, expire_on_commit=False)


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


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, committed by the route."""
    db = get_sessionmaker()()
    try:
        yield db
    finally:
        db.close()
