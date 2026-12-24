"""People: who is calling, what they may do, and whether an investigation is theirs.

Without company sign-in (SSO, docs/15 F-37) a caller is a typed name. With it, a caller has a
row in ``people`` as well, with roles and perhaps with names they typed earlier. Everything that
asks "is this the same person?" or "may they?" asks here. What a LUMINA Admin does on the page
People is in services/people_admin.py.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lumina.errors import Forbidden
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
_CALLER = "caller"


@dataclass(frozen=True)
class Caller:
    """Who is calling: the name that is shown and recorded and, once they signed in with their
    company account, their row in ``people``. A typed name has nothing but the name."""

    name: str
    person_id: uuid.UUID | None = None
    # Names they typed before, as name_key gives them.
    names: frozenset[str] = frozenset()
    # Project -> role in it. None stands for LUMINA as a whole.
    roles: Mapping[uuid.UUID | None, str] = field(default_factory=dict)
    signed_in_until: datetime | None = None


def name_key(name: str) -> str:
    """Two typed names are the same when these are."""
    return " ".join(name.split()).casefold()


def as_caller(db: Session, person: Person, until: datetime | None = None) -> Caller:
    names = db.scalars(select(TypedName.key).where(TypedName.person_id == person.id))
    roles = db.execute(
        select(PersonRole.project_id, PersonRole.role).where(PersonRole.person_id == person.id)
    )
    return Caller(
        person.name,
        person.id,
        names=frozenset(names),
        roles={project_id: role for project_id, role in roles},
        signed_in_until=until,
    )


def sign_in_required(db: Session) -> bool:
    """Is company sign-in switched on? Only then is every route closed to typed names; "test"
    changes nothing for people (services/sign_in.py)."""
    setting = db.get(AppSetting, SIGN_IN_KEY)
    return setting is not None and setting.value.get("mode") == "on"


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
    return name_key(recorded.name) == name_key(who.name)


def started(inv: Investigation, who: Caller | None) -> bool:
    """Did this caller start it?"""
    return same(starter(inv), who)


def starter(inv: Investigation) -> Caller:
    return Caller(inv.started_by, inv.started_by_id)


# --- What may they do? ----------------------------------------------------------------------------


def is_admin(who: Caller | None) -> bool:
    """A person with the role LUMINA Admin."""
    return who is not None and who.roles.get(None) == AdminRole.lumina_admin


def role_in(db: Session, who: Caller | None, project_key: str) -> tuple[uuid.UUID, str] | None:
    """Their role in the project with this key, and the project's id."""
    if who is None or not who.roles:
        return None
    project_id = db.scalar(
        select(Project.id).where(Project.key == project_key.upper(), Project.deleted_at.is_(None))
    )
    role = who.roles.get(project_id) if project_id else None
    return (project_id, role) if project_id and role else None


def refuse_project_passwords(db: Session) -> None:
    """The passwords of projects are shared, so they open nothing while people sign in by name."""
    if sign_in_required(db):
        raise Forbidden(
            "Company sign-in is on, so a project's password opens nothing. A LUMINA Admin gives "
            "you the role on the page People."
        )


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
