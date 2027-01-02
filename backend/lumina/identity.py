"""Who is calling.

Normally there is no login (F-21): the browser asks for a name once and sends it, URL-encoded,
in the ``X-Lumina-User`` header. When the LUMINA Admin has switched company sign-in on (F-37),
that header counts for nothing: a cookie says who signed in, and the name comes from their
company account. :func:`caller` is the one place that decides who is calling; ``main.py`` puts
it in front of every API route except the few that must answer before anyone has signed in.

LUMINA Admins, Project Admins and Graph Managers have an ID and a password as well (F-40,
services/logins.py). Logging in gives a bearer token, and their roles say what it opens: LUMINA
Admin, or the code graph and agent setup of their projects.

With company sign-in on, people have these roles with their company account instead
(services/people_admin.py). Of the logins, only those of LUMINA Admins then open something, for the
day the company sign-in is down.
"""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import unquote

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from lumina.config import Settings
from lumina.db import get_db, get_sessionmaker
from lumina.models import AdminRole
from lumina.services import logins, people, sign_in, uploads
from lumina.services.people import Caller

USER_HEADER = "X-Lumina-User"
# The name that was typed in this browser before someone logged in with an ID of their own, which
# brings a name. What was started under the typed one stays theirs.
EARLIER_HEADER = "X-Lumina-Earlier"
# The web app sends this with every request. A page of another site can make a browser send
# LUMINA's cookie, but not this header, so it can't change anything in someone's name.
WEB_HEADER = "X-Lumina-Web"
# On a 401: company sign-in is needed (and not an ID and a password).
SIGN_IN_HEADER = "X-Lumina-Sign-In"
# Who is recorded when someone uses a shared login and hasn't signed in with a company account.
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
    x_lumina_earlier: Annotated[str | None, Header(alias=EARLIER_HEADER)] = None,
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
    name, earlier = clean_name(x_lumina_user), clean_name(x_lumina_earlier)
    if name is None:
        return None
    return Caller(name, names=frozenset({people.name_key(earlier)}) if earlier else frozenset())


def _signed_in_caller(request: Request, db: Session, authorization: str | None) -> Caller | None:
    here = sign_in.current(db, request.cookies.get(sign_in.COOKIE))
    if here is not None:
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            require_web(request)
        who = people.as_caller(db, here.person, here.expires_at)
        if who.only_projects is not None:
            # They may use the login of a LUMINA Admin as well, which opens every project.
            admin = logins.current(db, bearer(authorization))
            if admin is not None and admin.is_admin:
                return replace(who, only_projects=None)
        return who
    # The curl commands that an MCP assistant gets for one upload carry their own proof.
    upload = request.path_params.get("upload_id")
    if upload and uploads.link_fits(
        request.app.state.settings, upload, request.query_params.get("key")
    ):
        return None
    # The login of a LUMINA Admin still opens LUMINA when the company sign-in is down.
    here = logins.current(db, bearer(authorization))
    if here is not None and here.is_admin:
        return Caller(here.session.actor_name)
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


def login_caller(
    request: Request,
    x_lumina_user: Annotated[str | None, Header(alias=USER_HEADER)] = None,
) -> Caller | None:
    """Who enters an ID and a password. That must work without a company sign-in, so that a
    LUMINA Admin can repair or switch off one that doesn't work."""
    try:
        return caller(request, x_lumina_user)
    except HTTPException as exc:
        if exc.status_code != status.HTTP_401_UNAUTHORIZED:
            raise
        return Caller(PASSWORD_ONLY)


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


# "function": the connection to the database is given back before the answer is sent. A big file
# on a slow line takes minutes, and there are only a few connections.
Db = Annotated[Session, Depends(request_db, scope="function")]


@dataclass(frozen=True)
class AdminContext:
    """Someone who may do more than everyone: which role, and in which project."""

    role: str  # "" for someone who signed in and has no role in the project that was asked for
    actor: str
    expires_at: datetime
    # Set for a Graph Manager or a Project Admin: the project it is about.
    project_id: str | None = None
    # The sign-in with an ID and a password. None for a person with a company account.
    here: logins.Here | None = None

    @property
    def by_password(self) -> bool:
        return self.here is not None


