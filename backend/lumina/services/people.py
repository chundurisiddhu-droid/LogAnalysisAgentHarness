"""People: who is calling, and whether an investigation is theirs.

Without company sign-in (SSO, docs/15 F-37) a caller is a typed name. With it, a caller has a
row in ``people`` as well. Everything that asks "is this the same person?" asks here.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from lumina.models import AppSetting, Investigation

SIGN_IN_KEY = "sign_in"
_CALLER = "caller"


@dataclass(frozen=True)
class Caller:
    """Who is calling: the name that is shown and recorded and, once they signed in with their
    company account, their row in ``people``. A typed name has no ``person_id``."""

    name: str
    person_id: uuid.UUID | None = None


def sign_in_required(db: Session) -> bool:
    """Is company sign-in switched on? Only then is every route closed to typed names; "test"
    changes nothing for people (services/sign_in.py)."""
    setting = db.get(AppSetting, SIGN_IN_KEY)
    return setting is not None and setting.value.get("mode") == "on"


def set_caller(db: Session, who: Caller | None) -> None:
    """Remember on this request's session who is calling, for :func:`caller_of`."""
    db.info[_CALLER] = who


def caller_of(db: Session) -> Caller | None:
    """Who this session works for. None in background jobs, on the command line, and for a
    request without a name."""
    return db.info.get(_CALLER)


def person_id_of(db: Session) -> uuid.UUID | None:
    who = caller_of(db)
    return who.person_id if who else None


def same(recorded: Caller, who: Caller | None) -> bool:
    """Is this caller the one on record? People are compared as people. Names are compared
    only when neither side is known, because anyone can type a name."""
    if who is None:
        return False
    if recorded.person_id is not None or who.person_id is not None:
        return recorded.person_id == who.person_id
    return who.name.strip().casefold() == recorded.name.strip().casefold()


def started(inv: Investigation, who: Caller | None) -> bool:
    """Did this caller start it?"""
    return same(starter(inv), who)


def starter(inv: Investigation) -> Caller:
    return Caller(inv.started_by, inv.started_by_id)
