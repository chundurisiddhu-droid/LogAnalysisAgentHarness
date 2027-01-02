"""Agent setup routes (phase 6): the global bundle (LUMINA Admin) and each project's
(Project Admin or LUMINA Admin), script approvals and the Python sandbox settings
(LUMINA Admin).

``{scope}`` is ``global`` or a project key.
"""

import io
import uuid
import zipfile
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from sqlalchemy import select

from lumina.agentsetup import bundle as bb
from lumina.agentsetup import items
from lumina.agentsetup import service as setup
from lumina.api.intake import _brief
from lumina.db import let_go
from lumina.harness import agent_setup, sandbox
from lumina.identity import (
    Admin,
    AdminContext,
    AppSettings,
    Db,
    OptionalSignIn,
    not_allowed,
)
from lumina.models import (
    AdminRole,
    AgentConfig,
    AgentConfigVersion,
    Investigation,
    LlmModel,
    Project,
    ScriptApproval,
)
from lumina.schemas import (
    InvestigationBrief,
    SandboxOut,
    SandboxSettings,
    SandboxTestOut,
    ScriptApprovalOut,
    ScriptDecisionIn,
    SetupAccess,
    SetupContents,
    SetupDiff,
    SetupDiffFile,
    SetupFile,
    SetupFileIn,
    SetupFileText,
    SetupFound,
    SetupItem,
    SetupItemIn,
    SetupPage,
    SetupProblem,
    SetupPublishIn,
    SetupScript,
    SetupScriptArg,
    SetupSkill,
    SetupSubagent,
    SetupTestRunIn,
    SetupTestRunOut,
    SetupVersionOut,
)
from lumina.services import investigations, projects

router = APIRouter(prefix="/api/v1", tags=["agent setup"])

MAX_VERSIONS_SHOWN = 50


# -- who is asking -------------------------------------------------------------------------
def _target(db: Db, scope: str) -> Project | None:
    return None if scope == setup.GLOBAL else projects.get_live_project_by_key(db, scope)


def _allowed(ctx: AdminContext | None, project: Project | None) -> bool:
    if ctx is None:
        return False
    if ctx.role == AdminRole.lumina_admin:
        return True
    return (
        project is not None
        and ctx.role == AdminRole.project_admin
        and ctx.project_id == str(project.id)
    )


def _require(db: Db, ctx: AdminContext | None, project: Project | None) -> AdminContext:
    if ctx is None:
        raise not_allowed(
            db,
            "Sign in as "
            + ("Project Admin of this project, or as " if project else "")
            + "LUMINA Admin first.",
        )
    if not _allowed(ctx, project):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "The global agent setup is for the LUMINA Admin."
            if project is None
            else "This needs the Project Admin of this project.",
        )
    return ctx


def _access_out(ctx: AdminContext, project: Project | None) -> SetupAccess:
    return SetupAccess(
        role=ctx.role,
        actor=ctx.actor,
        project_key=project.key if project else None,
        expires_at=ctx.expires_at,
        by_password=ctx.by_password,
        can_approve=ctx.role == AdminRole.lumina_admin,
    )


def _check_ctx(db: Db, cfg: AgentConfig) -> bb.CheckContext:
    return setup.check_context(db, cfg, agent_setup.SUBAGENT_TOOLS)


# -- the page ------------------------------------------------------------------------------
def _contents(db: Db, cfg: AgentConfig, files: dict[str, str]) -> SetupContents:
    parsed = bb.parse(files, _check_ctx(db, cfg))
    live = setup.live_files(db, cfg)
    approvals = setup.approval_statuses(db, cfg, files)
    global_skills: set[str] = set()
    if cfg.scope != setup.GLOBAL:
        glob = setup.find_config(db, None)
        if glob is not None:
            global_skills = set(bb.parse(setup.live_files(db, glob)).skills)
    scope = "global" if cfg.scope == setup.GLOBAL else "project"
    return SetupContents(
        files=[
            SetupFile(
                path=p,
                bytes=len(t.encode("utf-8")),
                sha256=bb.sha256(t),
                change="added" if p not in live else "same" if live[p] == t else "changed",
                approval=approvals.get(p),
            )
            for p, t in sorted(files.items())
        ],
        problems=[SetupProblem(**p.as_dict()) for p in parsed.problems],
        bytes=bb.size(files),
        agents_md=bool(parsed.agents_md.strip()),
        skills=[
            SetupSkill(
                name=s.name,
                description=s.description,
                scope=scope,
                pinned=s.pinned,
                overrides_global=scope == "project" and s.name in global_skills,
            )
            for s in parsed.skills.values()
        ],
        subagents=[
            SetupSubagent(
                name=s.name,
                description=s.description,
                model=s.model,
                tools=s.tools,
                skills=s.skills,
            )
            for s in parsed.subagents.values()
        ],
        scripts=[
            SetupScript(
                name=s.name,
                description=s.description,
                script=s.script,
                args=[SetupScriptArg(**a.__dict__) for a in s.args],
                approval=approvals.get(s.script, "pending"),
            )
            for s in parsed.scripts.values()
        ],
        docs=len(parsed.docs),
    )


