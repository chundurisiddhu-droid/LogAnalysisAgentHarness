"""Deleting investigations and the files they hold, to free the disk (docs/13).

People delete; LUMINA never does it on its own. There are two kinds:

- ``files``: the log files, the log index and the agent's working state go. The report, chat,
  steps, notes and saved tool results stay readable, but nobody can continue the investigation.
- ``all``: the investigation goes with everything in it: reports, chat, steps, folder.

Test runs of an investigation (phase 6) are copies of its inputs: they go with it. An investigation
that was run more than once (services/runs.py) goes with all its runs, unless someone asks for one
run only.

An attachment or upload is stored once (``data/files``) however many tickets and investigations
use it. It is deleted only when no investigation that still has its files uses it. The workspace
can hold hard links to it, so bytes are counted per file on disk, not per name.

Files are first moved to ``data/trash`` in the same transaction as the database rows, and only
then removed: if the transaction fails they move back, and nothing is half deleted.
"""

import logging
import os
import shutil
import uuid
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import ColumnElement, and_, delete, exists, func, or_, select, update
from sqlalchemy.orm import Session, aliased

from lumina import audit
from lumina.config import Settings
from lumina.errors import Conflict, Forbidden, Invalid, LuminaError, NotFound
from lumina.harness import trace, turns
from lumina.models import (
    AdminRole,
    AgentConfigVersion,
    CodeQuestion,
    DownloadStatus,
    InventoryStatus,
    Investigation,
    InvestigationFile,
    InvestigationStatus,
    Project,
    ProjectStatus,
    Report,
    StoredFile,
    TicketAttachment,
    Turn,
    TurnStatus,
    Upload,
)
from lumina.services import people, runs, stored_files
from lumina.services.investigations import size_text, workspace
from lumina.services.people import Caller
from lumina.services.uploads import part_path

log = logging.getLogger("lumina.deletion")

FILES = "files"
ALL = "all"
MODES = (FILES, ALL)

# What a ``files`` delete leaves in the investigation's folder: small, and what the pages and
# the report point to. Everything else there is a log, made from the logs, or the agent's state.
KEEP = frozenset({"notes", "history", "reports", "scripts"})
KEEP_INPUTS = frozenset({"ticket.md", "manifest.json"})
WORKING = (
    InvestigationStatus.preparing,
    InvestigationStatus.queued,
    InvestigationStatus.running,
)
# A download or upload this fresh may be on someone's "New investigation" page right now.
IN_HAND = timedelta(hours=24)


# --- Moving files out, and counting what that frees ---------------------------------------


def trash_root(settings: Settings) -> Path:
    return settings.data_dir / "trash"


class _Trash:
    """Files moved aside by one transaction: gone for good after ``purge``, or put back."""

    def __init__(self, settings: Settings) -> None:
        self.dir = trash_root(settings) / uuid.uuid4().hex
        self._moved: list[tuple[Path, Path]] = []

    def take(self, path: Path) -> None:
        if not os.path.lexists(path):
            return
        self.dir.mkdir(parents=True, exist_ok=True)
        target = self.dir / str(len(self._moved))
        os.rename(path, target)
        self._moved.append((path, target))

    def undo(self) -> None:
        for path, target in reversed(self._moved):
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                os.rename(target, path)
            except OSError:
                log.exception("Couldn't put %s back; it is in %s", path, target)
        self._moved.clear()

    def purge(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)


def purge_trash(settings: Settings) -> None:
    """Remove what a stop of LUMINA in the middle of a delete left behind (at start)."""
    root = trash_root(settings)
    if not root.is_dir():
        return
    for child in root.iterdir():
        log.warning("Finishing a delete that was cut off: %s", child)
        shutil.rmtree(child, ignore_errors=True)


def _doomed(root: Path, mode: str) -> list[Path]:
    """What goes from an investigation's folder."""
    if not root.is_dir():
        return []
    if mode == ALL:
        return [root]
    out = [p for p in root.iterdir() if p.name not in KEEP and p.name != "inputs"]
    inputs = root / "inputs"
    if inputs.is_dir():
        out += [p for p in inputs.iterdir() if p.name not in KEEP_INPUTS]
    return out


def _blob_paths(settings: Settings, sha: str) -> list[Path]:
    return [
        stored_files.blob_path(settings, sha),
        stored_files.inventory_path(settings, sha),
        stored_files.cache_dir(settings, sha),
    ]


