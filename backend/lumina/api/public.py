"""Routes every user can call: me, projects, models. And health, which anyone can call."""

from fastapi import APIRouter
from sqlalchemy import text

from lumina import __version__
from lumina.graphs import choice
from lumina.graphs import service as graphs
from lumina.identity import Db, OpenDb, OptionalCaller
from lumina.models import GraphVersion, Project
from lumina.schemas import Contact, GraphBrief, Health, Me, ModelRef, ProjectOut, ReportExample
from lumina.services import contact, llm_models, projects, report_layouts, source_code

router = APIRouter(prefix="/api/v1", tags=["public"])
# Not behind identity.caller: these answer whoever asks (see main.py).
open_router = APIRouter(prefix="/api/v1", tags=["public"])


def graph_brief(version: GraphVersion | None, source: bool = False) -> GraphBrief | None:
    """``source``: whether the agent gets the source code with it."""
    info = graphs.describe(version)
    return GraphBrief.model_validate({**info, "source": source}) if info else None


def graph_briefs(db: Db, versions: list[GraphVersion]) -> list[GraphBrief]:
    source = source_code.has_copy(db, [v.id for v in versions])
    briefs = [graph_brief(v, v.id in source) for v in versions]
    return [b for b in briefs if b is not None]


def _public(project: Project, live: GraphVersion | None = None, source: bool = False) -> ProjectOut:
    out = ProjectOut.model_validate(project)
    # Users only see a default model they can actually pick.
    if project.default_model is not None and not project.default_model.enabled:
        out.default_model = None
    out.graph = graph_brief(live, source)
    return out


@open_router.get("/health", response_model=Health)
def health(db: OpenDb) -> Health:
    try:
        db.execute(text("SELECT 1"))
        database = "ok"
    except Exception:  # the health page must answer even when the database is down
        database = "unreachable"
    return Health(
        status="ok" if database == "ok" else "degraded", database=database, version=__version__
    )


@router.get("/me", response_model=Me)
def me(who: OptionalCaller) -> Me:
    return Me(name=who.name if who else None)


@router.get("/report-example", response_model=ReportExample)
def report_example(db: Db) -> ReportExample:
    """A made-up report in the template that new reports use, for the user guide."""
    drawn = report_layouts.example(db)
    return ReportExample(html=drawn.page, scripts=drawn.scripts, custom=drawn.layout_id is not None)


@router.get("/contact", response_model=Contact)
def get_contact(db: Db) -> Contact:
    """Whom to ask about LUMINA. Also for someone who has no project yet."""
    return Contact.model_validate(contact.get(db))


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(db: Db) -> list[ProjectOut]:
    items = projects.list_projects(db)
    live = graphs.live_by_project(db, [p.id for p in items])
    source = source_code.has_copy(db, [v.id for v in live.values()])
    several = choice.by_project(db, live)
    out = [_public(p, (v := live.get(p.id)), v is not None and v.id in source) for p in items]
    for p in out:
        p.graphs = graph_briefs(db, several.get(p.id, []))
    return out


@router.get("/projects/{key}", response_model=ProjectOut)
def get_project(key: str, db: Db) -> ProjectOut:
    project = projects.get_live_project_by_key(db, key)
    live = graphs.live(db, project.id)
    out = _public(project, live, live is not None and bool(source_code.has_copy(db, [live.id])))
    several = choice.by_project(db, {project.id: live} if live else {})
    out.graphs = graph_briefs(db, several.get(project.id, []))
    return out


@router.get("/models", response_model=list[ModelRef])
def list_models(db: Db) -> list[ModelRef]:
    """Models a user may pick for an investigation ("Run with")."""
    return [ModelRef.model_validate(m) for m in llm_models.list_models(db, enabled_only=True)]
