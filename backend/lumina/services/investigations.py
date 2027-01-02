"""Starting an investigation: check the inputs and limits, then prepare its workspace.

The workspace is ``data/investigations/<id>/`` in the central folder::

    inputs/ticket/<attachment>/...      ticked files from the ticket's attachments
    inputs/uploads/<file>/...           ticked files the user uploaded
    inputs/manifest.json                every input file: where it came from, size, why
    inputs/ticket.md                    ticket, description, extra request, picked comments
    notes/, history/, .lumina/          the agent's notes, full tool results, its own state

The inputs are put together in ``.lumina/`` and moved to their place when all of them are there. In
the same moment the first agent turn is queued (lumina.harness.turns). Before that, Cancel stops the
work within about a second, and Try again starts it from the beginning.

Files that come later, with a message or an answer, are in ``added_files.py``.
"""

import errno
import json
import logging
import os
import shutil
import uuid
from collections.abc import Callable, Iterator
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import ColumnElement, and_, case, exists, func, or_, select
from sqlalchemy.orm import Session, aliased

from lumina import jobs
from lumina.config import Settings
from lumina.errors import Conflict, Invalid, LuminaError, NotFound
from lumina.files import archives
from lumina.files.rules import Classifier, FileRules
from lumina.graphs import choice
from lumina.harness import trace, turns
from lumina.models import (
    AgentType,
    CodeQuestion,
    DownloadStatus,
    InventoryStatus,
    Investigation,
    InvestigationFile,
    InvestigationStatus,
    LlmModel,
    Project,
    ProjectStatus,
    SkillUsage,
    StoredFile,
    Ticket,
    TicketAttachment,
    Turn,
    TurnKind,
    Upload,
)
from lumina.services import flow, good_runs, people, starting, stored_files, tickets
from lumina.services.people import Caller
from lumina.trackers.comments import by_lumina

log = logging.getLogger("lumina.investigations")

ACTIVE = (
    InvestigationStatus.preparing,
    InvestigationStatus.queued,
    InvestigationStatus.running,
    InvestigationStatus.waiting,
)


PREPARING = "Copying and unpacking the ticked files."
PREPARING_TICKET = "Getting the ticket ready."
# Above such a comment in ticket.md, so that the agent doesn't take its own earlier conclusion for
# something a person saw.
LUMINA_COMMENT = (
    "(LUMINA wrote this comment. It is the summary of an earlier report, not a new observation.)",
    "",
)


def workspace(settings: Settings, investigation_id: uuid.UUID) -> Path:
    return settings.data_dir / "investigations" / str(investigation_id)


HIDDEN = {".lumina"}  # LUMINA's own files in it


def inside(root: Path, path: str) -> Path:
    """A path as the agent and people see it (``/inputs/...``), as a file or folder on disk."""
    parts = [p for p in path.strip().split("/") if p]
    if any(p in ("..", ".") for p in parts) or (parts and parts[0] in HIDDEN):
        raise NotFound("No such file.")
    target = root.joinpath(*parts)
    if not target.resolve().is_relative_to(root.resolve()):
        raise NotFound("No such file.")
    return target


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
    gap: str = ""  # added later: the missing item of the report it is for
    good_run: bool = False  # a log of a run that worked (services/good_runs.py)


@dataclass
class _Resolved:
    source: str
    source_id: uuid.UUID
    source_name: str
    stored: StoredFile
    member: str
    size: int
    why: str
    gap: str = ""
    good_run: bool = False


def get_investigation(db: Session, investigation_id: Any) -> Investigation:
    inv = db.get(Investigation, investigation_id)
    if inv is None:
        raise NotFound("Investigation not found.")
    people.check_open(db, inv.project_id)
    return inv


def _files_deleted(inv: Investigation) -> str:
    day = inv.files_deleted_at.strftime("%d %b %Y").lstrip("0") if inv.files_deleted_at else "?"
    return f"The log files of this investigation were deleted on {day} by {inv.files_deleted_by}"


def no_log_text(inv: Investigation) -> str:
    """What to tell someone who wants to look at a log that was deleted."""
    if inv.files_deleted_at is None:
        return ""
    return f"{_files_deleted(inv)}. A report keeps a copy of the lines it cites."


