"""The numbers of the Health page: what failed, how long everything takes, and where the time of one
investigation went.

Every time is shown as p50, p95 and p99: the time that 50, 95 and 99 of 100 stayed under. They are
counted by PostgreSQL from the single values, or for requests from how many fell into each range of
time (:mod:`lumina.meter`), never from other percentiles.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import ColumnElement, Float, Text, case, cast, func, or_, select
from sqlalchemy.orm import Session

from lumina.config import Settings
from lumina.db import CONNECTIONS
from lumina.errors import NotFound
from lumina.meter import DATABASE, LIMITED, MCP, TRACKER, WEB, Counted, percentile
from lumina.models import (
    HealthCheck,
    Investigation,
    Job,
    JobStatus,
    ModelCall,
    Project,
    Report,
    StepTime,
    Ticket,
    TicketAttachment,
    TicketTag,
    Turn,
    TurnKind,
    WorkTime,
)
from lumina.services import health, llm_models, request_times, trackers, work_times
from lumina.services.request_times import number_of

SHOWN_FAILURES = 300
LONGEST = 6


@dataclass
class Period:
    """A time that is counted, its parts for the charts, and the same time before it."""

    edges: list[datetime]  # of the parts, the last one is now
    before: datetime

    @property
    def start(self) -> datetime:
        return self.edges[0]

    @property
    def end(self) -> datetime:
        return self.edges[-1]


def period(days: int, zone: str) -> Period:
    """The last 24 hours, or so many whole days with today. An hour and a day begin when they do
    where the admin is."""
    now = datetime.now(UTC)
    try:
        there = now.astimezone(ZoneInfo(zone))
    except (ZoneInfoNotFoundError, ValueError, OSError):
        there = now
    if days == 1:
        hour = there.replace(minute=0, second=0, microsecond=0).astimezone(UTC)
        edges = [hour - timedelta(hours=n) for n in range(23, -1, -1)]
        return Period([now - health.DAY, *edges, now], now - 2 * health.DAY)
    midnight = there.replace(hour=0, minute=0, second=0, microsecond=0)
    edges = [midnight - timedelta(days=n) for n in range(days - 1, -1, -1)]
    return Period([*edges, now], midnight - timedelta(days=2 * days - 1))


# -- p50, p95, p99 ---------------------------------------------------------------------------
@dataclass
class Spread:
    """Milliseconds."""

    count: int = 0
    p50: float | None = None
    p95: float | None = None
    p99: float | None = None
    longest: float | None = None


def _spread(value: Any) -> tuple[Any, ...]:
    """The columns of a :class:`Spread`; empty values don't count."""
    shares = (func.percentile_cont(q).within_group(value) for q in (0.5, 0.95, 0.99))
    return (func.count(value), *shares, func.max(value))


def _of_requests(counted: Counted | None) -> Spread:
    if counted is None or not counted.count:
        return Spread()
    p50, p95, p99 = (percentile(counted.ranges, q) for q in (0.5, 0.95, 0.99))
    most = counted.longest_ms  # the end of a range can be above it
    shares = [min(p, most) for p in (p50, p95, p99) if p is not None]
    return Spread(counted.count, *shares, most)


@dataclass
class Number:
    """One line of "All numbers"."""

    key: str  # what the chart is asked for with
    group: str  # work | models | tools | connections | lumina
    name: str
    count: int  # how many there were, also those that went wrong
    errors: int
    now: Spread  # of those that worked
    before: Spread
    # Only for models.
    trend: list[float | None] = field(default_factory=list)
    tokens_per_second: float | None = None
    read_p95: float | None = None
    cached_share: float | None = None
    limited: int = 0


WORK = {
    "whole": WorkTime.total_ms,
    "wait": WorkTime.wait_ms,
    "files": WorkTime.files_ms,
    "index": WorkTime.index_ms,
    "report": WorkTime.report_ms,
}


def _first_work(project: Project | None) -> list[ColumnElement[bool]]:
    """The work from the start of an investigation to its report, or to its failure."""
    return [
        WorkTime.kind.in_(("start", work_times.FILES)),
        Investigation.test_run.is_(False),
        *_in(project),
    ]


def _in(project: Project | None) -> list[ColumnElement[bool]]:
    return [Investigation.project_id == project.id] if project else []