def bearer(authorization: str | None) -> str | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    return authorization.split(" ", 1)[1].strip()


def _by_login(
    db: Session, here: logins.Here, role: str, project_id: uuid.UUID | None = None
) -> AdminContext:
    people.set_login(db, None if here.login.shared else here.login.person_id)
    return AdminContext(
        role=role,
        actor=here.session.actor_name,
        expires_at=here.session.expires_at,
        project_id=str(project_id) if project_id else None,
        here=here,
    )


def _by_name(who: Caller, role: str, project_id: uuid.UUID | None = None) -> AdminContext:
    return AdminContext(
        role=role,
        actor=who.name,
        expires_at=who.signed_in_until or datetime.now(UTC),
        project_id=str(project_id) if project_id else None,
    )


def require_admin(
    db: Db,
    authorization: Annotated[str | None, Header()] = None,
) -> AdminContext:
    """A LUMINA Admin, by their company account or their login."""
    admin = optional_admin(db, authorization)
    if admin is not None:
        return admin
    token = bearer(authorization)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to LUMINA Admin first.")
    if logins.current(db, token) is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Your sign-in has ended. Sign in again.")
    raise HTTPException(status.HTTP_403_FORBIDDEN, "This is for a LUMINA Admin.")


def optional_admin(
    db: Db,
    authorization: Annotated[str | None, Header()] = None,
) -> AdminContext | None:
    """The LUMINA Admin's sign-in when the request carries a valid one, else None."""
    who = people.caller_of(db)
    if who is not None and people.is_admin(who):
        return _by_name(who, AdminRole.lumina_admin)
    here = logins.current(db, bearer(authorization))
    return _by_login(db, here, AdminRole.lumina_admin) if here and here.is_admin else None


def optional_sign_in(
    request: Request,
    db: Db,
    authorization: Annotated[str | None, Header()] = None,
) -> AdminContext | None:
    """The LUMINA Admin, or a Project Admin or Graph Manager with their role in the project that the
    path names. None for someone who hasn't signed in."""
    admin = optional_admin(db, authorization)
    if admin is not None:
        return admin
    key = request.path_params.get("key") or request.path_params.get("scope") or ""
    who = people.caller_of(db)
    if who is not None and who.person_id is not None:
        found = people.role_in(db, who.roles, key)
        return _by_name(who, found[1], found[0]) if found else None
    here = logins.current(db, bearer(authorization))
    if here is None:
        return None
    project_id, role = people.role_in(db, here.roles, key) or (None, "")
    return _by_login(db, here, role, project_id)


def login_here(
    db: Db,
    authorization: Annotated[str | None, Header()] = None,
) -> logins.Here:
    """Whoever signed in with an ID and a password, whatever their role."""
    here = logins.current(db, bearer(authorization))
    if here is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Your sign-in has ended. Sign in again.")
    people.set_login(db, None if here.login.shared else here.login.person_id)
    return here


def not_allowed(db: Session, hint: str) -> HTTPException:
    """What someone who hasn't signed in is told. With company sign-in on, an ID is no help."""
    if people.sign_in_required(db):
        return HTTPException(
            status.HTTP_403_FORBIDDEN,
            "You don't have a role for this. A LUMINA Admin gives it to you on the page People.",
        )
    return HTTPException(status.HTTP_401_UNAUTHORIZED, hint)


def app_settings(request: Request) -> Settings:
    """The settings the running app was created with (tests use their own)."""
    return request.app.state.settings


User = Annotated[Caller, Depends(require_caller)]
UserName = Annotated[str, Depends(require_user)]  # where only the name is recorded
LoginCaller = Annotated[Caller | None, Depends(login_caller)]
AppSettings = Annotated[Settings, Depends(app_settings)]
Admin = Annotated[AdminContext, Depends(require_admin)]
OptionalAdmin = Annotated[AdminContext | None, Depends(optional_admin)]
OptionalSignIn = Annotated[AdminContext | None, Depends(optional_sign_in)]
LoginHere = Annotated[logins.Here, Depends(login_here)]
# For the routes that are open to everyone (``open_router``): they ask nobody who they are.
OpenDb = Annotated[Session, Depends(get_db, scope="function")]
