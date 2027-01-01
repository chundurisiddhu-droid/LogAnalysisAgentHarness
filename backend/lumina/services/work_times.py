"""Where the time of an investigation went.

The trace says when each step ended and how long it took. Once a turn has ended, LUMINA adds that
up for the Health page (:class:`lumina.models.WorkTime`), and draws it as a timeline when an admin
opens one investigation. Investigations of earlier releases have the same trace, so they count too.

Steps run side by side: sub-agents ask the model while others search. So that the parts of a turn
don't add up to more than it took, each moment counts once: for the report if anyone wrote on it,
else for the model if any agent waited for an answer, else for the tools.
"""

import logging
import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Text, and_, cast, exists, or_, select
from sqlalchemy.orm import Session, sessionmaker

from lumina.harness.config import SET_UP
from lumina.models import (
    Event,
    Investigation,
    InvestigationStatus,
    Job,
    JobStatus,
    Turn,
    TurnKind,
    TurnStatus,
    WorkTime,
)

log = logging.getLogger("lumina.health")

PREPARE = "prepare_investigation"  # the job (services/investigations.py)
FILES = "files"  # WorkTime.kind when the files couldn't be prepared
REPORT_TOOLS = frozenset({"report_fill_section", "report_clear_section", "submit_report"})
# Somebody else works or answers while these run, and that is counted by itself.
NOT_WORK = frozenset({"task", "ask_user"})
INDEXED = re.compile(r"^Indexed .* \((\d+\.\d) s\)")  # what runner.py writes when it is done

# Why something failed. The web app has the words for each.
REASONS = (
    "model",  # no answer: it took too long, no connection, or an error of the endpoint
    "limit",  # too many requests (429)
    "key",  # the endpoint refused LUMINA (401, 403)
    "request",  # the endpoint or the model refused this request
    "setup",  # the model's endpoint isn't set up, or the model was switched off
    "files",  # a file couldn't be unpacked
    "disk",
    "stopped",  # LUMINA itself was stopped, more than twice
    "other",
)
# These are over once a part of LUMINA works again, so trying again makes sense.
FROM_OUTSIDE = ("model", "limit", "key", "disk")

MEASURED_DAYS = 61  # the last 30 days, and the 30 days before
AT_ONCE = 100


@dataclass
class Step:
    lane: str  # wait | files | index | model | tools | report | answer
    start: datetime
    end: datetime
    name: str = ""  # of the tool or the model
    agent: str = ""  # who did it, "main" or a sub-agent
    failed: bool = False


@dataclass
class Work:
    """One turn, or files that couldn't be prepared, with its steps."""

    kind: str
    start: datetime
    end: datetime
    steps: list[Step]
    model_name: str = ""
    turn: Turn | None = None
    job: Job | None = None
    error: str = ""
    model_error: str = ""  # of the last model call without an answer
    model_status: int | None = None

    @property
    def reason(self) -> str:
        """Why it failed. The words are those that LUMINA wrote when it happened."""
        said = self.error
        if not said:
            return ""
        if "disk is full" in said:
            return "disk"
        if said.startswith("LUMINA stopped while"):
            return "stopped"
        # Until 0.47 there was one endpoint, the LLM proxy.
        if SET_UP in said or said.startswith("The LLM proxy") or "is no longer available" in said:
            return "setup"
        if self.model_error and said == self.model_error:
            status = self.model_status or 0
            if status in (401, 403):
                return "key"
            if status == 429:
                return "limit"
            return "request" if 400 <= status < 500 and status != 408 else "model"
        if self.kind == FILES or "can't be added" in said:
            return "files"
        return "other"


# -- reading the trace ---------------------------------------------------------------------
def _prepare_job(db: Session, investigation_id: uuid.UUID, before: datetime) -> Job | None:
    """The job that prepared the files for a turn. It adds the turn as the last thing it does."""
    return db.scalar(
        select(Job)
        .where(
            Job.kind == PREPARE,
            Job.payload["investigation_id"].as_string() == str(investigation_id),
            Job.created_at <= before,
        )
        .order_by(Job.id.desc())
        .limit(1)
    )


def _of_job(job: Job) -> list[Step]:
    if job.started_at is None or job.finished_at is None:
        return []
    failed = job.status == JobStatus.failed
    return [
        Step("wait", job.created_at, job.started_at),
        Step("files", job.started_at, job.finished_at, failed=failed),
    ]


def of_job(job: Job, error: str = "") -> Work | None:
    """Files that couldn't be prepared."""
    if job.finished_at is None:
        return None
    said = job.error or error
    return Work(FILES, job.created_at, job.finished_at, _of_job(job), job=job, error=said)


