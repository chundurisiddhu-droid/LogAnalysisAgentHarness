"""The trace: every step of an investigation stored as an event and pushed to the UI.

Events are written in their own short transactions, so the page sees each step as it
happens. The live stream in this process hears of a new one at once; others poll.
"""

import threading
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import anyio
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from lumina.models import Event, Investigation, ModelCall, StepTime

TIME_LIMIT = "Stopped after "  # how the result of a script begins that ran too long (sandbox.py)

_lock = threading.Lock()
_version = 0
SETTLED = timedelta(seconds=30)  # how long ago a step was written that can't come late any more


def notify() -> None:
    global _version
    with _lock:
        _version += 1


def current_version() -> int:
    return _version


async def wait_for_change(seen: int, timeout: float) -> int:
    """Wait until something was recorded after ``seen`` (or the timeout); returns the new version
    to pass next time. It holds no thread: every open page waits here, and the threads are what
    LUMINA answers with."""
    until = anyio.current_time() + timeout
    while _version == seen and anyio.current_time() < until:
        await anyio.sleep(0.2)
    return _version


def short(value: Any, limit: int = 400) -> Any:
    """Arguments for the trace: long strings are cut, so a script body doesn't fill it."""
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + f"… ({len(value):,} chars)"
    if isinstance(value, dict):
        return {k: short(v, limit) for k, v in value.items()}
    if isinstance(value, list):
        items = [short(v, limit) for v in value[:50]]
        return items + ([f"… {len(value) - 50} more"] if len(value) > 50 else [])
    return value


def record(
    sessions: sessionmaker[Session],
    investigation_id: uuid.UUID,
    turn_id: int | None,
    kind: str,
    data: dict[str, Any],
) -> int:
    with sessions() as db:
        event = Event(investigation_id=investigation_id, turn_id=turn_id, kind=kind, data=data)
        db.add(event)
        step = _step_time(investigation_id, kind, data)
        if step is not None:
            db.add(step)
        db.commit()
        event_id = event.id
    notify()
    return event_id


def _step_time(investigation_id: uuid.UUID, kind: str, data: dict[str, Any]) -> StepTime | None:
    """How long a tool took, and which model gave no answer: small rows of their own, because the
    Health page counts them over months."""
    if kind == "tool_result":
        what, name, problem = "tool", data["name"], ""
        if data.get("error"):
            problem = "error"
        elif str(data.get("preview", "")).startswith(TIME_LIMIT):
            problem = "time"
    elif kind == "model_call_failed":
        what, name = "model", data["model"]
        problem = str(data.get("status") or data["error"].split(":", 1)[0])
    else:
        return None
    return StepTime(
        kind=what,
        investigation_id=investigation_id,
        name=name[:80],
        ms=data["ms"],
        problem=problem[:40],
    )


def add(
    db: Session, investigation_id: uuid.UUID, turn_id: int | None, kind: str, data: dict[str, Any]
) -> None:
    """Add an event inside the caller's transaction (call :func:`notify` after commit)."""
    db.add(Event(investigation_id=investigation_id, turn_id=turn_id, kind=kind, data=data))


def record_model_call(
    sessions: sessionmaker[Session],
    investigation_id: uuid.UUID,
    turn_id: int,
    *,
    agent_name: str,
    model_name: str,
    input_tokens: int,
    cached_tokens: int,
    output_tokens: int,
    reasoning_tokens: int,
    cost: Decimal | None,
    duration_ms: int,
    text: str,
    tool_calls: list[str],
) -> None:
    """Store one model call and add it to the investigation's running totals (M-1)."""
    with sessions() as db:
        db.add(
            ModelCall(
                investigation_id=investigation_id,
                turn_id=turn_id,
                agent_name=agent_name,
                model_name=model_name,
                input_tokens=input_tokens,
                cached_tokens=cached_tokens,
                output_tokens=output_tokens,
                reasoning_tokens=reasoning_tokens,
                cost=cost,
                duration_ms=duration_ms,
            )
        )
        values: dict[str, Any] = {
            "input_tokens": Investigation.input_tokens + input_tokens,
            "output_tokens": Investigation.output_tokens + output_tokens,
        }
        if cost is not None:
            values["cost"] = Investigation.cost + cost
        else:
            values["cost_missing"] = True
        db.execute(
            update(Investigation).where(Investigation.id == investigation_id).values(**values)
        )
        totals = db.execute(
            select(
                Investigation.cost,
                Investigation.cost_missing,
                Investigation.input_tokens,
                Investigation.output_tokens,
            ).where(Investigation.id == investigation_id)
        ).one()
        db.add(
            Event(
                investigation_id=investigation_id,
                turn_id=turn_id,
                kind="model_call",
                data={
                    "agent": agent_name,
                    "model": model_name,
                    "input_tokens": input_tokens,
                    "cached_tokens": cached_tokens,
                    "output_tokens": output_tokens,
                    "reasoning_tokens": reasoning_tokens,
                    "cost": float(cost) if cost is not None else None,
                    "ms": duration_ms,
                    "text": short(text, 4000),
                    "tool_calls": tool_calls,
                    "totals": {
                        "cost": float(totals[0]),
                        "cost_missing": bool(totals[1]),
                        "input_tokens": int(totals[2]),
                        "output_tokens": int(totals[3]),
                    },
                },
            )
        )
        db.commit()
    notify()


