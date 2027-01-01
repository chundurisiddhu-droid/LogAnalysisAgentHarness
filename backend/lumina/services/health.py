"""Does LUMINA work? The Health page of LUMINA Admin (docs/07, F-50).

Every few minutes LUMINA looks at all its parts: it signs in to each Jira and RTC, reads how busy
the server is, asks if the sandbox is ready. What it found is kept (:class:`HealthCheck`), for the
last 24 hours on the page and for the numbers over a month. Everything that a query can tell is read
again whenever someone opens the page, so a repair shows at once.

Models are judged only by the answers that agents wait for: a question every few minutes only to
test them would cost money. Warnings stay inside LUMINA; nothing is sent.
"""

import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Text, case, cast, func, select, text
from sqlalchemy.dialects.postgresql import DATE
from sqlalchemy.orm import Session, sessionmaker

from lumina import __version__, audit, load
from lumina.config import Settings
from lumina.errors import Invalid, LuminaError
from lumina.harness import sandbox, turns
from lumina.identity import AdminContext
from lumina.meter import WEB, meter, percentile
from lumina.models import (
    AppSetting,
    Event,
    HealthCheck,
    Investigation,
    InvestigationStatus,
    Job,
    JobStatus,
    LlmEndpoint,
    LlmModel,
    ModelCall,
    Project,
    Question,
    Release,
    StepTime,
    Turn,
    TurnStatus,
    WorkTime,
)
from lumina.services import deletion, graph_updates, investigations, request_times, trackers
from lumina.services import work_times as work
from lumina.services.people import Caller

log = logging.getLogger("lumina.health")

EVERY = timedelta(minutes=5)
KEY = "health_limits"  # in app_settings
STARTED = datetime.now(UTC)  # this process

LOW_DISK_SHARE, LOW_DISK_BYTES = 0.05, 5 * 1024**3
FULL_DISK_BYTES = 1024**3  # with less than this, hardly anything can start
RECENT = timedelta(minutes=15)
DAY = timedelta(days=1)
MONTH = timedelta(days=30)
# How many values are needed before LUMINA says that something is slower than usual.
FEW_ANSWERS, USUAL_ANSWERS, FEW_REQUESTS = 3, 20, 20
# With one of these a model or its endpoint refused one call, which says nothing about the rest.
NOT_THE_MODEL = ("400", "404", "413", "422")
MODEL_STEPS = ("model", "model_test", "skill_builder")
STATES = ("fail", "warn", "ok", "off")  # in this order on the page


# -- when to warn ----------------------------------------------------------------------------
CHOICES: dict[str, tuple[int, ...]] = {
    "disk_days": (7, 14, 30),
    "model_slower": (2, 3, 5),
    "still_minutes": (10, 20, 60),
    "wait_minutes": (15, 30, 120),
    "failed_in_an_hour": (1, 3, 5),
    "page_seconds": (1, 2, 5),
    "memory_percent": (80, 90, 95),
    "backup_days": (1, 2, 7, 0),  # 0: never
}


@dataclass
class Limits:
    """From when on LUMINA warns. What doesn't work always shows."""

    disk_days: int = 14
    model_slower: int = 3  # times
    still_minutes: int = 20
    wait_minutes: int = 30
    failed_in_an_hour: int = 3
    page_seconds: int = 2
    memory_percent: int = 90
    backup_days: int = 2

    def check(self) -> None:
        for name, value in asdict(self).items():
            if value not in CHOICES[name]:
                raise Invalid(f"{name}: one of {', '.join(map(str, CHOICES[name]))}.")


def get_limits(db: Session) -> Limits:
    row = db.get(AppSetting, KEY)
    saved = row.value if row is not None and isinstance(row.value, dict) else {}
    return Limits(**{k: v for k, v in saved.items() if v in CHOICES.get(k, ())})


def save_limits(db: Session, limits: Limits, admin: AdminContext) -> None:
    limits.check()
    before, after = asdict(get_limits(db)), asdict(limits)
    if before == after:
        return
    row = db.get(AppSetting, KEY)
    if row is None:
        db.add(AppSetting(key=KEY, value=after))
    else:
        row.value = after
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action="health_limits.update",
        entity="settings",
        entity_id=KEY,
        summary="Changed when the Health page warns",
        before=before,
        after=after,
    )


