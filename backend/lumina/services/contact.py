"""Whom people ask about LUMINA: names and a text that LUMINA Admins enter, and everyone sees when
they click *Contact* at the bottom of the sidebar (F-60). LUMINA sends nothing to anybody."""

import re
from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from lumina import audit
from lumina.errors import Invalid
from lumina.identity import AdminContext
from lumina.models import AppSetting

KEY = "contact"  # in app_settings
MAX_PEOPLE = 30
_EMAIL = re.compile(r"[^\s@,;<>]+@[^\s@,;<>]+")


@dataclass
class ContactPerson:
    name: str
    about: str = ""  # what to ask them about, such as "Access to projects"
    email: str = ""
    phone: str = ""


@dataclass
class Contact:
    people: list[ContactPerson] = field(default_factory=list)
    text: str = ""

    def check(self) -> None:
        if len(self.people) > MAX_PEOPLE:
            raise Invalid(f"At most {MAX_PEOPLE} people.")
        for p in self.people:
            if not p.name:
                raise Invalid("Each person needs a name.")
            if p.email and not _EMAIL.fullmatch(p.email):
                raise Invalid(f"The e-mail address of {p.name} doesn't look right: {p.email}")


def _row_text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _of(value: dict[str, Any]) -> Contact:
    people = [
        ContactPerson(**{k: _row_text(p.get(k)) for k in ("name", "about", "email", "phone")})
        for p in value.get("people") or []
    ]
    # A row that nobody filled in is no person.
    people = [p for p in people if any(asdict(p).values())]
    return Contact(people=people, text=str(value.get("text") or "").strip())


def get(db: Session) -> Contact:
    row = db.get(AppSetting, KEY)
    return _of(row.value) if row is not None and isinstance(row.value, dict) else Contact()


def save(db: Session, value: dict[str, Any], admin: AdminContext) -> Contact:
    contact = _of(value)
    contact.check()
    before, after = asdict(get(db)), asdict(contact)
    if before == after:
        return contact
    row = db.get(AppSetting, KEY)
    if row is None:
        db.add(AppSetting(key=KEY, value=after))
    else:
        row.value = after
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action="contact.update",
        entity="settings",
        entity_id=KEY,
        summary="Changed whom people can contact",
        before=before,
        after=after,
    )
    return contact
