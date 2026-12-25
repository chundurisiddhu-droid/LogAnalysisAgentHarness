"""Reading a log of an investigation in the web app: any line of it, a search, a jump to a time.

People come here from a cited line in a report, the chat or the notes. Lines are read from the file
itself (``files/lines.py``), so this works for every text file the investigation has. Only the jump
to a time needs the log index, because that knows the time of each line.
"""

import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from lumina.config import Settings
from lumina.errors import Invalid, NotFound
from lumina.files import lines
from lumina.harness import logindex
from lumina.harness.logindex import FileInfo, LogIndex, LogQueryError
from lumina.models import Investigation
from lumina.services import investigations

NO_TEXT = "This file isn't text, so it has no lines to show."
NOT_YET = (
    "This file was added later, and the agent hasn't got it yet. You can open it as soon as the "
    "turn it came with starts."
)
NO_INDEX = "LUMINA doesn't know the times in this file. Type a line number instead."


@dataclass
class Part:
    """Some lines of a file, and what there is to know about the file."""

    path: str
    size: int
    total: int
    first: int
    lines: list[lines.TextLine]
    starts: str  # the time of the first and the last line, if the index knows them
    ends: str


@dataclass
class _File:
    path: str  # as the index has it
    target: Path
    root: Path  # the investigation's folder


def _file(db: Session, settings: Settings, inv_id: uuid.UUID, path: str) -> _File:
    inv: Investigation = investigations.get_investigation(db, inv_id)
    root = investigations.workspace(settings, inv.id)
    target = investigations.inside(root, path)
    if not target.is_file():
        why = investigations.no_log_text(inv)
        if not why and target.relative_to(root).as_posix() in _waiting(inv):
            why = NOT_YET
        raise NotFound(why or "No such file.")
    if not lines.is_text(target):
        raise Invalid(NO_TEXT)
    return _File("/" + target.relative_to(root).as_posix(), target, root)


def _waiting(inv: Investigation) -> set[str]:
    """Added files that aren't in the folder yet (``services/added_files.py``)."""
    return {f"inputs/{f.input_path}" for f in inv.files if f.added_at and f.told_turn_id is None}


def _index(root: Path) -> LogIndex | None:
    try:
        return LogIndex(root / ".lumina" / "logs.sqlite")
    except LogQueryError:
        return None


def _known(index: LogIndex, file: _File) -> FileInfo | None:
    """What the index has about the file, unless the file is another one by now."""
    try:
        found = next((f for f in index.files() if f.path == file.path), None)
    except sqlite3.Error:
        return None
    return found if found and found.size == file.target.stat().st_size else None


def read(
    db: Session, settings: Settings, inv_id: uuid.UUID, path: str, first: int, number: int
) -> Part:
    file = _file(db, settings, inv_id, path)
    starts = ends = ""
    if index := _index(file.root):
        if info := _known(index, file):
            starts, ends = _times(info)
        index.close()
    return Part(
        path=file.path,
        size=file.target.stat().st_size,
        total=lines.count(file.target),
        first=first,
        lines=lines.read(file.target, first, number),
        starts=starts,
        ends=ends,
    )


def _times(info: FileInfo) -> tuple[str, str]:
    if info.first_ts and info.last_ts:
        no_date, no_year = (info.first_ts.startswith(x) for x in ("0000-00", "0000-"))
        kind = "t" if no_date else "md" if no_year else "f"
        return logindex.display_ts(info.first_ts, kind), logindex.display_ts(info.last_ts, kind)
    if info.first_up is not None and info.last_up is not None:
        return f"{info.first_up:.3f}s", f"{info.last_up:.3f}s"
    return "", ""


def find(
    db: Session, settings: Settings, inv_id: uuid.UUID, path: str, text: str, near: int
) -> lines.Found:
    return lines.find(_file(db, settings, inv_id, path).target, text, near)


def line_at(
    db: Session, settings: Settings, inv_id: uuid.UUID, path: str, at: str, near: int
) -> int:
    """The first line at or after a time. What the time leaves out (the day, the year, which boot)
    is that of line ``near``, where the reader is."""
    file = _file(db, settings, inv_id, path)
    try:
        wanted = logindex.parse_window(at.strip().removesuffix("s"), None)
    except logindex.WindowError as exc:
        raise Invalid(str(exc)) from exc
    index = _index(file.root)
    info = _known(index, file) if index else None
    if index is None or info is None:
        raise Invalid(NO_INDEX)
    try:
        return _line_at(index, info, wanted, near)
    finally:
        index.close()


def _line_at(index: LogIndex, info: FileInfo, wanted: logindex.Window, near: int) -> int:
    here = index.conn.execute(
        "SELECT ts, ts_kind, boot FROM lines WHERE file_id = ? AND line_no <= ? "
        "AND (ts IS NOT NULL OR uptime IS NOT NULL) ORDER BY line_no DESC LIMIT 1",
        (info.id, near),
    ).fetchone() or (info.first_ts, None, 1)
    starts, ends = _times(info)
    if not starts:
        raise Invalid("The lines of this file have no time. Type a line number instead.")
    row = None
    if wanted.up_start is not None:
        if info.first_ts:
            raise Invalid(f"This log has times of day, {starts} to {ends}. Use HH:MM:SS.")
        row = index.conn.execute(
            "SELECT line_no FROM lines WHERE file_id = ? AND boot = ? AND uptime >= ? "
            "ORDER BY line_no LIMIT 1",
            (info.id, here[2], wanted.up_start),
        ).fetchone()
    elif wanted.start is not None:
        if not info.first_ts:
            raise Invalid(f"This log counts seconds since boot, {starts} to {ends}.")
        row = index.conn.execute(
            "SELECT line_no FROM lines WHERE file_id = ? AND ts >= ? ORDER BY ts, line_no LIMIT 1",
            (info.id, _complete(wanted, here[0] or info.first_ts)),
        ).fetchone()
    if row is None:
        raise Invalid(f"No line at that time or later. This log goes from {starts} to {ends}.")
    return int(row[0])


def _complete(wanted: logindex.Window, here: str) -> str:
    """The time in the form this file has: with its year and day where it gives none, and without
    them where the file has none."""
    ts = wanted.start or ""
    if here.startswith("0000-00-00") or wanted.precision == "t":
        return here[:11] + ts[11:]
    if here.startswith("0000-") or wanted.precision == "md":
        return here[:5] + ts[5:]
    return ts