# -- the parts -------------------------------------------------------------------------------
@dataclass
class Part:
    """Something that LUMINA needs in order to work. The web app has the words for each ``kind``,
    from its ``facts``."""

    id: str
    kind: str
    name: str = ""
    state: str = "ok"  # one of STATES
    since: datetime | None = None  # when it began to be like this
    used: bool = True  # False: nobody needed it lately, so nothing says that it works
    facts: dict[str, Any] = field(default_factory=dict)

    @property
    def bad(self) -> bool:
        return self.state in ("fail", "warn")


def last_check(db: Session) -> HealthCheck | None:
    return db.scalar(select(HealthCheck).order_by(HealthCheck.at.desc()).limit(1))


def parts(db: Session, settings: Settings, seen: HealthCheck | None = None) -> list[Part]:
    """Every part as it is now, what is broken first. ``seen`` has what only a check finds out."""
    seen = seen or last_check(db) or HealthCheck(facts={}, states={})
    limits, facts = get_limits(db), seen.facts
    found = [
        *_work(db, settings, limits),
        *_trackers(db, facts),
        *_models(db, limits, facts),
        _disk(settings, limits, facts),
        _app(limits, facts),
        _server(db, limits, facts),
        Part("database", "database", facts=facts.get("database", {})),
        _sandbox(db, facts),
        _graphs(db, facts),
        _backup(db, settings, limits),
    ]
    now = datetime.now(UTC)
    for part in found:
        before = seen.states.get(part.id)
        if part.since is None:
            same = before is not None and before["state"] == part.state
            part.since = datetime.fromisoformat(before["since"]) if same and before else now
    return sorted(found, key=lambda p: STATES.index(p.state))


def _trackers(db: Session, facts: dict[str, Any]) -> list[Part]:
    said, users = trackers.states(db), trackers.projects_by_tracker(db)
    out = []
    for t in trackers.list_trackers(db):
        state = said.get(t.id)
        works = state is None or state["ok"]
        out.append(
            Part(
                f"tracker:{t.id}",
                "tracker",
                t.name,
                "ok" if works else "fail",
                since=datetime.fromisoformat(state["since"]) if state else None,
                used=state is not None,
                facts={
                    "type": t.tracker_type,
                    "demo": t.mode == "demo",
                    "projects": [p.name for p in users.get(t.id, [])],
                    "message": "" if state is None else state["message"],
                    "refused": bool(state) and not works and not trackers.may_probe(state),
                    "ms": facts.get("trackers", {}).get(str(t.id)),
                },
            )
        )
    return out


def calls_of_models(
    db: Session, since: datetime
) -> tuple[dict[str, datetime], dict[str, list[tuple[datetime, str]]]]:
    """By the name of the model: when it answered last, and its calls without an answer, the last
    one first, each with its problem."""
    call, step = ModelCall, StepTime
    answered: dict[str, datetime] = {
        name: at
        for name, at in db.execute(
            select(call.model_name, func.max(call.created_at))
            .where(call.created_at >= since)
            .group_by(call.model_name)
        )
    }
    # Tests by an admin and the skill builder aren't in ModelCall, also when the model answered.
    of_models = (step.kind.in_(MODEL_STEPS), step.created_at >= since)
    for name, at in db.execute(
        select(step.name, func.max(step.created_at))
        .where(*of_models, step.problem == "")
        .group_by(step.name)
    ):
        answered[name] = max(at, answered.get(name, at))
    failures: dict[str, list[tuple[datetime, str]]] = {}
    for name, at, problem in db.execute(
        select(step.name, step.created_at, step.problem)
        .where(*of_models, step.problem.not_in(("", *NOT_THE_MODEL)))
        .order_by(step.created_at.desc())
        .limit(500)
    ):
        failures.setdefault(name, []).append((at, problem))
    return answered, failures