def _stats(path: Path) -> Iterator[os.stat_result]:
    try:
        if path.is_dir() and not path.is_symlink():
            for child in os.scandir(path):
                yield from _stats(Path(child.path))
        else:
            yield path.lstat()
    except OSError:  # gone in the meantime, or never there
        return


def freed_bytes(paths: Iterable[Path]) -> int:
    """How much disk removing these paths frees. A file with another name that stays (a hard
    link from a workspace to the stored attachment, or the other way) frees nothing."""
    seen: Counter[tuple[int, int]] = Counter()
    size: dict[tuple[int, int], tuple[int, int]] = {}
    for path in paths:
        for st in _stats(path):
            key = (st.st_dev, st.st_ino)
            seen[key] += 1
            size[key] = (st.st_size, st.st_nlink)
    return sum(n for key, (n, links) in size.items() if seen[key] >= links)


# --- Stored attachments and uploads -------------------------------------------------------


def _used(sha: Any, leaving: Iterable[uuid.UUID] = ()) -> ColumnElement[bool]:
    """An investigation that still has its files (and isn't leaving) uses this stored file."""
    return exists().where(
        InvestigationFile.sha256 == sha,
        InvestigationFile.investigation_id == Investigation.id,
        Investigation.files_deleted_at.is_(None),
        Investigation.id.not_in(list(leaving)),
    )


def _in_hand(sha: Any, cutoff: datetime, sources: Iterable[uuid.UUID] = ()) -> ColumnElement[bool]:
    """Downloaded or uploaded a short while ago, by something else than ``sources`` (the
    attachments and uploads of the investigation being deleted)."""
    skip = list(sources)
    return or_(
        exists().where(
            TicketAttachment.sha256 == sha,
            TicketAttachment.downloaded_at > cutoff,
            TicketAttachment.id.not_in(skip),
        ),
        exists().where(
            Upload.sha256 == sha,
            Upload.status != "removed",
            Upload.completed_at > cutoff,
            Upload.id.not_in(skip),
        ),
    )


def _still_looking(cutoff: datetime) -> ColumnElement[bool]:
    """LUMINA is looking inside it at the moment (a job works on its files)."""
    return and_(
        StoredFile.inventory_status.in_([InventoryStatus.pending, InventoryStatus.working]),
        StoredFile.created_at > cutoff,
    )


def _releasable(
    db: Session, shas: set[str], leaving: set[uuid.UUID], sources: set[uuid.UUID]
) -> list[str]:
    """Which of these stored files nothing needs once the investigations have left."""
    if not shas:
        return []
    cutoff = datetime.now(UTC) - IN_HAND
    sha = StoredFile.sha256
    return list(
        db.scalars(
            select(sha)
            .where(
                sha.in_(shas),
                ~_used(sha, leaving),
                ~_in_hand(sha, cutoff, sources),
                ~_still_looking(cutoff),
            )
            .order_by(sha)
        )
    )


def _release(
    db: Session, settings: Settings, shas: Iterable[str], sources: set[uuid.UUID] = frozenset()
) -> int:
    """Delete each stored file that nothing uses any more. Returns the bytes freed.

    One transaction per file. The row is locked first, and whoever starts to use a stored
    file holds the same row (``stored_files.hold``), so a file can't go while an
    investigation that uses it is being created. The caller has committed its own work."""
    freed = 0
    for sha in sorted(shas):
        trash = _Trash(settings)
        try:
            stored = db.scalar(select(StoredFile).where(StoredFile.sha256 == sha).with_for_update())
            if stored is None or not _releasable(db, {sha}, set(), sources):
                db.rollback()
                continue
            paths = _blob_paths(settings, sha)
            size = freed_bytes(paths)
            for path in paths:
                trash.take(path)
            # The next person who wants this attachment downloads it again.
            db.execute(
                update(TicketAttachment)
                .where(TicketAttachment.sha256 == sha)
                .values(
                    sha256=None,
                    download_status=DownloadStatus.none,
                    bytes_done=0,
                    downloaded_at=None,
                )
            )
            db.execute(
                update(Upload).where(Upload.sha256 == sha).values(sha256=None, status="removed")
            )
            db.execute(delete(StoredFile).where(StoredFile.sha256 == sha))
            db.commit()
        except OSError as exc:  # Windows: a file that is open can't be moved
            db.rollback()
            trash.undo()
            log.warning("Stored file %s is not deleted: %s", sha, exc)
            continue
        except Exception:
            db.rollback()
            trash.undo()
            raise
        trash.purge()
        freed += size
    db.expire_all()
    return freed


