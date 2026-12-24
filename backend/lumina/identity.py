"""Who is calling.

Normally there is no login (F-21): the browser asks for a name once and sends it, URL-encoded,
in the ``X-Lumina-User`` header. When the LUMINA Admin has switched company sign-in on (F-37),
that header counts for nothing: a cookie says who signed in, and the name comes from their
company account. :func:`caller` is the one place that decides who is calling; ``main.py`` puts
it in front of every API route except the few that must answer before anyone has signed in.

LUMINA Admin pages also need a password (F-33), which gives a bearer token for
``/api/v1/admin/*``. A project's Graph Manager has a password of its own (set by the LUMINA
Admin) that opens only that project's graphs, and its Project Admin one that opens its agent
setup and graphs (phase 6).

With company sign-in on, people have these roles by name instead (services/people_admin.py). The
passwords of the projects then open nothing. The one of the LUMINA Admin still does, for the day
the company sign-in is down.
"""

import uuid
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
from lumina.services import people, sign_in, uploads
from lumina.services.people import Caller

USER_HEADER = "X-Lumina-User"
# The web app sends this with every request. A page of another site can make a browser send
# LUMINA's cookie, but not this header, so it can't change anything in someone's name.
WEB_HEADER = "X-Lumina-Web"
# On a 401: company sign-in is needed (and not a password for LUMINA Admin or a project).
SIGN_IN_HEADER = "X-Lumina-Sign-In"
# Who is recorded when the LUMINA Admin gets in with the password alone.
PASSWORD_ONLY = "password only"
MAX_NAME_LENGTH = 80


def clean_name(raw: str | None) -> str | None:
    if raw is None:
        return None
    name = " ".join(unquote(raw).split())
    if not name or len(name) > MAX_NAME_LENGTH or any(ord(c) < 32 for c in name):
        return None
    return name


def caller(
    request: Request,
    x_lumina_user: Annotated[str | None, Header(alias=USER_HEADER)] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> Caller | None:
    """Who is calling, or None for a request without a name, which may read but not change
    anything. With company sign-in on, everyone must have signed in, and the typed name counts
    for nothing.

    It uses a database session of its own and gives it back at once: the live steps of an
    investigation stay open for half an hour and must not hold one that long.
    """
    with get_sessionmaker()() as db:
        if people.sign_in_required(db):
            return _signed_in_caller(request, db, authorization)
    name = clean_name(x_lumina_user)
    return Caller(name) if name else None


def _signed_in_caller(request: Request, db: Session, authorization: str | None) -> Caller | None:
    here = sign_in.current(db, request.cookies.get(sign_in.COOKIE))
    if here is not None:
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            require_web(request)
        return people.as_caller(db, here.person, here.expires_at)
    # The curl commands that an MCP assistant gets for one upload carry their own proof.
    upload = request.path_params.get("upload_id")
    if upload and uploads.link_fits(
        request.app.state.settings, upload, request.query_params.get("key")
    ):
        return None
    # The LUMINA Admin password still opens LUMINA when the company sign-in is down.
    admin = signed_in(db, authorization)
    if admin is not None and admin.role == AdminRole.lumina_admin:
        return Caller(admin.actor)
    raise HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "Sign in with your company account first.",
        headers={SIGN_IN_HEADER: "required"},
    )


def require_web(request: Request) -> None:
    if WEB_HEADER not in request.headers:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, f"A change needs the header {WEB_HEADER} with a sign-in."
        )


def password_caller(
    request: Request,
    x_lumina_user: Annotated[str | None, Header(alias=USER_HEADER)] = None,
) -> Caller:
    """Who enters the LUMINA Admin password. That must work without a company sign-in, so that
    the LUMINA Admin can repair or switch off one that doesn't work."""
    try:
        who = caller(request, x_lumina_user)
    except HTTPException as exc:
        if exc.status_code != status.HTTP_401_UNAUTHORIZED:
            raise
        return Caller(PASSWORD_ONLY)
    return require_caller(who)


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
    """Someone who may do more than everyone: which role, and in which project."""

    session_id: str  # of the password's sign-in; "" for a person who has the role by name
    role: str
    actor: str
    expires_at: datetime
    # Set for a Graph Manager or a Project Admin: the one project they manage.
    project_id: str | None = None

    @property
    def by_password(self) -> bool:
        return bool(self.session_id)