def files_deleted_text(inv: Investigation) -> str:
    """What to tell someone who wants to go on with an investigation without its files."""
    if inv.files_deleted_at is None:
        return ""
    return (
        f"{_files_deleted(inv)}, so it can't be continued. Its report, chat and notes stay "
        "readable. Start a new investigation to look into it again."
    )


# --- Lists ---------------------------------------------------------------------------------
# An investigation that was run more than once is one row: the run that stands for it
# (services/runs.py). Test runs stay on the agent setup page.


# The same for all runs of an investigation, to count it once.
WHOLE = func.coalesce(Investigation.run_group_id, Investigation.id)


def _listed(db: Session) -> tuple[ColumnElement[bool], ...]:
    return (
        Investigation.test_run.is_(False),
        Investigation.run_stands.is_(True),
        people.opens(db, Investigation.project_id),
    )


def _any_run(condition: Callable[[Any], ColumnElement[bool]]) -> ColumnElement[bool]:
    """Does it hold for the row, or for another run of the same investigation?"""
    other = aliased(Investigation)
    return or_(
        condition(Investigation),
        exists().where(other.run_group_id == Investigation.run_group_id, condition(other)),
    )


def _last_started() -> ColumnElement[Any]:
    """When its newest run was started: that is what "newest first" goes by."""
    other = aliased(Investigation)
    newest = (
        select(func.max(other.created_at))
        .where(other.run_group_id == Investigation.run_group_id)
        .correlate(Investigation)
        .scalar_subquery()
    )
    return func.greatest(Investigation.created_at, newest)


def _has_status(status: str) -> ColumnElement[bool]:
    """A list shows the status of the run at work, if there is one."""
    if status in ACTIVE:
        return _any_run(lambda i: i.status == status)
    return and_(Investigation.status == status, ~_any_run(lambda i: i.status.in_(ACTIVE)))


def list_investigations(
    db: Session,
    project: Project | None = None,
    ticket_key: str | None = None,
    statuses: tuple[str, ...] | None = None,
    limit: int = 50,
) -> list[Investigation]:
    query = select(Investigation).where(*_listed(db)).order_by(_last_started().desc()).limit(limit)
    if statuses:
        query = query.where(_any_run(lambda i: i.status.in_(statuses)))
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
        item = tickets.shown_as(att)
        if item.att.id != att.id:
            raise Invalid(f"{att.filename} is a part of {item.name}. Pick files inside that one.")
        if att.download_status != DownloadStatus.ready or att.stored is None:
            raise Invalid(f"{item.name} is not downloaded yet.")
        stored, name = att.stored, item.name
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
        if inv.get("one_part"):
            raise Invalid(f"{name}: {inv['error']}")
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
    return _Resolved(
        pick.source,
        pick.id,
        name,
        stored,
        pick.member,
        size,
        verdict.why,
        pick.gap,
        pick.good_run,
    )


def resolve(
    db: Session,
    settings: Settings,
    project: Project,
    ticket: Ticket | None,
    picks: list[FilePick],
    have: list[InvestigationFile] | None = None,
) -> list[_Resolved]:
    """The picked files, checked one by one and together with those the investigation has. Holds
    each stored file until the caller commits."""
    have = have or []
    classifier = Classifier(FileRules.from_json(project.file_rules))
    there = {(f.sha256, f.member): f for f in have}
    seen: set[tuple[str, uuid.UUID, str]] = set()
    resolved: list[_Resolved] = []
    for pick in picks:
        key = (pick.source, pick.id, pick.member)
        if key in seen:
            continue
        seen.add(key)
        r = _resolve(db, settings, project, ticket, pick, classifier)
        same = there.get((r.stored.sha256, r.member))
        if same is not None:
            raise Invalid(
                f"{r.member or r.source_name} is already in this investigation, as "
                f"/inputs/{same.input_path}. Take it out of the files to add."
            )
        resolved.append(r)
    old = sum(f.size for f in have)
    total = old + sum(r.size for r in resolved)
    if total > settings.max_investigation_bytes:
        raise Invalid(
            f"The ticked files are {size_text(total)} after unpacking, more than the "
            f"{size_text(settings.max_investigation_bytes)} limit per investigation. "
            "Untick some files."
            if not have
            else f"With these files the investigation would have {size_text(total)}, more than the "
            f"limit of {size_text(settings.max_investigation_bytes)}. It has {size_text(old)} "
            "already. Take some files out."
        )
    return resolved


