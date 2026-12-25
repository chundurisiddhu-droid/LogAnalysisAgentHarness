"""How far the start of an investigation is: from "Start investigation" to the agent's first step.

The web app shows a start screen until the agent works, and a small card on the other pages. So that
it shows what LUMINA really does, and also to someone who comes back an hour later, each step is
written to ``investigations.start_progress`` as it begins, and about once a second while it runs::

    space   the investigation exists, its files wait for a worker
    ticket  the ticket is written down (an FTA without log files)
    logs    the ticked files are copied and unpacked
    index   every line of the logs goes into the search index
    graph   the code graph is connected
    agent   the agent is built
    done    the agent works; the start is never shown again

The same writes tell the worker when nobody wants the investigation any more, so Cancel works in the
middle of a long step. Investigations from before release 0.18.0, and test runs, have no progress.
"""

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from lumina.config import Settings
from lumina.graphs import service as graphs
from lumina.harness import turns
from lumina.models import (
    GraphVersion,
    Investigation,
    InvestigationFile,
    InvestigationStatus,
    Turn,
    TurnStatus,
)

DONE = "done"
EVERY = 1.0  # seconds between two writes inside a step
SHOWN_FILES = 60  # names for the start screen; the rest is a number


def begin(logs: bool, attempt: int = 1) -> dict[str, Any]:
    """The progress of an investigation that was started just now, or is prepared again."""
    return {"attempt": attempt, "step": "space", "at": _now(), "logs": logs}


def prepared(inv: Investigation) -> dict[str, Any] | None:
    """The files are ready; the next step begins when the agent has a place."""
    p = inv.start_progress
    if not p:
        return None
    logs = bool(p.get("logs"))
    step = "index" if logs else "graph" if inv.graph_version_id else "agent"
    return {"attempt": attempt(inv), "logs": logs, "step": step, "at": None}


def attempt(inv: Investigation) -> int:
    """Which preparation of the files is the valid one. Cancel and Try again can leave an older one
    running for a moment."""
    return int((inv.start_progress or {}).get("attempt", 1))


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Progress:
    """Writes the progress of one start. ``check`` raises when the work isn't wanted any more; it is
    called at every step and about once a second in between."""

    def __init__(
        self,
        sessions: sessionmaker[Session],
        investigation_id: uuid.UUID,
        start: dict[str, Any] | None,
        check: Callable[[], None],
    ) -> None:
        self.sessions, self.investigation_id, self.check = sessions, investigation_id, check
        # Later turns and investigations of earlier releases have nothing to show.
        self._now = dict(start) if start and start.get("step") != DONE else None
        self._last = 0.0

    def step(self, name: str, text: str, **numbers: Any) -> None:
        """A new step begins."""
        self.check()
        self._last = time.monotonic()
        if self._now is not None:
            kept = {k: self._now[k] for k in ("attempt", "logs", "lines") if k in self._now}
            self._save({**kept, "step": name, "at": _now(), **numbers}, text)

    def tick(self, text: str, **numbers: Any) -> None:
        """The step goes on. Cheap enough to call for every chunk."""
        if time.monotonic() - self._last < EVERY:
            return
        self.check()
        self._last = time.monotonic()
        if self._now is not None:
            self._save({**self._now, **numbers}, text)

    def _save(self, values: dict[str, Any], text: str) -> None:
        self._now = values
        with self.sessions() as db:
            db.execute(
                update(Investigation)
                .where(
                    Investigation.id == self.investigation_id,
                    Investigation.status.in_(
                        (InvestigationStatus.preparing, InvestigationStatus.running)
                    ),
                )
                .values(start_progress=values, status_detail=text)
            )
            db.commit()


@dataclass
class View:
    """What the start screen shows."""

    step: str
    attempt: int
    seconds: float  # since the step began
    done: int
    total: int
    file: str
    lines: int
    logs: bool
    file_count: int
    files: list[str]  # the first names, without folders
    graph: str  # the code graph's name, or nothing
    queue: turns.Queue | None  # set while all places are taken


def view(db: Session, settings: Settings, inv: Investigation) -> View | None:
    """The progress for the web app; nothing for investigations that never recorded one."""
    p = inv.start_progress
    if not p:
        return None
    step, at, queue = str(p.get("step", "space")), p.get("at"), None
    graph = db.get(GraphVersion, inv.graph_version_id) if inv.graph_version_id else None
    if inv.status == InvestigationStatus.queued and step != DONE:
        at = None  # prepared, or cut off by a restart: this step begins once it has a place
        turn = db.scalar(
            select(Turn)
            .where(Turn.investigation_id == inv.id, Turn.status == TurnStatus.queued)
            .order_by(Turn.number)
            .limit(1)
        )
        if turn is not None:
            queue = turns.queue(db, turn, settings.agent_workers)
    named = select(InvestigationFile.input_path).where(
        InvestigationFile.investigation_id == inv.id,
        InvestigationFile.turn_id.is_(None),  # those that were added later aren't of the start
    )
    names = (
        db.scalars(named.order_by(InvestigationFile.position).limit(SHOWN_FILES)).all()
        if step != DONE
        else []
    )
    count = db.scalar(select(func.count()).select_from(named.subquery())) or 0
    running = at is not None
    return View(
        step=step,
        attempt=attempt(inv),
        seconds=(datetime.now(UTC) - datetime.fromisoformat(at)).total_seconds() if at else 0.0,
        done=int(p.get("done", 0)) if running else 0,
        total=int(p.get("total", 0)) if running else 0,
        file=str(p.get("file", "")) if running else "",
        lines=int(p.get("lines", 0)),
        logs=bool(p.get("logs")),
        file_count=count,
        files=[n.rsplit("/", 1)[-1] for n in names],
        graph=graphs.label(graph) if graph else "",
        queue=queue,
    )
