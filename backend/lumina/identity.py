"""Who is calling.

There is no login (F-21): the browser asks for a name once and sends it, URL-encoded,
in the ``X-Lumina-User`` header. LUMINA Admin pages also need a password (F-33),
which gives a bearer token for ``/api/v1/admin/*``. A project's Graph Manager has a
password of its own (set by the LUMINA Admin) that opens only that project's graphs, and
its Project Admin one that opens its agent setup and graphs (phase 6).
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import unquote

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from lumina.config import Settings
from lumina.db import get_db
from lumina.models import AdminRole, AdminSession
from lumina.security import token_hash

USER_HEADER = "X-Lumina-User"
MAX_NAME_LENGTH = 80


def clean_name(raw: str | None) -> str | None:
    if raw is None:
        return None
    name = " ".join(unquote(raw).split())
    if not name or len(name) > MAX_NAME_LENGTH or any(ord(c) < 32 for c in name):
        return None
    return name


def optional_user(
    x_lumina_user: Annotated[str | None, Header(alias=USER_HEADER)] = None,
) -> str | None:
    return clean_name(x_lumina_user)


def require_user(name: Annotated[str | None, Depends(optional_user)]) -> str:
    if name is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Tell LUMINA your name first (header X-Lumina-User, 1 to 80 characters).",
        )
    return name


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
    db: Annotated[Session, Depends(get_db)],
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
    db: Annotated[Session, Depends(get_db)],
    authorization: Annotated[str | None, Header()] = None,
) -> AdminContext | None:
    """The admin's sign-in when the request carries a valid one, else None."""
    ctx = signed_in(db, authorization)
    return ctx if ctx is not None and ctx.role == AdminRole.lumina_admin else None


def optional_sign_in(
    db: Annotated[Session, Depends(get_db)],
    authorization: Annotated[str | None, Header()] = None,
) -> AdminContext | None:
    """A LUMINA Admin's or a Graph Manager's sign-in, else None (graph pages check which)."""
    return signed_in(db, authorization)


def app_settings(request: Request) -> Settings:
    """The settings the running app was created with (tests use their own)."""
    return request.app.state.settings


UserName = Annotated[str, Depends(require_user)]
AppSettings = Annotated[Settings, Depends(app_settings)]
OptionalUserName = Annotated[str | None, Depends(optional_user)]
Admin = Annotated[AdminContext, Depends(require_admin)]
OptionalAdmin = Annotated[AdminContext | None, Depends(optional_admin)]
OptionalSignIn = Annotated[AdminContext | None, Depends(optional_sign_in)]
Db = Annotated[Session, Depends(get_db)]
