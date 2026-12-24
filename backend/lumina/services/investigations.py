"""Starting an investigation: check the inputs and limits, then prepare its workspace.

The workspace is ``data/investigations/<id>/`` in the central folder::

    inputs/ticket/<attachment>/...      ticked files from the ticket's attachments
    inputs/uploads/<file>/...           ticked files the user uploaded
    inputs/manifest.json                every input file: where it came from, size, why
    inputs/ticket.md                    ticket, description, extra request, picked comments
    notes/, history/, .lumina/          the agent's notes, full tool results, its own state

Once the inputs are ready, the first agent turn is queued (lumina.harness.turns).
"""

import json
import os
import shutil
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from lumina import jobs
from lumina.config import Settings
from lumina.errors import Conflict, Invalid, LuminaError, NotFound
from lumina.files import archives
from lumina.files.rules import Classifier, FileRules
from lumina.harness import trace, turns
from lumina.models import (
    AgentType,
    CodeQuestion,
    DownloadStatus,
    GraphStatus,
    GraphVersion,
    InventoryStatus,
    Investigation,
    InvestigationFile,
    InvestigationStatus,
    LlmModel,
    Project,
    ProjectStatus,
    StoredFile,
    Ticket,
    TicketAttachment,
    TurnKind,
    Upload,
)
from lumina.services import people, stored_files
from lumina.services.people import Caller

ACTIVE = (
    InvestigationStatus.preparing,
    InvestigationStatus.queued,
    InvestigationStatus.running,
    InvestigationStatus.waiting,
)


def workspace(settings: Settings, investigation_id: uuid.UUID) -> Path:
    return settings.data_dir / "investigations" / str(investigation_id)


MAX_NOTE = 256 * 1024  # bytes of one note shown


@dataclass
class Note:
    path: str  # as the agent sees it: /notes/...
    size: int
    content: str
    truncated: bool


def read_notes(root: Path) -> Iterator[Note]:
    """The files the agent wrote under /notes; none if the folder is gone."""
    folder = root / "notes"
    for f in sorted(folder.rglob("*")) if folder.is_dir() else ():
        if not f.is_file() or f.is_symlink():
            continue
        size = f.stat().st_size
        with f.open("rb") as fh:
            raw = fh.read(MAX_NOTE)
        yield Note(
            path="/" + str(f.relative_to(root)).replace("\\", "/"),
            size=size,
            content=raw.decode("utf-8", errors="replace"),
            truncated=size > MAX_NOTE,
        )


def size_text(n: int) -> str:
    if n >= 1024**3:
        return f"{n / 1024**3:.2f} GB"
    if n >= 1024**2:
        return f"{n / 1024**2:.0f} MB"
    return f"{n / 1024:.0f} KB"


@dataclass
class FilePick:
    source: str  # attachment | upload
    id: uuid.UUID
    member: str = ""


@dataclass
class _Resolved:
    source: str
    source_id: uuid.UUID
    source_name: str
    stored: StoredFile
    member: str
    size: int
    why: str


def get_investigation(db: Session, investigation_id: Any) -> Investigation:
    inv = db.get(Investigation, investigation_id)
    if inv is None:
        raise NotFound("Investigation not found.")
    return inv


def files_deleted_text(inv: Investigation) -> str:
    """What to tell someone who wants to go on with an investigation without its files."""
    if inv.files_deleted_at is None:
        return ""
    day = inv.files_deleted_at.strftime("%d %b %Y").lstrip("0")
    return (
        f"The log files of this investigation were deleted on {day} by {inv.files_deleted_by}, "
        "so it can't be continued. Its report, chat and notes stay readable. Start a new "
        "investigation to look into it again."
    )


