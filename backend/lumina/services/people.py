"""People: who is calling, what they may do, and whether an investigation is theirs.

Without company sign-in (SSO, docs/15 F-37) a caller is a typed name. With it, a caller has a
row in ``people`` as well, with roles and perhaps with names they typed earlier. Everything that
asks "is this the same person?" or "may they?" asks here. Who signed in with an ID and a password
is in services/logins.py, and what a LUMINA Admin does on the page People in
services/people_admin.py.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import ColumnElement, and_, func, or_, select, true
from sqlalchemy.orm import InstrumentedAttribute, Session

from lumina.errors import NoAccess, NotFound
from lumina.models import (
    AdminRole,
    AppSetting,
    Investigation,
    Person,
    PersonRole,
    Project,
    TypedName,
)

SIGN_IN_KEY = "sign_in"
ACCESS_KEY = "project_access"
_CALLER = "caller"
_LOGIN = "login"


@dataclass(frozen=True)
class Caller:
    """Who is calling: the name that is shown and recorded and, once they signed in with their
    company account, their row in ``people``. A typed name has nothing but the name."""

    name: str
    person_id: uuid.UUID | None = None
    # Other names they typed, as name_key gives them.
    names: frozenset[str] = frozenset()
    # Project -> role in it. None stands for LUMINA as a whole.
    roles: Mapping[uuid.UUID | None, str] = field(default_factory=dict)
    signed_in_until: datetime | None = None
    # The projects they may open while project access is on. None: all of them.
    only_projects: frozenset[uuid.UUID] | None = None


def name_key(name: str) -> str:
    """Two typed names are the same when these are."""
    return " ".join(name.split()).casefold()


def roles_of(db: Session, person_id: uuid.UUID) -> dict[uuid.UUID | None, str]:
    """Project -> role in it. None stands for LUMINA as a whole."""
    roles = db.execute(
        select(PersonRole.project_id, PersonRole.role).where(PersonRole.person_id == person_id)
    )
    return {project_id: role for project_id, role in roles}


def as_caller(db: Session, person: Person, until: datetime | None = None) -> Caller:
    names = db.scalars(select(TypedName.key).where(TypedName.person_id == person.id))
    roles = roles_of(db, person.id)
    limited = access_required(db) and roles.get(None) != AdminRole.lumina_admin
    return Caller(
        person.name,
        person.id,
        names=frozenset(names),
        roles=roles,
        signed_in_until=until,
        only_projects=frozenset(p for p in roles if p is not None) if limited else None,
    )


def sign_in_required(db: Session) -> bool:
    """Is company sign-in switched on? Only then is every route closed to typed names; "test"
    changes nothing for people (services/sign_in.py)."""
    setting = db.get(AppSetting, SIGN_IN_KEY)
    return setting is not None and setting.value.get("mode") == "on"


def access_required(db: Session) -> bool:
    """Does everyone open only the projects they were given access to (services/access.py)? It has
    a switch of its own, which counts only while company sign-in is on: a typed name proves
    nothing."""
    setting = db.get(AppSetting, ACCESS_KEY)
    return setting is not None and setting.value.get("on") is True and sign_in_required(db)


def set_caller(db: Session, who: Caller | None) -> None:
    """Remember on this request's session who is calling, for :func:`caller_of`."""
    db.info[_CALLER] = who


def caller_of(db: Session) -> Caller | None:
    """Who this session works for. None in background jobs, on the command line, and for a
    request without a name."""
    return db.info.get(_CALLER)


def person_id_of(db: Session) -> uuid.UUID | None:
    who = caller_of(db)
    return who.person_id if who else None


def set_login(db: Session, person_id: uuid.UUID | None) -> None:
    """Remember whose login (ID and password) gave this request its role."""
    db.info[_LOGIN] = person_id


def actor_id_of(db: Session) -> uuid.UUID | None:
    """Who is behind the name in the audit log: whoever signed in with their own ID and password,
    else the caller's company account."""
    return db.info.get(_LOGIN) or person_id_of(db)


# --- Is this theirs? ------------------------------------------------------------------------------