# --- Which investigations -------------------------------------------------------------------


@dataclass
class Skipped:
    id: uuid.UUID
    title: str
    reason: str


@dataclass
class Outcome:
    """What a delete did, or (``plan``) what it would do."""

    investigations: int = 0
    runs: int = 0  # of those investigations, beside the one that stands for each
    test_runs: int = 0
    reports: int = 0
    files_bytes: int = 0  # freed by deleting the files only
    all_bytes: int = 0  # freed by deleting everything
    skipped: list[Skipped] = field(default_factory=list)


def _name(inv: Investigation) -> str:
    return f"{inv.ticket_key}: {inv.title}" if inv.ticket_key else inv.title


def _unit(db: Session, inv: Investigation, only_run: bool = False) -> list[Investigation]:
    """What goes together: the investigation, its other runs, and the test runs made from them (and
    from those). ``only_run``: not the other runs."""
    unit = [inv]
    if not only_run:
        unit += [r for r in runs.of(db, inv) if r.id != inv.id]
    todo = [i.id for i in unit]
    while todo:
        found = db.scalars(
            select(Investigation).where(
                Investigation.test_of_id.in_(todo),
                Investigation.id.not_in([i.id for i in unit]),
            )
        ).unique()
        rows = list(found)
        unit += rows
        todo = [i.id for i in rows]
    return unit


def _refusal(db: Session, unit: list[Investigation], mode: str | None) -> str | None:
    """Why this investigation (with its test runs) can't be deleted now."""
    working = db.scalar(
        select(Turn.investigation_id)
        .where(
            Turn.investigation_id.in_([i.id for i in unit]),
            Turn.status.in_([TurnStatus.queued, TurnStatus.running]),
        )
        .limit(1)
    )
    for inv in unit:
        if inv.status in WORKING or inv.id == working:
            if inv.test_run and inv.id != unit[0].id:
                return "A test run of it is still working. Cancel that first."
            if inv.id != unit[0].id:
                return f"Run {inv.run_number} of it is still working. Cancel that first."
            return "It is still working. Cancel it first."
    if mode == FILES and all(i.files_deleted_at is not None for i in unit if not i.test_run):
        return "Its files are already deleted."
    return None


def check_may_delete(
    db: Session, inv: Investigation, user: Caller, is_admin: bool, only_run: bool = False
) -> None:
    """Who may delete it: who started it, or the LUMINA Admin (the rule for Cancel, A-10). That
    counts for each run that goes."""
    if is_admin:
        return
    if not people.started(inv, user):
        raise Forbidden(
            f"Only {inv.started_by}, who started this investigation, or the LUMINA Admin can "
            "delete it."
        )
    for run in [] if only_run else runs.of(db, inv):
        if not people.started(run, user):
            raise Forbidden(
                f"Run {run.run_number} was started by {run.started_by}. Only the LUMINA Admin can "
                "delete it together with yours. You can delete your own run on its page."
            )
    if inv.project.status == ProjectStatus.locked:
        raise Conflict(f"{inv.project.name} is locked. Only the LUMINA Admin can delete here.")


# --- Deleting -------------------------------------------------------------------------------


def _check_mode(mode: str) -> None:
    if mode not in MODES:
        raise Invalid("Delete the files only, or everything.")


def plan(
    db: Session, settings: Settings, ids: Iterable[uuid.UUID], only_run: bool = False
) -> Outcome:
    """What deleting these investigations together would free. Changes nothing."""
    out = Outcome()
    units: dict[uuid.UUID, Investigation] = {}
    for inv_id in dict.fromkeys(ids):
        inv = db.get(Investigation, inv_id)
        if inv is None or inv.id in units:
            continue
        unit = _unit(db, inv, only_run)
        reason = _refusal(db, unit, None)
        if reason:
            out.skipped.append(Skipped(inv.id, _name(inv), reason))
            continue
        out.investigations += 1
        more = [i for i in unit[1:] if i.id not in units]
        out.test_runs += sum(i.test_run for i in more)
        out.runs += sum(not i.test_run for i in more)
        units.update({i.id: i for i in unit})
    if not units:
        return out
    leaving = set(units)
    out.reports = (
        db.scalar(
            select(func.count()).select_from(Report).where(Report.investigation_id.in_(leaving))
        )
        or 0
    )
    shas, sources = _files_of(db, leaving)
    blobs = [
        p for sha in _releasable(db, shas, leaving, sources) for p in _blob_paths(settings, sha)
    ]
    roots = [workspace(settings, i) for i in leaving]
    out.files_bytes = freed_bytes([p for r in roots for p in _doomed(r, FILES)] + blobs)
    out.all_bytes = freed_bytes([p for r in roots for p in _doomed(r, ALL)] + blobs)
    return out


