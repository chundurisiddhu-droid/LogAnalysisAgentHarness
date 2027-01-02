"""Project access (docs/15 F-56): people ask for a project, and its Project Admins say yes or no.

It has a switch of its own, so that company sign-in can run for some days first. While the switch
is off, or company sign-in is, everyone opens every project. While both are on, whoever signed in
opens the projects in which they have a role (:class:`lumina.models.PersonRole`; ``user`` is the
one that does nothing else), and a LUMINA Admin opens all of them. What may be opened is asked in
services/people.py (``check_open``, ``opens``).

The Project Admins of a project answer. It must be someone with a company account, because the
others can't sign in then; a project without one is up to the LUMINA Admins, who may answer for
every project. LUMINA sends no e-mails: whoever answers sees a number in the menu.

A no can have a reason, and the person can ask again. Taking access away counts at once. What the
person started stays, and a running investigation goes on.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, joinedload

from lumina import audit
from lumina.errors import Conflict, Invalid, NotFound
from lumina.identity import AdminContext
from lumina.models import (
    AccessRequest,
    AccessStatus,
    AdminRole,
    AppSetting,
    Person,
    PersonRole,
    Project,
)
from lumina.services import logins, people
from lumina.services.people import ACCESS_KEY, Caller

LATE = timedelta(days=3)  # a request that waits longer shows on the first page of LUMINA Admin
DECIDED_SHOWN = 100
FOUND_SHOWN = 20

EVERYONE = "Project access is off, so everyone opens every project."
ANSWERED = "Somebody answered this already, or the person took it back."


# --- The switch ----------------------------------------------------------------------------------


def is_switched_on(db: Session) -> bool:
    """The position of the switch. It counts only while company sign-in is on
    (:func:`people.access_required`)."""
    row = db.get(AppSetting, ACCESS_KEY)
    return row is not None and row.value.get("on") is True


def switch(db: Session, on: bool, admin: AdminContext) -> None:
    if on and not people.sign_in_required(db):
        raise Conflict(
            "Switch company sign-in on first. Until then people type a name, and LUMINA can't "
            "know who may open what."
        )
    if on == is_switched_on(db):
        return
    value = {"on": on, "since": datetime.now(UTC).isoformat()}
    row = db.get(AppSetting, ACCESS_KEY)
    if row is None:
        db.add(AppSetting(key=ACCESS_KEY, value=value))
    else:
        row.value = value
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action="access.switch",
        entity="settings",
        entity_id=ACCESS_KEY,
        summary=f"Project access switched {'on' if on else 'off'}",
        before={"on": not on},
        after={"on": on},
    )


def _must_be_on(db: Session) -> None:
    if not people.access_required(db):
        raise Conflict(EVERYONE)


# --- Who answers ---------------------------------------------------------------------------------


def _can_sign_in():
    """A company account that isn't blocked."""
    return Person.issuer != logins.ISSUER, Person.blocked_at.is_(None)


def project_admins(db: Session) -> dict[uuid.UUID, list[Person]]:
    """Project -> its Project Admins who can sign in, by name."""
    rows = db.execute(
        select(PersonRole.project_id, Person)
        .join(Person, Person.id == PersonRole.person_id)
        .where(PersonRole.role == AdminRole.project_admin, *_can_sign_in())
        .order_by(func.lower(Person.name))
    )
    found: dict[uuid.UUID, list[Person]] = {}
    for project_id, person in rows:
        found.setdefault(project_id, []).append(person)
    return found


def lumina_admins(db: Session) -> list[Person]:
    return list(
        db.scalars(
            select(Person)
            .join(PersonRole, PersonRole.person_id == Person.id)
            .where(PersonRole.role == AdminRole.lumina_admin, *_can_sign_in())
            .order_by(func.lower(Person.name))
        )
    )


def live_projects(db: Session) -> list[Project]:
    """All of them, also those that the caller may not open: their names are no secret."""
    return list(
        db.scalars(
            select(Project).where(Project.deleted_at.is_(None)).order_by(func.lower(Project.name))
        ).unique()
    )


# --- For whoever asks ----------------------------------------------------------------------------


@dataclass
class Choice:
    """A project, for someone who signed in."""

    project: Project
    open: bool
    admins: list[Person]
    request: AccessRequest | None = None  # that waits, or that got a no


