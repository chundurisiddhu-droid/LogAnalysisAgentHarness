"""Jira and RTC connections: the server and its service account, kept once by the LUMINA Admin.
Each project uses one of them (T-1, F-13, F-14, F-39)."""

import re
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lumina import audit, secret_box
from lumina.config import Settings
from lumina.errors import Conflict, Invalid, LuminaError, NotFound
from lumina.identity import AdminContext
from lumina.models import (
    AppSetting,
    Investigation,
    Project,
    ProjectStatus,
    Ticket,
    Tracker,
    TrackerConnection,
    TrackerMode,
)
from lumina.schemas import TrackerCreate, TrackerUpdate
from lumina.trackers.base import ConnectionConfig, LoginRefused, TrackerAdapter, TrackerError
from lumina.trackers.registry import make_adapter

AUTH_TYPES = {"jira": ("basic", "bearer"), "rtc": ("form", "basic", "bearer")}
LABELS = {"jira": "Jira", "rtc": "RTC"}
FIELDS = (
    "name",
    "mode",
    "base_url",
    "auth_type",
    "username",
    "api_version",
    "verify_tls",
    "ca_bundle",
    "timeout_seconds",
    "extra",
    "post_summaries",
)
# When one of these or the secret changes, the login from before is out of date.
LOGIN = ("mode", "base_url", "auth_type", "username")


class TrackerUnavailable(LuminaError):
    status_code = 502


def list_trackers(db: Session) -> list[Tracker]:
    return list(db.scalars(select(Tracker).order_by(func.lower(Tracker.name))))


def get_tracker(db: Session, tracker_id: uuid.UUID) -> Tracker:
    tracker = db.get(Tracker, tracker_id)
    if tracker is None:
        raise NotFound("Connection not found.")
    return tracker


def projects_by_tracker(db: Session) -> dict[uuid.UUID, list[Project]]:
    """The projects that use each connection, without the deleted ones."""
    rows = db.scalars(
        select(Project)
        .where(Project.tracker_id.is_not(None), Project.deleted_at.is_(None))
        .order_by(func.lower(Project.name))
    )
    users: dict[uuid.UUID, list[Project]] = {}
    for project in rows:
        assert project.tracker_id is not None
        users.setdefault(project.tracker_id, []).append(project)
    return users


# -- does it work: what the last sign-in said ----------------------------------------------
STATE = "tracker_state:"  # the key in app_settings, with the id of the connection behind it


def states(db: Session) -> dict[uuid.UUID, dict[str, Any]]:
    """Whether each connection worked the last time (ok, message), when that was (at) and since
    when it is like this (since). A connection nobody used or tested yet is not in it."""
    rows = db.scalars(select(AppSetting).where(AppSetting.key.startswith(STATE)))
    return {uuid.UUID(row.key.removeprefix(STATE)): row.value for row in rows}


def _remember(
    db: Session, tracker_id: uuid.UUID, ok: bool, message: str = "", refused: bool = False
) -> None:
    now = datetime.now(UTC).isoformat()
    row = db.get(AppSetting, f"{STATE}{tracker_id}")
    was = row.value if row is not None else None
    since = was["since"] if was and was["ok"] == ok else now
    value = {"ok": ok, "message": message[:1000], "at": now, "since": since, "refused": refused}
    if row is not None:
        row.value = value
        return
    # Not add(): someone else may use it for the first time at the same moment.
    new = insert(AppSetting).values(key=f"{STATE}{tracker_id}", value=value)
    db.execute(new.on_conflict_do_update(index_elements=[AppSetting.key], set_={"value": value}))


def _forget_state(db: Session, tracker_id: uuid.UUID) -> None:
    db.execute(delete(AppSetting).where(AppSetting.key == f"{STATE}{tracker_id}"))