def _models(db: Session, limits: Limits, facts: dict[str, Any]) -> list[Part]:
    now, known = datetime.now(UTC), facts.get("models", {})
    call = ModelCall
    recent = {
        name: (count, median)
        for name, count, median in db.execute(
            select(call.model_name, func.count(), _median(call.duration_ms))
            .where(call.created_at >= now - RECENT)
            .group_by(call.model_name)
        )
    }
    answered, failures = calls_of_models(db, now - DAY)
    endpoints = {
        row.id: row
        for row in db.execute(select(LlmEndpoint.id, LlmEndpoint.name, LlmEndpoint.updated_at))
    }
    out = []
    models = db.scalars(select(LlmModel).order_by(func.lower(LlmModel.name))).all()
    for m in models:
        numbers = known.get(m.name, {})
        if not m.enabled and not numbers:
            continue  # switched off, and nobody used it for a month
        # What failed before an answer, or before somebody changed something, is over.
        endpoint = endpoints.get(m.endpoint_id) if m.endpoint_id else None
        changed = [m.updated_at, *([endpoint.updated_at] if endpoint else [])]
        over = max(changed + ([answered[m.name]] if m.name in answered else []))
        failed = [f for f in failures.get(m.name, []) if f[0] > over]
        count, median = recent.get(m.name, (0, None))
        usual = numbers.get("usual_ms")
        slow = (
            count >= FEW_ANSWERS
            and numbers.get("usual_count", 0) >= USUAL_ANSWERS
            and median > limits.model_slower * usual
        )
        state = "off" if not m.enabled else "fail" if failed else "warn" if slow else "ok"
        out.append(
            Part(
                f"model:{m.id}",
                "model",
                m.name,
                state,
                since=failed[-1][0] if state == "fail" else None,
                used=bool(count or failed or answered.get(m.name, now - DAY) >= now - RECENT),
                facts={
                    "model_id": str(m.id),
                    "endpoint": endpoint.name if endpoint else "",
                    "others": sum(o.enabled for o in models if o is not m),
                    "now_ms": median,
                    "day_ms": numbers.get("day_ms"),
                    "usual_ms": usual,
                    "failed": len(failed),
                    "problem": failed[0][1] if failed else "",
                    "answered_at": answered[m.name].isoformat() if m.name in answered else None,
                },
            )
        )
    return out


def _median(column: Any) -> Any:
    return func.percentile_cont(0.5).within_group(column)


def _disk(settings: Settings, limits: Limits, facts: dict[str, Any]) -> Part:
    disk = deletion.disk(settings)
    per_day = facts.get("disk_per_day") or 0
    days = disk.free / per_day if per_day else None
    low = disk.free < max(disk.total * LOW_DISK_SHARE, LOW_DISK_BYTES)
    state = "ok"
    if disk.free < FULL_DISK_BYTES:
        state = "fail"
    elif low or (days is not None and days < limits.disk_days):
        state = "warn"
    return Part(
        "disk",
        "disk",
        state=state,
        facts={"free": disk.free, "total": disk.total, "per_day": per_day, "days": days},
    )


def _app(limits: Limits, facts: dict[str, Any]) -> Part:
    recent, day = facts.get("pages_now", {}), facts.get("pages_day", {})
    slow = recent.get("count", 0) >= FEW_REQUESTS and recent["p95"] > limits.page_seconds * 1000
    return Part(
        "app",
        "app",
        state="warn" if slow else "ok",
        facts={
            "started": STARTED.isoformat(),
            "version": __version__,
            "p95_now": recent.get("p95"),
            "p50": day.get("p50"),
            "p95": day.get("p95"),
        },
    )