def _files_of(db: Session, ids: set[uuid.UUID]) -> tuple[set[str], set[uuid.UUID]]:
    """The stored files these investigations use, and the attachments and uploads they came
    from."""
    rows = db.execute(
        select(InvestigationFile.sha256, InvestigationFile.source_id)
        .where(InvestigationFile.investigation_id.in_(ids))
        .distinct()
    ).all()
    return {r[0] for r in rows}, {r[1] for r in rows}


def delete_one(
    db: Session,
    settings: Settings,
    inv_id: uuid.UUID,
    mode: str,
    *,
    by: str,
    role: str,
    only_run: bool = False,
) -> Outcome:
    """Delete one investigation with its other runs and its test runs. Commits. Raises if it
    can't."""
    _check_mode(mode)
    inv = db.get(Investigation, inv_id)
    if inv is None:
        raise NotFound("Investigation not found.")
    unit = _unit(db, inv, only_run)
    reason = _refusal(db, unit, mode)
    if reason:
        raise Conflict(reason)
    who = Caller(by, people.person_id_of(db))
    for i in unit:
        if i.status == InvestigationStatus.waiting:
            turns.cancel(db, i, who, is_admin=True)  # nobody will answer its question

    # From here nobody can add a run: that needs the same lock. Nor a turn, below: that needs the
    # same row (turns._check_open).
    group = runs.hold(db, inv)
    inv = db.get(Investigation, inv_id, populate_existing=True)  # it may have another run by now
    ids = {i.id for i in _unit(db, inv, only_run)} if inv is not None else set()
    unit = list(
        db.scalars(
            select(Investigation)
            .where(Investigation.id.in_(ids))
            .order_by(Investigation.test_run, Investigation.id)
            .with_for_update(of=Investigation)
            .execution_options(populate_existing=True)
        ).unique()
    )
    unit.sort(key=lambda i: i.id != inv_id)
    if not unit or unit[0].id != inv_id:
        db.rollback()
        raise NotFound("Investigation not found.")
    reason = _refusal(db, unit, mode)
    if reason:
        db.rollback()
        raise Conflict(reason)

    out = Outcome(investigations=1, test_runs=sum(i.test_run for i in unit[1:]))
    out.runs = len(unit) - 1 - out.test_runs
    out.reports = (
        db.scalar(select(func.count()).select_from(Report).where(Report.investigation_id.in_(ids)))
        or 0
    )
    shas, sources = _files_of(db, ids)
    paths = [p for i in ids for p in _doomed(workspace(settings, i), mode)]
    size = freed_bytes(paths)
    # A stored file with a link in the workspace is freed with its last name, below.
    name, project, main = _name(unit[0]), unit[0].project, unit[0]
    part = f"run {main.run_number} of " if only_run and main.run_group_id else ""
    snapshot = {
        "title": main.title,
        "ticket": main.ticket_key,
        "project": project.key,
        "started_by": main.started_by,
        "started_at": main.created_at.isoformat(),
        "reports": out.reports,
        "runs": out.runs + 1,
        "test_runs": out.test_runs,
        "cost": sum(float(i.cost or 0) for i in unit if not i.test_run),
    }
    trash = _Trash(settings)
    try:
        for path in paths:
            trash.take(path)
        if mode == ALL:
            # Questions about the code from releases 0.19 to 0.30 stay, without what they had of
            # its log files.
            db.execute(
                update(CodeQuestion).where(CodeQuestion.investigation_id.in_(ids)).values(logs=None)
            )
            runs.after_delete(db, group, ids)
            snapshots = [i.test_config_version_id for i in unit if i.test_config_version_id]
            db.execute(delete(Investigation).where(Investigation.id.in_(ids)))
            db.execute(
                delete(AgentConfigVersion).where(
                    AgentConfigVersion.id.in_(snapshots), AgentConfigVersion.kind == "test"
                )
            )
        else:
            for i in unit:
                if i.files_deleted_at is None:
                    i.files_deleted_at = datetime.now(UTC)
                    i.files_deleted_by = by
                    trace.add(db, i.id, None, "files_deleted", {"by": by})
        event = audit.record(
            db,
            actor=by,
            actor_role=role,
            action="investigation.delete" if mode == ALL else "investigation.delete_files",
            entity="investigation",
            entity_id=str(inv_id),
            summary=f"Deleted {'' if mode == ALL else 'the log files of '}{part}{name[:200]}",
            before=snapshot,
        )
        db.commit()
    except OSError as exc:  # Windows: a file that is open can't be moved
        db.rollback()
        trash.undo()
        raise Conflict(f"A file of it is in use ({exc.strerror}). Try again in a moment.") from exc
    except Exception:
        db.rollback()
        trash.undo()
        raise
    trash.purge()
    size += _release(db, settings, shas, sources)
    out.files_bytes = out.all_bytes = size
    event.summary += f" ({size_text(size)})"
    db.commit()
    trace.notify()
    return out


