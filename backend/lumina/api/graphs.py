"""Code graph routes (phase 5): a project's graph page, for its Graph Managers and Project Admins,
and for the LUMINA Admins."""

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select

from lumina import jobs
from lumina.graphs import service as graphs
from lumina.identity import (
    AdminContext,
    AppSettings,
    Db,
    OptionalSignIn,
    not_allowed,
)
from lumina.models import AdminRole, GraphVersion, Investigation, Project
from lumina.schemas import (
    GraphAccessOut,
    GraphCreate,
    GraphLiveIn,
    GraphNotesIn,
    GraphPage,
    GraphVersionOut,
)
from lumina.services import logins, projects

router = APIRouter(prefix="/api/v1", tags=["graphs"])

MANAGERS = (AdminRole.graph_manager, AdminRole.project_admin)


def _project(db: Db, key: str) -> Project:
    return projects.get_live_project_by_key(db, key)


def _access(db: Db, project: Project, ctx: AdminContext | None) -> AdminContext:
    if ctx is None:
        raise not_allowed(db, "Sign in as Graph Manager or Project Admin of this project first.")
    if ctx.role == AdminRole.lumina_admin:
        return ctx
    if _manages(ctx, project):
        return ctx
    raise HTTPException(status.HTTP_403_FORBIDDEN, "You have no role in this project.")


def _manages(ctx: AdminContext, project: Project) -> bool:
    """A Graph Manager or Project Admin of this project (both run its graphs)."""
    return ctx.role in MANAGERS and ctx.project_id == str(project.id)


def _access_out(project: Project, ctx: AdminContext) -> GraphAccessOut:
    admin = ctx.role == AdminRole.lumina_admin
    return GraphAccessOut(
        role=ctx.role,
        actor=ctx.actor,
        project_key=project.key,
        expires_at=ctx.expires_at,
        by_password=ctx.by_password,
        can_delete=admin,
        can_override=admin,
    )


def _out(db: Db, version: GraphVersion) -> GraphVersionOut:
    used = db.scalar(
        select(func.count(Investigation.id)).where(Investigation.graph_version_id == version.id)
    )
    return GraphVersionOut(
        id=version.id,
        number=version.number,
        status=version.status,
        code_date=version.code_date,
        software_version=version.software_version,
        built_at_commit=version.built_at_commit,
        graphify_version=version.graphify_version,
        live_at=version.live_at,
        deleted_at=version.deleted_at,
        label=graphs.label(version),
        filename=version.filename,
        upload_size=version.upload_size,
        received=version.received,
        json_size=version.json_size,
        sha256=version.sha256,
        notes=version.notes,
        make_live_if_pass=version.make_live_if_pass,
        uploaded_by=version.uploaded_by,
        uploaded_role=version.uploaded_role,
        created_at=version.created_at,
        checked_at=version.checked_at,
        result=version.result,
        checks=version.checks or [],
        stats=version.stats or {},
        diff=version.diff,
        progress=version.progress or {},
        error=version.error,
        override_reason=version.override_reason,
        live_by=version.live_by,
        retired_at=version.retired_at,
        deleted_by=version.deleted_by,
        investigations=int(used or 0),
    )


@router.get("/projects/{key}/graphs", response_model=GraphPage)
def graph_page(key: str, db: Db, ctx: OptionalSignIn) -> GraphPage:
    """The project's graph versions, or (without a role in it) how to sign in."""
    project = _project(db, key)
    allowed = None
    if ctx is not None and (ctx.role == AdminRole.lumina_admin or _manages(ctx, project)):
        allowed = ctx
    return GraphPage(
        project_key=project.key,
        project_name=project.name,
        access=_access_out(project, allowed) if allowed else None,
        signed_in_as=ctx.actor if ctx and not allowed else None,
        shared_ids=[] if allowed else logins.shared_ids(db, project.id, MANAGERS),
        versions=[_out(db, v) for v in graphs.versions(db, project)] if allowed else [],
    )