def list_investigations(
    db: Session,
    project: Project | None = None,
    ticket_key: str | None = None,
    statuses: tuple[str, ...] | None = None,
    limit: int = 50,
) -> list[Investigation]:
    query = (
        select(Investigation)
        .where(Investigation.test_run.is_(False))  # test runs stay on the agent setup page
        .order_by(Investigation.created_at.desc())
        .limit(limit)
    )
    if statuses:
        query = query.where(Investigation.status.in_(statuses))
    if project is not None:
        query = query.where(Investigation.project_id == project.id)
    if ticket_key is not None:
        query = query.where(Investigation.ticket_key == ticket_key)
    return list(db.scalars(query).unique())


def _resolve(
    db: Session,
    settings: Settings,
    project: Project,
    ticket: Ticket | None,
    pick: FilePick,
    classifier: Classifier,
) -> _Resolved:
    if pick.source == "attachment":
        att = db.get(TicketAttachment, pick.id)
        if att is None or ticket is None or att.ticket_id != ticket.id:
            raise Invalid("A picked attachment is not on this ticket.")
        if att.download_status != DownloadStatus.ready or att.stored is None:
            raise Invalid(f"{att.filename} is not downloaded yet.")
        stored, name = att.stored, att.filename
    elif pick.source == "upload":
        upload = db.get(Upload, pick.id)
        if upload is None or upload.project_id != project.id or upload.status == "removed":
            raise Invalid("A picked upload doesn't exist in this project.")
        if upload.status != "ready" or upload.stored is None:
            raise Invalid(f"{upload.filename} hasn't finished uploading.")
        stored, name = upload.stored, upload.filename
    else:
        raise Invalid("Files come from an attachment or an upload.")

    held = stored_files.hold(db, stored.sha256)
    if held is None or not stored_files.blob_path(settings, held.sha256).is_file():
        again = "Download" if pick.source == "attachment" else "Upload"
        raise Invalid(f"{name} was deleted to free the disk. {again} it again.")
    stored = held
    if stored.inventory_status != InventoryStatus.ready:
        raise Invalid(f"LUMINA is still looking inside {name}. Try again in a moment.")
    inv = stored_files.read_inventory(settings, stored.sha256)
    if inv is None:
        raise Invalid(f"LUMINA can't read the file list of {name}. Download it again.")

    if pick.member == "":
        openable = inv["kind"] == "archive" and (inv.get("entries") or not inv.get("error"))
        if openable:
            raise Invalid(f"Pick files inside {name}, not the whole archive.")
        sniff = inv.get("sniff") or {}
        size = int(inv.get("size") or stored.size)
        verdict = classifier.classify(name, size, sniff)
    else:
        entry = archives.find_member(inv, pick.member)
        if entry is None:
            raise Invalid(f"{pick.member} is not in {name}.")
        if entry["kind"] == "archive" and (entry.get("entries") or not entry.get("error")):
            raise Invalid(f"Pick files inside {pick.member}, not the whole archive.")
        size = int(entry.get("size") or 0)
        verdict = classifier.classify(pick.member, size, entry.get("sniff") or {})
    if verdict.locked:
        raise Invalid(f"{pick.member or name}: {verdict.text}. It can't be used yet.")
    if size > settings.max_file_bytes:
        raise Invalid(
            f"{pick.member or name} is {size_text(size)} after unpacking, more than the "
            f"{size_text(settings.max_file_bytes)} limit per file."
        )
    return _Resolved(pick.source, pick.id, name, stored, pick.member, size, verdict.why)


def _unique(name: str, used: set[str]) -> str:
    candidate, n = name, 2
    while candidate.lower() in used:
        stem, dot, ext = name.partition(".")
        candidate = f"{stem} ({n}){dot}{ext}"
        n += 1
    used.add(candidate.lower())
    return candidate


