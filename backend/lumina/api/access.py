"""Project access (docs/15 F-56): asking for a project, the page People of a project for its
Project Admins, and the switch for LUMINA Admins (services/access.py)."""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from lumina.identity import Admin, AdminContext, Db, OptionalSignIn, User, not_allowed
from lumina.models import AccessRequest, AdminRole, Person, Project
from lumina.schemas import (
    AccessAdmin,
    AccessAdminPage,
    AccessAdminProject,
    AccessAskIn,
    AccessBy,
    AccessDecides,
    AccessDeclineIn,
    AccessGiveIn,
    AccessMember,
    AccessMyRequest,
    AccessNews,
    AccessPerson,
    AccessProject,
    AccessRequestOut,
    AccessState,
    AccessSwitchIn,
    ProjectPeople,
)
from lumina.services import access, people, projects

router = APIRouter(prefix="/api/v1", tags=["access"])


# -- for everyone ----------------------------------------------------------------------------------


def _admins(listed: list[Person], asked: bool) -> list[AccessAdmin]:
    """Their e-mail addresses are only for someone who asked, to write to them."""
    return [AccessAdmin(name=p.name, email=p.email if asked else "") for p in listed]


def _state(db: Db, user: User) -> AccessState:
    m = access.mine(db, user)
    alone = any(c.request and c.request.status == "waiting" and not c.admins for c in m.choices)
    return AccessState(
        on=m.on,
        everything=m.everything,
        projects=[
            AccessProject(
                key=c.project.key,
                name=c.project.name,
                open=c.open,
                admins=_admins(c.admins, c.request is not None),
                request=c.request
                and AccessMyRequest.model_validate(c.request, from_attributes=True),
            )
            for c in m.choices
        ],
        lumina_admins=_admins(m.lumina_admins, alone),
        news=[
            AccessNews(
                id=r.id, project_key=r.project.key, project_name=r.project.name, by=r.decided_by
            )
            for r in m.news
        ],
        decides=[AccessDecides(key=p.key, name=p.name, waiting=n) for p, n in m.decides],
    )


@router.get("/access", response_model=AccessState)
def my_access(user: User, db: Db) -> AccessState:
    return _state(db, user)


@router.post("/access/requests", response_model=AccessState)
def ask(body: AccessAskIn, user: User, db: Db) -> AccessState:
    access.ask(db, user, body.projects, body.text)
    db.commit()
    return _state(db, user)


@router.post("/access/requests/{request_id}/take-back", response_model=AccessState)
def take_back(request_id: uuid.UUID, user: User, db: Db) -> AccessState:
    access.take_back(db, user, request_id)
    db.commit()
    return _state(db, user)


@router.post("/access/requests/{request_id}/seen", response_model=AccessState)
def seen(request_id: uuid.UUID, user: User, db: Db) -> AccessState:
    """The person closed the note about the answer."""
    access.seen(db, user, request_id)
    db.commit()
    return _state(db, user)


# -- for whoever answers ---------------------------------------------------------------------------


def _answers(db: Db, key: str, ctx: AdminContext | None) -> tuple[Project, AdminContext]:
    """A Project Admin of this project, or a LUMINA Admin."""
    project = projects.get_live_project_by_key(db, key)
    if ctx is None:
        raise not_allowed(db, "Sign in as Project Admin of this project first.")
    if ctx.role != AdminRole.lumina_admin and not (
        ctx.role == AdminRole.project_admin and ctx.project_id == str(project.id)
    ):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "This is for the Project Admins of this project and LUMINA Admins.",
        )
    return project, ctx


def _person(p: Person) -> AccessPerson:
    return AccessPerson(id=p.id, name=p.name, email=p.email)


def _request(r: AccessRequest, has: list[str], admins: list[str]) -> AccessRequestOut:
    return AccessRequestOut(
        id=r.id,
        person=_person(r.person),
        project_key=r.project.key,
        project_name=r.project.name,
        text=r.text,
        asked_at=r.asked_at,
        status=r.status,
        decided_at=r.decided_at,
        decided_by=r.decided_by,
        reason=r.reason,
        has=has,
        admins=admins,
        late=r.status == "waiting" and r.asked_at < datetime.now(UTC) - access.LATE,
    )