def input_files(
    resolved: list[_Resolved], have: list[InvestigationFile] | None = None
) -> list[InvestigationFile]:
    """A row for each file, with its place under ``inputs/``. The files that are there keep theirs,
    because reports cite them; another file of the same archive goes next to them."""
    tops: dict[tuple[str, uuid.UUID], str] = {}
    used: dict[str, set[str]] = {"ticket": set(), "uploads": set()}
    for f in have or []:
        folder, top = f.input_path.split("/")[:2]
        tops[(f.source, f.source_id)] = top
        used[folder].add(top.lower())
    first = max((f.position for f in have or []), default=-1) + 1
    places = _Places([f.input_path for f in have or []])
    out = []
    for position, r in enumerate(resolved, start=first):
        folder = "ticket" if r.source == "attachment" else "uploads"
        if (r.source, r.source_id) not in tops:
            tops[(r.source, r.source_id)] = _unique(r.source_name, used[folder])
        top = tops[(r.source, r.source_id)]
        inner = r.member.replace(archives.SEPARATOR, "/")
        out.append(
            InvestigationFile(
                position=position,
                source=r.source,
                source_id=r.source_id,
                source_name=r.source_name,
                sha256=r.stored.sha256,
                member=r.member,
                size=r.size,
                input_path=places.add(f"{folder}/{top}" + (f"/{inner}" if inner else "")),
                why=r.why,
                good_run=r.good_run,
            )
        )
    return out


class _Places:
    """Paths that can all be there together. In an archive a file and a folder may have one
    name, and a name may be longer than the disk takes."""

    def __init__(self, paths: list[str]) -> None:
        self.files: set[str] = set()
        self.folders: set[str] = set()
        for path in paths:
            self._note(path)

    def _note(self, path: str) -> None:
        self.files.add(path)
        parts = path.split("/")
        self.folders.update("/".join(parts[:n]) for n in range(1, len(parts)))

    def add(self, path: str) -> str:
        done = ""
        parts = path.split("/")
        for at, part in enumerate(parts, start=1):
            name, n = _short(part), 2
            while done + name in self.files or (at == len(parts) and done + name in self.folders):
                stem, dot, ext = part.rpartition(".")
                name = _short(f"{stem} ({n}){dot}{ext}" if stem else f"{part} ({n})", f" ({n})")
                n += 1
            done += name + "/"
        self._note(done[:-1])
        return done[:-1]


def _short(name: str, number: str = "") -> str:
    """``name`` in the 255 bytes the disk takes, with its ending (and its ``number``) kept."""
    if len(name.encode()) <= 255:
        return name
    stem, dot, ext = name.rpartition(".")
    end = f"{number}{dot}{ext}" if len(ext) <= 10 else number
    return (stem or name).encode()[: 255 - len(end.encode())].decode(errors="ignore") + end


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
    agent: str | None = None,
    model_id: uuid.UUID | None,
    comment_ids: list[str],
    files: list[FilePick],
    started_via: str = "ui",
    graph_version_id: uuid.UUID | None = None,
) -> Investigation:
    """``graph_version_id``: the version of the code graph that a person chose, when there are
    several (graphs/choice.py)."""
    if project.status == ProjectStatus.locked:
        reason = f": {project.locked_reason}" if project.locked_reason else ""
        raise Conflict(f"{project.name} is locked{reason}. New investigations can't start.")
    agent = flow.agent_for(project, agent)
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

    # RCA and RCA + FTA work from what the logs show; the others can start without (AT-9).
    if not files and agent not in (AgentType.flow, AgentType.fta):
        raise Invalid(
            "Add at least one log file: tick files from the ticket, or upload your own. RCA and "
            "RCA + FTA can't start without logs."
        )
    resolved = resolve(db, settings, project, ticket, files)
    total = sum(r.size for r in resolved)

    # The graph that is live now, or the chosen one, stays this investigation's graph (docs/08).
    graph, logs_versions = choice.for_new(
        db, project.id, graph_version_id, ticket.versions if ticket else None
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
        graph_version_id=graph.id if graph else None,
        logs_versions=logs_versions,
    )
    inv.files.extend(input_files(resolved))
    good_runs.check(inv.files, inv.agent)
    db.add(inv)
    db.flush()
    begin(db, inv)
    return inv


def begin(db: Session, inv: Investigation) -> None:
    """Its files are to be prepared, and then the agent starts. Once the caller has committed."""
    logs = bool(inv.files)
    inv.status_detail = PREPARING if logs else PREPARING_TICKET
    inv.start_progress = starting.begin(logs)
    db.flush()
    _enqueue_prepare(db, inv)