def _time_of(key: str) -> Any:
    """The time of work that was done to the end; a step that wasn't needed doesn't count as 0."""
    column = WORK[key]
    done = WorkTime.reason == ""
    return case((done if key in ("whole", "wait") else done & (column > 0), column))


def _in_time(at: Any, p: Period) -> list[ColumnElement[bool]]:
    return [at >= p.before, at < p.end]


def _now(at: Any, p: Period) -> Any:
    """Is it in the period, or in the time before? Group by the same object: PostgreSQL takes two
    with equal values for different ones."""
    return (at >= p.start).label("is_now")


def numbers(db: Session, p: Period, project: Project | None) -> list[Number]:
    return [
        *_work(db, p, project),
        *_models(db, p, project),
        *_tools(db, p, project),
        *_requests(db, p, project),
    ]


def _work(db: Session, p: Period, project: Project | None) -> list[Number]:
    row = WorkTime
    is_now = _now(row.ended_at, p)
    columns = [c for key in WORK for c in _spread(_time_of(key))]
    found = {
        rest[0]: rest[1:]
        for rest in db.execute(
            select(
                is_now,
                func.count(),
                func.count().filter(row.reason != ""),
                func.count().filter(row.kind == work_times.FILES),
                *columns,
            )
            .join(Investigation, Investigation.id == row.investigation_id)
            .where(*_in_time(row.ended_at, p), *_first_work(project))
            .group_by(is_now)
        )
    }
    nothing = (0, 0, 0, *(0, None, None, None, None) * len(WORK))
    now, before = (found.get(k, nothing) for k in (True, False))
    out = []
    for i, key in enumerate(WORK):
        at = 3 + i * 5
        a, b = Spread(*now[at : at + 5]), Spread(*before[at : at + 5])
        errors = {"whole": now[1], "files": now[2]}.get(key, 0)
        count = now[0] if key == "whole" else a.count + errors
        out.append(Number(key, "work", "", count, errors, a, b))
    return out


def _with_project(query: Any, table: Any, project: Project | None) -> Any:
    if project is None:
        return query
    return query.join(Investigation, Investigation.id == table.investigation_id).where(
        *_in(project)
    )


def _models(db: Session, p: Period, project: Project | None) -> list[Number]:
    call = ModelCall
    is_now = _now(call.created_at, p)
    per_second = case(
        (
            (call.duration_ms > 0) & (call.output_tokens > 0),
            call.output_tokens * 1000.0 / call.duration_ms,
        )
    )
    query = select(
        call.model_name,
        is_now,
        *_spread(call.duration_ms),
        func.percentile_cont(0.5).within_group(per_second),
        func.percentile_cont(0.95).within_group(call.input_tokens),
        func.sum(call.cached_tokens) * 1.0 / func.nullif(func.sum(call.input_tokens), 0),
    ).where(*_in_time(call.created_at, p))
    query = _with_project(query, call, project)
    answers = {
        (name, now): rest
        for name, now, *rest in db.execute(query.group_by(call.model_name, is_now))
    }
    failed = _failed_steps(db, "model", p, project)
    number = number_of(call.created_at, p.edges)
    trend: dict[str, list[float | None]] = {}
    query = _with_project(
        select(call.model_name, number, func.percentile_cont(0.5).within_group(call.duration_ms)),
        call,
        project,
    )
    for name, n, median in db.execute(
        query.where(call.created_at >= p.start, call.created_at < p.end).group_by(
            call.model_name, number
        )
    ):
        trend.setdefault(name, [None] * (len(p.edges) - 1))[n - 1] = median
    limited = request_times.between(db, p.start, p.end)
    out = []
    names = {name for name, now in answers if now} | set(failed)
    for name in names:
        got = answers.get((name, True), [0, None, None, None, None, None, None, None])
        before = answers.get((name, False), [0, None, None, None, None])
        errors = failed.get(name, 0)
        said_no = limited.get(LIMITED + name)
        out.append(
            Number(
                f"model:{name}",
                "models",
                name,
                got[0] + errors,
                errors,
                Spread(*got[:5]),
                Spread(*before[:5]),
                trend=trend.get(name, []),
                tokens_per_second=got[5],
                read_p95=got[6],
                cached_share=float(got[7]) if got[7] is not None else None,
                limited=said_no.count if said_no else 0,
            )
        )
    return sorted(out, key=lambda n: -n.count)