def _waiting(db: Db, project: Project | None = None) -> list[AccessRequestOut]:
    return [_request(a.request, a.has, a.admins) for a in access.waiting(db, project)]


def _people(db: Db, project: Project, ctx: AdminContext) -> ProjectPeople:
    return ProjectPeople(
        on=people.access_required(db),
        project_key=project.key,
        project_name=project.name,
        access=AccessBy(role=ctx.role, actor=ctx.actor, by_password=ctx.by_password),
        waiting=_waiting(db, project),
        members=[
            AccessMember(
                person=_person(p),
                role=r.role,
                given_by=r.given_by,
                given_at=r.given_at,
                last_sign_in_at=p.last_sign_in_at,
            )
            for r, p in access.members(db, project)
        ],
    )


@router.get("/projects/{key}/people", response_model=ProjectPeople)
def project_people(key: str, db: Db, ctx: OptionalSignIn) -> ProjectPeople:
    """Who may open the project, and who asks to."""
    return _people(db, *_answers(db, key, ctx))


@router.get("/projects/{key}/people/others", response_model=list[AccessPerson])
def others(
    key: str, db: Db, ctx: OptionalSignIn, q: Annotated[str, Query(max_length=200)] = ""
) -> list[AccessPerson]:
    """People who signed in once and can't open the project, to give them access."""
    project, _ = _answers(db, key, ctx)
    return [_person(p) for p in access.candidates(db, project, q)]


@router.post("/projects/{key}/people/requests/give", response_model=ProjectPeople)
def give(key: str, body: AccessGiveIn, db: Db, ctx: OptionalSignIn) -> ProjectPeople:
    project, by = _answers(db, key, ctx)
    access.give(db, project, body.requests, by)
    db.commit()
    return _people(db, project, by)


@router.post("/projects/{key}/people/requests/{request_id}/decline", response_model=ProjectPeople)
def decline(
    key: str, request_id: uuid.UUID, body: AccessDeclineIn, db: Db, ctx: OptionalSignIn
) -> ProjectPeople:
    project, by = _answers(db, key, ctx)
    access.decline(db, project, request_id, body.reason, by)
    db.commit()
    return _people(db, project, by)


@router.post("/projects/{key}/people/requests/{request_id}/undo", response_model=ProjectPeople)
def undo(key: str, request_id: uuid.UUID, db: Db, ctx: OptionalSignIn) -> ProjectPeople:
    """An answer that was a mistake: the request waits again."""
    project, by = _answers(db, key, ctx)
    access.undo(db, project, request_id, by)
    db.commit()
    return _people(db, project, by)


@router.put("/projects/{key}/people/{person_id}", response_model=ProjectPeople)
def add(key: str, person_id: uuid.UUID, db: Db, ctx: OptionalSignIn) -> ProjectPeople:
    """Give someone access who didn't ask."""
    project, by = _answers(db, key, ctx)
    access.add(db, project, person_id, by)
    db.commit()
    return _people(db, project, by)


@router.delete("/projects/{key}/people/{person_id}", response_model=ProjectPeople)
def remove(key: str, person_id: uuid.UUID, db: Db, ctx: OptionalSignIn) -> ProjectPeople:
    project, by = _answers(db, key, ctx)
    access.remove(db, project, person_id, by)
    db.commit()
    return _people(db, project, by)


# -- for LUMINA Admins -----------------------------------------------------------------------------


@router.get("/admin/project-access", response_model=AccessAdminPage)
def admin_page(_: Admin, db: Db) -> AccessAdminPage:
    """The switch, who answers for which project, and the requests of all projects."""
    admins = access.project_admins(db)
    return AccessAdminPage(
        on=access.is_switched_on(db),
        sign_in_on=people.sign_in_required(db),
        projects=[
            AccessAdminProject(
                key=p.key, name=p.name, admins=[a.name for a in admins.get(p.id, [])]
            )
            for p in access.live_projects(db)
        ],
        waiting=_waiting(db),
        decided=[_request(r, [], []) for r in access.decided(db)],
        without=access.without_any(db),
    )


@router.put("/admin/project-access", response_model=AccessAdminPage)
def switch(body: AccessSwitchIn, admin: Admin, db: Db) -> AccessAdminPage:
    access.switch(db, body.on, admin)
    db.commit()
    return admin_page(admin, db)
