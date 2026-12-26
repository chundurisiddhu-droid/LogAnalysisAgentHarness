"""The code that the agent of an investigation looked at, for the conversation (docs/08).

``harness/code_seen.py`` writes it down during a turn. Here are the reading, and the job that
looks for the log lines of code whose log statements the agent didn't look for itself.
"""

import time
import uuid
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from lumina import jobs
from lumina.config import Settings
from lumina.errors import Conflict, NotFound
from lumina.graphs import service as graphs
from lumina.graphs.query import GraphIndex
from lumina.harness import code_seen, codeask, codelines, logindex, trace
from lumina.harness.logindex import LogIndex
from lumina.models import GraphVersion, Investigation, InvestigationFile, Turn, TurnStatus
from lumina.services import investigations
from lumina.services.good_runs import path_of

FILTER = "filter_seen_code_logs"
WORKING = (TurnStatus.queued, TurnStatus.running)


class _Deleted(Exception):
    """The log files were deleted meanwhile."""


def statements(data: dict[str, Any]) -> list[codelines.Logged]:
    """The log statements of the code; their place in this list is their number."""
    return [(p["text"], p["pieces"]) for c in data["code"] for p in c["prints"]]


def _index_path(root: Path) -> Path:
    return root / ".lumina" / "logs.sqlite"


@dataclass
class _Seen:
    inv: Investigation
    turn: int
    root: Path
    data: dict[str, Any]


def _get(db: Session, settings: Settings, inv_id: uuid.UUID, turn: int) -> _Seen:
    inv = investigations.get_investigation(db, inv_id)
    root = investigations.workspace(settings, inv.id)
    data = code_seen.load(root, turn)
    if data is None:
        raise NotFound("The agent looked at no code in this turn.")
    return _Seen(inv, turn, root, data)


def view(db: Session, settings: Settings, inv_id: uuid.UUID, turn: int) -> dict[str, Any]:
    """The code of one turn, and what the log files have of its log statements."""
    seen = _get(db, settings, inv_id, turn)
    data = seen.data
    version = _graph(db, data)
    return {
        "turn": turn,
        "graph": data["graph"],
        "can_open": version is not None and graphs.index_path(settings, version).is_file(),
        **{k: data[k] for k in ("code", "links", "found", "more", "named", "notes", "searched")},
        "logs": _logs(db, seen),
    }


def _graph(db: Session, data: dict[str, Any]) -> GraphVersion | None:
    return db.get(GraphVersion, uuid.UUID(data["graph_id"]))


def _logs(db: Session, seen: _Seen) -> dict[str, Any] | None:
    inv, wanted = seen.inv, statements(seen.data)
    if inv.files_deleted_at is not None:
        return {"status": "deleted", "error": investigations.no_log_text(inv)}
    if not inv.files or not _index_path(seen.root).is_file():
        return None
    if not wanted:
        return {"status": "none", "error": "This code has no log statements to look for."}
    store = codelines.LineStore(seen.root)
    if not store.filled(wanted):
        if error := seen.data.get("lines_error"):
            return {"status": "failed", "error": error}
        turn = db.scalar(
            select(Turn).where(Turn.investigation_id == inv.id, Turn.number == seen.turn)
        )
        later = turn is not None and turn.status in WORKING
        return {"status": "queued" if later else "running", "error": ""}
    with closing(LogIndex(_index_path(seen.root))) as logs:
        files = logs.files()
        good = _good(inv)
        looked = [f for f in files if f.path not in good]
        counted = store.counted(logs, wanted, good)
        _, total = store.read(logs, wanted, files=_but(files, good), limit=0)
        return {
            "status": "done",
            "error": "",
            "files": [{"path": f.path, "lines": f.lines} for f in looked if f.kind == "text"],
            "not_searched": [
                f"{f.path} ({logindex.BINARY_TEXT.get(f.kind, 'a binary file')})"
                for f in looked
                if f.kind != "text"
            ]
            + [f"{path} (a good run)" for path in sorted(good)],
            "searched_lines": sum(f.lines for f in looked),
            "found_lines": total,
            "texts": [{"count": c.count, "spans": [list(s) for s in c.spans]} for c in counted],
        }


def _good(inv: Investigation) -> set[str]:
    """Logs of a run that worked: they show nothing about the failure."""
    return {path_of(f) for f in inv.files if f.good_run}


def _but(files: list[logindex.FileInfo], good: set[str]) -> list[str] | None:
    return [f.path for f in files if f.path not in good] if good else None


def _store(seen: _Seen) -> codelines.LineStore:
    store = codelines.LineStore(seen.root)
    if seen.inv.files_deleted_at is not None or not store.filled(statements(seen.data)):
        raise NotFound(
            investigations.no_log_text(seen.inv) or "The log lines of this code aren't there yet."
        )
    return store


