"""Files that are added to an investigation that already exists (docs/06).

They come with a message, or with the answer to the agent's question, so the agent knows what they
are for. Adding one writes a row and nothing else: the agent may be working at that moment, and its
inputs must not change under it. The turn that the files came with puts them in their place as its
first step (:func:`place`), reads only them into the log index, and tells the agent about them.

A file keeps its place for good, and so do the files that were there before, because notes and
reports cite them by path and line.

``told_turn_id`` is the turn in which the agent heard of a file. As long as it is empty, the next
turn that starts takes care of the file. So a file isn't lost when its own turn was cancelled or
failed before the agent could read it.
"""

import logging
import os
import shutil
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Select, delete, func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from lumina.config import Settings
from lumina.files import archives
from lumina.harness import turns
from lumina.models import Investigation, InvestigationFile, Question, Report, Ticket, Turn
from lumina.services import good_runs, investigations
from lumina.services.investigations import FilePick, workspace
from lumina.services.people import Caller

log = logging.getLogger("lumina.added_files")

STAGING = ".lumina/adding"
SHOWN = 200  # files named in one step of the trace


class CantAdd(Exception):
    """A file can't be unpacked. It was taken out again; the text says so."""


# --- Adding --------------------------------------------------------------------------------


def send(
    db: Session,
    settings: Settings,
    inv: Investigation,
    by: Caller,
    message: str,
    picks: list[FilePick],
    model_id: uuid.UUID | None = None,
    channel: str = "ui",
) -> Turn:
    """A message with files: the agent reads both in its next turn."""
    return turns.post_message(
        db, inv, by, message, model_id, channel, _attach(db, settings, inv, by, picks)
    )


def answer(
    db: Session,
    settings: Settings,
    inv: Investigation,
    question_id: uuid.UUID,
    by: Caller,
    answers: list[dict[str, Any]],
    skipped: bool,
    picks: list[FilePick],
) -> Question:
    """An answer to the agent's question, with files or without."""
    attach = None if skipped else _attach(db, settings, inv, by, picks)
    return turns.answer(db, inv, question_id, by, answers, skipped, attach)


def _attach(
    db: Session, settings: Settings, inv: Investigation, by: Caller, picks: list[FilePick]
) -> turns.Attach | None:
    if not picks:
        return None

    def attach(turn: Turn) -> list[dict[str, Any]]:
        """Called with the investigation's row held, so nobody adds files at the same time."""
        ticket = db.get(Ticket, inv.ticket_id) if inv.ticket_id else None
        have = list(inv.files)
        found = investigations.resolve(db, settings, inv.project, ticket, picks, have)
        rows = investigations.input_files(found, have)
        now = datetime.now(UTC)
        for row, r in zip(rows, found, strict=True):
            row.turn_id = turn.id
            row.added_by, row.added_by_id, row.added_at = by.name, by.person_id, now
            row.gap = r.gap.strip() or None
        good_runs.check([*have, *rows])
        inv.files.extend(rows)
        inv.input_bytes = sum(f.size for f in inv.files)
        return [as_event(row) for row in rows[:SHOWN]] + (
            [{"more": len(rows) - SHOWN}] if len(rows) > SHOWN else []
        )

    return attach


def as_event(f: InvestigationFile) -> dict[str, Any]:
    """An added file in the trace."""
    out: dict[str, Any] = {"path": f"/inputs/{f.input_path}", "size": f.size}
    if f.gap:
        out["gap"] = f.gap
    if f.good_run:
        out["good_run"] = True
    return out


# --- Which files a turn has ------------------------------------------------------------------


def _until(investigation_id: uuid.UUID, turn_number: int) -> Select[tuple[InvestigationFile]]:
    return (
        select(InvestigationFile)
        .outerjoin(Turn, Turn.id == InvestigationFile.turn_id)
        .where(
            InvestigationFile.investigation_id == investigation_id,
            or_(InvestigationFile.turn_id.is_(None), Turn.number <= turn_number),
        )
        .order_by(InvestigationFile.position)
    )


def of_turn(db: Session, investigation_id: uuid.UUID, turn_number: int) -> list[InvestigationFile]:
    """The files that the agent has in this turn: those of the start, and those that came with it
    or before. Files for a later turn may be waiting already."""
    return list(db.scalars(_until(investigation_id, turn_number)))


def in_place(settings: Settings, inv: Investigation) -> bool:
    """Is at least one of its files where the agent reads them?"""
    inputs = workspace(settings, inv.id) / "inputs"
    return any((inputs / f.input_path).is_file() for f in inv.files)


def has_logs(db: Session, investigation_id: uuid.UUID, turn_number: int) -> bool:
    return db.scalar(_until(investigation_id, turn_number).limit(1)) is not None


# --- The first step of a turn ------------------------------------------------------------------


@dataclass
class New:
    """What the agent has to hear about in this turn."""

    files: list[InvestigationFile] = field(default_factory=list)
    first_logs: bool = False  # the investigation had no log files until now
    placed: int = 0  # of them, how many this turn put in their place