def of_turn(db: Session, turn: Turn) -> Work:
    """The steps of a turn so far."""
    start = turn.created_at
    steps: list[Step] = []
    if turn.kind == TurnKind.start:
        job = _prepare_job(db, turn.investigation_id, turn.created_at)
        if job is not None:
            start, steps = job.created_at, _of_job(job)
    end = turn.finished_at or datetime.now(UTC)
    work = Work(turn.kind, start, end, steps, turn.model_name, turn, error=turn.error)
    data = Event.data
    rows = db.execute(
        select(
            Event.kind,
            Event.created_at,
            data["ms"].as_integer(),
            data["n"].as_integer(),
            data["name"].as_string(),
            data["agent"].as_string(),
            data["model"].as_string(),
            data["tool_calls"],
            data["error"].as_string(),
            data["status"].as_string(),
            data["text"].as_string(),
        )
        .where(
            Event.investigation_id == turn.investigation_id,
            Event.turn_id == turn.id,
            Event.kind.in_(
                (
                    "turn_started",
                    "question",
                    "answer",
                    "status",
                    "model_call",
                    "model_call_failed",
                    "tool_call",
                    "tool_result",
                )
            ),
        )
        .order_by(Event.id)
    )
    waits_since: datetime | None = turn.created_at
    asked_at: datetime | None = None
    agents: dict[int, str] = {}
    for kind, at, ms, n, name, agent, model, calls, error, status, text in rows:
        began = at - timedelta(milliseconds=ms or 0)
        if kind == "turn_started":
            if waits_since is not None:
                steps.append(Step("wait", waits_since, at))
            waits_since = None
        elif kind == "question":
            asked_at = at
        elif kind == "answer":
            if asked_at is not None:
                steps.append(Step("answer", asked_at, at))
            asked_at, waits_since = None, at
        elif kind == "status":
            indexed = INDEXED.match(text or "")
            if indexed:
                began = at - timedelta(seconds=float(indexed[1]))
                steps.append(Step("index", began, at))
        elif kind == "model_call":
            lane = "report" if REPORT_TOOLS.intersection(calls or []) else "model"
            steps.append(Step(lane, began, at, model or "", agent or "main"))
        elif kind == "model_call_failed":
            steps.append(Step("model", began, at, model or "", agent or "main", failed=True))
            work.model_error = error or ""
            work.model_status = int(status) if status and status.isdigit() else None
        elif kind == "tool_call":
            agents[n] = agent or "main"
        elif name not in NOT_WORK:
            lane = "report" if name in REPORT_TOOLS else "tools"
            failed = error == "true"
            steps.append(Step(lane, began, at, name or "?", agents.get(n, "main"), failed))
    if turn.finished_at is None and waits_since is not None:
        steps.append(Step("wait", waits_since, end))
    if turn.finished_at is None and asked_at is not None:
        steps.append(Step("answer", asked_at, end))
    return work


# -- adding up -----------------------------------------------------------------------------
def _covered(steps: Iterable[Step]) -> int:
    """The milliseconds in which at least one of the steps ran."""
    total, until = timedelta(), None
    for step in sorted(steps, key=lambda s: s.start):
        begin = step.start if until is None else max(step.start, until)
        if step.end > begin:
            total += step.end - begin
            until = step.end
    return round(total.total_seconds() * 1000)


def add_up(work: Work) -> dict[str, int]:
    """The milliseconds of each part, and in all."""
    lanes: dict[str, list[Step]] = {}
    for step in work.steps:
        lanes.setdefault(step.lane, []).append(step)
    report, model, tools = (lanes.get(k, []) for k in ("report", "model", "tools"))
    upto_report, upto_model = _covered(report), _covered(report + model)
    whole = round((work.end - work.start).total_seconds() * 1000)
    return {
        "total_ms": max(0, whole - _covered(lanes.get("answer", []))),
        "wait_ms": _covered(lanes.get("wait", [])),
        "files_ms": _covered(lanes.get("files", [])),
        "index_ms": _covered(lanes.get("index", [])),
        "model_ms": upto_model - upto_report,
        "tools_ms": _covered(report + model + tools) - upto_model,
        "report_ms": upto_report,
    }


def _row(work: Work, investigation_id: uuid.UUID, failed: bool) -> WorkTime:
    return WorkTime(
        investigation_id=investigation_id,
        turn_id=work.turn.id if work.turn else None,
        job_id=work.job.id if work.job else None,
        kind=work.kind,
        model_name=work.model_name,
        reason=(work.reason or "other") if failed else "",
        error=work.error[:1000] if failed else "",
        ended_at=work.end,
        **add_up(work),
    )


# -- keeping it ----------------------------------------------------------------------------
def measure_new(sessions: sessionmaker[Session]) -> int:
    """Add up the work that ended and isn't counted yet, also that of earlier releases. Returns how
    much it was; call it again while it is :data:`AT_ONCE`."""
    since = datetime.now(UTC) - timedelta(days=MEASURED_DAYS)
    with sessions() as db:
        turns = db.scalars(
            select(Turn)
            .where(
                Turn.status.in_((TurnStatus.done, TurnStatus.failed)),
                Turn.finished_at >= since,
                ~exists().where(WorkTime.turn_id == Turn.id),
            )
            .order_by(Turn.id.desc())
            .limit(AT_ONCE)
        ).all()
        for turn in turns:
            work = of_turn(db, turn)
            db.add(_row(work, turn.investigation_id, turn.status == TurnStatus.failed))
        found = len(turns) + _measure_failed_files(db, since)
        db.commit()
    return found


def _measure_failed_files(db: Session, since: datetime) -> int:
    inv = Investigation
    never_began = and_(
        inv.status == InvestigationStatus.failed, ~exists().where(Turn.investigation_id == inv.id)
    )
    rows = db.execute(
        select(Job, inv.id, inv.status_detail)
        .join(inv, cast(inv.id, Text) == Job.payload["investigation_id"].as_string())
        .where(
            Job.kind == PREPARE,
            Job.finished_at >= since,
            or_(Job.status == JobStatus.failed, and_(Job.status == JobStatus.done, never_began)),
            ~exists().where(WorkTime.job_id == Job.id),
        )
        .order_by(Job.id.desc())
        .limit(AT_ONCE)
    ).all()
    for job, investigation_id, detail in rows:
        work = of_job(job, detail)
        if work is not None:
            db.add(_row(work, investigation_id, failed=True))
    return len(rows)