def log_lines(
    db: Session,
    settings: Settings,
    inv_id: uuid.UUID,
    turn: int,
    texts: list[int] | None,
    offset: int,
    limit: int,
) -> tuple[list[codelines.Kept], int]:
    seen = _get(db, settings, inv_id, turn)
    store = _store(seen)
    with closing(LogIndex(_index_path(seen.root))) as logs:
        found, total = store.read(
            logs,
            statements(seen.data),
            texts,
            files=_but(logs.files(), _good(seen.inv)),
            offset=offset,
            limit=limit,
        )
    kept = [codelines.Kept(x.path, x.line_no, x.when(), x.level, x.text, fits) for x, fits in found]
    return kept, total


def download(
    db: Session, settings: Settings, inv_id: uuid.UUID, turn: int, texts: list[int] | None
) -> Iterator[bytes]:
    """The filtered log: each line with its file and number, in time order."""
    seen = _get(db, settings, inv_id, turn)
    store, good = _store(seen), _good(seen.inv)
    index, wanted = _index_path(seen.root), statements(seen.data)

    def lines() -> Iterator[bytes]:
        with closing(LogIndex(index)) as logs:
            for x in store.stream(logs, wanted, texts):
                if x.path not in good:
                    yield codelines.as_filed(x)

    return lines()


def around(
    db: Session,
    settings: Settings,
    inv_id: uuid.UUID,
    turn: int,
    ref: str,
    follow: str,
    steps: int,
    shown: list[str],
) -> dict[str, Any]:
    """The next callers or calls of one function that the drawing doesn't show yet."""
    seen = _get(db, settings, inv_id, turn)
    version = _graph(db, seen.data)
    if version is None or not graphs.index_path(settings, version).is_file():
        raise Conflict("The code graph that the agent used here was deleted.")
    with closing(GraphIndex(graphs.index_path(settings, version))) as graph:
        return codeask.next_boxes(graph, ref, follow, steps, shown)


# -- the log lines -----------------------------------------------------------------------------
def look_for_lines(sessions: sessionmaker[Session], inv_id: uuid.UUID, turn: int) -> None:
    """After a turn: find the log lines of the code that it shows."""
    with sessions() as db:
        jobs.enqueue(db, FILTER, {"investigation_id": str(inv_id), "turn": turn})
        db.commit()
    jobs.wake()


def _failed(ctx: jobs.JobContext, payload: dict[str, Any], message: str) -> None:
    root = investigations.workspace(ctx.settings, uuid.UUID(payload["investigation_id"]))
    if data := code_seen.load(root, payload["turn"]):
        code_seen.save(root, payload["turn"], {**data, "lines_error": message[:1000]})
        _tell(ctx, payload, {"lines": None})


def _tell(ctx: jobs.JobContext, payload: dict[str, Any], found: dict[str, Any]) -> None:
    inv_id = uuid.UUID(payload["investigation_id"])
    with ctx.sessions() as db:
        turn = db.scalar(
            select(Turn.id).where(Turn.investigation_id == inv_id, Turn.number == payload["turn"])
        )
    if turn is not None:
        trace.record(ctx.sessions, inv_id, turn, "code", {"turn": payload["turn"], **found})


@jobs.handler(FILTER, on_failure=_failed, one_at_a_time=True)
def run_filter(ctx: jobs.JobContext, payload: dict[str, Any]) -> None:
    inv_id, checked = uuid.UUID(payload["investigation_id"]), [0.0]

    def stop() -> None:
        if time.monotonic() - checked[0] < 1:
            return
        checked[0] = time.monotonic()
        with ctx.sessions() as db:
            inv = db.get(Investigation, inv_id)
            if inv is None or inv.files_deleted_at is not None:
                raise _Deleted

    with ctx.sessions() as db:
        inv = db.get(Investigation, inv_id)
        has_files = inv is not None and db.scalar(
            select(InvestigationFile.id).where(InvestigationFile.investigation_id == inv_id)
        )
        good = _good(inv) if inv is not None else set()
    root = investigations.workspace(ctx.settings, inv_id)
    data = code_seen.load(root, payload["turn"])
    if not has_files or data is None or not (wanted := statements(data)):
        return
    index = _index_path(root)
    try:
        stop()
        logindex.ensure(root / "inputs", index, lambda _: stop(), stop)
        with closing(LogIndex(index)) as logs:
            store = codelines.LineStore(root)
            store.fill(logs, wanted, stop)
            _, total = store.read(logs, wanted, files=_but(logs.files(), good), limit=0)
    except _Deleted:
        return
    _tell(ctx, payload, {"lines": total})