def _server(db: Session, limits: Limits, facts: dict[str, Any]) -> Part:
    known = facts.get("server", {})
    last = db.scalars(
        select(HealthCheck.memory)
        .where(HealthCheck.at >= datetime.now(UTC) - RECENT - EVERY / 2)
        .order_by(HealthCheck.at.desc())
        .limit(RECENT // EVERY)
    ).all()
    full = len(last) == RECENT // EVERY and all((m or 0) > limits.memory_percent for m in last)
    return Part(
        "server",
        "server",
        state="warn" if full else "ok",
        used=known.get("memory") is not None,
        facts=known,
    )


def _sandbox(db: Session, facts: dict[str, Any]) -> Part:
    cfg = sandbox.get_sandbox(db)
    if not cfg.on:
        return Part("sandbox", "sandbox", state="off")
    known = facts.get("sandbox", {})
    missing = known.get("missing", "") if known.get("of") == _named(cfg) else ""
    return Part(
        "sandbox",
        "sandbox",
        state="fail" if missing else "ok",
        facts={"engine": cfg.engine, "message": missing},
    )


def _named(cfg: sandbox.SandboxConfig) -> str:
    return f"{cfg.engine} {cfg.command} {cfg.image}"


def _graphs(db: Session, facts: dict[str, Any]) -> Part:
    if not graph_updates.is_on(db):
        return Part("graphs", "graphs", state="off")
    known = facts.get("graphs", {})
    return Part("graphs", "graphs", state="warn" if known.get("look") else "ok", facts=known)


def _backup(db: Session, settings: Settings, limits: Limits) -> Part:
    newest = None
    if settings.backups_dir.is_dir():
        files = [f.stat() for f in settings.backups_dir.glob("lumina-db-*.sql.gz")]
        newest = max(files, key=lambda f: f.st_mtime, default=None)
    at = datetime.fromtimestamp(newest.st_mtime, UTC) if newest else None
    # A new LUMINA has some days for its first one.
    since = at or db.scalar(select(func.min(Release.first_started_at)))
    late = (
        limits.backup_days > 0
        and since is not None
        and since < datetime.now(UTC) - timedelta(days=limits.backup_days)
    )
    return Part(
        "backup",
        "backup",
        state="warn" if late else "ok",
        facts={"at": at.isoformat() if at else None, "bytes": newest.st_size if newest else 0},
    )


# -- the investigations ----------------------------------------------------------------------
def _seconds(since: datetime | None) -> float:
    return max(0.0, (datetime.now(UTC) - since).total_seconds()) if since else 0.0


@dataclass
class Running:
    """An investigation at work, and what it does this moment."""

    id: uuid.UUID
    title: str
    ticket_key: str | None
    project_name: str
    test_run: bool
    seconds: float
    # A step of its start (services/starting.py), or "tool", "model".
    doing: str
    name: str  # of the tool or the model
    step_seconds: float


def running(db: Session) -> list[Running]:
    """The turns that have a place now, and the files that are being prepared."""
    out = []
    data = Event.data
    rows = db.execute(
        select(Turn, Investigation)
        .join(Investigation, Investigation.id == Turn.investigation_id)
        .where(Turn.status == TurnStatus.running)
        .order_by(Turn.started_at)
    ).all()
    for turn, inv in rows:
        kind, name, at = db.execute(
            select(Event.kind, data["name"].as_string(), Event.created_at)
            .where(Event.investigation_id == inv.id)
            .order_by(Event.id.desc())
            .limit(1)
        ).one_or_none() or ("", "", turn.started_at)
        step = (inv.start_progress or {}).get("step", "done")
        if turn.kind == "start" and step != "done":
            doing, name = step, ""
        elif kind == "tool_call":
            doing = "tool"
        else:
            doing, name = "model", turn.model_name
        out.append(_running(inv, turn.started_at, doing, name or "", _seconds(at)))
    preparing = db.execute(
        select(Investigation, Job.started_at)
        .join(
            Job,
            Job.payload["investigation_id"].as_string() == cast(Investigation.id, Text),
        )
        .where(
            Investigation.status == InvestigationStatus.preparing,
            Job.kind == work.PREPARE,
            Job.status == JobStatus.running,
        )
        .order_by(Job.id)
    ).all()
    return out + [_running(inv, at, "logs", "", _seconds(at)) for inv, at in preparing]


def _running(
    inv: Investigation, since: datetime | None, doing: str, name: str, step_seconds: float
) -> Running:
    return Running(
        inv.id,
        inv.title,
        inv.ticket_key,
        inv.project.name,
        inv.test_run,
        _seconds(since),
        doing,
        name,
        step_seconds,
    )


def waiting(db: Session) -> list[datetime]:
    """Since when investigations wait for a free place, the longest first."""
    answered = (
        select(func.max(Question.answered_at)).where(Question.turn_id == Turn.id).scalar_subquery()
    )
    queued = db.scalars(
        select(func.coalesce(answered, Turn.created_at)).where(turns.can_run())
    ).all()
    files = db.scalars(
        select(Job.created_at).where(Job.kind == work.PREPARE, Job.status == JobStatus.queued)
    ).all()
    return sorted([*queued, *files])


def _work(db: Session, settings: Settings, limits: Limits) -> list[Part]:
    """The investigations themselves: one part while all is well, else one for each problem."""
    now = running(db)
    waits = [_seconds(since) for since in waiting(db)]
    still = [r for r in now if r.step_seconds > limits.still_minutes * 60 and r.doing != "logs"]
    long_waits = [s for s in waits if s > limits.wait_minutes * 60]
    since = datetime.now(UTC) - timedelta(hours=1)
    failed = (
        db.scalar(
            select(func.count(func.distinct(WorkTime.investigation_id)))
            .join(Investigation, Investigation.id == WorkTime.investigation_id)
            .where(
                WorkTime.ended_at >= since,
                WorkTime.reason != "",
                Investigation.test_run.is_(False),
            )
        )
        or 0
    )
    out = []
    if still:
        first = max(still, key=lambda r: r.step_seconds)
        out.append(
            Part(
                "work:still",
                "still",
                state="warn",
                facts={
                    "count": len(still),
                    "minutes": first.step_seconds / 60,
                    "id": str(first.id),
                    "title": first.title,
                    "doing": first.doing,
                    "name": first.name,
                },
            )
        )
    if long_waits:
        facts = {"count": len(long_waits), "minutes": max(long_waits) / 60}
        facts["places"] = settings.agent_workers
        out.append(Part("work:wait", "wait", state="warn", facts=facts))
    if failed >= limits.failed_in_an_hour:
        out.append(Part("work:failed", "failed", state="warn", facts={"count": failed}))
    return out or [Part("work", "work", facts={"running": len(now), "waiting": len(waits)})]


# -- the last 24 hours -----------------------------------------------------------------------
HOURS = 24
_WORST = ("", "idle", "ok", "warn", "fail")


def hours(db: Session, found: list[Part]) -> dict[str, list[str]]:
    """The worst state of each part in each of the last 24 hours, the oldest first. "idle": nobody
    needed it, or it was switched off. Empty: LUMINA didn't look, for example because it was
    stopped."""
    now = datetime.now(UTC)
    out = {p.id: [""] * HOURS for p in found}
    rows = db.execute(select(HealthCheck.at, HealthCheck.states).where(HealthCheck.at > now - DAY))
    for at, states in rows:
        hour = HOURS - 1 - int((now - at) / timedelta(hours=1))
        for part_id, strip in out.items():
            said = states.get(part_id)
            if said is None:
                # A problem with investigations is a part only as long as there is one.
                state = "ok" if part_id.startswith("work") else ""
            elif said["state"] == "off" or (said["state"] == "ok" and not said["used"]):
                state = "idle"
            else:
                state = said["state"]
            strip[hour] = max(strip[hour], state, key=_WORST.index)
    return out


# -- trying again ------------------------------------------------------------------------------
@dataclass
class Again:
    """Investigations that failed because of a part that works again."""

    part_id: str
    name: str
    kind: str
    investigations: list[uuid.UUID]


def again(db: Session, found: list[Part]) -> list[Again]:
    latest = (
        select(WorkTime.investigation_id, func.max(WorkTime.id).label("id"))
        .group_by(WorkTime.investigation_id)
        .subquery()
    )
    rows = db.execute(
        select(WorkTime.investigation_id, WorkTime.reason, WorkTime.model_name, WorkTime.ended_at)
        .join(latest, latest.c.id == WorkTime.id)
        .join(Investigation, Investigation.id == WorkTime.investigation_id)
        .join(Project, Project.id == Investigation.project_id)
        .where(
            WorkTime.ended_at >= datetime.now(UTC) - DAY,
            WorkTime.reason.in_(work.FROM_OUTSIDE),
            *can_try_again(),
        )
        .order_by(WorkTime.ended_at.desc())
    )
    models = {p.name: p for p in found if p.kind == "model"}
    disk = next(p for p in found if p.kind == "disk")
    out: dict[str, Again] = {}
    for investigation_id, reason, model_name, at in rows:
        part = disk if reason == "disk" else models.get(model_name)
        if part is None or part.state not in ("ok", "warn"):
            continue
        answered = part.facts.get("answered_at")
        if part is not disk and (not answered or datetime.fromisoformat(answered) < at):
            continue  # nobody has asked it since
        one = out.setdefault(part.id, Again(part.id, part.name, part.kind, []))
        one.investigations.append(investigation_id)
    return list(out.values())


def can_try_again() -> tuple[Any, ...]:
    """Of investigations joined with their projects: is Try again there?"""
    return (
        Investigation.status == InvestigationStatus.failed,
        Investigation.test_run.is_(False),
        Investigation.files_deleted_at.is_(None),
        Project.status == "active",
    )


def try_again(db: Session, ids: list[uuid.UUID], by: Caller) -> tuple[int, list[str]]:
    """Try these again, as their own pages do. How many it was, and why others couldn't."""
    count, problems = 0, []
    for investigation_id in ids:
        try:
            inv = investigations.get_investigation(db, investigation_id)
            investigations.try_again(db, inv, by)
            count += 1
        except LuminaError as exc:
            db.rollback()
            problems.append(exc.message)
    return count, list(dict.fromkeys(problems))


# -- looking ---------------------------------------------------------------------------------
_checking = threading.Lock()


def check(sessions: sessionmaker[Session], settings: Settings) -> None:
    """Look at every part, and keep what it was like."""
    with _checking:
        meter.save(sessions)
        busy = load.now()
        with sessions() as db:
            facts = _find_out(db, settings, busy)
        facts["trackers"] = _sign_in(sessions, settings)
        with sessions() as db:
            before = last_check(db)
            row = HealthCheck(
                at=datetime.now(UTC),
                cpu=busy.cpu,
                memory=busy.memory,
                busy=turns.busy(db),
                connections=meter.most_connections(),
                disk_free=deletion.disk(settings).free,
                facts=facts,
                states=before.states if before else {},
            )
            found = parts(db, settings, row)
            row.states = {
                p.id: {"state": p.state, "since": p.since.isoformat(), "used": p.used}
                for p in found
                if p.since is not None
            }
            db.add(row)
            db.commit()
    for part in found:
        was = before.states.get(part.id, {}).get("state") if before else None
        if part.bad and was != part.state:
            log.warning("Health: %s %s is now %s: %s", part.kind, part.name, part.state, part.facts)


def _sign_in(sessions: sessionmaker[Session], settings: Settings) -> dict[str, float]:
    """How long each Jira and RTC takes for a sign-in, those that let LUMINA in. At the same time:
    one that doesn't answer must not hold up the others."""
    with sessions() as db:
        said = trackers.states(db)
        ids = [t.id for t in trackers.list_trackers(db) if trackers.may_probe(said.get(t.id))]

    def one(tracker_id: uuid.UUID) -> tuple[str, float | None]:
        try:
            with sessions() as db:
                return str(tracker_id), trackers.probe(db, settings, tracker_id)
        except Exception:
            log.exception("Looking at the connection %s failed", tracker_id)
            return str(tracker_id), None

    if not ids:
        return {}
    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="lumina-health") as pool:
        return {tracker_id: ms for tracker_id, ms in pool.map(one, ids) if ms is not None}