def next_tool_number(sessions: sessionmaker[Session], investigation_id: uuid.UUID) -> int:
    """Tool calls are numbered per investigation (#1, #2, ...), across all turns."""
    with sessions() as db:
        number = db.execute(
            update(Investigation)
            .where(Investigation.id == investigation_id)
            .values(tool_calls=Investigation.tool_calls + 1)
            .returning(Investigation.tool_calls)
        ).scalar_one()
        db.commit()
    return int(number)


@dataclass
class ToolCall:
    """One call as the trace has it: what a citation of ``#n`` points at."""

    n: int
    name: str
    args: dict[str, Any]
    failed: bool
    result: str  # the start of its result
    agent: str = "main"
    turn_id: int | None = None
    hidden: bool = False  # the decision model gave the agent only a note at first

    @property
    def first_line(self) -> str:
        return self.result.strip().split("\n", 1)[0]

    def text(self) -> str:
        shown = {k: v for k, v in self.args.items() if k != "looking_for" and v is not None}
        args = ", ".join(f"{k}={str(v)[:60]!r}" for k, v in list(shown.items())[:4])
        return f"#{self.n} {self.name}({args}): {self.first_line[:120]}"


def _tool_calls(rows: Iterable[Event]) -> list[ToolCall]:
    """One entry per call number, from its ``tool_call`` and ``tool_result`` events."""
    found: dict[int, dict[str, Event]] = {}
    for e in rows:
        n = int((e.data or {}).get("n") or 0)
        if n:
            found.setdefault(n, {})[e.kind] = e
    out = []
    for n, pair in sorted(found.items()):
        first = pair.get("tool_call") or pair["tool_result"]
        call = dict(pair["tool_call"].data or {}) if "tool_call" in pair else {}
        result = dict(pair["tool_result"].data or {}) if "tool_result" in pair else {}
        args = call.get("args")
        out.append(
            ToolCall(
                n=n,
                name=str(call.get("name") or result.get("name") or "?"),
                args=args if isinstance(args, dict) else {},
                failed=bool(result.get("error")),
                result=str(result.get("preview") or ""),
                agent=str(call.get("agent") or "main"),
                turn_id=first.turn_id,
                hidden=bool((result.get("check") or {}).get("hidden")),
            )
        )
    return out


def tool_call(
    sessions: sessionmaker[Session], investigation_id: uuid.UUID, number: int
) -> ToolCall | None:
    """The call with this number, or None if there was none."""
    with sessions() as db:
        calls = _tool_calls(
            db.scalars(
                select(Event).where(
                    Event.investigation_id == investigation_id,
                    Event.kind.in_(("tool_call", "tool_result")),
                    Event.data["n"].as_integer() == number,
                )
            )
        )
    return calls[0] if calls else None


def last_source(db: Session, investigation_id: uuid.UUID) -> str:
    """The fingerprint of the source code that the agent had last, or nothing."""
    data = db.scalar(
        select(Event.data)
        .where(Event.investigation_id == investigation_id, Event.kind == "source")
        .order_by(Event.id.desc())
        .limit(1)
    )
    return str((data or {}).get("digest") or "")


def tool_calls(db: Session, investigation_id: uuid.UUID) -> list[ToolCall]:
    """Every tool call of an investigation, in order."""
    return _tool_calls(
        db.scalars(
            select(Event)
            .where(
                Event.investigation_id == investigation_id,
                Event.kind.in_(("tool_call", "tool_result")),
            )
            .order_by(Event.id)
        )
    )


def events_after(
    db: Session, investigation_id: uuid.UUID, after: int, limit: int = 2000
) -> Iterable[Event]:
    return db.scalars(
        select(Event)
        .where(Event.investigation_id == investigation_id, Event.id > after)
        .order_by(Event.id)
        .limit(limit)
    ).all()


class Follower:
    """The steps of one investigation for a page that follows it live.

    Two steps that are written at the same moment can appear in another order than their ids: the
    later one is there, and the earlier one comes a moment after it. So this looks at the last
    half minute again each time, and gives what it hasn't given yet. What the page had before
    (``after``) can come a second time at first; it knows a step by its id."""

    def __init__(self, investigation_id: uuid.UUID, after: int) -> None:
        self.investigation_id, self.after = investigation_id, after
        self._settled: int | None = None  # everything up to this id was given
        self._given: dict[int, datetime] = {}  # what was given after it, and when it was written

    def new(self, db: Session, limit: int = 500) -> list[Event]:
        mine = Event.investigation_id == self.investigation_id
        old = db.scalar(select(func.clock_timestamp())) - SETTLED
        if self._settled is None:
            self._settled = db.scalar(
                select(Event.id)
                .where(mine, Event.id <= self.after, Event.created_at < old)
                .order_by(Event.id.desc())
                .limit(1)
            )
            self._settled = self._settled or 0
        elif passed := [n for n, at in self._given.items() if at < old]:
            self._settled = max(passed)
            self._given = {n: at for n, at in self._given.items() if n > self._settled}
        rows = db.scalars(
            select(Event)
            .where(mine, Event.id > self._settled, Event.id.not_in(list(self._given)))
            .order_by(Event.id)
            .limit(limit)
        ).all()
        self._given.update((e.id, e.created_at) for e in rows)
        return list(rows)
