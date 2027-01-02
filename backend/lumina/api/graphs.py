"""Code graph routes (phase 5): a project's graph page, for its Graph Managers and Project Admins,
and for the LUMINA Admins."""

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select

from lumina import jobs
from lumina.api.public import graph_brief, graph_briefs
from lumina.db import let_go
from lumina.graphs import checks, choice
from lumina.graphs import service as graphs
from lumina.identity import (
    Admin,
    AdminContext,
    AppSettings,
    Db,
    OptionalSignIn,
    not_allowed,
)
from lumina.models import AdminRole, GraphVersion, Investigation, Project
from lumina.schemas import (
    GraphAccessOut,
    GraphArrivalOut,
    GraphChoiceAdmin,
    GraphChoiceProject,
    GraphComing,
    GraphCreate,
    GraphLiveIn,
    GraphNotesIn,
    GraphPage,
    GraphUpdatesAdmin,
    GraphUpdatesIn,
    GraphUpdatesOut,
    GraphUpdatesProject,
    GraphUpdatesSwitch,
    GraphVersionOut,
)
from lumina.services import graph_updates, projects, source_code

router = APIRouter(prefix="/api/v1", tags=["graphs"])

MANAGERS = (AdminRole.graph_manager, AdminRole.project_admin)


def _project(db: Db, key: str) -> Project:
    return projects.get_live_project_by_key(db, key)


def access(db: Db, project: Project, ctx: AdminContext | None) -> AdminContext:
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


def version_out(
    db: Db, version: GraphVersion, states: dict[uuid.UUID, str] | None = None
) -> GraphVersionOut:
    used = db.scalar(
        select(func.count(Investigation.id)).where(Investigation.graph_version_id == version.id)
    )
    if states is None:
        states = source_code.of_versions(db, version.project_id)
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
        source_state=states.get(version.id, ""),
        offered=version.offered and choice.is_on(db),
    )


@router.get("/projects/{key}/graphs", response_model=GraphPage)
def graph_page(key: str, db: Db, settings: AppSettings, ctx: OptionalSignIn) -> GraphPage:
    """The project's graph versions, or (without a role in it) how to sign in."""
    project = _project(db, key)
    allowed = None
    if ctx is not None and (ctx.role == AdminRole.lumina_admin or _manages(ctx, project)):
        allowed = ctx
    states = source_code.of_versions(db, project.id) if allowed else {}
    return GraphPage(
        project_key=project.key,
        project_name=project.name,
        access=_access_out(project, allowed) if allowed else None,
        signed_in_as=ctx.actor if ctx and not allowed else None,
        versions=[version_out(db, v, states) for v in graphs.versions(db, project)]
        if allowed
        else [],
        updates=_updates(db, settings, project) if allowed and graph_updates.is_on(db) else None,
        source_on=bool(allowed and source_code.settings_of(db, project.id).is_on),
        several=bool(allowed and choice.is_on(db)),
    )


def _updates(db: Db, settings: AppSettings, project: Project) -> GraphUpdatesOut:
    s = graph_updates.standing(db, settings, project, graphs.live(db, project.id))
    coming = None
    if s.stage:
        file = next(iter(s.folder.files), None) if s.stage != "check" else None
        coming = GraphComing(
            stage=s.stage,
            filename=file.name if file else (s.arrivals[0].filename if s.arrivals else ""),
            size=file.size if file else (s.arrivals[0].size if s.arrivals else 0),
        )
    return GraphUpdatesOut(
        state=s.state,
        folder=str(s.folder.path.absolute()),
        every_minutes=graph_updates.LOOK_MINUTES,
        looked_at=s.inbox.looked_at,
        problem=s.problem,
        left=s.folder.left[:20],
        coming=coming,
        version_id=s.version.id if s.version else None,
        quiet_days=s.inbox.quiet_days,
        quiet_choices=list(graph_updates.QUIET_DAYS),
        hold_by=s.inbox.hold_by,
        hold_at=s.inbox.hold_at,
        tested_builds=list(checks.TESTED_BUILDS.values()),
        arrivals=[GraphArrivalOut.model_validate(a) for a in s.arrivals],
    )