def login_refused(db: Session, project_id: uuid.UUID, exc: LoginRefused) -> None:
    """Real work with a project's connection failed at the login. Remembered, so that the LUMINA
    Admin sees it without testing. Commits, because the caller gives up now."""
    project = db.get(Project, project_id)
    if project is not None and project.tracker_id is not None:
        _remember(db, project.tracker_id, False, str(exc), refused=True)
        db.commit()


def login_worked(db: Session, project: Project) -> None:
    if project.tracker_id is None:
        return
    row = db.get(AppSetting, f"{STATE}{project.tracker_id}")
    if row is None or not row.value["ok"]:
        _remember(db, project.tracker_id, True)


def _snapshot(tracker: Tracker) -> dict[str, Any]:
    """For the audit log: everything but the secret."""
    return {
        "tracker_type": tracker.tracker_type,
        **{key: getattr(tracker, key) for key in FIELDS},
        "has_secret": tracker.secret_encrypted is not None,
    }


def _check(tracker: Tracker) -> None:
    if tracker.mode != TrackerMode.live:
        return
    allowed = AUTH_TYPES[tracker.tracker_type]
    if tracker.auth_type not in allowed:
        label = LABELS[tracker.tracker_type]
        raise Invalid(f"Login type for {label}: one of {', '.join(allowed)}.")
    if not tracker.base_url.startswith(("https://", "http://")):
        raise Invalid("The address must start with https:// (or http://).")


def _save(db: Session, name: str) -> None:
    try:
        db.flush()
    except IntegrityError as exc:
        raise Conflict(f"A connection named “{name}” already exists.") from exc


def _record(
    db: Session,
    admin: AdminContext,
    action: str,
    tracker: Tracker,
    summary: str,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action=f"tracker.{action}",
        entity="tracker",
        entity_id=str(tracker.id),
        summary=summary,
        before=before,
        after=after,
    )


def create_tracker(
    db: Session, settings: Settings, body: TrackerCreate, admin: AdminContext
) -> Tracker:
    values = body.model_dump(exclude={"secret", "tracker_type"})
    values["auth_type"] = values["auth_type"] or AUTH_TYPES[body.tracker_type][0]
    tracker = Tracker(tracker_type=body.tracker_type, updated_by=admin.actor, **values)
    if body.secret:
        tracker.secret_encrypted = secret_box.encrypt(settings.home, body.secret)
    _check(tracker)
    db.add(tracker)
    _save(db, body.name)
    summary = f"Added the {LABELS[tracker.tracker_type]} connection {tracker.name}"
    _record(db, admin, "create", tracker, summary, after=_snapshot(tracker))
    return tracker


def update_tracker(
    db: Session,
    settings: Settings,
    tracker_id: uuid.UUID,
    body: TrackerUpdate,
    admin: AdminContext,
) -> Tracker:
    """Change what ``body`` names, for all projects that use the connection."""
    tracker = get_tracker(db, tracker_id)
    before = _snapshot(tracker)
    values = body.model_dump(exclude_unset=True, exclude={"secret", "clear_secret"})
    for key, value in values.items():
        setattr(tracker, key, value)
    tracker.auth_type = tracker.auth_type or AUTH_TYPES[tracker.tracker_type][0]
    _check(tracker)
    new_secret = bool(body.secret) and not body.clear_secret
    if body.clear_secret:
        tracker.secret_encrypted = None
    elif body.secret:
        tracker.secret_encrypted = secret_box.encrypt(settings.home, body.secret)
    after = _snapshot(tracker)
    if after == before and not new_secret:
        return tracker
    tracker.updated_by = admin.actor
    _save(db, after["name"])
    if new_secret or body.clear_secret or any(before[key] != after[key] for key in LOGIN):
        forget_old_login(db, Project.tracker_id == tracker.id)
        _forget_state(db, tracker.id)
    if new_secret:
        after["secret_changed"] = True
    _record(db, admin, "update", tracker, f"Changed the connection {tracker.name}", before, after)
    return tracker