@dataclass
class Mine:
    on: bool = False
    everything: bool = True
    choices: list[Choice] = field(default_factory=list)
    lumina_admins: list[Person] = field(default_factory=list)
    news: list[AccessRequest] = field(default_factory=list)  # a yes they haven't seen yet
    decides: list[tuple[Project, int]] = field(default_factory=list)  # and how many wait


def _waiting():
    """The requests that somebody has to answer."""
    return (
        AccessRequest.status == AccessStatus.waiting,
        AccessRequest.person_id.in_(select(Person.id).where(Person.blocked_at.is_(None))),
        AccessRequest.project_id.in_(select(Project.id).where(Project.deleted_at.is_(None))),
    )


def waiting_by_project(db: Session) -> dict[uuid.UUID, int]:
    rows = db.execute(
        select(AccessRequest.project_id, func.count())
        .where(*_waiting())
        .group_by(AccessRequest.project_id)
    )
    return {project_id: count for project_id, count in rows}


def mine(db: Session, who: Caller) -> Mine:
    """What this caller may open, and what became of their requests."""
    if who.only_projects is None or who.person_id is None:
        return Mine(on=people.access_required(db))
    admins = project_admins(db)
    projects = live_projects(db)
    out = Mine(on=True, everything=False, lumina_admins=lumina_admins(db))
    last: dict[uuid.UUID, AccessRequest] = {}
    for r in db.scalars(
        select(AccessRequest)
        .where(AccessRequest.person_id == who.person_id)
        .order_by(AccessRequest.asked_at)
    ):
        last[r.project_id] = r
    waits = waiting_by_project(db) if AdminRole.project_admin in who.roles.values() else {}
    for p in projects:
        is_open, r = p.id in who.only_projects, last.get(p.id)
        choice = Choice(p, is_open, admins.get(p.id, []))
        if r is not None and r.seen_at is None:
            if r.status == AccessStatus.given and is_open:
                out.news.append(r)
            elif not is_open and r.status in (AccessStatus.waiting, AccessStatus.declined):
                choice.request = r
        out.choices.append(choice)
        if who.roles.get(p.id) == AdminRole.project_admin:
            out.decides.append((p, waits.get(p.id, 0)))
    return out


def ask(db: Session, who: Caller, keys: Iterable[str], text: str) -> None:
    """Ask for one or more projects. Those that are open, or were asked for already, stay as they
    are."""
    _must_be_on(db)
    if who.only_projects is None or who.person_id is None:
        raise Conflict("You can open every project already.")
    wanted = {k.upper() for k in keys}
    found = [p for p in live_projects(db) if p.key in wanted]
    if not found:
        raise Invalid("Choose a project.")
    for p in found:
        if p.id in who.only_projects:
            continue
        new = db.scalar(
            insert(AccessRequest)
            .values(
                id=uuid.uuid4(),
                person_id=who.person_id,
                project_id=p.id,
                text=text.strip(),
                status=AccessStatus.waiting,
                decided_by="",
                reason="",
            )
            .on_conflict_do_nothing(
                index_elements=["person_id", "project_id"],
                index_where=AccessRequest.status == AccessStatus.waiting,
            )
            .returning(AccessRequest.id)
        )
        if new is not None:
            _record(db, who.name, "user", "access.ask", p, who.person_id, f"{who.name} asked for")


def _own(db: Session, who: Caller, request_id: uuid.UUID) -> AccessRequest:
    r = db.get(AccessRequest, request_id, with_for_update=True)
    if r is None or r.person_id != who.person_id:
        raise NotFound("That request isn't there.")
    return r


def take_back(db: Session, who: Caller, request_id: uuid.UUID) -> None:
    r = _own(db, who, request_id)
    if r.status == AccessStatus.taken_back:
        return
    if r.status != AccessStatus.waiting:
        raise Conflict("It was answered in the meantime.")
    r.status, r.decided_at = AccessStatus.taken_back, datetime.now(UTC)
    _record(
        db,
        who.name,
        "user",
        "access.take_back",
        db.get_one(Project, r.project_id),
        r.person_id,
        f"{who.name} no longer asks for",
    )


def seen(db: Session, who: Caller, request_id: uuid.UUID) -> None:
    """The person closed the note about the answer."""
    r = _own(db, who, request_id)
    if r.status in (AccessStatus.given, AccessStatus.declined):
        r.seen_at = r.seen_at or datetime.now(UTC)


def without_any(db: Session) -> int:
    """How many people signed in once and have no role: with project access on, they see only the
    page where they ask."""
    has = select(PersonRole.person_id)
    query = select(func.count()).select_from(Person)
    return db.scalar(query.where(*_can_sign_in(), Person.id.not_in(has))) or 0


