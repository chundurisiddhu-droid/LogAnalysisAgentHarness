"""Routes for starting an investigation: tickets, attachments, uploads, investigations."""

import uuid
from collections.abc import Sequence
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select

from lumina import jobs
from lumina.api.investigations import start_out
from lumina.api.public import graph_brief
from lumina.config import Settings
from lumina.db import let_go
from lumina.errors import Conflict
from lumina.files.rules import Classifier, FileRules, attachment_hint
from lumina.graphs import choice
from lumina.harness import turns
from lumina.identity import AppSettings, Db, User, UserName
from lumina.models import (
    AgentType,
    DownloadStatus,
    GraphVersion,
    InventoryStatus,
    Investigation,
    InvestigationFile,
    Project,
    ProjectStatus,
    Question,
    Report,
    StoredFile,
    Ticket,
    TicketAttachment,
    TicketPost,
    Turn,
    Upload,
)
from lumina.reports import service as reports
from lumina.reports import source, template
from lumina.schemas import (
    AttachmentOut,
    CodeGapOut,
    CommentOut,
    DownloadRequest,
    FileTreeOut,
    FlowStageOut,
    InvestigationBrief,
    InvestigationCreate,
    InvestigationFileOut,
    InvestigationList,
    InvestigationOut,
    Limits,
    MissingOut,
    ProjectStats,
    QuestionItem,
    QuestionOut,
    ReportBrief,
    RunFromOut,
    RunGroupOut,
    RunOut,
    TicketFetch,
    TicketOut,
    TicketPostOut,
    TicketTagOut,
    TurnOut,
    UploadCreate,
    UploadOut,
)
from lumina.services import (
    added_files,
    file_tree,
    flow,
    investigations,
    people,
    projects,
    runs,
    source_code,
    stored_files,
    ticket_posts,
    ticket_tags,
    tickets,
    trackers,
    uploads,
)
from lumina.trackers.comments import by_lumina

router = APIRouter(prefix="/api/v1", tags=["intake"])


def _usable_project(db: Db, key: str) -> Project:
    project = projects.get_live_project_by_key(db, key)
    if project.status == ProjectStatus.locked:
        reason = f": {project.locked_reason}" if project.locked_reason else ""
        raise Conflict(f"{project.name} is locked{reason}.")
    return project


def _rules(project: Project) -> FileRules:
    return FileRules.from_json(project.file_rules)


def _attachment_out(item: tickets.Shown, rules: FileRules) -> AttachmentOut:
    att = item.att
    hint = attachment_hint(item.name, rules)
    stored: StoredFile | None = att.stored
    return AttachmentOut(
        id=att.id,
        filename=item.name,
        parts=[p.filename for p in item.parts],
        size=item.size,
        mime_type=att.mime_type,
        author=att.author,
        created=item.created,
        present=att.present,
        tag=hint.tag,
        tag_why=hint.why,
        suggested=hint.suggested and att.present,
        locked=hint.locked,
        download_status=att.download_status,
        bytes_done=att.bytes_done,
        download_error=att.download_error,
        inventory_status=stored.inventory_status if stored else None,
        inventory_error=stored.inventory_error if stored else "",
        kind=stored.kind if stored and stored.inventory_status == InventoryStatus.ready else None,
        entry_count=stored.entry_count if stored else 0,
        unpacked_size=stored.unpacked_size if stored else 0,
    )


def _brief(db: Db, inv: Investigation) -> InvestigationBrief:
    count = db.scalar(
        select(func.count())
        .select_from(InvestigationFile)
        .where(InvestigationFile.investigation_id == inv.id)
    )
    group = runs.group(db, inv)
    return InvestigationBrief(
        id=inv.id,
        project_key=inv.project.key,
        project_name=inv.project.name,
        ticket_key=inv.ticket_key,
        title=inv.title,
        status=inv.status,
        status_detail=inv.status_detail,
        agent=inv.agent,
        model_name=inv.model_name,
        started_by=inv.started_by,
        mine=people.started(inv, people.caller_of(db)),
        created_at=inv.created_at,
        input_bytes=inv.input_bytes,
        file_count=count or 0,
        cost=float(inv.cost or 0),
        cost_missing=inv.cost_missing,
        input_tokens=inv.input_tokens,
        output_tokens=inv.output_tokens,
        report_version=inv.report_version,
        root_cause_label=inv.root_cause_label,
        root_cause=inv.root_cause,
        test_run=inv.test_run,
        started_via=inv.started_via,
        files_deleted_at=inv.files_deleted_at,
        files_deleted_by=inv.files_deleted_by,
        run_number=inv.run_number,
        run_group=RunGroupOut.model_validate(group) if group else None,
    )


