"""Routes for the source code that the agent gets (docs/21): the tab Source code of a project in
LUMINA Admin. Only LUMINA Admins change it; the project's own admins see how it stands."""

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, status

from lumina import jobs
from lumina.api.graphs import access, version_out
from lumina.api.public import graph_brief
from lumina.graphs import service as graphs
from lumina.identity import AppSettings, Db, OptionalSignIn
from lumina.models import AdminRole, Project, SourceCopy, SourceStatus
from lumina.schemas import (
    GraphVersionOut,
    SourceCheckIn,
    SourceCopyOut,
    SourceFoldersIn,
    SourceFound,
    SourceOffIn,
    SourceOnIn,
    SourceOut,
)
from lumina.services import projects, source_code

router = APIRouter(prefix="/api/v1", tags=["source code"])


def _copy(copy: SourceCopy | None) -> SourceCopyOut | None:
    if copy is None:
        return None
    seen: dict[str, Any] = copy.found or {}
    fields = {c: getattr(copy, c) for c in SourceCopyOut.model_fields if c != "found"}
    return SourceCopyOut(**fields, found=SourceFound.model_validate(seen) if seen else None)


def _out(db: Db, settings: AppSettings, project: Project, role: str) -> SourceOut:
    row = source_code.settings_of(db, project.id)
    live = graphs.live(db, project.id)
    used = source_code.used(db, live.id) if live else None
    check = source_code.not_used(db, live.id) if live else None
    return SourceOut(
        on=bool(row.is_on),
        can_change=role == AdminRole.lumina_admin,
        folder=row.folder,
        left_out=row.left_out or [],
        changed_by=row.changed_by,
        changed_at=row.changed_at,
        graph=graph_brief(live, bool(row.is_on and used)),
        used=_copy(used),
        check=_copy(check),
        copies=source_code.copies(db, settings, project.id),
        runs_as=source_code.runs_as(),
    )


@router.get("/projects/{key}/source", response_model=SourceOut)
def get_source(key: str, db: Db, settings: AppSettings, ctx: OptionalSignIn) -> SourceOut:
    project = projects.get_live_project_by_key(db, key)
    return _out(db, settings, project, access(db, project, ctx).role)


@router.post("/projects/{key}/source/check", response_model=SourceOut)
def check_source(
    key: str, body: SourceCheckIn, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> SourceOut:
    """Read the folder and compare it with the live graph, in the background. Ask again with GET
    until ``check.status`` isn't ``checking`` any more."""
    project = projects.get_live_project_by_key(db, key)
    who = access(db, project, ctx)
    source_code.check(db, settings, project, body.folder, actor=who.actor, role=who.role)
    db.commit()
    jobs.wake()
    return _out(db, settings, project, who.role)


@router.post("/projects/{key}/source/on", response_model=SourceOut)
def turn_on(
    key: str, body: SourceOnIn, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> SourceOut:
    """The agent gets the source code from now on. A copy that doesn't fit the graph needs a
    reason."""
    project = projects.get_live_project_by_key(db, key)
    who = access(db, project, ctx)
    source_code.turn_on(
        db,
        settings,
        project,
        body.copy_id,
        body.left_out,
        reason=body.reason,
        actor=who.actor,
        role=who.role,
    )
    db.commit()
    jobs.wake()
    return _out(db, settings, project, who.role)


@router.put("/projects/{key}/source/folders", response_model=SourceOut)
def put_folders(
    key: str, body: SourceFoldersIn, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> SourceOut:
    """Which folders the agent must not see. It counts from its next step on."""
    project = projects.get_live_project_by_key(db, key)
    who = access(db, project, ctx)
    source_code.set_folders(db, settings, project, body.left_out, actor=who.actor, role=who.role)
    db.commit()
    jobs.wake()
    return _out(db, settings, project, who.role)


@router.post("/projects/{key}/source/off", response_model=SourceOut)
def turn_off(
    key: str, body: SourceOffIn, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> SourceOut:
    """The agent gets only the code graph again, at once."""
    project = projects.get_live_project_by_key(db, key)
    who = access(db, project, ctx)
    source_code.turn_off(
        db,
        settings,
        project,
        delete_copies=body.delete_copies,
        actor=who.actor,
        role=who.role,
    )
    db.commit()
    return _out(db, settings, project, who.role)


@router.post("/projects/{key}/graphs/{version_id}/source", response_model=GraphVersionOut)
def take_again(
    key: str, version_id: uuid.UUID, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> GraphVersionOut:
    """The folder has the code of this version now: read it again. A graph that waited only for
    that goes live."""
    project = projects.get_live_project_by_key(db, key)
    who = access(db, project, ctx)
    version = graphs.get(db, project, version_id)
    copy = source_code.take_again(db, settings, project, version, actor=who.actor)
    if copy.status != SourceStatus.checking:
        raise HTTPException(status.HTTP_409_CONFLICT, "LUMINA is not looking at the folder.")
    db.commit()
    jobs.wake()
    return version_out(db, version)