def _find_out(db: Session, settings: Settings, busy: load.Load) -> dict[str, Any]:
    """What takes too long to find out each time someone opens the page."""
    now = datetime.now(UTC)
    started = time.monotonic()
    db.execute(text("SELECT 1"))
    ping = (time.monotonic() - started) * 1000
    size = db.scalar(select(func.pg_database_size(func.current_database())))
    row = HealthCheck
    cpu95, memory95 = db.execute(
        select(
            func.percentile_cont(0.95).within_group(row.cpu),
            func.percentile_cont(0.95).within_group(row.memory),
        ).where(row.at >= now - DAY)
    ).one()
    cfg = sandbox.get_sandbox(db)
    return {
        "database": {"ms": ping, "bytes": size},
        "server": {
            "cpu": busy.cpu,
            "memory": busy.memory,
            "memory_total": busy.memory_total,
            "cores": busy.cores,
            "cpu95": cpu95,
            "memory95": memory95,
        },
        "models": _usual(db, now),
        "disk_per_day": _disk_per_day(db, now),
        "pages_now": _pages(db, now - RECENT, now),
        "pages_day": _pages(db, now - DAY, now),
        "sandbox": {"of": _named(cfg), "missing": sandbox.missing(cfg)},
        "graphs": _new_graphs(db, settings),
    }