def _ticket_out(db: Db, ticket: Ticket) -> TicketOut:
    project = projects.get_project(db, ticket.project_id)
    rules = _rules(project)
    previous = investigations.previous_for_ticket(db, project, ticket.key)
    names = ticket.versions or [] if choice.is_on(db) else []
    graph = choice.find(names, choice.offered(db, project.id)) if names else None
    return TicketOut(
        id=ticket.id,
        project_key=project.key,
        key=ticket.key,
        url=ticket.url,
        summary=ticket.summary,
        description=ticket.description,
        status=ticket.status,
        priority=ticket.priority,
        component=ticket.component,
        reporter=ticket.reporter,
        created=ticket.created,
        fetched_at=ticket.fetched_at,
        comments=[CommentOut(**c, by_lumina=by_lumina(c["body"])) for c in ticket.comments],
        attachments=[_attachment_out(a, rules) for a in tickets.shown(ticket)],
        investigations=[_brief(db, i) for i in previous],
        versions=names,
        graph_version_id=graph.id if graph else None,
    )


@router.get("/limits", response_model=Limits)
def limits(settings: AppSettings) -> Limits:
    return Limits(
        max_file_bytes=settings.max_file_bytes,
        max_investigation_bytes=settings.max_investigation_bytes,
        max_upload_bytes=settings.max_upload_bytes,
        archive_max_depth=settings.archive_max_depth,
        upload_chunk_bytes=uploads.CHUNK_SIZE,
    )


# --- Tickets ------------------------------------------------------------------------------


@router.post("/projects/{key}/tickets/fetch", response_model=TicketOut)
def fetch_ticket(
    key: str, body: TicketFetch, user: UserName, db: Db, settings: AppSettings
) -> TicketOut:
    """Fetch a ticket (key or link) from the project's tracker. Cached for a few minutes."""
    project = _usable_project(db, key)
    ticket = tickets.fetch(db, settings, project, body.ref, user, body.refresh)
    db.commit()
    return _ticket_out(db, ticket)


@router.get("/tickets/{ticket_id}", response_model=TicketOut)
def get_ticket(ticket_id: uuid.UUID, db: Db) -> TicketOut:
    return _ticket_out(db, tickets.get_ticket(db, ticket_id))


@router.post("/tickets/{ticket_id}/downloads", response_model=TicketOut)
def download_attachments(
    ticket_id: uuid.UUID, body: DownloadRequest, _: UserName, db: Db, settings: AppSettings
) -> TicketOut:
    """Download and look inside these attachments. Downloads are kept per ticket."""
    ticket = tickets.get_ticket(db, ticket_id)
    _usable_project(db, projects.get_project(db, ticket.project_id).key)
    tickets.request_downloads(db, settings, ticket, list(body.attachment_ids))
    db.commit()
    jobs.wake()
    return _ticket_out(db, ticket)


def _tree(
    settings: Settings,
    source: str,
    item_id: uuid.UUID,
    name: str,
    stored: StoredFile | None,
    waiting_error: str,
    rules: FileRules,
) -> FileTreeOut:
    if stored is None:
        state = "failed" if waiting_error else "waiting"
        return FileTreeOut(
            source=source, id=item_id, name=name, state=state, error=waiting_error, tree=None
        )
    if stored.inventory_status in (InventoryStatus.pending, InventoryStatus.working):
        return FileTreeOut(
            source=source, id=item_id, name=name, state="looking", error="", tree=None
        )
    if stored.inventory_status == InventoryStatus.failed:
        return FileTreeOut(
            source=source,
            id=item_id,
            name=name,
            state="failed",
            error=stored.inventory_error,
            tree=None,
        )
    found = stored_files.read_inventory(settings, stored.sha256)
    tree = file_tree.build_tree(name, found, Classifier(rules))
    return FileTreeOut(
        source=source,
        id=item_id,
        name=name,
        state="ready" if tree else "failed",
        error="" if tree else "The file list is missing. Download the file again.",
        tree=tree,
    )


