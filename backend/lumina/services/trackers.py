"""Each project's tracker connection, set by the LUMINA Admin (T-1, F-13, F-14)."""

from typing import Any

from sqlalchemy.orm import Session

from lumina import audit, secret_box
from lumina.config import Settings
from lumina.errors import Conflict, Invalid, LuminaError
from lumina.models import Project, TrackerConnection, TrackerMode
from lumina.trackers.base import ConnectionConfig, TrackerAdapter, TrackerError
from lumina.trackers.registry import make_adapter

AUTH_TYPES = {"jira": ("basic", "bearer"), "rtc": ("form", "basic", "bearer")}


class TrackerUnavailable(LuminaError):
    status_code = 502


def get_connection(db: Session, project: Project) -> TrackerConnection | None:
    return db.get(TrackerConnection, project.id)


def snapshot(conn: TrackerConnection | None) -> dict[str, Any] | None:
    if conn is None:
        return None
    return {
        "mode": conn.mode,
        "base_url": conn.base_url,
        "auth_type": conn.auth_type,
        "username": conn.username,
        "has_secret": conn.secret_encrypted is not None,
        "api_version": conn.api_version,
        "ticket_prefixes": list(conn.ticket_prefixes or []),
        "verify_tls": conn.verify_tls,
        "ca_bundle": conn.ca_bundle,
        "timeout_seconds": conn.timeout_seconds,
        "extra": dict(conn.extra or {}),
    }


def save_connection(
    db: Session,
    settings: Settings,
    project: Project,
    values: dict[str, Any],
    secret: str | None,
    clear_secret: bool,
    actor: str,
    role: str,
) -> TrackerConnection:
    conn = get_connection(db, project)
    before = snapshot(conn)
    if conn is None:
        conn = TrackerConnection(project_id=project.id)
        db.add(conn)
    for key, value in values.items():
        setattr(conn, key, value)
    if conn.mode == TrackerMode.live:
        allowed = AUTH_TYPES[project.tracker_type]
        if conn.auth_type not in allowed:
            raise Invalid(f"Login type for {project.tracker_type}: one of {', '.join(allowed)}.")
        if not conn.base_url.startswith(("https://", "http://")):
            raise Invalid("The tracker address must start with https:// (or http://).")
    if clear_secret:
        conn.secret_encrypted = None
    elif secret:
        conn.secret_encrypted = secret_box.encrypt(settings.home, secret)
    conn.updated_by = actor
    db.flush()
    after = snapshot(conn)
    if secret and not clear_secret and after is not None:
        after["secret_changed"] = True
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="tracker.update",
        entity="project",
        entity_id=str(project.id),
        summary=f"Tracker connection of {project.key}: {conn.mode}",
        before=before,
        after=after,
    )
    return conn


def config_for(settings: Settings, project: Project, conn: TrackerConnection) -> ConnectionConfig:
    secret = ""
    if conn.secret_encrypted:
        try:
            secret = secret_box.decrypt(settings.home, conn.secret_encrypted)
        except secret_box.SecretUnreadable as exc:
            raise TrackerUnavailable(str(exc)) from exc
    return ConnectionConfig(
        kind=project.tracker_type,
        mode=conn.mode,
        base_url=conn.base_url,
        auth_type=conn.auth_type,
        username=conn.username,
        secret=secret,
        api_version=conn.api_version,
        verify_tls=conn.verify_tls,
        ca_bundle=conn.ca_bundle,
        timeout_seconds=conn.timeout_seconds,
        extra=dict(conn.extra or {}),
    )


def adapter_for(db: Session, settings: Settings, project: Project) -> TrackerAdapter:
    conn = get_connection(db, project)
    if conn is None:
        raise Conflict(
            f"{project.name} has no tracker connection yet. The LUMINA Admin sets it up under "
            "Projects, Tracker. You can still start with your own files."
        )
    try:
        return make_adapter(config_for(settings, project, conn))
    except TrackerError as exc:
        raise TrackerUnavailable(str(exc)) from exc


def test_connection(db: Session, settings: Settings, project: Project) -> str:
    adapter = adapter_for(db, settings, project)
    try:
        return adapter.test_connection()
    except TrackerError as exc:
        raise TrackerUnavailable(str(exc)) from exc
    finally:
        adapter.close()