# --- For whoever answers -------------------------------------------------------------------------


@dataclass
class Asked:
    """A request, with what helps to answer it."""

    request: AccessRequest
    has: list[str]  # the projects that the person may open already, by name
    admins: list[str] = field(default_factory=list)  # who else can answer it, by name


def _projects_of(db: Session, person_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, list[str]]:
    rows = db.execute(
        select(PersonRole.person_id, Project.name)
        .join(Project, Project.id == PersonRole.project_id)
        .where(PersonRole.person_id.in_(list(person_ids)), Project.deleted_at.is_(None))
        .order_by(func.lower(Project.name))
    )
    found: dict[uuid.UUID, list[str]] = {}
    for person_id, name in rows:
        found.setdefault(person_id, []).append(name)
    return found


_WITH = (joinedload(AccessRequest.person), joinedload(AccessRequest.project))


def waiting(db: Session, project: Project | None = None) -> list[Asked]:
    """What waits for an answer, the oldest first."""
    query = select(AccessRequest).options(*_WITH).where(*_waiting())
    if project is not None:
        query = query.where(AccessRequest.project_id == project.id)
    rows = list(db.scalars(query.order_by(AccessRequest.asked_at)).unique())
    has = _projects_of(db, {r.person_id for r in rows})
    admins = project_admins(db)
    return [
        Asked(r, has.get(r.person_id, []), [p.name for p in admins.get(r.project_id, [])])
        for r in rows
    ]


def decided(db: Session) -> list[AccessRequest]:
    """The last answers, the newest first."""
    return list(
        db.scalars(
            select(AccessRequest)
            .options(*_WITH)
            .where(AccessRequest.status.in_([AccessStatus.given, AccessStatus.declined]))
            .order_by(AccessRequest.decided_at.desc())
            .limit(DECIDED_SHOWN)
        ).unique()
    )


def members(db: Session, project: Project) -> list[tuple[PersonRole, Person]]:
    """Who may open the project: those who look after it first, then by name. LUMINA Admins open
    every project and aren't here, unless they have a role in it as well."""
    order = [AdminRole.project_admin, AdminRole.graph_manager, AdminRole.user]
    rows = db.execute(
        select(PersonRole, Person)
        .join(Person, Person.id == PersonRole.person_id)
        .where(PersonRole.project_id == project.id, *_can_sign_in())
        .order_by(func.lower(Person.name))
    ).all()
    return sorted(((r, p) for r, p in rows), key=lambda row: order.index(AdminRole(row[0].role)))


def candidates(db: Session, project: Project, q: str) -> list[Person]:
    """People who signed in once and can't open the project yet."""
    has = select(PersonRole.person_id).where(
        or_(PersonRole.project_id == project.id, PersonRole.project_id.is_(None))
    )
    query = select(Person).where(*_can_sign_in(), Person.id.not_in(has))
    for word in q.split()[:4]:
        query = query.where(
            or_(
                Person.name.icontains(word, autoescape=True),
                Person.email.icontains(word, autoescape=True),
            )
        )
    return list(db.scalars(query.order_by(func.lower(Person.name)).limit(FOUND_SHOWN)))


def _record(
    db: Session,
    actor: str,
    role: str,
    action: str,
    project: Project,
    person_id: uuid.UUID,
    said: str,
    **more: str,
) -> None:
    """``more``: what is in the audit log besides the project."""
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action=action,
        entity="person",
        entity_id=str(person_id),
        summary=f"{said} access to {project.key}",
        after={"project": project.key, **more},
    )


def _role_row(db: Session, project: Project, person_id: uuid.UUID) -> PersonRole | None:
    return db.scalar(
        select(PersonRole)
        .where(PersonRole.person_id == person_id, PersonRole.project_id == project.id)
        .with_for_update()
    )


def _let_in(db: Session, project: Project, person: Person, admin: AdminContext) -> None:
    new = db.scalar(
        insert(PersonRole)
        .values(
            id=uuid.uuid4(),
            person_id=person.id,
            project_id=project.id,
            role=AdminRole.user,
            given_by=admin.actor,
        )
        .on_conflict_do_nothing(constraint="uq_person_roles_person_project")
        .returning(PersonRole.id)
    )
    if new is not None:
        said = f"{person.name} got"
        _record(db, admin.actor, admin.role, "access.give", project, person.id, said)


