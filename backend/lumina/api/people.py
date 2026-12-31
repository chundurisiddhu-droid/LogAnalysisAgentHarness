"""The page People in LUMINA Admin: roles and logins (docs/15 F-37, F-40)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from lumina.identity import Admin, Db
from lumina.models import AdminRole
from lumina.schemas import (
    AccountOut,
    EarlierRolesIn,
    EarlierRolesOut,
    GivenRole,
    PeopleOut,
    PersonIn,
    PersonLogin,
    PersonOut,
    PersonPasswordIn,
    PersonRoleIn,
    ProjectRoleOut,
    TypedNameIn,
    TypedNameOut,
)
from lumina.services import logins, people, people_admin

router = APIRouter(prefix="/api/v1/admin/people", tags=["admin"])


def _roles(shown: people_admin.Shown) -> list[ProjectRoleOut]:
    return [
        ProjectRoleOut(
            project_id=project.id,
            project_key=project.key,
            project_name=project.name,
            role=role.role,
            given_by=role.given_by,
            given_at=role.given_at,
        )
        for role, project in shown.roles
    ]


def _earlier(e: people_admin.Earlier) -> EarlierRolesOut:
    person, login = e.shown.person, e.shown.login
    return EarlierRolesOut(
        id=person.id,
        name=person.name,
        login_id=login.login_id if login else "",
        admin=e.shown.admin,
        roles=_roles(e.shown),
        accounts=[AccountOut(id=a.id, name=a.name, email=a.email) for a in e.accounts],
    )


def _out(shown: people_admin.Shown) -> PersonOut:
    p, login = shown.person, shown.login
    return PersonOut(
        id=p.id,
        name=p.name,
        email=p.email,
        company=p.issuer != logins.ISSUER,
        login=login
        and PersonLogin(
            login_id=login.login_id,
            shared=login.shared,
            must_change=login.must_change,
            created_by=login.created_by,
            created_at=login.created_at,
        ),
        created_at=p.created_at,
        last_sign_in_at=p.last_sign_in_at,
        signed_in=shown.signed_in,
        blocked_at=p.blocked_at,
        blocked_by=p.blocked_by,
        admin=shown.admin,
        roles=_roles(shown),
        typed_names=[n.name for n in shown.names],
        mcp_keys=shown.mcp_keys,
    )


@router.get("", response_model=PeopleOut)
def list_people(
    _: Admin,
    db: Db,
    q: Annotated[str, Query(max_length=200)] = "",
    project_id: uuid.UUID | None = None,
    no_role: bool = False,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> PeopleOut:
    """Everyone with a login that opens something or a company account, those with a role first."""
    found, total = people_admin.find(db, q, project_id, limit, no_role)
    return PeopleOut(
        people=[_out(s) for s in found],
        total=total,
        typed_names=[TypedNameOut(**vars(n)) for n in people_admin.names_without_person(db)],
        earlier=[_earlier(e) for e in people_admin.earlier(db)],
        sign_in_on=people.sign_in_required(db),
        access_on=people.access_required(db),
    )


@router.post("", response_model=PersonOut, status_code=status.HTTP_201_CREATED)
def add(body: PersonIn, admin: Admin, db: Db) -> PersonOut:
    """Someone new, with an ID, a first password and at least one role."""
    roles = [(r.project_id, r.role) for r in body.roles]
    if body.admin:
        roles.insert(0, (None, AdminRole.lumina_admin))
    person = people_admin.add(db, body.name, body.login_id, body.password, roles, admin)
    db.commit()
    return _out(people_admin.show(db, person))


@router.put("/{person_id}/password", response_model=PersonOut)
def set_password(person_id: uuid.UUID, body: PersonPasswordIn, admin: Admin, db: Db) -> PersonOut:
    """A new first password for someone who forgot theirs."""
    person = people_admin.set_password(db, person_id, body.password, admin)
    db.commit()
    return _out(people_admin.show(db, person))


@router.delete("/{person_id}/login", status_code=status.HTTP_204_NO_CONTENT)
def remove_login(person_id: uuid.UUID, admin: Admin, db: Db) -> None:
    people_admin.remove_login(db, person_id, admin)
    db.commit()


@router.put("/{person_id}/role", response_model=PersonOut)
def set_role(person_id: uuid.UUID, body: PersonRoleIn, admin: Admin, db: Db) -> PersonOut:
    person = people_admin.set_role(db, person_id, body.project_id, body.role, admin)
    db.commit()
    return _out(people_admin.show(db, person))


@router.post("/{person_id}/earlier-roles", response_model=list[GivenRole])
def give_earlier(
    person_id: uuid.UUID, body: EarlierRolesIn, admin: Admin, db: Db
) -> list[GivenRole]:
    """Give a company account the roles that the same person had with an ID and a password."""
    given = people_admin.give_earlier(db, person_id, body.from_id, admin)
    db.commit()
    return [GivenRole(project_id=project_id, role=role) for project_id, role in given]


@router.post("/{person_id}/block", response_model=PersonOut)
def block(person_id: uuid.UUID, admin: Admin, db: Db) -> PersonOut:
    person = people_admin.block(db, person_id, admin)
    db.commit()
    return _out(people_admin.show(db, person))


@router.post("/{person_id}/unblock", response_model=PersonOut)
def unblock(person_id: uuid.UUID, admin: Admin, db: Db) -> PersonOut:
    person = people_admin.unblock(db, person_id, admin)
    db.commit()
    return _out(people_admin.show(db, person))


@router.post("/{person_id}/typed-names", response_model=PersonOut)
def link_name(person_id: uuid.UUID, body: TypedNameIn, admin: Admin, db: Db) -> PersonOut:
    """Say that a name typed earlier is this person's."""
    person = people_admin.link_name(db, person_id, body.name, admin)
    db.commit()
    return _out(people_admin.show(db, person))


@router.delete("/{person_id}/typed-names", response_model=PersonOut)
def unlink_name(
    person_id: uuid.UUID, name: Annotated[str, Query(max_length=80)], admin: Admin, db: Db
) -> PersonOut:
    person = people_admin.unlink_name(db, person_id, name, admin)
    db.commit()
    return _out(people_admin.show(db, person))
