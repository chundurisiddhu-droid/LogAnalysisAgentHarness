"""Projects: created, changed, locked and deleted by the LUMINA Admin."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lumina import audit
from lumina.errors import Conflict, Invalid, NotFound
from lumina.files.rules import FileRules, RuleError
from lumina.files.rules import validate as validate_rules
from lumina.identity import AdminContext
from lumina.models import LlmModel, Project, ProjectStatus
from lumina.schemas import ProjectAdminOut, ProjectCreate, ProjectUpdate
from lumina.services import people, trackers


def _snapshot(project: Project) -> dict:
    return ProjectAdminOut.model_validate(project).model_dump(
        mode="json", exclude={"created_at", "updated_at", "created_by"}
    )


def _enabled_model(db: Session, model_id: uuid.UUID) -> LlmModel:
    model = db.get(LlmModel, model_id)
    if model is None:
        raise Invalid("That model doesn't exist.")
    if not model.enabled:
        raise Invalid(f"{model.name} is disabled, so it can't be a project's default model.")
    return model


def _name_taken(db: Session, name: str, *, except_id: uuid.UUID | None = None) -> bool:
    query = select(Project.id).where(
        func.lower(Project.name) == name.lower(), Project.deleted_at.is_(None)
    )
    if except_id is not None:
        query = query.where(Project.id != except_id)
    return db.scalar(query) is not None


def list_projects(db: Session, *, include_deleted: bool = False) -> list[Project]:
    """Those that the caller may open."""
    query = select(Project).where(people.opens(db, Project.id)).order_by(func.lower(Project.name))
    if not include_deleted:
        query = query.where(Project.deleted_at.is_(None))
    return list(db.scalars(query))


def get_project(db: Session, project_id: uuid.UUID) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise NotFound("Project not found.")
    people.check_open(db, project.id)
    return project


def get_live_project_by_key(db: Session, key: str) -> Project:
    project = db.scalar(
        select(Project).where(Project.key == key.upper(), Project.deleted_at.is_(None))
    )
    if project is None:
        raise NotFound(f"No project with key {key.upper()}.")
    people.check_open(db, project.id)
    return project


def _require_live(project: Project) -> None:
    if project.deleted_at is not None:
        raise Conflict(f"{project.name} was deleted and can't be changed.")


def create_project(db: Session, body: ProjectCreate, admin: AdminContext) -> Project:
    if db.scalar(select(Project.id).where(Project.key == body.key, Project.deleted_at.is_(None))):
        raise Conflict(f"The key {body.key} is already used by another project.")
    if _name_taken(db, body.name):
        raise Conflict(f"A project named “{body.name}” already exists.")
    if body.default_model_id is not None:
        _enabled_model(db, body.default_model_id)
    if body.tracker_id is not None:
        tracker_type = trackers.choose(db, body.tracker_id).tracker_type
    elif body.tracker_type is not None:
        tracker_type = body.tracker_type
    else:
        raise Invalid(
            "Choose a Jira or RTC connection, or say which of the two the project will use."
        )
    project = Project(
        key=body.key,
        name=body.name,
        description=body.description,
        tracker_type=tracker_type,
        tracker_id=body.tracker_id,
        ticket_prefixes=body.ticket_prefixes or None,
        agent_choice=body.agent_choice,
        default_model_id=body.default_model_id,
        status=ProjectStatus.active,
        created_by=admin.actor,
    )
    db.add(project)
    try:
        db.flush()
    except IntegrityError as exc:  # lost a race with another create
        raise Conflict("A project with that key or name already exists.") from exc
    db.refresh(project)
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action="project.create",
        entity="project",
        entity_id=str(project.id),
        summary=f"Created project {project.name} ({project.key})",
        after=_snapshot(project),
    )
    return project


def _set_tracker(db: Session, project: Project, body: ProjectUpdate) -> None:
    """Which Jira or RTC connection the project's tickets come from."""
    before = project.tracker_id
    if body.clear_tracker:
        project.tracker_id = None
    elif body.tracker_id is not None:
        project.tracker_type = trackers.choose(db, body.tracker_id).tracker_type
        project.tracker_id = body.tracker_id
    if body.tracker_type is not None and body.tracker_type != project.tracker_type:
        if project.tracker_id is not None:
            raise Invalid(
                "The project's connection says whether it uses Jira or RTC. Choose another "
                "connection instead."
            )
        project.tracker_type = body.tracker_type
    if project.tracker_id != before:
        trackers.forget_old_login(db, Project.id == project.id)


