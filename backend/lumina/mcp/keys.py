"""MCP keys (F-28): one key per person, made and revoked by the LUMINA Admin.

A key stands for its person: what an MCP client does with it is recorded under that
person's name, like the name typed in the web app. The key is shown once when it is made;
LUMINA keeps only its SHA-256 and the first characters (to tell keys apart).

With company sign-in on (docs/15 F-37), a key belongs to someone who signed in. It rests while
they are blocked, and when they haven't signed in to the web app for :data:`IDLE_DAYS`: LUMINA
doesn't hear when someone leaves the company. A key that was made for a typed name belongs to the
person whom the LUMINA Admin gave that name; until then it goes on for as many days.
"""

import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from lumina import audit
from lumina.errors import Conflict, Invalid, NotFound
from lumina.identity import AdminContext, clean_name
from lumina.models import McpKey, Person, TypedName
from lumina.security import token_hash
from lumina.services import logins, people, sign_in
from lumina.services.people import Caller
from lumina.services.sign_in import SignInConfig

KEY_PREFIX = "lmn_"
SHOWN = 12  # characters of the key kept to tell keys apart ("lmn_" and 8 more)
TOUCH_EVERY = timedelta(minutes=1)  # "last used" is updated at most this often
IDLE_DAYS = 90

NO_KEY = (
    "LUMINA needs your MCP key: Authorization: Bearer lmn_… (ask the LUMINA Admin for one). "
    "Without a key, or with one that was revoked, nothing works."
)
BLOCKED = "The person this MCP key belongs to is blocked in LUMINA. Ask the LUMINA Admin."
ASLEEP = (
    f"This MCP key rests, because its person hasn't signed in to LUMINA for {IDLE_DAYS} days. "
    "Open LUMINA in the browser and sign in once; then the key works again."
)
NOBODYS = (
    "This MCP key belongs to nobody who signed in to LUMINA with a company account. Ask the "
    "LUMINA Admin for a new one."
)


class KeyRefused(Exception):
    """Says why, for the person whose assistant asks."""


@dataclass(frozen=True)
class Standing:
    """Does a key work, whose is it, and until when?"""

    state: str  # active, revoked, blocked, asleep
    person: Person | None
    works_until: datetime | None


def new_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


def list_keys(db: Session) -> list[McpKey]:
    return list(
        db.scalars(
            select(McpKey).order_by(McpKey.revoked_at.is_not(None), McpKey.user_name, McpKey.id)
        )
    )


def _owner(db: Session, row: McpKey) -> Person | None:
    if row.person_id is not None:
        return db.get(Person, row.person_id)
    typed = db.get(TypedName, people.name_key(row.user_name))
    return db.get(Person, typed.person_id) if typed else None


def _standing(cfg: SignInConfig, row: McpKey, person: Person | None) -> Standing:
    if row.revoked_at is not None:
        return Standing("revoked", person, None)
    if person is not None and person.blocked_at is not None:
        return Standing("blocked", person, None)
    if cfg.mode != "on":
        return Standing("active", person, None)
    # Nobody could sign in before it was switched on, so the days count from then at the earliest.
    seen = [datetime.fromisoformat(cfg.on_since)] if cfg.on_since else []
    if person is not None:
        seen.append(person.last_sign_in_at or person.created_at)
    until = max(seen) + timedelta(days=IDLE_DAYS) if seen else None
    asleep = until is not None and until <= datetime.now(UTC)
    return Standing("asleep" if asleep else "active", person, until)


def standings(db: Session) -> Callable[[McpKey], Standing]:
    """For a list of keys: reads the settings and who typed what only once."""
    cfg = sign_in.get_config(db)
    persons = {p.id: p for p in db.scalars(select(Person))}
    typed = {n.key: n.person_id for n in db.scalars(select(TypedName))}

    def of(row: McpKey) -> Standing:
        whose = row.person_id or typed.get(people.name_key(row.user_name))
        return _standing(cfg, row, persons.get(whose) if whose else None)

    return of


def create_key(
    db: Session,
    user_name: str,
    note: str,
    admin: AdminContext,
    person_id: uuid.UUID | None = None,
) -> tuple[McpKey, str]:
    """A key for a person or, only while company sign-in is off, for a typed name."""
    if person_id is not None:
        person = db.get(Person, person_id)
        if person is None:
            raise NotFound("That person doesn't exist.")
        if person.blocked_at is not None:
            raise Conflict(f"{person.name} is blocked.")
        if person.issuer == logins.ISSUER and people.sign_in_required(db):
            raise Invalid(f"{person.name} has no company account. Choose someone who does.")
        name = person.name
    elif people.sign_in_required(db):
        raise Invalid("Choose the person. They are in the list after they signed in once.")
    else:
        name = clean_name(user_name)
    if name is None:
        raise Invalid("Type the person's name (1 to 80 characters), as they type it in LUMINA.")
    key = new_key()
    row = McpKey(
        user_name=name,
        person_id=person_id,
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


def check(db: Session, authorization: str | None) -> Caller:
    """Whose key is in an ``Authorization: Bearer lmn_…`` header. Raises :class:`KeyRefused`
    if it doesn't work. Notes when it was last used (at most once a minute)."""
    key = bearer(authorization)
    if key is None or not key.startswith(KEY_PREFIX):
        raise KeyRefused(NO_KEY)
    row = db.scalar(select(McpKey).where(McpKey.token_hash == token_hash(key)))
    if row is None or row.revoked_at is not None:
        raise KeyRefused(NO_KEY)
    cfg = sign_in.get_config(db)
    now_is = _standing(cfg, row, _owner(db, row))
    if now_is.state == "blocked":
        raise KeyRefused(BLOCKED)
    if now_is.state == "asleep":
        raise KeyRefused(ASLEEP if now_is.person else NOBODYS)
    now = datetime.now(UTC)
    if row.last_used_at is None or now - row.last_used_at >= TOUCH_EVERY:
        row.last_used_at = now
        db.commit()
    # While people type their names, a key stands for a name too: nobody is known by person.
    if cfg.mode != "on" or now_is.person is None:
        # A mere name can't have access to a project.
        nothing = people.access_required(db)
        return Caller(row.user_name, only_projects=frozenset() if nothing else None)
    return people.as_caller(db, now_is.person)
