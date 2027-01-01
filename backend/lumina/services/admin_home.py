"""The first page of LUMINA Admin: what needs someone now, and what each project has and is used
for. The badges in the menu come from here too, so it is asked for on every page: a few queries,
and nothing outside the server is called.
"""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Text, and_, case, cast, func, or_, select, text
from sqlalchemy.orm import Session

from lumina.config import Settings
from lumina.graphs import service as graphs
from lumina.models import (
    AgentConfig,
    AgentConfigVersion,
    AuditEvent,
    GraphStatus,
    GraphVersion,
    Investigation,
    LlmEndpoint,
    LlmModel,
    ModelProvider,
    Project,
    ProjectStatus,
    ScriptApproval,
)
from lumina.services import (
    access,
    graph_updates,
    health,
    investigations,
    people,
    project_skills,
    source_code,
)
from lumina.services.health import Part

DAYS = 30
# Something doesn't work, someone waits, or something is not finished. In this order.
LEVELS = ["fail", "warn", "info"]


@dataclass
class Need:
    """Something a LUMINA Admin should do. The web app has the words for each ``kind``."""

    kind: str
    level: str  # one of LEVELS
    project_key: str | None = None
    project_name: str | None = None
    name: str = ""
    count: int = 0
    message: str = ""
    by: str = ""
    at: datetime | None = None


@dataclass
class InUse:
    """What a project has, and how much it was used in the last days."""

    key: str
    name: str
    status: str
    investigations: int = 0
    people: int = 0
    skills: int = 0  # its own live ones
    waiting_by: str = ""  # who changed the skills and instructions without making it live
    waiting_at: datetime | None = None
    graph_number: int | None = None
    graph_code_date: date | None = None
    graph_live_at: datetime | None = None
    source_on: bool = False
    source_lines: int = 0
    source_fits: bool = True


@dataclass
class Home:
    health: list[Part] = field(default_factory=list)  # what doesn't work or needs a look
    needs: list[Need] = field(default_factory=list)
    projects: list[InUse] = field(default_factory=list)
    this_week: int = 0
    running: int = 0
    asking: int = 0


def home(db: Session, settings: Settings) -> Home:
    projects = list(
        db.scalars(
            select(Project).where(Project.deleted_at.is_(None)).order_by(func.lower(Project.name))
        )
    )
    live = graphs.live_by_project(db, [p.id for p in projects])
    used = _used(db)
    skills = _own_skills(db)
    waiting = _not_live_yet(db)
    source = source_code.briefs(db, live)
    out = Home()
    for p in projects:
        count, busy = used.get(p.id, (0, 0))
        graph = live.get(p.id)
        by, at = waiting.get(str(p.id), ("", None))
        code = source.get(p.id)
        out.projects.append(
            InUse(
                key=p.key,
                name=p.name,
                status=p.status,
                investigations=count,
                people=busy,
                skills=skills.get(p.id, 0),
                waiting_by=by,
                waiting_at=at,
                graph_number=graph.number if graph else None,
                graph_code_date=graph.code_date if graph else None,
                graph_live_at=graph.live_at if graph else None,
                source_on=code is not None,
                source_lines=code.lines if code else 0,
                source_fits=code.fits if code else True,
            )
        )
    out.this_week, out.running = _now(db)
    active = [p for p in projects if p.status == ProjectStatus.active]
    out.health = [part for part in health.parts(db, settings) if part.bad]
    asked = access.waiting(db) if people.access_required(db) else []
    out.asking = len(asked)
    out.needs = [
        *_models(db),
        *_asked(asked),
        *_scripts(db, projects),
        *(
            Need(
                "skill_waiting",
                "warn",
                project_key=chat.project.key,
                project_name=chat.project.name,
                name=chat.skill_name,
                count=1 if chat.in_use is not None else 0,  # a change of one that is in use
                by=v.sent_by,
                at=v.sent_at,
            )
            for chat, v in project_skills.waiting(db, projects)
        ),
        *_graphs(db, settings, active, live),
        *_changes(projects, waiting),
        *(
            Need("no_tracker", "info", project_key=p.key, project_name=p.name)
            for p in active
            if p.tracker_id is None
        ),
    ]
    out.needs.sort(key=lambda n: LEVELS.index(n.level))
    return out


