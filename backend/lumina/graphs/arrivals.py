"""Graphs that came in by themselves: what came with them, and what happens after the checks
(docs/08, F-41). Taking them from the folder is :mod:`lumina.services.graph_updates`.

A graph goes live without a person only when every check passes. The rules here are the ones a
person applies when they upload a graph: is it newer than the live one, does what they know about
it fit the file, and is it a new graph at all?
"""

import json
import os
import re
import stat
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from lumina.graphs import checks, choice
from lumina.models import GraphArrival, GraphInbox, GraphStatus, GraphVersion

INFO = "graph-info.json"
INFO_MAX_BYTES = 64 * 1024
MOST_LOOKED_AT = 200  # versions, for the newest one of the same software
ACTOR, ROLE = "LUMINA", "system"  # who uploaded it, in GraphVersion and the audit log


def by_itself(version: GraphVersion) -> bool:
    return version.uploaded_role == ROLE


# -- graph-info.json ---------------------------------------------------------------------
@dataclass
class Info:
    """What the job wrote next to the graph. Everything is optional: ``notes`` says what is
    missing or couldn't be used."""

    commit: str = ""
    code_date: str = ""  # ISO
    software_version: str = ""
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def read_info(folder: Path) -> Info:
    """Read ``graph-info.json``. A file that is missing or wrong doesn't stop the graph."""
    try:
        data = json.loads(_read_small(folder / INFO))
    except FileNotFoundError:
        return Info(notes=[f"No {INFO} came with the graph."])
    except (OSError, ValueError) as exc:  # ValueError: also bad JSON and bad UTF-8
        return Info(notes=[f"{INFO} couldn't be read ({exc})."])
    if not isinstance(data, dict):
        return Info(notes=[f'{INFO} has to be like {{"commit": "...", "code_date": "..."}}.'])
    info = Info()
    info.commit = _commit(data.get("commit"), info.notes)
    info.code_date = _code_date(data.get("code_date"), info.notes)
    info.software_version = _software(data.get("software_version"))
    return info


def _read_small(path: Path) -> str:
    # The folder belongs to another program: don't follow a link out of it.
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as fh:
        if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
            raise ValueError("it isn't a file")
        data = fh.read(INFO_MAX_BYTES + 1)
    if len(data) > INFO_MAX_BYTES:
        raise ValueError("it is too big")
    return data.decode("utf-8-sig")


def _commit(value: Any, notes: list[str]) -> str:
    text = str(value or "").strip()
    if text and not re.fullmatch(r"[0-9a-fA-F]{7,64}", text):
        notes.append(f"The commit in {INFO} isn't a commit id, so it isn't used.")
        return ""
    return text.lower()


def _code_date(value: Any, notes: list[str]) -> str:
    text = str(value or "").strip()
    if not text:
        notes.append(f"{INFO} has no code_date.")
        return ""
    try:
        day = date.fromisoformat(text[:10])
    except ValueError:
        notes.append(f"The code_date in {INFO} isn't like 2026-12-24, so it isn't used.")
        return ""
    if day > datetime.now(UTC).date() + timedelta(days=1):
        notes.append(f"The code_date in {INFO} is in the future, so it isn't used.")
        return ""
    return day.isoformat()


def _software(value: Any) -> str:
    # Optional, as in the upload form: nothing is said when it is missing.
    text = " ".join(str(value).split()) if isinstance(value, str | int | float) else ""
    return text[:80]


# -- after the checks --------------------------------------------------------------------
def of_version(db: Session, version: GraphVersion) -> GraphArrival | None:
    return db.scalar(select(GraphArrival).where(GraphArrival.version_id == version.id))


def add_checks(
    results: checks.Results,
    info: dict[str, Any],
    built_at_commit: str,
    code_date: date,
    live: tuple[int, date] | None,
) -> None:
    """What a person would have seen while filling in the upload form."""
    notes = info.get("notes") or []
    if notes:
        detail = " ".join(notes)
        if not info.get("code_date"):
            detail += " The code date is the day of the file."
        results.add("File", INFO, "info", detail)
    else:
        has = "the commit's date"
        if info.get("software_version"):
            has += " and the software version"
        results.add("File", INFO, "pass", f"It has {has}.")
    said = info.get("commit") or ""
    if said and built_at_commit and not _same_commit(said, built_at_commit):
        results.add(
            "Content",
            "Another commit",
            "warn",
            f"{INFO} says commit {said[:12]}, but graph.json was built at "
            f"{built_at_commit[:12]}. The two files may not belong together.",
        )
    if live and info.get("code_date") and code_date < live[1]:
        results.add(
            "Content",
            "Older code",
            "warn",
            f"Its code is from {code_date:%d %b %Y}, older than the live graph's "
            f"(v{live[0]}, {live[1]:%d %b %Y}).",
        )


def _same_commit(a: str, b: str) -> bool:
    n = min(len(a), len(b))
    return a[:n].lower() == b[:n].lower()


def unchanged(diff: dict[str, Any] | None) -> bool:
    """No node, link, log statement or file was added, removed or changed."""
    if not diff:
        return False
    kinds = ("nodes", "edges", "log_statements", "files")
    return not any(diff[k].get(c) for k in kinds for c in ("added", "removed", "changed"))


def nothing_new(result: str, software_version: str, before: GraphVersion) -> bool:
    """Whether a graph with the same code as ``before`` needs no version of its own. It does when
    it passes now (a newer LUMINA knows its Graphify), or stands for another release."""
    if checks.ORDER[result] < checks.ORDER.get(before.result or "fail", 0):
        return False
    return not software_version or software_version == before.software_version


def newest_before(db: Session, version: GraphVersion) -> GraphVersion | None:
    """The newest checked version before this one: the live one, or one that waits. When several
    can be live, the newest of the same software, if there is one."""
    found = db.scalars(
        select(GraphVersion)
        .where(
            GraphVersion.project_id == version.project_id,
            GraphVersion.number < version.number,
            GraphVersion.status.in_([GraphStatus.checked, GraphStatus.live, GraphStatus.retired]),
            GraphVersion.result.is_not(None),
        )
        .order_by(GraphVersion.number.desc())
        .limit(MOST_LOOKED_AT if choice.is_on(db) else 1)
    ).all()
    name = choice.key(version.software_version)
    same = (v for v in found if choice.key(v.software_version) == name)
    return next(same, None) or next(iter(found), None)


def may_go_live(db: Session, version: GraphVersion, live: GraphVersion | None) -> bool:
    """Not while someone holds the live graph, and not over a newer one that a person made live
    while this one was checked."""
    inbox = db.get(GraphInbox, version.project_id)
    if inbox is not None and inbox.hold:
        return False
    return live is None or live.number < version.number
