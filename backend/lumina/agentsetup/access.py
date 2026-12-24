"""The Project Admin (phase 6): a password per project, set by the LUMINA Admin. It opens
the project's agent setup and its code graph page (where it counts as Graph Manager)."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import update
from sqlalchemy.orm import Session

from lumina import audit
from lumina.errors import Invalid
from lumina.models import AdminRole, AdminSession, Project
from lumina.security import (
    MIN_PASSWORD_LENGTH,
    hash_password,
    new_token,
    token_hash,
    verify_password,
)
from lumina.services import people


def set_password(db: Session, project: Project, password: str | None, *, actor: str) -> None:
    """Set (or with None, turn off) the project's Project Admin password. Every Project
    Admin sign-in of the project ends."""
    if password is not None and len(password) < MIN_PASSWORD_LENGTH:
        raise Invalid(f"The password needs at least {MIN_PASSWORD_LENGTH} characters.")
    had = project.admin_password_hash is not None
    project.admin_password_hash = hash_password(password) if password is not None else None
    db.execute(
        update(AdminSession)
        .where(
            AdminSession.project_id == project.id,
            AdminSession.role == AdminRole.project_admin,
            AdminSession.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(UTC))
    )
    if password is None:
        action = "project_admin.password_removed"
        summary = f"Project Admin password of {project.key} removed"
    else:
        action = "project_admin.password_changed" if had else "project_admin.password_set"
        summary = f"Project Admin password of {project.key} {'changed' if had else 'set'}"
    audit.record(
        db,
        actor=actor,
        actor_role=AdminRole.lumina_admin,
        action=action,
        entity="project",
        entity_id=str(project.id),
        summary=summary,
    )


def sign_in(
    db: Session, project: Project, password: str, *, actor: str, hours: int
) -> tuple[str, AdminSession] | None:
    """A Project Admin sign-in for one project, or None if the password is wrong."""
    people.refuse_project_passwords(db)
    if project.admin_password_hash is None or not verify_password(
        password, project.admin_password_hash
    ):
        return None
    token = new_token()
    session = AdminSession(
        token_hash=token_hash(token),
        role=AdminRole.project_admin,
        project_id=project.id,
        actor_name=actor,
        expires_at=datetime.now(UTC) + timedelta(hours=hours),
    )
    db.add(session)
    audit.record(
        db,
        actor=actor,
        actor_role=AdminRole.project_admin,
        action="project_admin.sign_in",
        entity="project",
        entity_id=str(project.id),
        summary=f"Signed in as Project Admin of {project.key}",
    )
    return token, session


def sign_out(db: Session, session_id: str, *, actor: str) -> None:
    session = db.get(AdminSession, uuid.UUID(session_id))
    if session is None or session.revoked_at is not None:
        return
    session.revoked_at = datetime.now(UTC)
    audit.record(
        db,
        actor=actor,
        actor_role=session.role,
        action="project_admin.sign_out",
        entity="project",
        entity_id=str(session.project_id),
        summary="Signed out as Project Admin",
    )