@router.get("/attachments/{attachment_id}/tree", response_model=FileTreeOut)
def attachment_tree(attachment_id: uuid.UUID, db: Db, settings: AppSettings) -> FileTreeOut:
    att = db.get(TicketAttachment, attachment_id)
    if att is None:
        raise Conflict("That attachment is gone. Fetch the ticket again.")
    project = projects.get_project(db, att.ticket.project_id)
    error = att.download_error if att.download_status == DownloadStatus.failed else ""
    name = tickets.shown_as(att).name
    return _tree(settings, "attachment", att.id, name, att.stored, error, _rules(project))


# --- Uploads ------------------------------------------------------------------------------


def _upload_out(upload: Upload) -> UploadOut:
    stored = upload.stored
    return UploadOut(
        id=upload.id,
        filename=upload.filename,
        size=upload.size,
        received=upload.received,
        status=upload.status,
        uploaded_by=upload.uploaded_by,
        error=upload.error,
        inventory_status=stored.inventory_status if stored else None,
        inventory_error=stored.inventory_error if stored else "",
        kind=stored.kind if stored and stored.inventory_status == InventoryStatus.ready else None,
        unpacked_size=stored.unpacked_size if stored else 0,
        chunk_size=uploads.CHUNK_SIZE,
    )


@router.post("/uploads", response_model=UploadOut, status_code=status.HTTP_201_CREATED)
def create_upload(body: UploadCreate, user: UserName, db: Db, settings: AppSettings) -> UploadOut:
    """Start an upload. Then PUT the bytes in chunks and POST .../complete. A split zip is one
    upload: ``parts`` says what comes one after the other."""
    project = _usable_project(db, body.project_key)
    parts = [(p.name, p.size) for p in body.parts]
    upload = uploads.create(db, settings, project, body.filename, body.size, user, parts)
    db.commit()
    return _upload_out(upload)


@router.get("/uploads/{upload_id}", response_model=UploadOut)
def get_upload(upload_id: uuid.UUID, db: Db) -> UploadOut:
    return _upload_out(uploads.get_upload(db, upload_id))


@router.put("/uploads/{upload_id}", response_model=UploadOut)
async def put_upload_chunk(
    upload_id: uuid.UUID,
    request: Request,
    db: Db,
    settings: AppSettings,
    offset: Annotated[int, Query(ge=0)],
) -> UploadOut:
    """Send the next chunk (raw bytes) at ``offset``. After an error, GET the upload to see
    where to continue."""
    upload = await run_in_threadpool(uploads.get_upload, db, upload_id)
    await let_go(db)
    await uploads.write_chunk(settings, upload, offset, request.stream())
    await run_in_threadpool(db.commit)
    return await run_in_threadpool(_upload_out, upload)


@router.post("/uploads/{upload_id}/complete", response_model=UploadOut)
def complete_upload(upload_id: uuid.UUID, db: Db) -> UploadOut:
    upload = uploads.complete(db, uploads.get_upload(db, upload_id))
    db.commit()
    jobs.wake()
    return _upload_out(upload)