def delete_many(
    db: Session,
    settings: Settings,
    ids: Iterable[uuid.UUID],
    mode: str,
    *,
    by: str,
    role: str = AdminRole.lumina_admin,
) -> Outcome:
    """The LUMINA Admin's bulk delete. What can't be deleted is skipped, with the reason."""
    _check_mode(mode)
    total = Outcome()
    for inv_id in dict.fromkeys(ids):
        inv = db.get(Investigation, inv_id)
        if inv is None:
            continue  # deleted meanwhile, or a run that went with its investigation
        name = _name(inv)
        try:
            one = delete_one(db, settings, inv_id, mode, by=by, role=role)
        except NotFound:
            continue
        except LuminaError as exc:
            total.skipped.append(Skipped(inv_id, name, exc.message))
            continue
        total.investigations += one.investigations
        total.runs += one.runs
        total.test_runs += one.test_runs
        total.reports += one.reports
        total.files_bytes += one.files_bytes
        total.all_bytes += one.all_bytes
    return total


# --- Downloads and uploads that no investigation uses ----------------------------------------


@dataclass
class Unused:
    shas: list[str]
    parts: list[Path]
    bytes: int

    @property
    def count(self) -> int:
        return len(self.shas) + len(self.parts)


def unused(db: Session, settings: Settings) -> Unused:
    """Stored files that no investigation (with its files) uses and that nobody downloaded or
    uploaded in the last day, and transfers that stopped part way more than a day ago."""
    cutoff = datetime.now(UTC) - IN_HAND
    sha = StoredFile.sha256
    shas = list(
        db.scalars(
            select(sha)
            .where(StoredFile.created_at <= cutoff, ~_used(sha), ~_in_hand(sha, cutoff))
            .order_by(sha)
        )
    )
    parts = _stale_parts(db, settings, cutoff)
    paths = [p for s in shas for p in _blob_paths(settings, s)]
    return Unused(shas, parts, freed_bytes([*paths, *parts]))


def _stale_parts(db: Session, settings: Settings, cutoff: datetime) -> list[Path]:
    found = [
        *(settings.data_dir / "uploads").glob("*.part"),
        *(stored_files.files_root(settings) / "tmp").glob("*.part"),
    ]
    busy = {
        part_path(settings, i)
        for i in db.scalars(select(Upload.id).where(Upload.status == "processing"))
    }
    out = []
    for path in found:
        try:
            old = path.stat().st_mtime < cutoff.timestamp()
        except OSError:
            continue
        if old and path not in busy:
            out.append(path)
    return sorted(out)


def delete_unused(db: Session, settings: Settings, *, by: str, role: str) -> tuple[int, int]:
    """Delete them. Returns how many files and how many bytes went."""
    found = unused(db, settings)
    freed = freed_bytes(found.parts)
    count = 0
    for path in found.parts:
        try:
            path.unlink(missing_ok=True)
            count += 1
        except OSError as exc:
            log.warning("%s is not deleted: %s", path, exc)
    db.execute(
        update(Upload)
        .where(
            Upload.id.in_([uuid.UUID(p.stem) for p in found.parts if p.parent.name == "uploads"]),
            Upload.status.in_(["receiving", "failed"]),
        )
        .values(status="removed")
    )
    db.commit()
    freed += _release(db, settings, found.shas)
    left = set(db.scalars(select(StoredFile.sha256).where(StoredFile.sha256.in_(found.shas))))
    count += len(found.shas) - len(left)
    if count:
        audit.record(
            db,
            actor=by,
            actor_role=role,
            action="storage.delete_unused",
            entity="investigation",
            entity_id="unused",
            summary="Deleted downloads and uploads that no investigation used: "
            f"{count} file{'' if count == 1 else 's'} ({size_text(freed)})",
        )
        db.commit()
    return count, freed