def _failed_steps(db: Session, kind: str, p: Period, project: Project | None) -> dict[str, int]:
    step = StepTime
    query = select(step.name, func.count()).where(
        step.kind == kind, step.problem != "", step.created_at >= p.start, step.created_at < p.end
    )
    rows = db.execute(_with_project(query, step, project).group_by(step.name))
    return {name: count for name, count in rows}


def _tools(db: Session, p: Period, project: Project | None) -> list[Number]:
    step = StepTime
    is_now = _now(step.created_at, p)
    worked = case((step.problem == "", step.ms))
    query = select(
        step.name,
        is_now,
        func.count(),
        func.count().filter(step.problem != ""),
        *_spread(worked),
    ).where(step.kind == "tool", *_in_time(step.created_at, p))
    found = {
        (name, now): rest
        for name, now, *rest in db.execute(
            _with_project(query, step, project).group_by(step.name, is_now)
        )
    }
    out = []
    for name, now in found:
        if not now:
            continue
        count, errors, *spread = found[name, True]
        _, _, *before = found.get((name, False), (0, 0))
        out.append(
            Number(f"tool:{name}", "tools", name, count, errors, Spread(*spread), Spread(*before))
        )
    return sorted(out, key=lambda n: -n.count)


def _requests(db: Session, p: Period, project: Project | None) -> list[Number]:
    found = request_times.by_time(db, [p.before, p.start, p.end])
    kinds = [
        (TRACKER + str(t.id), "connections", t.name)
        for t in trackers.list_trackers(db)
        if project is None or t.id == project.tracker_id
    ]
    if project is None:
        kinds += [(kind, "lumina", "") for kind in (WEB, MCP, DATABASE)]
    out = []
    for kind, group, name in kinds:
        now = found.get((kind, 1))
        if now is None and group == "connections":
            continue  # a demo connection, or nobody used it
        before = found.get((kind, 0))
        out.append(
            Number(
                kind,
                group,
                name,
                now.count if now else 0,
                now.failed if now else 0,
                _of_requests(now),
                _of_requests(before),
            )
        )
    return out


# -- one number over the time ----------------------------------------------------------------
def chart(db: Session, key: str, p: Period, project: Project | None) -> list[Spread]:
    """The spread of one number in each part of the period."""
    out = [Spread() for _ in p.edges[1:]]
    kind, _, name = key.partition(":")
    if key in WORK:
        query = _over_time(WorkTime.ended_at, _time_of(key), p).join(
            Investigation, Investigation.id == WorkTime.investigation_id
        )
        query = query.where(*_first_work(project))
    elif kind == "model":
        call = ModelCall
        query = _over_time(call.created_at, call.duration_ms, p).where(call.model_name == name)
        query = _with_project(query, call, project)
    elif kind == "tool":
        step = StepTime
        query = _over_time(step.created_at, step.ms, p).where(
            step.kind == "tool", step.name == name, step.problem == ""
        )
        query = _with_project(query, step, project)
    elif key in (WEB, MCP, DATABASE) or key.startswith(TRACKER):
        for (_, n), counted in request_times.by_time(db, p.edges, key).items():
            out[n] = _of_requests(counted)
        return out
    else:
        raise NotFound("LUMINA doesn't measure this.")
    for n, *spread in db.execute(query):
        out[n - 1] = Spread(*spread)
    return out


def _over_time(at: Any, value: Any, p: Period) -> Any:
    number = number_of(at, p.edges)
    return select(number, *_spread(value)).where(at >= p.start, at < p.end).group_by(number)


# -- the server ------------------------------------------------------------------------------
@dataclass
class Level:
    """How busy something of the server was: now, and over the time."""

    kind: str  # cpu | memory | busy | connections
    full: float
    now: float | None
    p95: float | None
    most: float | None
    trend: list[float | None]