def _items(db: Db, cfg: AgentConfig, contents: SetupContents, now: dict, live: dict):
    """The bundle as the things in it, with what is not live yet."""
    problems = [bb.Problem(p.path, p.message, p.level) for p in contents.problems]
    shadowed = {s.name for s in contents.skills if s.overrides_global}
    approvals = {f.path: f.approval for f in contents.files if f.approval}
    return [
        SetupItem(
            **i.__dict__,
            overrides_global=i.kind == items.SKILL and i.name in shadowed,
            off=i.kind == items.SKILL and i.name in (cfg.off or []),
        )
        for i in items.list_items(now, live, problems, approvals)
    ]


def _versions(db: Db, cfg: AgentConfig) -> list[SetupVersionOut]:
    rows = setup.versions(db, cfg)[: MAX_VERSIONS_SHOWN + 1]
    out = []
    for i, v in enumerate(rows[:MAX_VERSIONS_SHOWN]):
        prev = rows[i + 1].files if i + 1 < len(rows) else {}
        diff = setup.changes(prev or {}, v.files or {})
        out.append(
            SetupVersionOut(
                number=v.number or 0,
                note=v.note,
                created_by=v.created_by,
                created_role=v.created_role,
                created_at=v.created_at,
                live=v.number == cfg.live_number,
                files=len(v.files or {}),
                bytes=bb.size(v.files or {}),
                **{k: lst[:50] for k, lst in diff.items()},
            )
        )
    return out


def _test_run_out(db: Db, inv: Investigation) -> SetupTestRunOut:
    of = db.get(Investigation, inv.test_of_id) if inv.test_of_id else None
    snap = db.get(AgentConfigVersion, inv.test_config_version_id)
    return SetupTestRunOut(
        id=inv.id,
        title=inv.title,
        status=inv.status,
        created_at=inv.created_at,
        started_by=inv.started_by,
        source=snap.note if snap else "?",
        of_id=of.id if of else None,
        of_title=of.title if of else None,
        of_ticket_key=of.ticket_key if of else None,
        of_root_cause_label=of.root_cause_label if of else None,
        of_root_cause=of.root_cause if of else None,
        report_version=inv.report_version,
        root_cause_label=inv.root_cause_label,
        root_cause=inv.root_cause,
        cost=float(inv.cost or 0),
    )


def _page(db: Db, project: Project | None, ctx: AdminContext | None) -> SetupPage:
    base = SetupPage(
        scope="global" if project is None else "project",
        project_key=project.key if project else None,
        project_name=project.name if project else None,
        max_file_bytes=bb.MAX_FILE_BYTES,
        max_bundle_bytes=bb.MAX_BUNDLE_BYTES,
    )
    if not _allowed(ctx, project):
        base.signed_in_as = ctx.actor if ctx else None
        return base
    assert ctx is not None
    cfg = setup.get_config(db, project)
    draft = setup.draft_files(db, cfg)
    live = setup.live_files(db, cfg)
    glob = setup.find_config(db, None) if project is not None else None
    base.access = _access_out(ctx, project)
    base.live_number = cfg.live_number
    base.has_draft = cfg.draft is not None
    base.draft_base = cfg.draft_base
    base.draft_by = cfg.draft_by
    base.draft_at = cfg.draft_at
    base.draft_changed = cfg.draft is not None and (draft != live or cfg.live_number is None)
    base.contents = _contents(db, cfg, draft)
    base.items = _items(db, cfg, base.contents, draft, live)
    if glob is not None:
        shared = setup.live_files(db, glob)
        base.global_items = _items(db, glob, _contents(db, glob, shared), shared, shared)
    base.versions = _versions(db, cfg)
    base.test_runs = [_test_run_out(db, i) for i in setup.test_runs(db, cfg)]
    base.tools = sorted(agent_setup.SUBAGENT_TOOLS)
    base.models = list(
        db.scalars(select(LlmModel.name).where(LlmModel.enabled.is_(True)).order_by(LlmModel.name))
    )
    base.global_skills = (
        sorted(bb.parse(setup.live_files(db, glob)).skills) if glob is not None else []
    )
    base.sandbox_on = sandbox.get_sandbox(db).on
    return base


