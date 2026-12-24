"""The LUMINA Admin password and admin sign-in sessions."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from lumina import audit
from lumina.models import AdminRole, AdminSession, AppSetting
from lumina.security import (
    MIN_PASSWORD_LENGTH,
    hash_password,
    new_token,
    token_hash,
    verify_password,
)

PASSWORD_KEY = "lumina_admin_password"


class PasswordTooShort(ValueError):
    pass


def password_is_set(db: Session) -> bool:
    return db.get(AppSetting, PASSWORD_KEY) is not None


def _check_length(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordTooShort(f"The password needs at least {MIN_PASSWORD_LENGTH} characters.")


def set_password(db: Session, password: str, *, actor: str) -> None:
    """Store a new LUMINA Admin password and end every admin sign-in."""
    _check_length(password)
    setting = db.get(AppSetting, PASSWORD_KEY)
    hashed = {"hash": hash_password(password)}
    if setting is None:
        db.add(AppSetting(key=PASSWORD_KEY, value=hashed))
        action, summary = "admin.password_set", "LUMINA Admin password set"
    else:
        setting.value = hashed
        action, summary = "admin.password_changed", "LUMINA Admin password changed"
    db.execute(
        update(AdminSession)
        .where(AdminSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    audit.record(
        db,
        actor=actor,
        actor_role=AdminRole.lumina_admin,
        action=action,
        entity="admin",
        entity_id=AdminRole.lumina_admin,
        summary=summary,
    )


def ensure_initial_password(db: Session, password: str | None) -> bool:
    """On first start, take the password from LUMINA_ADMIN_PASSWORD. Returns True if set now."""
    if not password or password_is_set(db):
        return False
    set_password(db, password, actor="LUMINA setup")
    db.commit()
    return True


def check_password(db: Session, password: str) -> bool:
    setting = db.get(AppSetting, PASSWORD_KEY)
    return setting is not None and verify_password(password, setting.value["hash"])


def sign_in(db: Session, password: str, *, actor: str, hours: int) -> tuple[str, AdminSession]:
    token = new_token()
    session = AdminSession(
        token_hash=token_hash(token),
        role=AdminRole.lumina_admin,
        actor_name=actor,
        expires_at=datetime.now(UTC) + timedelta(hours=hours),
    )
    db.add(session)
    audit.record(
        db,
        actor=actor,
        actor_role=AdminRole.lumina_admin,
        action="admin.sign_in",
        entity="admin",
        entity_id=AdminRole.lumina_admin,
        summary="Signed in to LUMINA Admin with the password",
    )
    return token, session


def sign_out(db: Session, session_id: str, *, actor: str) -> None:
    session = db.scalar(select(AdminSession).where(AdminSession.id == session_id))
    if session is not None and session.revoked_at is None:
        session.revoked_at = datetime.now(UTC)
        audit.record(
            db,
            actor=actor,
            actor_role=session.role,
            action="admin.sign_out",
            entity="admin",
            entity_id=session.role,
            summary="Signed out of LUMINA Admin",
        )