def delete_tracker(db: Session, tracker_id: uuid.UUID, admin: AdminContext) -> None:
    """Delete a connection that no project uses any more."""
    # Locked, so that no project can choose it at the same moment (see ``choose``).
    tracker = db.get(Tracker, tracker_id, with_for_update=True)
    if tracker is None:
        raise NotFound("Connection not found.")
    users = projects_by_tracker(db).get(tracker.id, [])
    if users:
        names = ", ".join(p.name for p in users)
        raise Conflict(f"{tracker.name} is used by {names}. Choose another connection there first.")
    forget_old_login(db, Project.tracker_id == tracker.id)  # of deleted projects
    _forget_state(db, tracker.id)
    _record(
        db,
        admin,
        "delete",
        tracker,
        f"Deleted the connection {tracker.name}",
        before=_snapshot(tracker),
    )
    db.delete(tracker)
    db.flush()


def choose(db: Session, tracker_id: uuid.UUID) -> Tracker:
    """The connection that a project is about to use."""
    tracker = db.get(Tracker, tracker_id, with_for_update={"read": True})
    if tracker is None:
        raise Invalid("That Jira or RTC connection doesn't exist any more. Choose another one.")
    return tracker


def forget_old_login(db: Session, which: Any) -> None:
    """Remove the copies that 0.19 kept per project (:class:`TrackerConnection`) once they are
    out of date: a removed password must be gone, and an old one could lock the service account
    if 0.19 ran again."""
    db.execute(
        update(TrackerConnection)
        .where(TrackerConnection.project_id.in_(select(Project.id).where(which)))
        .values(secret_encrypted=None)
        .execution_options(synchronize_session=False)
    )


def config_for(settings: Settings, tracker: Tracker) -> ConnectionConfig:
    secret = ""
    if tracker.secret_encrypted:
        try:
            secret = secret_box.decrypt(settings.home, tracker.secret_encrypted)
        except secret_box.SecretUnreadable as exc:
            raise TrackerUnavailable(str(exc)) from exc
    return ConnectionConfig(
        kind=tracker.tracker_type,
        mode=tracker.mode,
        id=str(tracker.id),
        base_url=tracker.base_url,
        auth_type=tracker.auth_type,
        username=tracker.username,
        secret=secret,
        api_version=tracker.api_version,
        verify_tls=tracker.verify_tls,
        ca_bundle=tracker.ca_bundle,
        timeout_seconds=tracker.timeout_seconds,
        extra=dict(tracker.extra or {}),
    )


def _adapter(settings: Settings, tracker: Tracker) -> TrackerAdapter:
    try:
        return make_adapter(config_for(settings, tracker))
    except TrackerError as exc:
        raise TrackerUnavailable(str(exc)) from exc


def adapter_for(settings: Settings, project: Project) -> TrackerAdapter:
    if project.tracker is None:
        raise Conflict(
            f"{project.name} has no {LABELS[project.tracker_type]} connection yet. The LUMINA "
            "Admin chooses one on the project's page. You can still start with your own files."
        )
    return _adapter(settings, project.tracker)


def ticket_to_change(db: Session, inv: Investigation) -> tuple[Tracker, Ticket] | None:
    """The connection and the ticket when LUMINA may write something to an investigation's ticket,
    a comment or a tag. None when it must leave the ticket alone."""
    project = inv.project
    tracker = project.tracker
    if tracker is None:
        return None
    if project.status == ProjectStatus.locked or project.deleted_at is not None:
        return None
    # A test run of an agent setup copies a real ticket, which must not hear about it.
    if inv.test_run or inv.ticket_id is None:
        return None
    ticket = db.get(Ticket, inv.ticket_id)
    if ticket is None or not _same_server(tracker, ticket):
        return None
    return tracker, ticket


def _same_server(tracker: Tracker, ticket: Ticket) -> bool:
    """The project may have another connection by now, and there the same key is another ticket."""
    if tracker.mode == TrackerMode.demo:
        return ticket.url.startswith("demo:")
    return ticket.url.startswith(tracker.base_url.rstrip("/") + "/")