def _open(
    db: Db, scope: str, ctx: AdminContext | None
) -> tuple[AgentConfig, Project | None, AdminContext]:
    project = _target(db, scope)
    who = _require(db, ctx, project)
    return setup.get_config(db, project), project, who


@router.get("/agent-setup/{scope}", response_model=SetupPage)
def get_page(scope: str, db: Db, ctx: OptionalSignIn) -> SetupPage:
    """The bundle's draft, versions and test runs; without the role, how to sign in."""
    project = _target(db, scope)
    if project is None and not _allowed(ctx, None):
        _require(db, ctx, None)
    page = _page(db, project, ctx)
    db.commit()
    return page


@router.get("/agent-setup/{scope}/file", response_model=SetupFileText)
def get_file(
    scope: str,
    db: Db,
    ctx: OptionalSignIn,
    path: Annotated[str, Query(max_length=bb.MAX_PATH)],
    which: str = "draft",
) -> SetupFileText:
    """A file of the draft, the live version, or a version by its number. ``global`` is the live
    file that every project has: a Project Admin may read it, as the project's agent does."""
    cfg, _, _ = _open(db, scope, ctx)
    if which == "global":
        cfg, which = setup.get_config(db, None), "live"
    files = setup.files_of(db, cfg, which)
    if path not in files:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"There is no {path} in {which}.")
    text = files[path]
    approval = setup.approval_statuses(db, cfg, {path: text}).get(path)
    return SetupFileText(path=path, content=text, sha256=bb.sha256(text), approval=approval)


async def _body(request: Request) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > bb.MAX_BUNDLE_BYTES:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE, "The upload is over the 20 MB bundle limit."
            )
    return bytes(data)


# -- one skill, document, sub-agent or script ----------------------------------------------
@router.post("/agent-setup/{scope}/recognize", response_model=SetupFound)
async def recognize(
    scope: str,
    request: Request,
    db: Db,
    ctx: OptionalSignIn,
    filename: Annotated[str, Query(min_length=1, max_length=300)],
    hint: Annotated[str, Query(max_length=20)] = "",
) -> SetupFound:
    """What is this file (raw bytes)? A skill, a document, a sub-agent, a script, or a zip with
    one or several of them. Saves nothing; ``PUT .../item`` does."""
    await run_in_threadpool(_open, db, scope, ctx)
    await let_go(db)
    data = await _body(request)
    found = await run_in_threadpool(items.recognize, filename, data, hint)
    inside = items.list_items(found.files, {}) if found.kind == items.SEVERAL else []
    return SetupFound(
        **{k: v for k, v in found.__dict__.items() if k != "args"},
        args=[SetupScriptArg(**a.__dict__) for a in found.args],
        items=[SetupItem(**i.__dict__) for i in inside],
    )


@router.put("/agent-setup/{scope}/item", response_model=SetupPage)
def put_item(scope: str, body: SetupItemIn, db: Db, ctx: OptionalSignIn) -> SetupPage:
    """Add or change one of them. With ``live`` it counts for new investigations at once, and
    other changes that are not live yet go on waiting."""
    cfg, project, who = _open(db, scope, ctx)
    how = {"live": body.live, "actor": who.actor, "role": who.role}
    if body.kind == items.SEVERAL:
        setup.save_files(db, cfg, project, body.files or {}, _check_ctx(db, cfg), **how)
    else:
        spec = items.Spec(
            kind=body.kind,
            name=body.name,
            description=body.description,
            text=body.text,
            files=body.files,
            args=None if body.args is None else [bb.ScriptArg(**a.model_dump()) for a in body.args],
        )
        setup.save_item(db, cfg, project, spec, _check_ctx(db, cfg), **how)
    db.commit()
    return _page(db, project, who)


@router.delete("/agent-setup/{scope}/item", response_model=SetupPage)
def delete_item(
    scope: str,
    db: Db,
    ctx: OptionalSignIn,
    kind: Annotated[str, Query(max_length=20)],
    name: Annotated[str, Query(max_length=300)] = "",
    live: bool = False,
) -> SetupPage:
    cfg, project, who = _open(db, scope, ctx)
    how = {"live": live, "actor": who.actor, "role": who.role}
    setup.delete_item(db, cfg, project, kind, name, _check_ctx(db, cfg), **how)
    db.commit()
    return _page(db, project, who)