def server(db: Session, settings: Settings, p: Period) -> list[Level]:
    row = HealthCheck
    columns = {
        "cpu": (row.cpu, 100),
        "memory": (row.memory, 100),
        "busy": (row.busy, settings.agent_workers),
        "connections": (row.connections, CONNECTIONS),
    }
    last = health.last_check(db)
    where = [row.at >= p.start, row.at < p.end]
    whole = db.execute(
        select(
            *(func.percentile_cont(0.95).within_group(cast(c, Float)) for c, _ in columns.values()),
            *(func.max(c) for c, _ in columns.values()),
        ).where(*where)
    ).one()
    trend: list[list[float | None]] = [[None] * (len(p.edges) - 1) for _ in columns]
    number = number_of(row.at, p.edges)
    for n, *means in db.execute(
        select(number, *(func.avg(cast(c, Float)) for c, _ in columns.values()))
        .where(*where)
        .group_by(number)
    ):
        for line, mean in zip(trend, means, strict=True):
            line[n - 1] = mean
    return [
        Level(
            kind,
            full,
            getattr(last, kind) if last else None,
            whole[i],
            whole[len(columns) + i],
            trend[i],
        )
        for i, (kind, (_, full)) in enumerate(columns.items())
    ]


# -- what failed -----------------------------------------------------------------------------
@dataclass
class Counts:
    done: int = 0
    failed: int = 0


@dataclass
class Failure:
    id: int  # of the WorkTime, for its timeline
    investigation_id: UUID
    title: str
    ticket_key: str | None
    project_name: str
    model_name: str
    reason: str
    error: str
    by: str
    at: datetime
    kind: str
    status: str  # of the investigation now
    can: bool  # is Try again there?


@dataclass
class Failures:
    edges: list[datetime]
    parts: list[Counts]
    now: Counts
    before: Counts
    failures: list[Failure]
    tool_errors: int
    time_limits: int  # scripts that ran too long
    tags: int  # tickets that didn't get their tag
    downloads: int  # attachments that couldn't be fetched


def _counted(db: Session, edges: Sequence[datetime], project: Project | None) -> list[Counts]:
    """Investigations that ended in each time. One that failed in it counts as failed, also if
    somebody tried it again with success. An answer in the chat doesn't count, unless it failed."""
    row = WorkTime
    number = number_of(row.ended_at, edges).label("number")
    each = (
        select(number, row.investigation_id, func.bool_or(row.reason != "").label("failed"))
        .join(Investigation, Investigation.id == row.investigation_id)
        .where(
            row.ended_at >= edges[0],
            row.ended_at < edges[-1],
            or_(row.kind != TurnKind.message, row.reason != ""),
            Investigation.test_run.is_(False),
            *_in(project),
        )
        .group_by(number, row.investigation_id)
        .subquery()
    )
    out = [Counts() for _ in edges[1:]]
    for n, done, failed in db.execute(
        select(
            each.c.number,
            func.count().filter(~each.c.failed),
            func.count().filter(each.c.failed),
        ).group_by(each.c.number)
    ):
        out[n - 1] = Counts(done, failed)
    return out


def failures(db: Session, p: Period, project: Project | None) -> Failures:
    row, inv = WorkTime, Investigation
    can = func.coalesce(func.bool_and(True).filter(*health.can_try_again()), False)
    rows = db.execute(
        select(row, inv, can)
        .join(inv, inv.id == row.investigation_id)
        .join(Project, Project.id == inv.project_id)
        .where(
            row.reason != "",
            row.ended_at >= p.start,
            row.ended_at < p.end,
            inv.test_run.is_(False),
            *_in(project),
        )
        .group_by(row.id, inv.id)
        .order_by(row.ended_at.desc())
        .limit(SHOWN_FAILURES)
    )
    found: dict[tuple[UUID, str], Failure] = {}
    for w, i, may in rows:
        # Of the same failure again and again, the last one.
        found.setdefault(
            (i.id, w.reason),
            Failure(
                w.id,
                i.id,
                i.title,
                i.ticket_key,
                i.project.name,
                w.model_name,
                w.reason,
                w.error,
                i.started_by,
                w.ended_at,
                w.kind,
                i.status,
                may,
            ),
        )
    before, now = _counted(db, [p.before, p.start, p.end], project)
    went_on = db.execute(
        _with_project(
            select(
                func.count().filter(StepTime.problem == "error"),
                func.count().filter(StepTime.problem == "time"),
            ).where(
                StepTime.kind == "tool",
                StepTime.created_at >= p.start,
                StepTime.created_at < p.end,
            ),
            StepTime,
            project,
        )
    ).one()
    return Failures(
        edges=p.edges,
        parts=_counted(db, p.edges, project),
        now=now,
        before=before,
        failures=list(found.values()),
        tool_errors=went_on[0],
        time_limits=went_on[1],
        tags=_failed_tags(db, p, project),
        downloads=_failed_downloads(db, p, project),
    )