def _usual(db: Session, now: datetime) -> dict[str, dict[str, Any]]:
    """How long each model usually takes: in the last 30 days, and in the last 24 hours."""
    call = ModelCall
    today = case((call.created_at >= now - DAY, call.duration_ms))
    rows = db.execute(
        select(call.model_name, func.count(), _median(call.duration_ms), _median(today))
        .where(call.created_at >= now - MONTH)
        .group_by(call.model_name)
    )
    return {
        name: {"usual_count": count, "usual_ms": usual, "day_ms": day}
        for name, count, usual, day in rows
    }


def free_by_day(db: Session, now: datetime) -> list[tuple[datetime, int]]:
    """The free bytes at the end of each of the last 30 days, the oldest first."""
    last = (
        select(func.max(HealthCheck.at))
        .where(HealthCheck.at >= now - MONTH)
        .group_by(cast(HealthCheck.at, DATE))
    )
    rows = db.execute(
        select(HealthCheck.at, HealthCheck.disk_free)
        .where(HealthCheck.at.in_(last))
        .order_by(HealthCheck.at)
    )
    return [(at, free) for at, free in rows]


def _disk_per_day(db: Session, now: datetime) -> float | None:
    """How many bytes LUMINA takes in a day. Space that somebody freed doesn't make up for it."""
    days = free_by_day(db, now)
    if len(days) < 4:
        return None
    pairs = zip(days, days[1:], strict=False)
    used = sum(max(0, before - after) for (_, before), (_, after) in pairs)
    return used / ((days[-1][0] - days[0][0]) / DAY)