# -- the files behind them -----------------------------------------------------------------
@router.put("/agent-setup/{scope}/draft/file", response_model=SetupPage)
def put_file(
    scope: str,
    body: SetupFileIn,
    db: Db,
    ctx: OptionalSignIn,
    path: Annotated[str, Query(max_length=bb.MAX_PATH)],
) -> SetupPage:
    cfg, project, who = _open(db, scope, ctx)
    setup.put_file(db, cfg, project, path, body.content, actor=who.actor, role=who.role)
    db.commit()
    return _page(db, project, who)


@router.delete("/agent-setup/{scope}/draft/file", response_model=SetupPage)
def delete_file(
    scope: str,
    db: Db,
    ctx: OptionalSignIn,
    path: Annotated[str, Query(max_length=bb.MAX_PATH)],
) -> SetupPage:
    """Delete a file, or a folder with everything in it (``skills/x/``)."""
    cfg, project, who = _open(db, scope, ctx)
    setup.delete_path(db, cfg, project, path, actor=who.actor, role=who.role)
    db.commit()
    return _page(db, project, who)


@router.post("/agent-setup/{scope}/draft/upload", response_model=SetupPage)
async def upload(
    scope: str,
    request: Request,
    db: Db,
    ctx: OptionalSignIn,
    path: Annotated[str | None, Query(max_length=bb.MAX_PATH)] = None,
    prefix: Annotated[str, Query(max_length=bb.MAX_PATH)] = "",
) -> SetupPage:
    """Upload one text file (``?path=``, raw bytes) or a zip of files (into ``prefix``)."""
    cfg, project, who = await run_in_threadpool(_open, db, scope, ctx)
    await let_go(db)
    data = await _body(request)

    def put() -> SetupPage:
        db.refresh(cfg)  # someone may have saved a file in the meantime
        if path:
            clean = bb.clean_path(path)
            new = {clean: bb.decode_text(data, clean)}
        else:
            new = bb.read_zip(data, prefix)
        setup.put_files(db, cfg, project, new, actor=who.actor, role=who.role)
        db.commit()
        return _page(db, project, who)

    return await run_in_threadpool(put)


@router.post("/agent-setup/{scope}/draft/discard", response_model=SetupPage)
def discard(scope: str, db: Db, ctx: OptionalSignIn) -> SetupPage:
    cfg, project, who = _open(db, scope, ctx)
    setup.discard_draft(db, cfg, project, actor=who.actor, role=who.role)
    db.commit()
    return _page(db, project, who)


@router.post("/agent-setup/{scope}/draft/from/{number}", response_model=SetupPage)
def draft_from(scope: str, number: int, db: Db, ctx: OptionalSignIn) -> SetupPage:
    """Start the draft from an older version, to change it before publishing."""
    cfg, project, who = _open(db, scope, ctx)
    setup.restore_into_draft(db, cfg, project, number, actor=who.actor, role=who.role)
    db.commit()
    return _page(db, project, who)


@router.post("/agent-setup/{scope}/publish", response_model=SetupPage)
def publish(scope: str, body: SetupPublishIn, db: Db, ctx: OptionalSignIn) -> SetupPage:
    cfg, project, who = _open(db, scope, ctx)
    setup.publish(db, cfg, project, body.note, _check_ctx(db, cfg), actor=who.actor, role=who.role)
    db.commit()
    return _page(db, project, who)


@router.post("/agent-setup/{scope}/versions/{number}/live", response_model=SetupPage)
def make_live(scope: str, number: int, db: Db, ctx: OptionalSignIn) -> SetupPage:
    """Make a published version live again (roll back)."""
    cfg, project, who = _open(db, scope, ctx)
    setup.make_live(db, cfg, project, number, actor=who.actor, role=who.role)
    db.commit()
    return _page(db, project, who)


@router.get("/agent-setup/{scope}/diff", response_model=SetupDiff)
def get_diff(scope: str, db: Db, ctx: OptionalSignIn, old: str = "live", new: str = "draft"):
    cfg, _, _ = _open(db, scope, ctx)
    files = setup.diff(setup.files_of(db, cfg, old), setup.files_of(db, cfg, new))
    return SetupDiff(old=old, new=new, files=[SetupDiffFile(**f) for f in files])