@router.put("/projects/{key}/graphs/updates", response_model=GraphUpdatesOut)
def put_updates(
    key: str, body: GraphUpdatesIn, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> GraphUpdatesOut:
    """Whether new graphs go live by themselves, and when none came for too long."""
    project = _project(db, key)
    who = access(db, project, ctx)
    graph_updates.change(db, project, actor=who.actor, role=who.role, **body.model_dump())
    db.commit()
    return _updates(db, settings, project)


@router.post("/projects/{key}/graphs/look", response_model=GraphUpdatesOut)
def look_for_graphs(
    key: str, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> GraphUpdatesOut:
    """Look into the project's folder for a new graph now."""
    project = _project(db, key)
    access(db, project, ctx)
    graph_updates.look_now(db, settings, project)
    return _updates(db, settings, project)


@router.post(
    "/projects/{key}/graphs", response_model=GraphVersionOut, status_code=status.HTTP_201_CREATED
)
def start_upload(
    key: str, body: GraphCreate, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> GraphVersionOut:
    project = _project(db, key)
    who = access(db, project, ctx)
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
    return version_out(db, version)


@router.get("/projects/{key}/graphs/{version_id}", response_model=GraphVersionOut)
def get_version(key: str, version_id: uuid.UUID, db: Db, ctx: OptionalSignIn) -> GraphVersionOut:
    project = _project(db, key)
    access(db, project, ctx)
    return version_out(db, graphs.get(db, project, version_id))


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

    def find() -> GraphVersion:
        project = _project(db, key)
        access(db, project, ctx)
        return graphs.get(db, project, version_id)

    version = await run_in_threadpool(find)
    await let_go(db)
    await graphs.write_chunk(settings, version, offset, request.stream())
    await run_in_threadpool(db.commit)
    return await run_in_threadpool(version_out, db, version)


@router.post("/projects/{key}/graphs/{version_id}/complete", response_model=GraphVersionOut)
def complete_upload(
    key: str, version_id: uuid.UUID, db: Db, ctx: OptionalSignIn
) -> GraphVersionOut:
    project = _project(db, key)
    access(db, project, ctx)
    version = graphs.complete(db, graphs.get(db, project, version_id))
    db.commit()
    jobs.wake()
    return version_out(db, version)


@router.get("/projects/{key}/graphs/{version_id}/graph.md", response_class=PlainTextResponse)
def get_map(
    key: str, version_id: uuid.UUID, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> str:
    project = _project(db, key)
    access(db, project, ctx)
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
    who = access(db, project, ctx)
    version = graphs.set_notes(
        db,
        settings,
        graphs.get(db, project, version_id),
        body.notes,
        actor=who.actor,
        role=who.role,
    )
    db.commit()
    return version_out(db, version)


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
    who = access(db, project, ctx)
    version = graphs.make_live(
        db,
        settings,
        graphs.get(db, project, version_id),
        actor=who.actor,
        role=who.role,
        confirm_warnings=body.confirm_warnings,
        override_reason=body.override_reason,
        source=body.source,
        default=body.default,
    )
    if body.hold is not None:
        graph_updates.change(db, project, actor=who.actor, role=who.role, hold=body.hold)
    db.commit()
    return version_out(db, version)


@router.post("/projects/{key}/graphs/{version_id}/take-out", response_model=GraphVersionOut)
def take_out(key: str, version_id: uuid.UUID, db: Db, ctx: OptionalSignIn) -> GraphVersionOut:
    """People can't choose this version for new investigations any more."""
    project = _project(db, key)
    who = access(db, project, ctx)
    version = graphs.take_out(
        db, graphs.get(db, project, version_id), actor=who.actor, role=who.role
    )
    db.commit()
    return version_out(db, version)


@router.delete("/projects/{key}/graphs/{version_id}", response_model=GraphVersionOut)
def delete_version(
    key: str, version_id: uuid.UUID, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> GraphVersionOut:
    project = _project(db, key)
    who = access(db, project, ctx)
    version = graphs.get(db, project, version_id)
    graphs.delete(db, settings, version, actor=who.actor, role=who.role)
    db.commit()
    return version_out(db, version)


# -- graphs that come in by themselves (LUMINA Admin) --------------------------------------
@router.get("/admin/graph-updates", response_model=GraphUpdatesAdmin)
def get_graph_updates(db: Db, settings: AppSettings, _: Admin) -> GraphUpdatesAdmin:
    on = graph_updates.is_on(db)
    rows = graph_updates.everything(db, settings) if on else []
    return GraphUpdatesAdmin(
        on=on,
        folder=str(settings.incoming_graphs_dir.absolute()),
        every_minutes=graph_updates.LOOK_MINUTES,
        tested_builds=list(checks.TESTED_BUILDS.values()),
        projects=[
            GraphUpdatesProject(
                key=project.key,
                name=project.name,
                folder=str(s.folder.path.absolute()),
                state=s.state,
                problem=s.problem,
                live=graph_brief(s.live),
                number=s.version.number if s.version else None,
                last=GraphArrivalOut.model_validate(s.arrivals[0]) if s.arrivals else None,
            )
            for project, s in rows
        ],
    )


@router.put("/admin/graph-updates", response_model=GraphUpdatesAdmin)
def put_graph_updates(
    body: GraphUpdatesSwitch, db: Db, settings: AppSettings, admin: Admin
) -> GraphUpdatesAdmin:
    """Switch it on or off. On makes a folder for every project."""
    graph_updates.switch(db, settings, body.on, actor=admin.actor, role=admin.role)
    db.commit()
    return get_graph_updates(db, settings, admin)


# -- several versions at the same time (LUMINA Admin) ---------------------------------------
@router.get("/admin/graph-choice", response_model=GraphChoiceAdmin)
def get_graph_choice(db: Db, _: Admin) -> GraphChoiceAdmin:
    """The switch, and the projects in which people have a choice now."""
    items = projects.list_projects(db)
    live = graphs.live_by_project(db, [p.id for p in items])
    several = choice.by_project(db, live)
    return GraphChoiceAdmin(
        on=choice.is_on(db),
        projects=[
            GraphChoiceProject(
                key=p.key,
                name=p.name,
                versions=graph_briefs(db, several[p.id]),
                default=live[p.id].id,
            )
            for p in items
            if p.id in several
        ],
    )


@router.put("/admin/graph-choice", response_model=GraphChoiceAdmin)
def put_graph_choice(body: GraphUpdatesSwitch, db: Db, admin: Admin) -> GraphChoiceAdmin:
    choice.switch(db, body.on, actor=admin.actor, role=admin.role)
    db.commit()
    return get_graph_choice(db, admin)