def _pages(db: Session, start: datetime, end: datetime) -> dict[str, Any]:
    counted = request_times.between(db, start, end).get(WEB)
    if counted is None:
        return {}
    return {
        "count": counted.count,
        "p50": percentile(counted.ranges, 0.5),
        "p95": percentile(counted.ranges, 0.95),
    }


def _new_graphs(db: Session, settings: Settings) -> dict[str, Any]:
    if not graph_updates.is_on(db):
        return {}
    everything = graph_updates.everything(db, settings)
    came = [s.arrivals[0].arrived_at for _, s in everything if s.arrivals]
    look = ("waiting", "stopped", "problem", "quiet")
    out = {
        "look": [p.name for p, s in everything if s.state in look],
        "last": max(came).isoformat() if came else None,
    }
    db.rollback()  # it only looked
    return out


class Watcher:
    """The thread that looks at everything every few minutes, and adds up the work that ended."""

    TICK_SECONDS = 30.0

    def __init__(self, sessions: sessionmaker[Session], settings: Settings) -> None:
        self.sessions, self.settings = sessions, settings
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._next = 0.0  # time.monotonic()

    def start(self) -> None:
        if self.settings.job_workers <= 0:
            return
        self._thread = threading.Thread(target=self._loop, name="lumina-health", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick(time.monotonic())
            except Exception:
                log.exception("Looking at the health of LUMINA failed")
            self._stop.wait(self.TICK_SECONDS)

    def tick(self, now: float) -> bool:
        """Do what is due. True when it looked at all parts."""
        while work.measure_new(self.sessions) >= work.AT_ONCE and not self._stop.is_set():
            pass
        if now < self._next:
            meter.save(self.sessions)
            return False
        self._next = now + EVERY.total_seconds()
        check(self.sessions, self.settings)
        return True

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            meter.save(self.sessions)