def place(
    sessions: sessionmaker[Session],
    settings: Settings,
    turn_id: int,
    since: datetime | None,
    unpacking: Callable[[int, int, int], None],
) -> New:
    """Put the files that the agent hasn't heard of under ``inputs/``. ``unpacking`` hears how many
    files there are, and how many bytes of how many are done; it may raise to stop. ``since``: the
    turn goes on after a question; files that came with the answer are new too."""
    with sessions() as db:
        turn = db.get_one(Turn, turn_id)
        inv_id = turn.investigation_id
        known = of_turn(db, inv_id, turn.number)
        db.expunge_all()

    def is_new(f: InvestigationFile) -> bool:
        if f.turn_id is None:
            return False
        if f.told_turn_id is None:
            return True
        # Told already, and then LUMINA stopped: this turn starts once more.
        return f.told_turn_id == turn_id and (since is None or f.added_at >= since)

    new = New(files=[f for f in known if is_new(f)])
    if not new.files:
        return new
    new.first_logs = len(new.files) == len(known)
    root = workspace(settings, inv_id)
    todo = [f for f in new.files if not (root / "inputs" / f.input_path).is_file()]
    new.placed = len(todo)
    try:
        _put(sessions, settings, root, known, todo, unpacking)
    finally:
        shutil.rmtree(root / STAGING, ignore_errors=True)
    investigations.write_manifest(root / "inputs", known)
    return new


def _put(
    sessions: sessionmaker[Session],
    settings: Settings,
    root: Path,
    known: list[InvestigationFile],
    todo: list[InvestigationFile],
    unpacking: Callable[[int, int, int], None],
) -> None:
    staging = root / STAGING
    shutil.rmtree(staging, ignore_errors=True)
    done, total = 0, sum(f.size for f in todo)

    def copied(_: str, size: int) -> None:
        nonlocal done
        done += size
        unpacking(len(todo), done, total)

    for sha in dict.fromkeys(f.sha256 for f in todo):
        files = [f for f in todo if f.sha256 == sha]
        try:
            investigations.unpack(settings, files, staging, copied)
            size, limit = sum(f.size for f in known), settings.max_investigation_bytes
            if size > limit:
                raise archives.ArchiveError(
                    f"with it the investigation would have {investigations.size_text(size)}, more "
                    f"than the limit of {investigations.size_text(limit)}"
                )
        except Exception as exc:
            reason = archives.damage(exc)
            if reason is None:
                raise
            # It would fail each time, and stand in the way of every later turn.
            _settle(sessions, files, remove=True)
            raise CantAdd(
                f"{files[0].source_name} can't be added: {reason.rstrip('.')}. It was taken out "
                "again. Press Try again to go on without it, or add it in another form."
            ) from exc
        # Only whole files get their name under inputs/.
        for f in files:
            target = root / "inputs" / f.input_path
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staging / f.input_path, target)
        _settle(sessions, files)


def _settle(
    sessions: sessionmaker[Session], files: list[InvestigationFile], remove: bool = False
) -> None:
    """Write down the real sizes of these files, or take the files out."""
    inv_id = files[0].investigation_id
    with sessions() as db:
        if remove:
            db.execute(
                delete(InvestigationFile).where(InvestigationFile.id.in_([f.id for f in files]))
            )
        else:
            db.execute(update(InvestigationFile), [{"id": f.id, "size": f.size} for f in files])
        size = select(func.coalesce(func.sum(InvestigationFile.size), 0)).where(
            InvestigationFile.investigation_id == inv_id
        )
        db.execute(
            update(Investigation)
            .where(Investigation.id == inv_id)
            .values(input_bytes=size.scalar_subquery())
        )
        db.commit()


def told(sessions: sessionmaker[Session], turn_id: int, files: list[InvestigationFile]) -> None:
    """The agent hears of these files now."""
    if not files:
        return
    with sessions() as db:
        db.execute(
            update(InvestigationFile)
            .where(InvestigationFile.id.in_([f.id for f in files]))
            .values(told_turn_id=turn_id)
        )
        db.commit()


# --- What is missing -----------------------------------------------------------------------------


@dataclass
class Missing:
    """An item of the report's gaps, with the files that were added for it."""

    missing: str
    would_decide: str
    files: list[InvestigationFile]
    good_run: bool = False  # a log of a run that worked is missing


def missing(db: Session, inv: Investigation) -> list[Missing]:
    """What the latest report says is missing. The agent writes this list anew in each version, so
    an item goes away when the agent has what it needs. What wasn't checked because someone stopped
    the search isn't missing: it is there."""
    gaps = db.scalar(
        select(Report.content["gaps"])
        .where(Report.investigation_id == inv.id)
        .order_by(Report.version.desc())
        .limit(1)
    )
    if not isinstance(gaps, list):
        return []
    out = []
    for g in gaps:
        text = str(g.get("missing") or "").strip()
        if text and not g.get("stopped_by"):
            files = [f for f in inv.files if f.gap == text]
            decide = str(g.get("would_decide") or "").strip()
            out.append(Missing(text, decide, files, bool(g.get("good_run"))))
    return out
