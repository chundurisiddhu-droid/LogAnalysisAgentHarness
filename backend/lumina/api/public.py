"""Routes every user can call: health, me, projects, models."""

from fastapi import APIRouter
from sqlalchemy import text

from lumina import __version__
from lumina.identity import Db, OptionalUserName
from lumina.models import Project
from lumina.schemas import Health, Me, ModelRef, ProjectOut
from lumina.services import llm_models, projects

router = APIRouter(prefix="/api/v1", tags=["public"])


def _public(project: Project) -> ProjectOut:
    out = ProjectOut.model_validate(project)
    # Users only see a default model they can actually pick.
    if project.default_model is not None and not project.default_model.enabled:
        out.default_model = None
    return out


@router.get("/health", response_model=Health)
def health(db: Db) -> Health:
    try:
        db.execute(text("SELECT 1"))
        database = "ok"
    except Exception:  # the health page must answer even when the database is down
        database = "unreachable"
    return Health(
        status="ok" if database == "ok" else "degraded", database=database, version=__version__
    )


@router.get("/me", response_model=Me)
def me(name: OptionalUserName) -> Me:
    return Me(name=name)


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(db: Db) -> list[ProjectOut]:
    return [_public(p) for p in projects.list_projects(db)]


@router.get("/projects/{key}", response_model=ProjectOut)
def get_project(key: str, db: Db) -> ProjectOut:
    return _public(projects.get_live_project_by_key(db, key))


@router.get("/models", response_model=list[ModelRef])
def list_models(db: Db) -> list[ModelRef]:
    """Models a user may pick for an investigation ("Run with")."""
    return [ModelRef.model_validate(m) for m in llm_models.list_models(db, enabled_only=True)]