def _set_tag(project: Project, body: ProjectUpdate) -> None:
    """The tag on tickets whose analysis is done, and whether LUMINA adds it by itself."""
    if body.ticket_tag is not None:
        project.ticket_tag = trackers.clean_tag(body.ticket_tag)
    if body.auto_tag and not project.ticket_tag:
        raise Invalid("Type a tag first. Without one LUMINA has nothing to add.")
    if body.auto_tag is not None:
        project.auto_tag = body.auto_tag
    project.auto_tag = project.auto_tag and bool(project.ticket_tag)


def update_project(
    db: Session, project_id: uuid.UUID, body: ProjectUpdate, admin: AdminContext
) -> Project:
    project = get_project(db, project_id)
    _require_live(project)
    before = _snapshot(project)
    if body.name is not None and body.name != project.name:
        if _name_taken(db, body.name, except_id=project.id):
            raise Conflict(f"A project named “{body.name}” already exists.")
        project.name = body.name
    if body.description is not None:
        project.description = body.description
    _set_tracker(db, project, body)
    if body.ticket_prefixes is not None:
        project.ticket_prefixes = body.ticket_prefixes or None
    _set_tag(project, body)
    if body.agent_choice is not None:
        project.agent_choice = body.agent_choice
    if body.clear_default_model:
        project.default_model_id = None
    elif body.default_model_id is not None:
        _enabled_model(db, body.default_model_id)
        project.default_model_id = body.default_model_id
    db.flush()
    db.refresh(project)
    after = _snapshot(project)
    if after != before:
        audit.record(
            db,
            actor=admin.actor,
            actor_role=admin.role,
            action="project.update",
            entity="project",
            entity_id=str(project.id),
            summary=f"Changed project {project.name}",
            before=before,
            after=after,
        )
    return project


def lock_project(db: Session, project_id: uuid.UUID, reason: str, admin: AdminContext) -> Project:
    project = get_project(db, project_id)
    _require_live(project)
    if project.status == ProjectStatus.locked:
        return project
    before = _snapshot(project)
    project.status = ProjectStatus.locked
    project.locked_reason = reason.strip()
    db.flush()
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action="project.lock",
        entity="project",
        entity_id=str(project.id),
        summary=f"Locked project {project.name}"
        + (f": {reason.strip()}" if reason.strip() else ""),
        before=before,
        after=_snapshot(project),
    )
    return project


def unlock_project(db: Session, project_id: uuid.UUID, admin: AdminContext) -> Project:
    project = get_project(db, project_id)
    _require_live(project)
    if project.status == ProjectStatus.active:
        return project
    before = _snapshot(project)
    project.status = ProjectStatus.active
    project.locked_reason = ""
    db.flush()
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action="project.unlock",
        entity="project",
        entity_id=str(project.id),
        summary=f"Unlocked project {project.name}",
        before=before,
        after=_snapshot(project),
    )
    return project


def delete_project(
    db: Session, project_id: uuid.UUID, keep_reports: bool, admin: AdminContext
) -> Project:
    """Soft delete (P-4). The admin chooses whether the reports stay readable.

    Investigations and reports arrive in later phases; deleting them when
    keep_reports is false is added there.
    """
    project = get_project(db, project_id)
    _require_live(project)
    before = _snapshot(project)
    project.status = ProjectStatus.deleted
    project.deleted_at = datetime.now(UTC)
    project.keep_reports = keep_reports
    db.flush()
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action="project.delete",
        entity="project",
        entity_id=str(project.id),
        summary=f"Deleted project {project.name}, "
        + ("kept its reports" if keep_reports else "deleted its reports"),
        before=before,
        after=_snapshot(project),
    )
    return project


def get_file_rules(project: Project) -> FileRules:
    return FileRules.from_json(project.file_rules)


def set_file_rules(
    db: Session, project_id: uuid.UUID, data: dict | None, admin: AdminContext
) -> Project:
    """Change which files are ticked for this project (F-16). None = back to the defaults."""
    project = get_project(db, project_id)
    _require_live(project)
    before = get_file_rules(project).to_json()
    if data is None:
        project.file_rules = None
    else:
        try:
            project.file_rules = validate_rules(data).to_json()
        except RuleError as exc:
            raise Invalid(str(exc)) from exc
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action="project.file_rules",
        entity="project",
        entity_id=str(project.id),
        summary=f"File rules of {project.key}" + (" reset to defaults" if data is None else ""),
        before=before,
        after=get_file_rules(project).to_json(),
    )
    return project
