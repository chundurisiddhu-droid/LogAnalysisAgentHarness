"""MCP keys (F-28): one key per person, made and revoked by the LUMINA Admin.

A key stands for its person: what an MCP client does with it is recorded under that
person's name, like the name typed in the web app. The key is shown once when it is made;
LUMINA keeps only its SHA-256 and the first characters (to tell keys apart).
"""

import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from lumina import audit
from lumina.errors import Conflict, Invalid, NotFound
from lumina.identity import AdminContext, clean_name
from lumina.models import McpKey
from lumina.security import token_hash

KEY_PREFIX = "lmn_"
SHOWN = 12  # characters of the key kept to tell keys apart ("lmn_" and 8 more)
TOUCH_EVERY = timedelta(minutes=1)  # "last used" is updated at most this often


def new_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


def list_keys(db: Session) -> list[McpKey]:
    return list(
        db.scalars(
            select(McpKey).order_by(McpKey.revoked_at.is_not(None), McpKey.user_name, McpKey.id)
        )
    )


def create_key(db: Session, user_name: str, note: str, admin: AdminContext) -> tuple[McpKey, str]:
    name = clean_name(user_name)
    if name is None:
        raise Invalid("Type the person's name (1 to 80 characters), as they type it in LUMINA.")
    key = new_key()
    row = McpKey(
        user_name=name,
        note=note.strip(),
        prefix=key[:SHOWN],
        token_hash=token_hash(key),
        created_by=admin.actor,
    )
    db.add(row)
    db.flush()
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action="mcp_key.create",
        entity="mcp_key",
        entity_id=str(row.id),
        summary=f"Made an MCP key for {name} ({row.prefix}…).",
        after={"user_name": name, "note": row.note, "prefix": row.prefix},
    )
    return row, key


def revoke_key(db: Session, key_id: uuid.UUID, admin: AdminContext) -> McpKey:
    row = db.get(McpKey, key_id)
    if row is None:
        raise NotFound("That MCP key doesn't exist.")
    if row.revoked_at is not None:
        raise Conflict("That key is already revoked.")
    row.revoked_at = datetime.now(UTC)
    row.revoked_by = admin.actor
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action="mcp_key.revoke",
        entity="mcp_key",
        entity_id=str(row.id),
        summary=f"Revoked the MCP key of {row.user_name} ({row.prefix}…).",
        before={"revoked": False},
        after={"revoked": True},
    )
    return row


def bearer(authorization: str | None) -> str | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    return authorization.split(" ", 1)[1].strip() or None


def verify(db: Session, authorization: str | None) -> McpKey | None:
    """The key in an ``Authorization: Bearer lmn_…`` header, if it is valid and not revoked.
    Notes when it was last used (at most once a minute)."""
    key = bearer(authorization)
    if key is None or not key.startswith(KEY_PREFIX):
        return None
    row = db.scalar(select(McpKey).where(McpKey.token_hash == token_hash(key)))
    if row is None or row.revoked_at is not None:
        return None
    now = datetime.now(UTC)
    if row.last_used_at is None or now - row.last_used_at >= TOUCH_EVERY:
        row.last_used_at = now
        db.commit()
    return row