def _enqueue_prepare(db: Session, inv: Investigation) -> None:
    payload = {"investigation_id": str(inv.id), "attempt": starting.attempt(inv)}
    jobs.enqueue(db, "prepare_investigation", payload)


def try_again(
    db: Session, inv: Investigation, by: Caller, model_id: uuid.UUID | None = None
) -> Turn | None:
    """Try a failed or cancelled investigation again. If its files were not prepared to the end,
    that starts from the beginning and there is no turn yet: the agent has nothing to go on with."""
    if turns.prepared(db, inv):
        return turns.retry(db, inv, by, model_id)
    turns.check_may_go_on(db, inv)
    if inv.status not in (InvestigationStatus.failed, InvestigationStatus.cancelled):
        raise Conflict("Only a failed or cancelled investigation can be tried again.")
    model = turns.model_for(db, inv, model_id)
    inv.model_id, inv.model_name = model.id, model.name
    logs = bool(inv.files)
    inv.start_progress = starting.begin(logs, starting.attempt(inv) + 1)
    inv.status = InvestigationStatus.preparing
    inv.status_detail = PREPARING if logs else PREPARING_TICKET
    _enqueue_prepare(db, inv)
    db.commit()
    jobs.wake()
    return None


@dataclass
class Filters:
    q: str = ""
    project: Project | None = None
    agent: str | None = None
    status: str | None = None  # a status, or "active"
    label: str | None = None  # confirmed | hypothesis | none
    started_by: str | None = None
    mine: Caller | None = None  # only what this caller started, in any of its runs
    days: int | None = None