def _failed_tags(db: Session, p: Period, project: Project | None) -> int:
    query = (
        select(func.count())
        .select_from(TicketTag)
        .join(Report, Report.id == TicketTag.report_id)
        .join(Investigation, Investigation.id == Report.investigation_id)
        .where(TicketTag.state == "failed", TicketTag.at >= p.start, *_in(project))
    )
    return db.scalar(query) or 0


def _failed_downloads(db: Session, p: Period, project: Project | None) -> int:
    query = select(func.count(Job.id)).where(
        Job.kind == "download", Job.status == JobStatus.failed, Job.finished_at >= p.start
    )
    if project is not None:
        query = (
            query.select_from(Job)
            .join(
                TicketAttachment,
                cast(TicketAttachment.id, Text) == Job.payload["attachment_id"].as_string(),
            )
            .join(Ticket, Ticket.id == TicketAttachment.ticket_id)
            .where(Ticket.project_id == project.id)
        )
    return db.scalar(query) or 0


# -- how long it takes -----------------------------------------------------------------------
@dataclass
class StepMean:
    """How long a step takes on average, so that the steps add up to the whole."""

    step: str
    now: float | None
    before: float | None


@dataclass
class Longest:
    id: int
    title: str
    ticket_key: str | None
    agent: str
    model_name: str
    total_ms: int


@dataclass
class Logs:
    """The logs of an investigation, on average, in bytes."""

    name: str  # of the project, empty for all
    now: float | None
    before: float | None


@dataclass
class Times:
    done: int
    steps: list[StepMean]
    logs: list[Logs]  # all, then each project
    longest: list[Longest]


STEPS = ("wait", "files", "index", "model", "tools", "report")


def times(db: Session, p: Period, project: Project | None) -> Times:
    row, inv = WorkTime, Investigation
    is_now = _now(row.ended_at, p)
    columns = [getattr(row, f"{step}_ms") for step in STEPS]
    rest = row.total_ms - sum(columns[1:], columns[0])
    where = [*_in_time(row.ended_at, p), *_first_work(project), row.reason == ""]
    means = {
        now: values
        for now, *values in db.execute(
            select(
                is_now,
                func.count(),
                *(func.avg(cast(c, Float)) for c in [*columns, rest]),
                func.avg(cast(case((inv.input_bytes > 0, inv.input_bytes)), Float)),
            )
            .join(inv, inv.id == row.investigation_id)
            .where(*where)
            .group_by(is_now)
        )
    }
    nothing = [0, *[None] * (len(STEPS) + 2)]
    now, before = means.get(True, nothing), means.get(False, nothing)
    logs: dict[str, dict[bool, float | None]] = {}
    for name, recent, size in db.execute(
        select(
            Project.name,
            is_now,
            func.avg(cast(case((inv.input_bytes > 0, inv.input_bytes)), Float)),
        )
        .join(inv, inv.id == row.investigation_id)
        .join(Project, Project.id == inv.project_id)
        .where(*where)
        .group_by(Project.name, is_now)
        .order_by(Project.name)
    ):
        logs.setdefault(name, {})[recent] = size
    longest = db.execute(
        select(row, inv)
        .join(inv, inv.id == row.investigation_id)
        .where(*where, row.ended_at >= p.start)
        .order_by(row.total_ms.desc())
        .limit(LONGEST)
    )
    return Times(
        done=now[0],
        steps=[
            StepMean(step, now[1 + i], before[1 + i]) for i, step in enumerate([*STEPS, "other"])
        ],
        logs=[
            Logs("", now[-1], before[-1]),
            *(Logs(name, sizes.get(True), sizes.get(False)) for name, sizes in logs.items()),
        ],
        longest=[
            Longest(w.id, i.title, i.ticket_key, i.agent, w.model_name, w.total_ms)
            for w, i in longest
        ],
    )