def signed_in(db: Session, authorization: str | None) -> AdminContext | None:
    """Any valid sign-in with a password (LUMINA Admin, Project Admin or Graph Manager) from a
    bearer token, else None."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    session = db.scalar(select(AdminSession).where(AdminSession.token_hash == token_hash(token)))
    now = datetime.now(UTC)
    if session is None or session.revoked_at is not None or session.expires_at <= now:
        return None
    if session.role != AdminRole.lumina_admin and people.sign_in_required(db):
        return None  # a shared password of a project; people have the role by name now
    return AdminContext(
        session_id=str(session.id),
        role=session.role,
        actor=session.actor_name,
        expires_at=session.expires_at,
        project_id=str(session.project_id) if session.project_id else None,
    )


def _by_name(who: Caller, role: str, project_id: uuid.UUID | None = None) -> AdminContext:
    return AdminContext(
        session_id="",
        role=role,
        actor=who.name,
        expires_at=who.signed_in_until or datetime.now(UTC),
        project_id=str(project_id) if project_id else None,
    )


def require_admin(
    db: Annotated[Session, Depends(request_db)],
    authorization: Annotated[str | None, Header()] = None,
) -> AdminContext:
    """The LUMINA Admin: a person with that role, or whoever knows the password. A Graph
    Manager's sign-in doesn't open LUMINA Admin."""
    who = people.caller_of(db)
    if who is not None and people.is_admin(who):
        return _by_name(who, AdminRole.lumina_admin)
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
    who = people.caller_of(db)
    if who is not None and people.is_admin(who):
        return _by_name(who, AdminRole.lumina_admin)
    ctx = signed_in(db, authorization)
    return ctx if ctx is not None and ctx.role == AdminRole.lumina_admin else None


def optional_sign_in(
    request: Request,
    db: Annotated[Session, Depends(request_db)],
    authorization: Annotated[str | None, Header()] = None,
) -> AdminContext | None:
    """The LUMINA Admin's, or a Project Admin's or Graph Manager's (the route checks of which
    project), else None. A person's role is the one in the project that the path names."""
    admin = optional_admin(db, authorization)
    if admin is not None:
        return admin
    who = people.caller_of(db)
    if who is not None and who.person_id is not None:
        key = request.path_params.get("key") or request.path_params.get("scope") or ""
        found = people.role_in(db, who, key)
        return _by_name(who, found[1], found[0]) if found else None
    return signed_in(db, authorization)


def not_allowed(db: Session, password_hint: str) -> HTTPException:
    """What someone without the role is told. With company sign-in on, a password is no help."""
    if people.sign_in_required(db):
        return HTTPException(
            status.HTTP_403_FORBIDDEN,
            "You don't have a role for this. A LUMINA Admin gives it to you on the page People.",
        )
    return HTTPException(status.HTTP_401_UNAUTHORIZED, password_hint)


def app_settings(request: Request) -> Settings:
    """The settings the running app was created with (tests use their own)."""
    return request.app.state.settings


User = Annotated[Caller, Depends(require_caller)]
UserName = Annotated[str, Depends(require_user)]  # where only the name is recorded
PasswordCaller = Annotated[Caller, Depends(password_caller)]
AppSettings = Annotated[Settings, Depends(app_settings)]
Admin = Annotated[AdminContext, Depends(require_admin)]
OptionalAdmin = Annotated[AdminContext | None, Depends(optional_admin)]
OptionalSignIn = Annotated[AdminContext | None, Depends(optional_sign_in)]
Db = Annotated[Session, Depends(request_db)]
# For the routes that are open to everyone (``open_router``): they ask nobody who they are.
OpenDb = Annotated[Session, Depends(get_db)]