# --- The Storage page of LUMINA Admin -------------------------------------------------------


@dataclass
class Disk:
    total: int
    free: int


def disk(settings: Settings) -> Disk:
    usage = shutil.disk_usage(settings.data_dir)
    return Disk(total=usage.total, free=usage.free)


@dataclass
class Filters:
    project_id: uuid.UUID | None = None
    q: str = ""
    older_than_days: int | None = None  # no activity for this many days
    kept: str = "with_files"  # with_files | files_deleted | any
    sort: str = "oldest"  # oldest | largest


@dataclass
class Row:
    investigation: Investigation
    last_activity: datetime
    runs: int
    test_runs: int
    bytes: int


def _last_activity() -> ColumnElement[Any]:
    """When someone last started it, wrote to it, or got an answer from the agent, in any of its
    runs. Opening a report doesn't count."""
    run = aliased(Investigation)
    times = (
        select(func.max(func.greatest(run.created_at, Turn.created_at, Turn.finished_at)))
        .select_from(run)
        .outerjoin(Turn, Turn.investigation_id == run.id)
        .where(or_(run.id == Investigation.id, run.run_group_id == Investigation.run_group_id))
        .correlate(Investigation)
        .scalar_subquery()
    )
    return func.greatest(Investigation.created_at, times)


def _any_run_has_files() -> ColumnElement[bool]:
    run = aliased(Investigation)
    return exists().where(
        or_(run.id == Investigation.id, run.run_group_id == Investigation.run_group_id),
        run.files_deleted_at.is_(None),
    )


def search(
    db: Session, settings: Settings, f: Filters, limit: int, offset: int, max_ids: int = 5000
) -> tuple[list[Row], list[uuid.UUID]]:
    """A page of investigations with the disk space each would free, and the ids of every
    match (for "select all"). Test runs count with the investigation they copy, and all runs of an
    investigation are one row."""
    if f.sort not in ("oldest", "largest") or f.kept not in ("with_files", "files_deleted", "any"):
        raise Invalid("Unknown filter.")
    last = _last_activity()
    where = [Investigation.test_of_id.is_(None), Investigation.run_stands.is_(True)]
    if f.project_id is not None:
        where.append(Investigation.project_id == f.project_id)
    if f.kept == "with_files":
        where.append(_any_run_has_files())
    elif f.kept == "files_deleted":
        where.append(~_any_run_has_files())
    if f.older_than_days is not None:
        where.append(last < datetime.now(UTC) - timedelta(days=f.older_than_days))
    for word in f.q.split()[:8]:
        where.append(
            or_(
                Investigation.ticket_key.icontains(word, autoescape=True),
                Investigation.title.icontains(word, autoescape=True),
                Investigation.started_by.icontains(word, autoescape=True),
            )
        )
    order = (
        (Investigation.input_bytes.desc(), Investigation.id)
        if f.sort == "largest"
        else (last, Investigation.id)
    )
    ids = list(db.scalars(select(Investigation.id).where(*where).order_by(*order).limit(max_ids)))
    page = ids[offset : offset + limit]
    found = {
        inv.id: (inv, at)
        for inv, at in db.execute(
            select(Investigation, last).join(Project).where(Investigation.id.in_(page))
        ).unique()
    }
    rows = []
    for inv_id in page:
        inv, at = found[inv_id]
        unit = _unit(db, inv)
        tests = sum(i.test_run for i in unit[1:])
        size = _disk_use(db, settings, {i.id for i in unit})
        rows.append(Row(inv, at, len(unit) - tests, tests, size))
    return rows, ids


def _disk_use(db: Session, settings: Settings, ids: set[uuid.UUID]) -> int:
    shas, sources = _files_of(db, ids)
    blobs = [p for s in _releasable(db, shas, ids, sources) for p in _blob_paths(settings, s)]
    return freed_bytes([*(workspace(settings, i) for i in ids), *blobs])