@router.delete("/uploads/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_upload(upload_id: uuid.UUID, db: Db, settings: AppSettings) -> None:
    uploads.remove(db, settings, uploads.get_upload(db, upload_id))
    db.commit()


@router.get("/uploads/{upload_id}/tree", response_model=FileTreeOut)
def upload_tree(upload_id: uuid.UUID, db: Db, settings: AppSettings) -> FileTreeOut:
    upload = uploads.get_upload(db, upload_id)
    project = projects.get_project(db, upload.project_id)
    error = ""
    if upload.status == "failed":
        error = upload.error or "The upload failed. Upload the file again."
    stored = upload.stored if upload.status == "ready" else None
    return _tree(settings, "upload", upload.id, upload.filename, stored, error, _rules(project))


# --- Investigations -----------------------------------------------------------------------


def _file_out(f: InvestigationFile, numbers: dict[int, int]) -> InvestigationFileOut:
    out = InvestigationFileOut.model_validate(f)
    if f.turn_id is not None:
        out.turn_number, out.waiting = numbers.get(f.turn_id), f.told_turn_id is None
    return out


def investigation_out(db: Db, settings: AppSettings, inv: Investigation) -> InvestigationOut:
    brief = _brief(db, inv)
    ticket = db.get(Ticket, inv.ticket_id) if inv.ticket_id else None
    rows = db.scalars(select(Turn).where(Turn.investigation_id == inv.id).order_by(Turn.number))
    all_turns = [TurnOut.model_validate(t) for t in rows]
    numbers = {t.id: t.number for t in all_turns}
    graph = db.get(GraphVersion, inv.graph_version_id) if inv.graph_version_id else None
    return InvestigationOut(
        **brief.model_dump(),
        ticket_url=ticket.url if ticket else None,
        description=inv.description,
        additional_request=inv.additional_request,
        comment_ids=list(inv.comment_ids or []),
        updated_at=inv.updated_at,
        files=[_file_out(f, numbers) for f in inv.files],
        missing=[
            MissingOut(
                missing=m.missing,
                would_decide=m.would_decide,
                files=[f.input_path for f in m.files],
                good_run=m.good_run,
            )
            for m in added_files.missing(db, inv)
        ],
        stages=[FlowStageOut.model_validate(s) for s in flow.of(inv)],
        model_id=inv.model_id,
        turns=all_turns,
        question=_question_out(turns.open_question(db, inv)),
        reports=report_briefs(db, inv),
        graph=graph_brief(graph, bool(source_code.has_copy(db, [graph.id]))) if graph else None,
        logs_versions=inv.logs_versions or [],
        other_software=choice.other_software(inv.logs_versions, graph),
        start=start_out(db, settings, inv),
        runs=_runs_out(db, runs.of(db, inv)),
        run_from=_run_from(inv),
        **_test_fields(db, inv),
    )


def _runs_out(db: Db, all_runs: list[Investigation]) -> list[RunOut]:
    out = [_run_out(r) for r in all_runs]
    if len({r.graph_version_id for r in all_runs}) > 1:
        for run, shown in zip(all_runs, out, strict=True):
            graph = db.get(GraphVersion, run.graph_version_id) if run.graph_version_id else None
            shown.software = graph.software_version if graph else ""
    return out


def _run_out(run: Investigation) -> RunOut:
    return RunOut(
        id=run.id,
        number=run.run_number,
        agent=run.agent,
        model_name=run.model_name,
        started_by=run.started_by,
        created_at=run.created_at,
        status=run.status,
        report_version=run.report_version,
        root_cause_label=run.root_cause_label,
        stands=run.run_stands,
    )


def _run_from(inv: Investigation) -> RunFromOut | None:
    f = inv.run_from
    return RunFromOut(id=f["id"], number=f["run"], said=len(f["said"])) if f else None


def _test_fields(db: Db, inv: Investigation) -> dict[str, Any]:
    """What a test run of an agent setup copies and tests (phase 6)."""
    if not inv.test_run:
        return {}
    from lumina.agentsetup.service import label  # noqa: PLC0415

    of = db.get(Investigation, inv.test_of_id) if inv.test_of_id else None
    turn = db.scalar(
        select(Turn).where(Turn.investigation_id == inv.id).order_by(Turn.number.desc()).limit(1)
    )
    return {
        "test_of_id": of.id if of else None,
        "test_of_title": of.title if of else None,
        "test_setup": label(turn.config_versions) if turn and turn.config_versions else None,
    }


def ticket_post_out(post: TicketPost) -> TicketPostOut:
    return TicketPostOut(
        state=ticket_posts.state_of(post),
        tracker=trackers.LABELS[post.tracker_type],
        ticket_key=post.ticket_key,
        url=post.url if post.url.startswith("http") else "",
        posted_by=post.posted_by,
        posted_at=post.created_at,
    )


def ticket_tag_out(tag: ticket_tags.Shown) -> TicketTagOut:
    return TicketTagOut(
        state=tag.state,
        tracker=trackers.LABELS[tag.tracker_type],
        ticket_key=tag.ticket_key,
        tag=tag.tag,
        url=tag.url if tag.url.startswith("http") else "",
        by=tag.by,
        at=tag.at,
        error=tag.error,
    )


def report_brief(
    report: Report,
    views: int = 0,
    post_to: str = "",
    posted: TicketPost | None = None,
    tag: ticket_tags.Shown | None = None,
) -> ReportBrief:
    return ReportBrief(
        version=report.version,
        created_at=report.created_at,
        turn_number=report.turn_number,
        requested_by=report.requested_by,
        agent=report.agent,
        model_name=report.model_name,
        label=report.root_cause_label,
        cause=template.by_template_id(report.template_id).cause_title,
        root_cause=report.root_cause,
        summary=report.summary,
        views=views,
        graph_label=report.graph_label,
        post_to=post_to,
        posted=ticket_post_out(posted) if posted else None,
        ticket_tag=ticket_tag_out(tag) if tag else None,
        gaps=[
            CodeGapOut(
                id=g["id"],
                statement=g["statement"],
                label=source.label_of(g),
                refs=[r for r in g["does"]["refs"] if r.startswith("code:")],
            )
            for g in (report.content or {}).get(source.GAP) or []
        ],
    )


def report_briefs(
    db: Db, inv: Investigation, items: Sequence[Report] | None = None
) -> list[ReportBrief]:
    """All report versions, or only ``items``."""
    items = reports.list_reports(db, inv) if items is None else items
    ids = [r.id for r in items]
    counts = reports.view_counts(db, ids)
    post_to = ticket_posts.post_to(db, inv, items)
    posts = ticket_posts.posts_of(db, ids)
    tags = ticket_tags.shown(db, inv, items)
    return [
        report_brief(r, counts.get(r.id, 0), post_to.get(r.id, ""), posts.get(r.id), tags.get(r.id))
        for r in items
    ]


def _question_out(q: Question | None) -> QuestionOut | None:
    if q is None:
        return None
    return QuestionOut(
        id=q.id,
        turn_id=q.turn_id,
        status=q.status,
        questions=[QuestionItem(**i) for i in q.questions.get("items", [])],
        created_at=q.created_at,
    )


@router.post(
    "/investigations", response_model=InvestigationOut, status_code=status.HTTP_201_CREATED
)
def start_investigation(
    body: InvestigationCreate, user: User, db: Db, settings: AppSettings
) -> InvestigationOut:
    project = projects.get_live_project_by_key(db, body.project_key)
    inv = investigations.create(
        db,
        settings,
        project=project,
        user=user,
        ticket_id=body.ticket_id,
        description=body.description,
        additional_request=body.additional_request,
        agent=body.agent,
        model_id=body.model_id,
        comment_ids=body.comment_ids,
        files=[
            investigations.FilePick(f.source, f.id, f.member, good_run=f.good_run)
            for f in body.files
        ],
        graph_version_id=body.graph_version_id,
    )
    db.commit()
    jobs.wake()
    return investigation_out(db, settings, inv)


@router.get("/investigations/search", response_model=InvestigationList)
def search_investigations(
    db: Db,
    q: str = "",
    project: str | None = None,
    agent: AgentType | None = None,
    status: Annotated[
        str | None,
        Query(pattern="^(active|preparing|queued|running|waiting|completed|failed|cancelled)$"),
    ] = None,
    label: Annotated[str | None, Query(pattern="^(confirmed|hypothesis|none)$")] = None,
    started_by: str | None = None,
    mine: bool = False,
    days: Annotated[int | None, Query(ge=1, le=3650)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> InvestigationList:
    """``mine``: only what the caller started, also in one of its later runs."""
    who = people.caller_of(db)
    if mine and who is None:
        return InvestigationList(items=[], total=0)
    proj = projects.get_live_project_by_key(db, project) if project else None
    rows, total = investigations.search(
        db,
        investigations.Filters(
            q=q[:200],
            project=proj,
            agent=agent,
            status=status,
            label=label,
            started_by=started_by,
            mine=who if mine else None,
            days=days,
        ),
        limit=limit,
        offset=offset,
    )
    return InvestigationList(items=[_brief(db, r) for r in rows], total=total)


@router.get("/stats", response_model=list[ProjectStats])
def project_stats(db: Db) -> list[ProjectStats]:
    return [ProjectStats(**row) for row in investigations.stats(db)]


@router.get("/investigations", response_model=list[InvestigationBrief])
def list_investigations(
    db: Db,
    project: str | None = None,
    ticket: str | None = None,
    active: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[InvestigationBrief]:
    proj = projects.get_live_project_by_key(db, project) if project else None
    rows = investigations.list_investigations(
        db,
        project=proj,
        ticket_key=ticket,
        statuses=investigations.ACTIVE if active else None,
        limit=limit,
    )
    return [_brief(db, r) for r in rows]


@router.get("/investigations/{investigation_id}", response_model=InvestigationOut)
def get_investigation(
    investigation_id: uuid.UUID, db: Db, settings: AppSettings
) -> InvestigationOut:
    return investigation_out(db, settings, investigations.get_investigation(db, investigation_id))