# -- the numbers ---------------------------------------------------------------------------
def _used(db: Session) -> dict[Any, tuple[int, int]]:
    inv = Investigation
    who = func.coalesce(cast(inv.started_by_id, Text), func.lower(inv.started_by))
    rows = db.execute(
        select(
            inv.project_id,
            func.count(func.distinct(investigations.WHOLE)),
            func.count(func.distinct(who)),
        )
        .where(inv.test_run.is_(False), inv.created_at >= _ago(DAYS))
        .group_by(inv.project_id)
    )
    return {pid: (count, people) for pid, count, people in rows}


def _now(db: Session) -> tuple[int, int]:
    inv, whole = Investigation, investigations.WHOLE
    week, running = db.execute(
        select(
            func.count(func.distinct(case((inv.created_at >= _ago(7), whole)))),
            func.count(func.distinct(case((inv.status.in_(investigations.ACTIVE), whole)))),
        )
        .join(Project, Project.id == inv.project_id)
        .where(inv.test_run.is_(False), Project.deleted_at.is_(None))
    ).one()
    return week, running


def _ago(days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


def _own_skills(db: Session) -> dict[Any, int]:
    """Counted in the database: a bundle can have 20 MB."""
    rows = db.execute(
        text(
            "SELECT c.project_id, count(*) FROM agent_configs c "
            "JOIN agent_config_versions v ON v.config_id = c.id AND v.number = c.live_number "
            "CROSS JOIN LATERAL jsonb_object_keys(v.files) AS f(path) "
            "WHERE c.project_id IS NOT NULL AND f.path ~ '^skills/[^/]+/SKILL\\.md$' "
            "GROUP BY c.project_id"
        )
    )
    return {pid: count for pid, count in rows}


def _not_live_yet(db: Session) -> dict[str, tuple[str, datetime | None]]:
    """The setups with changes that are not live, by their scope: who changed them last, and
    when. The files are not loaded."""
    cfg, version = AgentConfig, AgentConfigVersion
    rows = db.execute(
        select(cfg.scope, cfg.draft_by, cfg.draft_at)
        .outerjoin(version, and_(version.config_id == cfg.id, version.number == cfg.live_number))
        .where(
            func.jsonb_typeof(cfg.draft) == "object",
            cfg.draft.is_distinct_from(func.coalesce(version.files, text("'{}'::jsonb"))),
        )
    )
    return {scope: (by, at) for scope, by, at in rows}


# -- what needs someone --------------------------------------------------------------------
def _models(db: Session) -> list[Need]:
    """An endpoint that models can't be called at is named once, with the number of its models."""
    rows = db.execute(
        select(LlmModel, LlmEndpoint)
        .outerjoin(LlmEndpoint, LlmEndpoint.id == LlmModel.endpoint_id)
        .where(LlmModel.enabled.is_(True))
        .order_by(func.lower(LlmEndpoint.name), func.lower(LlmModel.name))
    ).all()
    if not rows:
        return [Need("no_model", "fail")]
    out: dict[Any, Need] = {}
    for model, endpoint in rows:
        if model.provider == ModelProvider.demo:
            continue
        if endpoint is None:
            out[model.id] = Need("no_endpoint", "fail", name=model.name)
        elif not endpoint.base_url or not endpoint.has_key:
            kind = "no_endpoint_key" if endpoint.base_url else "no_endpoint_address"
            need = out.setdefault(endpoint.id, Need(kind, "fail", name=endpoint.name))
            need.count += 1
    return list(out.values())


def _scripts(db: Session, projects: list[Project]) -> list[Need]:
    rows = db.execute(
        select(AgentConfig.project_id, func.count(), func.max(ScriptApproval.requested_by))
        .join(AgentConfig, AgentConfig.id == ScriptApproval.config_id)
        .add_columns(func.min(ScriptApproval.requested_at))
        .where(ScriptApproval.status == "pending")
        .group_by(AgentConfig.project_id)
    )
    known = {p.id: p for p in projects}
    return [
        Need(
            "scripts",
            "warn",
            project_key=known[pid].key if pid else None,
            project_name=known[pid].name if pid else None,
            count=count,
            by=by,
            at=at,
        )
        for pid, count, by, at in rows
        if pid is None or pid in known
    ]


def _asked(waiting: list[access.Asked]) -> list[Need]:
    """Requests for access that only a LUMINA Admin can answer, and those that nobody answered for
    days. Each project once."""
    out: dict[tuple[str, Any], Need] = {}
    late = datetime.now(UTC) - access.LATE
    for a in waiting:  # the oldest first
        r = a.request
        kind = "access_late" if a.admins else "access_alone"
        if a.admins and r.asked_at > late:
            continue
        need = out.setdefault(
            (kind, r.project_id),
            Need(
                kind,
                "warn",
                project_key=r.project.key,
                project_name=r.project.name,
                by=r.person.name,
                message=", ".join(a.admins),
                at=r.asked_at,
            ),
        )
        need.count += 1
    return list(out.values())


def _graphs(
    db: Session, settings: Settings, active: list[Project], live: dict[Any, GraphVersion]
) -> list[Need]:
    out: list[Need] = []
    told: set[Any] = set()
    if graph_updates.is_on(db):
        for project, now in graph_updates.everything(db, settings):
            if now.state not in ("waiting", "stopped", "problem", "quiet"):
                continue
            told.add(project.id)
            out.append(
                Need(
                    f"graph_{now.state}",
                    "fail" if now.state == "problem" else "warn",
                    project_key=project.key,
                    project_name=project.name,
                    count=now.version.number if now.version else now.inbox.quiet_days,
                    message=now.problem,
                    at=now.arrivals[0].arrived_at if now.arrivals else None,
                )
            )
    without = [p for p in active if p.id not in live and p.id not in told]
    checked = {
        pid: number
        for pid, number in db.execute(
            select(GraphVersion.project_id, func.max(GraphVersion.number))
            .where(GraphVersion.status == GraphStatus.checked)
            .group_by(GraphVersion.project_id)
        )
    }
    for p in without:
        kind = "graph_checked" if p.id in checked else "no_graph"
        out.append(
            Need(
                kind,
                "warn" if p.id in checked else "info",
                project_key=p.key,
                project_name=p.name,
                count=checked.get(p.id, 0),
            )
        )
    return out


def _changes(
    projects: list[Project], waiting: dict[str, tuple[str, datetime | None]]
) -> list[Need]:
    places: list[tuple[str, Project | None]] = [("global", None)]
    places += [(str(p.id), p) for p in projects]
    return [
        Need(
            "not_live",
            "info",
            project_key=p.key if p else None,
            project_name=p.name if p else None,
            by=waiting[scope][0],
            at=waiting[scope][1],
        )
        for scope, p in places
        if scope in waiting
    ]


# -- the audit log of one project ----------------------------------------------------------
def changes_of(project: Project) -> ColumnElement[bool]:
    """What was changed in or for one project."""
    e = AuditEvent
    versions = select(cast(GraphVersion.id, Text)).where(GraphVersion.project_id == project.id)
    scripts = (
        select(cast(ScriptApproval.id, Text))
        .join(AgentConfig, AgentConfig.id == ScriptApproval.config_id)
        .where(AgentConfig.project_id == project.id)
    )
    return or_(
        and_(e.entity.in_(["project", "agent_setup"]), e.entity_id == str(project.id)),
        and_(e.entity == "graph_version", e.entity_id.in_(versions)),
        and_(e.entity == "script", e.entity_id.in_(scripts)),
        and_(
            e.entity == "person",
            e.at >= project.created_at,
            e.after["project"].as_string() == project.key,
        ),
    )
