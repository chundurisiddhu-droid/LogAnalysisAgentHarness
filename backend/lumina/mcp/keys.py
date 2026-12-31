"""MCP keys: a key stands for its person, and what an MCP client does with it is recorded under that
person's name, like the name typed in the web app. The key is shown once when it is made;
LUMINA keeps only its SHA-256 and the first characters (to tell keys apart).

Who makes them (F-28, F-59): while people type a name, a LUMINA Admin makes each key, because a
typed name proves nothing. With company sign-in on, everyone who signed in makes their own on the
page MCP guide, as many as they have computers, and removes them there. The LUMINA Admin sees all of
them, but never a key itself, and can keep the making for LUMINA Admins (:func:`set_makers`).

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

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from lumina import audit
from lumina.errors import Conflict, Forbidden, Invalid, NotFound
from lumina.identity import AdminContext, clean_name
from lumina.models import AppSetting, McpKey, Person, TypedName
from lumina.security import token_hash
from lumina.services import logins, people, sign_in
from lumina.services.people import Caller
from lumina.services.sign_in import SignInConfig

NO_SUCH_KEY = "That MCP key doesn't exist."
KEY_PREFIX = "lmn_"
SHOWN = 12  # characters of the key kept to tell keys apart ("lmn_" and 8 more)
TOUCH_EVERY = timedelta(minutes=1)  # "last used" is updated at most this often
IDLE_DAYS = 90

MAKERS_KEY = "mcp_keys"  # in app_settings: {"makers": "everyone"}
EVERYONE, ADMINS = "everyone", "admins"  # who makes keys while company sign-in is on
GUIDE = "/guide/mcp"  # the page of the web app with the keys and how to connect

# The MCP server puts LUMINA's address behind these.
NO_KEY = (
    "LUMINA needs your MCP key: Authorization: Bearer lmn_… Without a key, or with one that was "
    "removed, nothing works. How to get one:"
)
BLOCKED = "The person this MCP key belongs to is blocked in LUMINA. Ask the LUMINA Admin."
ASLEEP = (
    f"This MCP key rests, because its person hasn't signed in to LUMINA for {IDLE_DAYS} days. "
    "Sign in to LUMINA in the browser once; then the key works again:"
)
NOBODYS = (
    "This MCP key belongs to nobody who signed in to LUMINA with a company account. How to get a "
    "new one:"
)


class KeyRefused(Exception):
    """Says why, for the person whose assistant asks, and which page helps ("" for none)."""

    def __init__(self, why: str, page: str = GUIDE) -> None:
        super().__init__(why)
        self.page = page


@dataclass(frozen=True)
class Standing:
    """Does a key work, whose is it, and until when?"""

    state: str  # active, revoked, blocked, asleep
    person: Person | None
    works_until: datetime | None


def new_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


# --- Who makes them -------------------------------------------------------------------------------


def makers(db: Session) -> str:
    """Who makes keys while company sign-in is on: ``everyone``, for themselves, or ``admins``."""
    row = db.get(AppSetting, MAKERS_KEY)
    only_admins = row is not None and row.value.get("makers") == ADMINS
    return ADMINS if only_admins else EVERYONE


def set_makers(db: Session, who: str, admin: AdminContext) -> None:
    """Keys that exist go on working either way."""
    if who not in (EVERYONE, ADMINS):
        raise Invalid("Everyone makes keys, or only LUMINA Admins do.")
    if not people.sign_in_required(db):
        raise Conflict(
            "Until company sign-in is on, a LUMINA Admin makes each key. A typed name proves "
            "nothing."
        )
    before = makers(db)
    if before == who:
        return
    row = db.get(AppSetting, MAKERS_KEY)
    if row is None:
        db.add(AppSetting(key=MAKERS_KEY, value={"makers": who}))
    else:
        row.value = {"makers": who}
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action="mcp_key.makers",
        entity="settings",
        entity_id=MAKERS_KEY,
        summary="Everyone makes their own MCP keys"
        if who == EVERYONE
        else "Only LUMINA Admins make MCP keys",
        before={"makers": before},
        after={"makers": who},
    )


def may_make_own(db: Session, who: Caller) -> bool:
    """Someone who signed in with their company account, unless only LUMINA Admins make keys."""
    return who.person_id is not None and people.sign_in_required(db) and makers(db) == EVERYONE


# --- Keys -----------------------------------------------------------------------------------------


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


def _make(
    db: Session, name: str, person_id: uuid.UUID | None, note: str, actor: str, role: str
) -> tuple[McpKey, str]:
    key = new_key()
    row = McpKey(
        user_name=name,
        person_id=person_id,
        note=note.strip(),
        prefix=key[:SHOWN],
        token_hash=token_hash(key),
        created_by=actor,
    )
    db.add(row)
    db.flush()
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="mcp_key.create",
        entity="mcp_key",
        entity_id=str(row.id),
        summary=f"Made an MCP key for {name} ({row.prefix}…).",
        after={"user_name": name, "note": row.note, "prefix": row.prefix},
    )
    return row, key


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
    return _make(db, name, person_id, note, admin.actor, admin.role)


def made_by_its_person(row: McpKey) -> bool:
    return row.person_id is not None and row.created_by == row.user_name


def _revoke(db: Session, row: McpKey, actor: str, role: str) -> McpKey:
    if row.revoked_at is not None:
        raise Conflict("That key is already revoked.")
    row.revoked_at = datetime.now(UTC)
    row.revoked_by = actor
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="mcp_key.revoke",
        entity="mcp_key",
        entity_id=str(row.id),
        summary=f"Revoked the MCP key of {row.user_name} ({row.prefix}…).",
        before={"revoked": False},
        after={"revoked": True},
    )
    return row


def revoke_key(db: Session, key_id: uuid.UUID, admin: AdminContext) -> McpKey:
    row = db.get(McpKey, key_id)
    if row is None:
        raise NotFound(NO_SUCH_KEY)
    return _revoke(db, row, admin.actor, admin.role)


# --- One's own ------------------------------------------------------------------------------------


def own_keys(db: Session, who: Caller) -> list[McpKey]:
    """This person's keys that weren't revoked, the oldest first: those made for them, and those of
    a name that they typed before. A typed name has none, because anyone can type it."""
    if who.person_id is None:
        return []
    rows = db.scalars(
        select(McpKey)
        .where(
            McpKey.revoked_at.is_(None),
            or_(McpKey.person_id == who.person_id, McpKey.person_id.is_(None)),
        )
        .order_by(McpKey.created_at, McpKey.id)
    )
    return [k for k in rows if k.person_id or people.name_key(k.user_name) in who.names]


def make_own(db: Session, who: Caller, note: str) -> tuple[McpKey, str]:
    if who.person_id is None:
        raise Forbidden("Sign in with your company account to make an MCP key for yourself.")
    if not may_make_own(db, who):
        raise Forbidden("Ask your LUMINA Admin for an MCP key.")
    return _make(db, who.name, who.person_id, note, who.name, "user")


def remove_own(db: Session, who: Caller, key_id: uuid.UUID) -> McpKey:
    """Also when only LUMINA Admins make keys: whoever lost one must be able to stop it."""
    row = next((k for k in own_keys(db, who) if k.id == key_id), None)
    if row is None:
        raise NotFound(NO_SUCH_KEY)
    return _revoke(db, row, who.name, "user")


# --- The check ------------------------------------------------------------------------------------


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
        raise KeyRefused(BLOCKED, "")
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