def create(
    db: Session,
    settings: Settings,
    *,
    project: Project,
    user: Caller,
    ticket_id: uuid.UUID | None,
    description: str,
    additional_request: str,
    agent: str,
    model_id: uuid.UUID | None,
    comment_ids: list[str],
    files: list[FilePick],
    started_via: str = "ui",
) -> Investigation:
    if project.status == ProjectStatus.locked:
        reason = f": {project.locked_reason}" if project.locked_reason else ""
        raise Conflict(f"{project.name} is locked{reason}. New investigations can't start.")
    if agent not in {a.value for a in AgentType}:
        raise Invalid("Pick the agent: RCA, RCA + FTA, or FTA.")
    description = description.strip()
    if not description:
        raise Invalid("Describe the bug (or fetch the ticket, which fills it in).")

    model = db.get(LlmModel, model_id) if model_id else project.default_model
    if model is None or not model.enabled:
        raise Invalid("Pick a model to run with. This project has no default model.")

    ticket = None
    if ticket_id is not None:
        ticket = db.get(Ticket, ticket_id)
        if ticket is None or ticket.project_id != project.id:
            raise Invalid("That ticket is not in this project. Fetch it again.")
    known_comments = {str(c["id"]) for c in (ticket.comments if ticket else [])}
    picked_comments = [str(c) for c in comment_ids]
    if any(c not in known_comments for c in picked_comments):
        raise Invalid("A picked comment is not on the ticket. Fetch it again.")

    # RCA and RCA + FTA work from what the logs show; FTA can work without (AT-9).
    if not files and agent != AgentType.fta:
        raise Invalid(
            "Add at least one log file: tick files from the ticket, or upload your own. Only "
            "the FTA agent can start without logs."
        )
    classifier = Classifier(FileRules.from_json(project.file_rules))
    seen: set[tuple[str, uuid.UUID, str]] = set()
    resolved: list[_Resolved] = []
    for pick in files:
        key = (pick.source, pick.id, pick.member)
        if key in seen:
            continue
        seen.add(key)
        resolved.append(_resolve(db, settings, project, ticket, pick, classifier))
    total = sum(r.size for r in resolved)
    if total > settings.max_investigation_bytes:
        raise Invalid(
            f"The ticked files are {size_text(total)} after unpacking, more than the "
            f"{size_text(settings.max_investigation_bytes)} limit per investigation. "
            "Untick some files."
        )

    title = (ticket.summary if ticket and ticket.summary else description.splitlines()[0])[:200]
    inv = Investigation(
        project_id=project.id,
        ticket_id=ticket.id if ticket else None,
        ticket_key=ticket.key if ticket else None,
        title=title,
        description=description,
        additional_request=additional_request.strip(),
        agent=agent,
        model_id=model.id,
        model_name=model.name,
        comment_ids=picked_comments,
        input_bytes=total,
        started_by=user.name,
        started_by_id=user.person_id,
        started_via=started_via,
        status_detail="Copying and unpacking the ticked files."
        if resolved
        else "Getting the ticket ready.",
        # The graph that is live now stays this investigation's graph (docs/08).
        graph_version_id=db.scalar(
            select(GraphVersion.id).where(
                GraphVersion.project_id == project.id, GraphVersion.status == GraphStatus.live
            )
        ),
    )
    tops: dict[tuple[str, uuid.UUID], str] = {}
    used: dict[str, set[str]] = {"ticket": set(), "uploads": set()}
    for position, r in enumerate(resolved):
        folder = "ticket" if r.source == "attachment" else "uploads"
        if (r.source, r.source_id) not in tops:
            tops[(r.source, r.source_id)] = _unique(r.source_name, used[folder])
        top = tops[(r.source, r.source_id)]
        inner = r.member.replace(archives.SEPARATOR, "/")
        path = f"{folder}/{top}" + (f"/{inner}" if inner else "")
        inv.files.append(
            InvestigationFile(
                position=position,
                source=r.source,
                source_id=r.source_id,
                source_name=r.source_name,
                sha256=r.stored.sha256,
                member=r.member,
                size=r.size,
                input_path=path,
                why=r.why,
            )
        )
    db.add(inv)
    db.flush()
    jobs.enqueue(db, "prepare_investigation", {"investigation_id": str(inv.id)})
    return inv