@router.get("/agent-setup/{scope}/download")
def download(scope: str, db: Db, ctx: OptionalSignIn, which: str = "live") -> Response:
    """The files as a zip (a backup, or to edit elsewhere and upload again)."""
    cfg, project, _ = _open(db, scope, ctx)
    files = setup.files_of(db, cfg, which)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, text in sorted(files.items()):
            zf.writestr(path, text)
    name = f"lumina-agent-setup-{project.key if project else 'global'}-{which}.zip"
    return Response(
        buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.get("/agent-setup/{scope}/investigations", response_model=list[InvestigationBrief])
def candidates(scope: str, db: Db, ctx: OptionalSignIn, q: str = "") -> list[InvestigationBrief]:
    """Investigations a test run can copy: the project's (any project's for global)."""
    _, project, _ = _open(db, scope, ctx)
    rows, _ = investigations.search(
        db, investigations.Filters(q=q[:200], project=project), limit=30
    )
    usable = [i for i in rows if i.status != "preparing" and i.files_deleted_at is None]
    return [_brief(db, i) for i in usable]


@router.post("/agent-setup/{scope}/test-runs", response_model=SetupTestRunOut, status_code=201)
def start_test_run(
    scope: str, body: SetupTestRunIn, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> SetupTestRunOut:
    from lumina.harness import turns  # noqa: PLC0415

    cfg, _, who = _open(db, scope, ctx)
    of = investigations.get_investigation(db, body.investigation_id)
    if of.test_run:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Pick a real investigation.")
    inv = setup.start_test_run(db, settings, cfg, body.source, of, actor=who.actor, role=who.role)
    db.commit()
    turns.wake()
    return _test_run_out(db, inv)


# -- script approvals (LUMINA Admin) -------------------------------------------------------
def _approval_out(db: Db, row: ScriptApproval, content: bool = False) -> ScriptApprovalOut:
    return ScriptApprovalOut(
        id=row.id,
        path=row.path,
        sha256=row.sha256,
        status=row.status,
        requested_by=row.requested_by,
        requested_at=row.requested_at,
        decided_by=row.decided_by,
        decided_at=row.decided_at,
        reason=row.reason,
        bytes=len(row.content.encode("utf-8")),
        content=row.content if content else None,
        **setup.approval_place(db, row),
    )


@router.get("/admin/scripts", response_model=list[ScriptApprovalOut])
def list_scripts(db: Db, _: Admin, status_filter: str | None = Query(None, alias="status")):
    return [_approval_out(db, r) for r in setup.list_approvals(db, status_filter)]


@router.get("/admin/scripts/{approval_id}", response_model=ScriptApprovalOut)
def get_script(approval_id: uuid.UUID, db: Db, _: Admin) -> ScriptApprovalOut:
    row = db.get(ScriptApproval, approval_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That script approval doesn't exist.")
    return _approval_out(db, row, content=True)


@router.post("/admin/scripts/{approval_id}/approve", response_model=ScriptApprovalOut)
def approve_script(
    approval_id: uuid.UUID, body: ScriptDecisionIn, db: Db, admin: Admin
) -> ScriptApprovalOut:
    row = setup.decide(db, approval_id, True, body.reason, actor=admin.actor)
    db.commit()
    return _approval_out(db, row, content=True)


@router.post("/admin/scripts/{approval_id}/reject", response_model=ScriptApprovalOut)
def reject_script(
    approval_id: uuid.UUID, body: ScriptDecisionIn, db: Db, admin: Admin
) -> ScriptApprovalOut:
    row = setup.decide(db, approval_id, False, body.reason, actor=admin.actor)
    db.commit()
    return _approval_out(db, row, content=True)


# -- the Python sandbox (LUMINA Admin) -----------------------------------------------------
def _sandbox_out(cfg: sandbox.SandboxConfig) -> SandboxOut:
    return SandboxOut(**cfg.__dict__, engines=sandbox.engines())


@router.get("/admin/sandbox", response_model=SandboxOut)
def get_sandbox(db: Db, _: Admin) -> SandboxOut:
    return _sandbox_out(sandbox.get_sandbox(db))


@router.put("/admin/sandbox", response_model=SandboxOut)
def put_sandbox(body: SandboxSettings, db: Db, admin: Admin) -> SandboxOut:
    return _sandbox_out(sandbox.save_sandbox(db, body.model_dump(), admin.actor, admin.role))


@router.post("/admin/sandbox/test", response_model=SandboxTestOut)
def test_sandbox(db: Db, settings: AppSettings, _: Admin) -> SandboxTestOut:
    """Run a small script in the sandbox as set now: Python version, libraries, and that
    there is no network and the inputs are read-only."""
    cfg = sandbox.get_sandbox(db)
    if cfg.engine == "off":
        return SandboxTestOut(ok=False, text="The sandbox is off. Pick an engine first.")
    result = sandbox.self_test(cfg, settings.home)
    ok = (
        not result.error
        and result.exit_code == 0
        and "REACHABLE" not in result.stdout
        and "WRITABLE" not in result.stdout
    )
    return SandboxTestOut(ok=ok, text=result.text())
