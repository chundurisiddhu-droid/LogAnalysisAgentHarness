"""Audit log: every admin change is recorded with a before and after snapshot."""

from typing import Any

from sqlalchemy.orm import Session

from lumina.models import AuditEvent
from lumina.services import people


def record(
    db: Session,
    *,
    actor: str,
    actor_role: str,
    action: str,
    entity: str,
    entity_id: str,
    summary: str = "",
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> AuditEvent:
    event = AuditEvent(
        actor=actor,
        actor_id=people.person_id_of(db),
        actor_role=actor_role,
        action=action,
        entity=entity,
        entity_id=entity_id,
        summary=summary,
        before=before,
        after=after,
    )
    db.add(event)
    return event