def _answer(r: AccessRequest, status: AccessStatus, by: str, reason: str = "") -> None:
    r.status, r.decided_at, r.decided_by, r.reason = status, datetime.now(UTC), by, reason
    r.seen_at = None


def _of_project(db: Session, project: Project, ids: Iterable[uuid.UUID]) -> list[AccessRequest]:
    """The requests, held until the caller commits, so that two people can't answer one at once."""
    return list(
        db.scalars(
            select(AccessRequest)
            .where(AccessRequest.project_id == project.id, AccessRequest.id.in_(list(ids)))
            .order_by(AccessRequest.asked_at)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )


def give(db: Session, project: Project, ids: list[uuid.UUID], admin: AdminContext) -> int:
    """Yes to these requests. Those that somebody else answered meanwhile are left out."""
    _must_be_on(db)
    open_ones = [r for r in _of_project(db, project, ids) if r.status == AccessStatus.waiting]
    if not open_ones:
        raise Conflict(ANSWERED)
    for r in open_ones:
        _let_in(db, project, r.person, admin)
        _answer(r, AccessStatus.given, admin.actor)
    return len(open_ones)


def decline(
    db: Session, project: Project, request_id: uuid.UUID, reason: str, admin: AdminContext
) -> None:
    _must_be_on(db)
    found = _of_project(db, project, [request_id])
    if not found or found[0].status != AccessStatus.waiting:
        raise Conflict(ANSWERED)
    r = found[0]
    _answer(r, AccessStatus.declined, admin.actor, reason.strip())
    _record(
        db,
        admin.actor,
        admin.role,
        "access.decline",
        project,
        r.person_id,
        f"{r.person.name} didn't get",
        reason=r.reason,
    )


def undo(db: Session, project: Project, request_id: uuid.UUID, admin: AdminContext) -> None:
    """An answer that was a mistake: the request waits again."""
    _must_be_on(db)
    found = _of_project(db, project, [request_id])
    if not found or found[0].status not in (AccessStatus.given, AccessStatus.declined):
        raise Conflict("That request has no answer to undo.")
    r = found[0]
    again = select(AccessRequest.id).where(
        AccessRequest.person_id == r.person_id,
        AccessRequest.project_id == project.id,
        AccessRequest.asked_at > r.asked_at,
    )
    if db.scalar(again.limit(1)) is not None:
        raise Conflict(f"{r.person.name} asked again in the meantime. Answer that request.")
    if r.status == AccessStatus.given:
        row = _role_row(db, project, r.person_id)
        if row is not None and row.role != AdminRole.user:
            raise Conflict(f"{r.person.name} has another role in {project.name} now.")
        if row is not None:
            db.delete(row)
    _answer(r, AccessStatus.waiting, "")
    r.decided_at = None
    said = f"The answer was undone, and {r.person.name} waits again for"
    _record(db, admin.actor, admin.role, "access.undo", project, r.person_id, said)


def add(db: Session, project: Project, person_id: uuid.UUID, admin: AdminContext) -> Person:
    """Give someone access who didn't ask."""
    _must_be_on(db)
    person = db.scalar(select(Person).where(Person.id == person_id, *_can_sign_in()))
    if person is None:
        raise NotFound("That person can't sign in with a company account.")
    _let_in(db, project, person, admin)
    close(db, project, person.id, admin.actor)
    return person


def remove(db: Session, project: Project, person_id: uuid.UUID, admin: AdminContext) -> Person:
    """The person can't open the project any more, from the next click on. They can ask again."""
    _must_be_on(db)
    row = _role_row(db, project, person_id)
    if row is None:
        raise Conflict("That person has no access any more.")
    person = db.get_one(Person, person_id)
    if row.role != AdminRole.user:
        raise Conflict(
            f"{person.name} looks after {project.name}. A LUMINA Admin takes that role away, on "
            "the page People."
        )
    db.execute(delete(PersonRole).where(PersonRole.id == row.id))
    said = f"{person.name} lost"
    _record(db, admin.actor, admin.role, "access.remove", project, person.id, said)
    return person


def close(db: Session, project: Project, person_id: uuid.UUID, by: str) -> None:
    """Somebody gave the person a role in the project, whether they asked or not: a request that
    waits has its answer."""
    r = db.scalar(
        select(AccessRequest)
        .where(
            AccessRequest.person_id == person_id,
            AccessRequest.project_id == project.id,
            AccessRequest.status == AccessStatus.waiting,
        )
        .with_for_update()
    )
    if r is not None:
        _answer(r, AccessStatus.given, by)