def search(
    db: Session, f: Filters, limit: int = 50, offset: int = 0
) -> tuple[list[Investigation], int]:
    """The dashboard's filters and search, newest first, with the total count. Test runs
    of an agent setup are left out."""
    query = select(Investigation).where(*_listed(db))
    if f.project is not None:
        query = query.where(Investigation.project_id == f.project.id)
    if f.agent:
        query = query.where(Investigation.agent == f.agent)
    if f.status == "active":
        query = query.where(_any_run(lambda i: i.status.in_(ACTIVE)))
    elif f.status:
        query = query.where(_has_status(f.status))
    if f.label == "none":
        query = query.where(Investigation.report_version.is_(None))
    elif f.label:
        query = query.where(Investigation.root_cause_label == f.label)
    if f.started_by:
        who = f.started_by.strip().lower()
        query = query.where(_any_run(lambda i: func.lower(i.started_by) == who))
    if f.mine is not None:
        mine = select(Investigation.id).where(people.started_by(f.mine)).correlate(None)
        query = query.where(_any_run(lambda i: i.id.in_(mine)))
    if f.days:
        query = query.where(_last_started() >= datetime.now(UTC) - timedelta(days=f.days))
    for word in f.q.split()[:8]:
        query = query.where(
            or_(
                Investigation.ticket_key.icontains(word, autoescape=True),
                Investigation.title.icontains(word, autoescape=True),
                Investigation.root_cause.icontains(word, autoescape=True),
                Investigation.description.icontains(word, autoescape=True),
                Investigation.started_by.icontains(word, autoescape=True),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(_last_started().desc()).limit(limit).offset(offset)).unique()
    return list(rows), total


def stats(db: Session) -> list[dict[str, Any]]:
    """Per-project counts for GET /stats (the live projects that the caller may open, with or
    without investigations). An investigation with more runs counts once, with the root cause of
    the run that stands for it; what its runs cost is added up."""
    inv = Investigation
    all_runs = (
        select(
            inv.project_id,
            func.sum(inv.cost).label("cost"),
            func.max(inv.created_at).label("last_at"),
        )
        .where(inv.test_run.is_(False))
        .group_by(inv.project_id)
        .subquery()
    )
    rows = db.execute(
        select(
            Project.key,
            Project.name,
            Project.status,
            func.count(inv.id),
            func.count(case((_any_run(lambda i: i.status.in_(ACTIVE)), 1))),
            func.count(case((inv.status == InvestigationStatus.completed, 1))),
            func.count(case((inv.status == InvestigationStatus.failed, 1))),
            func.count(case((inv.root_cause_label == "confirmed", 1))),
            func.count(case((inv.root_cause_label == "hypothesis", 1))),
            func.count(case(((inv.id.is_not(None)) & (inv.report_version.is_(None)), 1))),
            all_runs.c.cost,
            all_runs.c.last_at,
        )
        .select_from(Project)
        .outerjoin(inv, and_(inv.project_id == Project.id, *_listed(db)))
        .outerjoin(all_runs, all_runs.c.project_id == Project.id)
        .where(Project.deleted_at.is_(None), people.opens(db, Project.id))
        .group_by(Project.id, all_runs.c.cost, all_runs.c.last_at)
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
    # The skill builder, and what questions about the code cost (releases 0.19 to 0.30).
    more: dict[str, float] = {}
    for table in (SkillUsage, CodeQuestion):
        for key, cost in db.execute(
            select(Project.key, func.sum(table.cost))
            .join(table, table.project_id == Project.id)
            .where(Project.deleted_at.is_(None))
            .group_by(Project.key)
        ):
            more[key] = more.get(key, 0.0) + float(cost)
    return [
        dict(zip(keys, r, strict=True)) | {"cost": float(r[10] or 0) + more.get(r[0], 0.0)}
        for r in rows
    ]


def previous_for_ticket(db: Session, project: Project, ticket_key: str) -> list[Investigation]:
    return list_investigations(db, project=project, ticket_key=ticket_key, limit=20)


# --- Preparing the workspace -------------------------------------------------------------


def request_part(request: str) -> str:
    """The user's request as ticket.md has it. The agent gets it as a message of its own too, which
    is what it follows: the ticket is only data."""
    return "\n".join(["## Additional request", "", *request.splitlines(), ""])


def _ticket_markdown(inv: Investigation, ticket: Ticket | None) -> str:
    lines = [f"# {inv.title}", ""]
    in_ticket = bool(ticket and ticket.versions and inv.logs_versions)
    if ticket is not None:
        lines += [
            f"- Ticket: {ticket.key} ({ticket.url})",
            f"- Status: {ticket.status or '-'} · Priority: {ticket.priority or '-'}",
            f"- Component: {ticket.component or '-'} · Reporter: {ticket.reporter or '-'}",
            f"- Created: {ticket.created.isoformat() if ticket.created else '-'}",
            *([f"- Software version: {', '.join(ticket.versions)}"] if in_ticket else []),
            "",
        ]
    else:
        lines += ["- No ticket: the user's own files only.", ""]
    lines += ["## Bug description", "", inv.description, ""]
    if inv.additional_request:
        lines += [request_part(inv.additional_request)]
    if ticket is not None and inv.comment_ids:
        picked = set(inv.comment_ids)
        lines += ["## Comments picked by the user", ""]
        for c in ticket.comments:
            if str(c["id"]) in picked:
                lines += [
                    f"### {c.get('author') or '?'}, {c.get('created') or ''}",
                    "",
                    *(LUMINA_COMMENT if by_lumina(c["body"]) else ()),
                    c["body"],
                    "",
                ]
    return "\n".join([*lines, *_started_line(inv)])


def _started_line(inv: Investigation) -> list[str]:
    """How every ticket.md ends."""
    return [f"Started by {inv.started_by} with {inv.model_name}, agent {inv.agent}.", ""]


EARLIER_CHAT = """## What people wrote earlier

People wrote this in the chat of an earlier investigation of the same bug. What that one found is \
left out on purpose, so that you look at the problem yourself. When a message speaks of something \
from there that you can't see, take from it only what it says about the bug."""


def ticket_text(settings: Settings, inv: Investigation) -> str:
    """The ticket as this investigation has it, without what LUMINA put under it: for another run,
    which gets the same text at the same line numbers."""
    if inv.run_from:
        return str(inv.run_from["ticket"])
    text = (workspace(settings, inv.id) / "inputs" / "ticket.md").read_text(encoding="utf-8")
    return text.rstrip("\n").rpartition("\n")[0]


def _run_markdown(inv: Investigation) -> str:
    """ticket.md of a later run (services/runs.py)."""
    lines = [inv.run_from["ticket"]]
    if inv.run_from["said"]:
        lines += [EARLIER_CHAT, ""]
    for s in inv.run_from["said"]:
        when = datetime.fromisoformat(s["at"]).astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
        lines += [f"### {s['author'] or '?'}, {when}", ""]
        if s["question"]:
            lines += [f"Answer to the question: {s['question']}", ""]
        lines += [s["text"], ""]
    return "\n".join([*lines, *_started_line(inv)])


class _NotWanted(Exception):
    """It was cancelled or deleted, or its files are prepared again by another job."""


def _attempt(payload: dict[str, Any]) -> int:
    return int(payload.get("attempt", 1))


def _wanted(inv: Investigation | None, payload: dict[str, Any]) -> bool:
    return (
        inv is not None
        and inv.status == InvestigationStatus.preparing
        and starting.attempt(inv) == _attempt(payload)
    )


def _prepare_failed(ctx: jobs.JobContext, payload: dict[str, Any], error: str) -> None:
    with ctx.sessions() as db:
        inv = db.get(Investigation, payload["investigation_id"])
        if inv is not None and _wanted(inv, payload):
            inv.status = InvestigationStatus.failed
            inv.status_detail = f"Preparing the files failed: {error}"
            db.commit()
    _clean_up(ctx, payload)


def _clean_up(ctx: jobs.JobContext, payload: dict[str, Any]) -> None:
    """Take away what an attempt unpacked, and the whole folder if someone deleted the
    investigation in the meantime."""
    with ctx.sessions() as db:
        deleted = db.get(Investigation, payload["investigation_id"]) is None
    root = workspace(ctx.settings, payload["investigation_id"])
    shutil.rmtree(root if deleted else _staging(ctx.settings, payload), ignore_errors=True)


def _staging(settings: Settings, payload: dict[str, Any]) -> Path:
    """Where one attempt puts the inputs together. Nobody sees them there."""
    root = workspace(settings, payload["investigation_id"])
    return root / ".lumina" / f"inputs-{_attempt(payload)}"


@jobs.handler("prepare_investigation", on_failure=_prepare_failed)
def run_prepare(ctx: jobs.JobContext, payload: dict[str, Any]) -> None:
    inv_id = uuid.UUID(payload["investigation_id"])
    staging = _staging(ctx.settings, payload)
    shutil.rmtree(staging, ignore_errors=True)  # what a job left that a restart cut off
    try:
        _prepare(ctx, inv_id, payload, staging)
    except _NotWanted:
        _clean_up(ctx, payload)
        log.info("Not prepared to the end: cancelled, deleted or started again")
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            raise archives.ArchiveError("the server's disk is full") from exc
        raise


def _prepare(
    ctx: jobs.JobContext, inv_id: uuid.UUID, payload: dict[str, Any], inputs: Path
) -> None:
    settings = ctx.settings
    with ctx.sessions() as db:
        inv = db.get(Investigation, inv_id)
        if inv is None or not _wanted(inv, payload):
            raise _NotWanted
        inputs.mkdir(parents=True)
        progress = starting.Progress(
            ctx.sessions, inv.id, inv.start_progress, lambda: _check_wanted(ctx, inv_id, payload)
        )
        earlier = _earlier_run(settings, inv)
        if inv.files:
            _unpack(settings, inv, inputs, progress, earlier)
        else:
            progress.step("ticket", PREPARING_TICKET)

        total = sum(f.size for f in inv.files)
        if total > settings.max_investigation_bytes:
            raise archives.ArchiveError(
                f"the files unpacked to {size_text(total)}, more than the limit"
            )
        write_manifest(inputs, inv.files)
        ticket = db.get(Ticket, inv.ticket_id) if inv.ticket_id else None
        text = _run_markdown(inv) if inv.run_from else _ticket_markdown(inv, ticket)
        (inputs / "ticket.md").write_text(text, encoding="utf-8")

        # From here on Cancel waits, and then finds the turn.
        db.execute(
            select(Investigation.id)
            .where(Investigation.id == inv_id)
            .with_for_update(key_share=True, of=Investigation)
        )
        db.refresh(inv, ["status", "start_progress"])
        if not _wanted(inv, payload):
            raise _NotWanted
        place = workspace(settings, inv.id) / "inputs"
        if place.exists():
            shutil.rmtree(place)  # half-prepared by a release before 0.18.0
        os.replace(inputs, place)
        if earlier is not None:
            _take_index(earlier, workspace(settings, inv.id))
        inv.input_bytes = total
        inv.start_progress = starting.prepared(inv)
        inv.status = InvestigationStatus.queued
        try:
            turns.enqueue(db, inv, TurnKind.start, people.starter(inv), channel=inv.started_via)
        except LuminaError as exc:
            inv.status = InvestigationStatus.failed
            inv.status_detail = f"Inputs ready, but the agent can't start: {exc.message}"
        db.commit()
    trace.notify()
    turns.wake()


def _check_wanted(ctx: jobs.JobContext, inv_id: uuid.UUID, payload: dict[str, Any]) -> None:
    with ctx.sessions() as db:
        if not _wanted(db.get(Investigation, inv_id), payload):
            raise _NotWanted


def write_manifest(inputs: Path, files: list[InvestigationFile]) -> None:
    """The list of the input files, for the agent."""
    manifest = [
        {
            "path": f.input_path,
            "size": f.size,
            "source": f.source,
            "from": f.source_name,
            "member": f.member,
            "why": f.why,
            **({"good_run": True} if f.good_run else {}),
        }
        for f in files
    ]
    tmp = inputs / "manifest.json.tmp"
    tmp.write_text(json.dumps(manifest, indent=2))
    os.replace(tmp, inputs / "manifest.json")


def _earlier_run(settings: Settings, inv: Investigation) -> Path | None:
    """The folder of the run that this one was started from."""
    return workspace(settings, inv.run_from["id"]) if inv.run_from else None


def _take_index(earlier: Path, root: Path) -> None:
    """The log index of the earlier run fits as long as the files are the same (the first turn
    checks that), and reading big logs again can take an hour. A link is enough: an index is never
    changed, a new one takes its place."""
    name = Path(".lumina") / "logs.sqlite"
    with suppress(OSError):  # there is none, or the disk can't link: the first turn makes one
        os.link(earlier / name, root / name)


def _unpack(
    settings: Settings,
    inv: Investigation,
    inputs: Path,
    progress: starting.Progress,
    earlier: Path | None,
) -> None:
    """Every ticked file to its place under ``inputs``."""
    total, done = sum(f.size for f in inv.files), 0
    progress.step("logs", PREPARING, total=total)

    def copied(name: str, size: int) -> None:
        nonlocal done
        done += size
        text = f"Unpacking the files: {size_text(done)} of {size_text(total)}."
        progress.tick(text, done=done, total=total, file=name.rsplit("/", 1)[-1])

    files = inv.files
    if earlier is not None:
        files = [f for f in files if not _take_file(earlier, inputs, f, copied)]
    unpack(settings, files, inputs, copied)


def _take_file(
    earlier: Path, inputs: Path, f: InvestigationFile, copied: Callable[[str, int], None]
) -> bool:
    """The file as the earlier run has it. Not when that run is waiting for it itself, or was
    deleted meanwhile: then it comes from the stored attachment or upload, like the first time."""
    src, dest = earlier / "inputs" / f.input_path, inputs / f.input_path
    try:
        st = src.stat()
        archives.link_or_copy(src, dest)
        os.utime(dest, ns=(st.st_atime_ns, st.st_mtime_ns))  # a copy: the log index looks at it
    except FileNotFoundError:
        return False
    f.size = st.st_size
    copied(f.source_name, f.size)
    return True


def unpack(
    settings: Settings,
    files: list[InvestigationFile],
    inputs: Path,
    copied: Callable[[str, int], None],
) -> None:
    """These files to their places under ``inputs``, each with its real size. ``copied`` hears of
    every piece that was written; it may raise to stop."""
    lim = stored_files.limits(settings)
    groups: dict[str, list[InvestigationFile]] = {}
    for f in files:
        groups.setdefault(f.sha256, []).append(f)
    for sha, items in groups.items():
        blob = stored_files.blob_path(settings, sha)
        for f in items:
            if f.member == "":
                archives.link_or_copy(blob, inputs / f.input_path)
                f.size = (inputs / f.input_path).stat().st_size
                copied(f.source_name, f.size)
        members = [f for f in items if f.member]
        if not members:
            _as_utf8(items, inputs, copied)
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
            copied,
        )
        for f in members:
            f.size = written[f.member]
        _as_utf8(items, inputs, copied)


def _as_utf8(
    files: list[InvestigationFile], inputs: Path, copied: Callable[[str, int], None]
) -> None:
    """The agent reads only UTF-8, so a log in UTF-16 gets it here."""
    for f in files:
        path = inputs / f.input_path
        if archives.to_utf8(path, lambda name=f.source_name: copied(name, 0)):
            f.size = path.stat().st_size