@dataclass
class Filters:
    q: str = ""
    project: Project | None = None
    agent: str | None = None
    status: str | None = None  # a status, or "active"
    label: str | None = None  # confirmed | hypothesis | none
    started_by: str | None = None
    days: int | None = None


def search(
    db: Session, f: Filters, limit: int = 50, offset: int = 0
) -> tuple[list[Investigation], int]:
    """The dashboard's filters and search, newest first, with the total count. Test runs
    of an agent setup are left out."""
    query = select(Investigation).where(Investigation.test_run.is_(False))
    if f.project is not None:
        query = query.where(Investigation.project_id == f.project.id)
    if f.agent:
        query = query.where(Investigation.agent == f.agent)
    if f.status == "active":
        query = query.where(Investigation.status.in_(ACTIVE))
    elif f.status:
        query = query.where(Investigation.status == f.status)
    if f.label == "none":
        query = query.where(Investigation.report_version.is_(None))
    elif f.label:
        query = query.where(Investigation.root_cause_label == f.label)
    if f.started_by:
        query = query.where(func.lower(Investigation.started_by) == f.started_by.strip().lower())
    if f.days:
        query = query.where(Investigation.created_at >= datetime.now(UTC) - timedelta(days=f.days))
    for word in f.q.split()[:8]:
        like = f"%{word.replace('%', '').replace('_', '')}%"
        query = query.where(
            or_(
                Investigation.ticket_key.ilike(like),
                Investigation.title.ilike(like),
                Investigation.root_cause.ilike(like),
                Investigation.description.ilike(like),
                Investigation.started_by.ilike(like),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(Investigation.created_at.desc()).limit(limit).offset(offset)
    ).unique()
    return list(rows), total


def stats(db: Session) -> list[dict[str, Any]]:
    """Per-project counts for the dashboard (live projects, with or without investigations)."""
    inv = Investigation
    rows = db.execute(
        select(
            Project.key,
            Project.name,
            Project.status,
            func.count(inv.id),
            func.count(case((inv.status.in_(ACTIVE), 1))),
            func.count(case((inv.status == InvestigationStatus.completed, 1))),
            func.count(case((inv.status == InvestigationStatus.failed, 1))),
            func.count(case((inv.root_cause_label == "confirmed", 1))),
            func.count(case((inv.root_cause_label == "hypothesis", 1))),
            func.count(case(((inv.id.is_not(None)) & (inv.report_version.is_(None)), 1))),
            func.coalesce(func.sum(inv.cost), 0),
            func.max(inv.created_at),
        )
        .select_from(Project)
        .outerjoin(inv, (inv.project_id == Project.id) & inv.test_run.is_(False))
        .where(Project.deleted_at.is_(None))
        .group_by(Project.id)
        .order_by(Project.name)
    )
    keys = (
        "key",
        "name",
        "status",
        "total",
        "active",
        "completed",
        "failed",
        "confirmed",
        "hypothesis",
        "no_report",
        "cost",
        "last_at",
    )
    asked = {
        key: (count, float(cost))
        for key, count, cost in db.execute(
            select(Project.key, func.count(CodeQuestion.id), func.sum(CodeQuestion.cost))
            .join(CodeQuestion, CodeQuestion.project_id == Project.id)
            .where(Project.deleted_at.is_(None))
            .group_by(Project.key)
        )
    }
    out = []
    for r in rows:
        questions, cost = asked.get(r[0], (0, 0.0))
        out.append(
            dict(zip(keys, r, strict=True)) | {"cost": float(r[10]) + cost, "questions": questions}
        )
    return out


def previous_for_ticket(db: Session, project: Project, ticket_key: str) -> list[Investigation]:
    return list_investigations(db, project=project, ticket_key=ticket_key, limit=20)


# --- Preparing the workspace -------------------------------------------------------------


def _ticket_markdown(inv: Investigation, ticket: Ticket | None) -> str:
    lines = [f"# {inv.title}", ""]
    if ticket is not None:
        lines += [
            f"- Ticket: {ticket.key} ({ticket.url})",
            f"- Status: {ticket.status or '-'} · Priority: {ticket.priority or '-'}",
            f"- Component: {ticket.component or '-'} · Reporter: {ticket.reporter or '-'}",
            f"- Created: {ticket.created.isoformat() if ticket.created else '-'}",
            "",
        ]
    else:
        lines += ["- No ticket: the user's own files only.", ""]
    lines += ["## Bug description", "", inv.description, ""]
    if inv.additional_request:
        lines += ["## Additional request", "", inv.additional_request, ""]
    if ticket is not None and inv.comment_ids:
        picked = set(inv.comment_ids)
        lines += ["## Comments picked by the user", ""]
        for c in ticket.comments:
            if str(c["id"]) in picked:
                lines += [
                    f"### {c.get('author') or '?'}, {c.get('created') or ''}",
                    "",
                    c["body"],
                    "",
                ]
    lines += [f"Started by {inv.started_by} with {inv.model_name}, agent {inv.agent}.", ""]
    return "\n".join(lines)


def _prepare_failed(ctx: jobs.JobContext, payload: dict[str, Any], error: str) -> None:
    with ctx.sessions() as db:
        inv = db.get(Investigation, payload["investigation_id"])
        if inv is not None:
            inv.status = InvestigationStatus.failed
            inv.status_detail = f"Preparing the files failed: {error}"
            db.commit()


@jobs.handler("prepare_investigation", on_failure=_prepare_failed)
def run_prepare(ctx: jobs.JobContext, payload: dict[str, Any]) -> None:
    settings = ctx.settings
    lim = stored_files.limits(settings)
    with ctx.sessions() as db:
        inv = db.get(Investigation, payload["investigation_id"])
        if inv is None or inv.status != InvestigationStatus.preparing:
            return
        root = workspace(settings, inv.id)
        inputs = root / "inputs"
        if inputs.exists():
            shutil.rmtree(inputs)  # a retry after a restart starts clean
        inputs.mkdir(parents=True)

        groups: dict[str, list[InvestigationFile]] = {}
        for f in inv.files:
            groups.setdefault(f.sha256, []).append(f)
        for sha, items in groups.items():
            blob = stored_files.blob_path(settings, sha)
            whole = [f for f in items if f.member == ""]
            for f in whole:
                archives.link_or_copy(blob, inputs / f.input_path)
                f.size = (inputs / f.input_path).stat().st_size
            members = [f for f in items if f.member]
            if not members:
                continue
            found = stored_files.read_inventory(settings, sha)
            if found is None:
                raise archives.ArchiveError(f"The file list of {items[0].source_name} is missing")
            written = archives.extract_members(
                blob,
                items[0].source_name,
                found,
                stored_files.cache_dir(settings, sha),
                {f.member: inputs / f.input_path for f in members},
                lim,
            )
            for f in members:
                f.size = written[f.member]

        total = sum(f.size for f in inv.files)
        if total > settings.max_investigation_bytes:
            raise archives.ArchiveError(
                f"the files unpacked to {size_text(total)}, more than the limit"
            )
        manifest = [
            {
                "path": f.input_path,
                "size": f.size,
                "source": f.source,
                "from": f.source_name,
                "member": f.member,
                "why": f.why,
            }
            for f in inv.files
        ]
        (inputs / "manifest.json").write_text(json.dumps(manifest, indent=2))
        ticket = db.get(Ticket, inv.ticket_id) if inv.ticket_id else None
        tmp = inputs / "ticket.md.tmp"
        tmp.write_text(_ticket_markdown(inv, ticket))
        os.replace(tmp, inputs / "ticket.md")
        inv.input_bytes = total
        inv.status = InvestigationStatus.queued
        try:
            turns.enqueue(db, inv, TurnKind.start, people.starter(inv), channel=inv.started_via)
        except LuminaError as exc:
            inv.status = InvestigationStatus.failed
            inv.status_detail = f"Inputs ready, but the agent can't start: {exc.message}"
        db.commit()
    trace.notify()
    turns.wake()
