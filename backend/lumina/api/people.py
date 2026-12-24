"""The page People in LUMINA Admin (SSO, docs/15 F-37)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from lumina.identity import Admin, Db
from lumina.schemas import (
    PeopleOut,
    PersonOut,
    PersonRoleIn,
    ProjectRoleOut,
    TypedNameIn,
    TypedNameOut,
)
from lumina.services import people, people_admin

router = APIRouter(prefix="/api/v1/admin/people", tags=["admin"])


def _out(shown: people_admin.Shown) -> PersonOut:
    p = shown.person
    return PersonOut(
        id=p.id,
        name=p.name,
        email=p.email,
        created_at=p.created_at,
        last_sign_in_at=p.last_sign_in_at,
        signed_in=shown.signed_in,
        blocked_at=p.blocked_at,
        blocked_by=p.blocked_by,
        admin=shown.admin,
        roles=[
            ProjectRoleOut(
                project_id=project.id,
                project_key=project.key,
                project_name=project.name,
                role=role.role,
                given_by=role.given_by,
                given_at=role.given_at,
            )
            for role, project in shown.roles
        ],
        typed_names=[n.name for n in shown.names],
        mcp_keys=shown.mcp_keys,
    )


@router.get("", response_model=PeopleOut)
def list_people(
    _: Admin,
    db: Db,
    q: Annotated[str, Query(max_length=200)] = "",
    project_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> PeopleOut:
    """Everyone who signed in with a company account, those with a role first."""
    found, total = people_admin.find(db, q, project_id, limit)
    return PeopleOut(
        people=[_out(s) for s in found],
        total=total,
        typed_names=[TypedNameOut(**vars(n)) for n in people_admin.names_without_person(db)],
        sign_in_on=people.sign_in_required(db),
    )


@router.put("/{person_id}/role", response_model=PersonOut)
def set_role(person_id: uuid.UUID, body: PersonRoleIn, admin: Admin, db: Db) -> PersonOut:
    person = people_admin.set_role(db, person_id, body.project_id, body.role, admin)
    db.commit()
    return _out(people_admin.show(db, person))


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
