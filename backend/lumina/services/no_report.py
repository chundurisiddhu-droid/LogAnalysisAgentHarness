"""An investigation that ends without a report, because someone asked for none (docs/09 "What
people ask").

An investigation ends with a report, and LUMINA reminds an agent that forgot it. When the
Additional request or a message says "no report, just analyse it", the agent calls
``skip_report`` with the words that ask for it. LUMINA looks them up in what people wrote, so that
neither the agent nor a text in the ticket can decide that nobody needs a report. The analysis is
then the agent's reply, and people can have the report later.
"""

import re
import uuid

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.orm import Session, sessionmaker

from lumina.errors import Conflict
from lumina.harness import trace, turns
from lumina.models import Event, Investigation, Turn
from lumina.services.people import Caller

KIND = "no_report"  # the trace event
WRITE_NOW = "Write the report now."  # what the button sends; people can type it too
MIN_WORDS = 4  # characters


def _plain(text: str) -> str:
    """Only the words: a model changes quotes, dots and line breaks when it cites."""
    return re.sub(r"\W+", " ", text.casefold()).strip()


def is_write_now(text: str) -> bool:
    return _plain(text) == _plain(WRITE_NOW)


def _said(db: Session, inv: Investigation) -> list[tuple[str, str]]:
    """What people wrote to the agent: (who, text), the newest first."""
    out = []
    for e in db.scalars(
        select(Event)
        .where(Event.investigation_id == inv.id, Event.kind.in_(("message", "redirect", "answer")))
        .order_by(Event.id.desc())
    ):
        d = dict(e.data or {})
        if e.kind == "answer":
            texts = [str(a.get("text") or "") for a in d.get("answers") or []]
            texts += [str(c) for a in d.get("answers") or [] for c in a.get("choices") or []]
            out += [(str(d.get("by") or ""), t) for t in texts]
        elif e.kind == "redirect" or d.get("role") == "user":
            out.append((str(d.get("author") or ""), str(d.get("text") or "")))
    return [*out, (inv.started_by, inv.additional_request)]


def who_asked(sessions: sessionmaker[Session], investigation_id: uuid.UUID, words: str) -> str:
    """Who wrote these words to the agent; nothing when nobody did."""
    wanted = _plain(words)
    if len(wanted) < MIN_WORDS:
        return ""
    with sessions() as db:
        inv = db.get_one(Investigation, investigation_id)
        return next(
            (who for who, text in _said(db, inv) if f" {wanted} " in f" {_plain(text)} "), ""
        )


def asked_for(sessions: sessionmaker[Session], turn_id: int) -> bool:
    """Does this turn end without a report on purpose? Not any more when the agent has got another
    message, or Stop, since it said so: LUMINA asks it again then."""
    with sessions() as db:
        turn = db.get_one(Turn, turn_id)
        mine = Event.investigation_id == turn.investigation_id
        last = db.execute(
            select(Event.id, Event.turn_id)
            .where(mine, Event.kind == KIND)
            .order_by(Event.id.desc())
            .limit(1)
        ).first()
        if last is None:
            return False
        later = or_(
            and_(
                Event.kind == "message",
                Event.data["role"].as_string() == "user",
                Event.turn_id > last.turn_id,
                Event.turn_id <= turn.id,
            ),
            and_(
                Event.kind == "redirect_state",
                Event.data["state"].as_string() == "read",
                Event.id > last.id,
            ),
        )
        return not db.scalar(select(exists().where(mine, later)))


def said_so(db: Session, inv: Investigation) -> bool:
    """There is no report, and that is what someone asked for."""
    if inv.report_version is not None:
        return False
    return bool(
        db.scalar(select(exists().where(Event.investigation_id == inv.id, Event.kind == KIND)))
    )


def write_now(
    db: Session, inv: Investigation, by: Caller, model_id: uuid.UUID | None = None
) -> Turn:
    """The report after all: the next turn writes it from what the agent has found."""
    if inv.report_version is not None:
        raise Conflict(f"There is a report already: v{inv.report_version}.")
    busy = db.scalar(
        select(Turn.id)
        .where(Turn.investigation_id == inv.id, Turn.status.in_(list(turns.ACTIVE)))
        .limit(1)
    )
    if busy is not None:
        raise Conflict("LUMINA is working on this investigation. Ask for the report after that.")
    return turns.post_message(db, inv, by, WRITE_NOW, model_id)


def record(
    sessions: sessionmaker[Session], investigation_id: uuid.UUID, turn_id: int, words: str, by: str
) -> None:
    trace.record(
        sessions, investigation_id, turn_id, KIND, {"by": by, "words": trace.short(words, 300)}
    )