def clean_tag(text: str) -> str:
    """A project's tag as people type it. It is one word: Jira takes no label with a space, and in
    RTC a comma begins the next tag."""
    tag = text.strip()
    if re.search(r"[\s,]", tag):
        what = "a comma" if "," in tag else "spaces"
        example = re.sub(r"[\s,]+", "-", tag).strip("-") or "lumina-analysed"
        raise Invalid(f"A tag can't have {what}. Write {example} for example.")
    if not tag.isprintable():
        raise Invalid("The tag has a character that nobody can see. Type it again.")
    return tag


def _prefixes(db: Session, tracker: Tracker) -> list[str]:
    """The ticket prefixes of the projects that use the connection, for Jira its project keys."""
    users = projects_by_tracker(db).get(tracker.id, [])
    return sorted({prefix for project in users for prefix in project.ticket_prefixes or []})


def test_tracker(
    db: Session, settings: Settings, tracker_id: uuid.UUID, admin: AdminContext
) -> tuple[bool, str]:
    """Sign in to the server once, and ask for the right to add comments if people may post
    summaries. Says whether it worked, and what the server said."""
    tracker = get_tracker(db, tracker_id)
    message, signed_in, refused = "", False, False
    try:
        adapter = _adapter(settings, tracker)
        try:
            message = adapter.test_connection()
            signed_in = True
            if tracker.post_summaries:
                message += " " + adapter.comment_check(_prefixes(db, tracker))
        finally:
            adapter.close()
        ok = True
    except (LuminaError, TrackerError) as exc:
        message, ok = f"{message} {exc}".strip(), False
        refused = isinstance(exc, LoginRefused)
    # Without the right to add comments, tickets still come in: the connection works.
    _remember(db, tracker.id, ok or signed_in, message, refused and not signed_in)
    _record(
        db,
        admin,
        "test",
        tracker,
        f"Test of the connection {tracker.name}: {'ok' if ok else 'failed'}",
        after={"ok": ok, "message": message},
    )
    return ok, message


PROBE_SECONDS = 20  # nobody waits for the answer longer than this when LUMINA looks by itself


def may_probe(state: dict[str, Any] | None) -> bool:
    """May LUMINA sign in by itself, to see if a connection works? Not after its login was refused:
    trying the same password every few minutes can lock the service account. Then a test, real work
    or another password says when it works again. (States from before 0.35 don't know why.)"""
    return state is None or state["ok"] or state.get("refused") is False


def probe(db: Session, settings: Settings, tracker_id: uuid.UUID) -> float | None:
    """Sign in once, without anyone having asked for it, and remember whether it worked. The
    milliseconds it took, or None if it didn't work."""
    tracker = get_tracker(db, tracker_id)
    started, before = time.monotonic(), _login_of(tracker)
    try:
        config = config_for(settings, tracker)
        config.timeout_seconds = min(config.timeout_seconds, PROBE_SECONDS)
        db.commit()  # no transaction stays open while the server thinks
        adapter = make_adapter(config)
        try:
            ok, message, refused = True, adapter.test_connection(), False
        finally:
            adapter.close()
    except (LuminaError, TrackerError) as exc:
        ok, message, refused = False, str(exc), isinstance(exc, LoginRefused)
    ms = (time.monotonic() - started) * 1000
    # Somebody may have changed or deleted the connection meanwhile.
    tracker = db.get(Tracker, tracker_id, populate_existing=True)
    if tracker is None or _login_of(tracker) != before:
        db.commit()
        return None
    _remember(db, tracker_id, ok, message, refused)
    db.commit()
    return ms if ok else None


def _login_of(tracker: Tracker) -> tuple[Any, ...]:
    return tuple(getattr(tracker, key) for key in LOGIN) + (tracker.secret_encrypted,)