# -- the last 24 hours, in short ---------------------------------------------------------------
@dataclass
class Day:
    done: int
    failed: int
    p50: float | None  # of the whole investigation
    longest_wait: float | None


def last_days(db: Session) -> list[Day]:
    """The last 24 hours, and the 24 hours before."""
    p = period(1, "UTC")
    counts = _counted(db, [p.before, p.start, p.end], None)
    whole, wait, *_ = _work(db, p, None)
    return [
        Day(counts[1].done, counts[1].failed, whole.now.p50, wait.now.longest),
        Day(counts[0].done, counts[0].failed, whole.before.p50, wait.before.longest),
    ]


# -- one investigation -------------------------------------------------------------------------
@dataclass
class Bar:
    lane: str
    start_ms: float  # since the beginning
    ms: float
    name: str
    agent: str
    failed: bool


@dataclass
class Usual:
    p50: float | None
    p95: float | None


@dataclass
class Timeline:
    """Where the time of one piece of work went, beside what others of the same agent need."""

    investigation_id: UUID
    title: str
    ticket_key: str | None
    project_name: str
    agent: str
    model_name: str
    by: str
    start: datetime
    kind: str
    reason: str
    error: str
    took: dict[str, int]  # the steps, and "total"
    usual: dict[str, Usual]
    bars: list[Bar]


def timeline(db: Session, work_id: int) -> Timeline:
    row = db.get(WorkTime, work_id)
    if row is None:
        raise NotFound("This investigation isn't there any more.")
    inv = db.get_one(Investigation, row.investigation_id)
    if row.turn_id is not None:
        work = work_times.of_turn(db, db.get_one(Turn, row.turn_id))
    else:
        job = db.get(Job, row.job_id) if row.job_id is not None else None
        found = work_times.of_job(job) if job is not None else None
        if found is None:
            raise NotFound("LUMINA doesn't know the steps of this one.")
        work = found

    def ms(at: datetime) -> float:
        return (at - work.start).total_seconds() * 1000

    names = ("total", *STEPS)
    likes = db.execute(
        select(
            *(
                func.percentile_cont(q).within_group(getattr(WorkTime, f"{name}_ms"))
                for name in names
                for q in (0.5, 0.95)
            )
        )
        .join(Investigation, Investigation.id == WorkTime.investigation_id)
        .where(
            *_first_work(None),
            WorkTime.reason == "",
            WorkTime.id != row.id,
            WorkTime.ended_at >= datetime.now(UTC) - timedelta(days=30),
            Investigation.agent == inv.agent,
        )
    ).one()
    return Timeline(
        investigation_id=inv.id,
        title=inv.title,
        ticket_key=inv.ticket_key,
        project_name=inv.project.name,
        agent=inv.agent,
        model_name=row.model_name,
        by=inv.started_by,
        start=work.start,
        kind=row.kind,
        reason=row.reason,
        error=row.error,
        took={name: getattr(row, f"{name}_ms") for name in names},
        usual={
            name: Usual(likes[2 * i], likes[2 * i + 1])
            for i, name in enumerate(names)
            if row.kind == "start"  # an answer in the chat is another kind of work
        },
        bars=[
            Bar(s.lane, max(0.0, ms(s.start)), ms(s.end) - ms(s.start), s.name, s.agent, s.failed)
            for s in work.steps
        ],
    )


# -- the chart of one part -----------------------------------------------------------------------
@dataclass
class Point:
    at: datetime
    value: float | None


def part_chart(db: Session, part_id: str) -> list[Point]:
    """A model: the usual time for an answer in each of the last 24 hours. The disk: the free bytes
    on each of the last 30 days. Other parts have no chart."""
    now = datetime.now(UTC)
    if part_id == "disk":
        return [Point(at, free) for at, free in health.free_by_day(db, now)]
    kind, _, model_id = part_id.partition(":")
    if kind != "model":
        return []
    model = llm_models.get_model(db, model_id)
    p = period(1, "UTC")
    values = chart(db, f"model:{model.name}", p, None)
    return [Point(at, one.p50) for at, one in zip(p.edges, values, strict=False)]
