"""Who is calling.

There is no login (F-21): the browser asks for a name once and sends it, URL-encoded,
in the ``X-Lumina-User`` header. Company sign-in comes later (F-37). :func:`caller` is the
one place that decides who is calling; ``main.py`` puts it in front of every API route
except the few that must answer before anyone has signed in.

LUMINA Admin pages also need a password (F-33), which gives a bearer token for
``/api/v1/admin/*``. A project's Graph Manager has a password of its own (set by the LUMINA
Admin) that opens only that project's graphs, and its Project Admin one that opens its agent
setup and graphs (phase 6).
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import unquote

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from lumina.config import Settings
from lumina.db import get_db, get_sessionmaker
from lumina.models import AdminRole, AdminSession
from lumina.security import token_hash
from lumina.services import people
from lumina.services.people import Caller

USER_HEADER = "X-Lumina-User"
MAX_NAME_LENGTH = 80


def clean_name(raw: str | None) -> str | None:
    if raw is None:
        return None
    name = " ".join(unquote(raw).split())
    if not name or len(name) > MAX_NAME_LENGTH or any(ord(c) < 32 for c in name):
        return None
    return name


def caller(
    x_lumina_user: Annotated[str | None, Header(alias=USER_HEADER)] = None,
) -> Caller | None:
    """Who is calling, or None for a request without a name, which may read but not change
    anything. With company sign-in on, the typed name counts for nothing.

    It uses a database session of its own and gives it back at once: the live steps of an
    investigation stay open for half an hour and must not hold one that long.
    """
    with get_sessionmaker()() as db:
        if people.sign_in_required(db):
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, "Sign in with your company account first."
            )
    name = clean_name(x_lumina_user)
    return Caller(name) if name else None


OptionalCaller = Annotated[Caller | None, Depends(caller)]


def require_caller(who: OptionalCaller) -> Caller:
    if who is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Tell LUMINA your name first (header X-Lumina-User, 1 to 80 characters).",
        )
    return who


def require_user(who: Annotated[Caller, Depends(require_caller)]) -> str:
    return who.name


def request_db(who: OptionalCaller) -> Iterator[Session]:
    """The request's database session. It knows who is calling, for the audit log and for
    "is this one mine?"."""
    with get_sessionmaker()() as db:
        people.set_caller(db, who)
        yield db


@dataclass(frozen=True)
class AdminContext:
    session_id: str
    role: str
    actor: str
    expires_at: datetime
    # Set for a Graph Manager or a Project Admin: the one project they manage.
    project_id: str | None = None


def signed_in(db: Session, authorization: str | None) -> AdminContext | None:
    """Any valid sign-in (LUMINA Admin or Graph Manager) from a bearer token, else None."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    session = db.scalar(select(AdminSession).where(AdminSession.token_hash == token_hash(token)))
    now = datetime.now(UTC)
    if session is None or session.revoked_at is not None or session.expires_at <= now:
        return None
    return AdminContext(
        session_id=str(session.id),
        role=session.role,
        actor=session.actor_name,
        expires_at=session.expires_at,
        project_id=str(session.project_id) if session.project_id else None,
    )


def require_admin(
    db: Annotated[Session, Depends(request_db)],
    authorization: Annotated[str | None, Header()] = None,
) -> AdminContext:
    """The LUMINA Admin. A Graph Manager's sign-in doesn't open LUMINA Admin."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to LUMINA Admin first.")
    ctx = signed_in(db, authorization)
    if ctx is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Your admin sign-in has ended. Sign in again."
        )
    if ctx.role != AdminRole.lumina_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This needs the LUMINA Admin password.")
    return ctx


def optional_admin(
    db: Annotated[Session, Depends(request_db)],
    authorization: Annotated[str | None, Header()] = None,
) -> AdminContext | None:
    """The admin's sign-in when the request carries a valid one, else None."""
    ctx = signed_in(db, authorization)
    return ctx if ctx is not None and ctx.role == AdminRole.lumina_admin else None


def optional_sign_in(
    db: Annotated[Session, Depends(request_db)],
    authorization: Annotated[str | None, Header()] = None,
) -> AdminContext | None:
    """A LUMINA Admin's or a Graph Manager's sign-in, else None (graph pages check which)."""
    return signed_in(db, authorization)


def app_settings(request: Request) -> Settings:
    """The settings the running app was created with (tests use their own)."""
    return request.app.state.settings


User = Annotated[Caller, Depends(require_caller)]
UserName = Annotated[str, Depends(require_user)]  # where only the name is recorded
AppSettings = Annotated[Settings, Depends(app_settings)]
Admin = Annotated[AdminContext, Depends(require_admin)]
OptionalAdmin = Annotated[AdminContext | None, Depends(optional_admin)]
OptionalSignIn = Annotated[AdminContext | None, Depends(optional_sign_in)]
Db = Annotated[Session, Depends(request_db)]
# For the routes that are open to everyone (``open_router``): they ask nobody who they are.
OpenDb = Annotated[Session, Depends(get_db)]