def same(recorded: Caller, who: Caller | None) -> bool:
    """Is this caller the one on record? People are compared as people. A typed name counts only
    when nobody is known: for a caller who typed theirs, or for a person whom the LUMINA Admin has
    said it belongs to."""
    if who is None:
        return False
    if recorded.person_id is not None:
        return recorded.person_id == who.person_id
    if who.person_id is not None:
        return name_key(recorded.name) in who.names
    return name_key(recorded.name) in {name_key(who.name), *who.names}


def started(inv: Investigation, who: Caller | None) -> bool:
    """Did this caller start it?"""
    return same(starter(inv), who)


def started_by(who: Caller) -> ColumnElement[bool]:
    """:func:`started` for a query: the investigations that this caller started."""
    typed = Investigation.started_by_id.is_(None)
    name = func.lower(Investigation.started_by)
    if who.person_id is None:
        return and_(typed, name.in_([who.name.lower(), *who.names]))
    return or_(Investigation.started_by_id == who.person_id, and_(typed, name.in_(list(who.names))))


def starter(inv: Investigation) -> Caller:
    return Caller(inv.started_by, inv.started_by_id)


# --- What may they do? ----------------------------------------------------------------------------


def looks_after(db: Session, person_id: uuid.UUID) -> list[tuple[PersonRole, Project]]:
    """The projects that someone is Project Admin or Graph Manager of, by name."""
    rows = db.execute(
        select(PersonRole, Project)
        .join(Project, Project.id == PersonRole.project_id)
        .where(
            PersonRole.person_id == person_id,
            PersonRole.role != AdminRole.user,
            Project.deleted_at.is_(None),
        )
        .order_by(func.lower(Project.name))
    )
    return [(role, project) for role, project in rows]


def is_admin(who: Caller | None) -> bool:
    """A person with the role LUMINA Admin."""
    return who is not None and who.roles.get(None) == AdminRole.lumina_admin


def role_in(
    db: Session, roles: Mapping[uuid.UUID | None, str], project_key: str
) -> tuple[uuid.UUID, str] | None:
    """The role of someone who looks after the project with this key, and the project's id."""
    if not roles:
        return None
    project_id = db.scalar(
        select(Project.id).where(Project.key == project_key.upper(), Project.deleted_at.is_(None))
    )
    role = roles.get(project_id) if project_id else None
    return (project_id, role) if project_id and role and role != AdminRole.user else None


# --- What may they open? --------------------------------------------------------------------------
# Whatever belongs to a project asks one of these three. Without them a new page or MCP tool would
# show the project to people who have no access to it (tests/test_access.py walks through all).


def may_open(db: Session, project_id: uuid.UUID) -> bool:
    """May this caller open this project, and everything in it?"""
    who = caller_of(db)
    return who is None or who.only_projects is None or project_id in who.only_projects


def check_open(db: Session, project_id: uuid.UUID) -> None:
    """:func:`may_open`, or an error that the web app turns into "ask for access"."""
    if may_open(db, project_id):
        return
    project = db.get(Project, project_id)
    if project is None or project.deleted_at is not None:
        raise NotFound("The project was deleted.")
    raise NoAccess(project.key, project.name)


def opens(db: Session, project_id: InstrumentedAttribute[uuid.UUID]) -> ColumnElement[bool]:
    """:func:`may_open` for a query, on its column with the project's id."""
    who = caller_of(db)
    if who is None or who.only_projects is None:
        return true()
    return project_id.in_(who.only_projects)


def admins(db: Session, issuer: str) -> list[Person]:
    """Who can sign in as LUMINA Admin with this company sign-in service."""
    return list(
        db.scalars(
            select(Person)
            .join(PersonRole, PersonRole.person_id == Person.id)
            .where(
                PersonRole.project_id.is_(None),
                PersonRole.role == AdminRole.lumina_admin,
                Person.blocked_at.is_(None),
                func.rtrim(Person.issuer, "/") == issuer.rstrip("/"),
            )
            .order_by(Person.name)
        )
    )