@router.post(
    "/projects/{key}/graphs", response_model=GraphVersionOut, status_code=status.HTTP_201_CREATED
)
def start_upload(
    key: str, body: GraphCreate, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> GraphVersionOut:
    project = _project(db, key)
    who = _access(db, project, ctx)
    version = graphs.create(
        db,
        settings,
        project,
        filename=body.filename,
        size=body.size,
        code_date=body.code_date,
        software_version=body.software_version,
        notes=body.notes,
        make_live_if_pass=body.make_live_if_pass,
        actor=who.actor,
        role=who.role,
    )
    db.commit()
    return _out(db, version)


@router.get("/projects/{key}/graphs/{version_id}", response_model=GraphVersionOut)
def get_version(key: str, version_id: uuid.UUID, db: Db, ctx: OptionalSignIn) -> GraphVersionOut:
    project = _project(db, key)
    _access(db, project, ctx)
    return _out(db, graphs.get(db, project, version_id))


@router.put("/projects/{key}/graphs/{version_id}/content", response_model=GraphVersionOut)
async def put_chunk(
    key: str,
    version_id: uuid.UUID,
    request: Request,
    db: Db,
    settings: AppSettings,
    ctx: OptionalSignIn,
    offset: Annotated[int, Query(ge=0)],
) -> GraphVersionOut:
    """Send the next chunk (raw bytes) at ``offset``. After an error, GET the version to see
    where to continue."""
    project = _project(db, key)
    _access(db, project, ctx)
    version = graphs.get(db, project, version_id)
    await graphs.write_chunk(settings, version, offset, request.stream())
    db.commit()
    return _out(db, version)


@router.post("/projects/{key}/graphs/{version_id}/complete", response_model=GraphVersionOut)
def complete_upload(
    key: str, version_id: uuid.UUID, db: Db, ctx: OptionalSignIn
) -> GraphVersionOut:
    project = _project(db, key)
    _access(db, project, ctx)
    version = graphs.complete(db, graphs.get(db, project, version_id))
    db.commit()
    jobs.wake()
    return _out(db, version)


@router.get("/projects/{key}/graphs/{version_id}/graph.md", response_class=PlainTextResponse)
def get_map(
    key: str, version_id: uuid.UUID, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> str:
    project = _project(db, key)
    _access(db, project, ctx)
    return graphs.graph_md(settings, graphs.get(db, project, version_id))


@router.put("/projects/{key}/graphs/{version_id}/notes", response_model=GraphVersionOut)
def put_notes(
    key: str,
    version_id: uuid.UUID,
    body: GraphNotesIn,
    db: Db,
    settings: AppSettings,
    ctx: OptionalSignIn,
) -> GraphVersionOut:
    project = _project(db, key)
    who = _access(db, project, ctx)
    version = graphs.set_notes(
        db,
        settings,
        graphs.get(db, project, version_id),
        body.notes,
        actor=who.actor,
        role=who.role,
    )
    db.commit()
    return _out(db, version)


@router.post("/projects/{key}/graphs/{version_id}/live", response_model=GraphVersionOut)
def make_live(
    key: str,
    version_id: uuid.UUID,
    body: GraphLiveIn,
    db: Db,
    settings: AppSettings,
    ctx: OptionalSignIn,
) -> GraphVersionOut:
    """Make a checked version live, or an older one live again (roll back)."""
    project = _project(db, key)
    who = _access(db, project, ctx)
    version = graphs.make_live(
        db,
        settings,
        graphs.get(db, project, version_id),
        actor=who.actor,
        role=who.role,
        confirm_warnings=body.confirm_warnings,
        override_reason=body.override_reason,
    )
    db.commit()
    return _out(db, version)


@router.delete("/projects/{key}/graphs/{version_id}", response_model=GraphVersionOut)
def delete_version(
    key: str, version_id: uuid.UUID, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> GraphVersionOut:
    project = _project(db, key)
    who = _access(db, project, ctx)
    version = graphs.get(db, project, version_id)
    graphs.delete(db, settings, version, actor=who.actor, role=who.role)
    db.commit()
    return _out(db, version)
