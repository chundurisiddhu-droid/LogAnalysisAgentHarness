"""Telling the agent something while it works (docs/09 "Redirecting the agent").

The person who started an investigation, or an admin, writes to the working agent, or tells it to
stop searching and write the report with what it has. Neither ends the turn: the agent gets it
between two of its steps, before its next model call, and keeps everything it has found
(``LuminaRedirect`` in harness/middleware.py). A tool or a model call that runs can't be broken
off, so it can take a moment. Until the agent has read it, it can be taken back.

Nothing gets lost: when the agent is done before it has read a message, the message starts the next
turn, and when its turn failed or was cancelled, the next turn that starts reads it.

Whoever writes here locks the turn first and then the investigation, like the rest of turns.py.
"""

import uuid
from collections.abc import Collection
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.orm import Session, sessionmaker

from lumina.errors import Conflict, Invalid, LuminaError, NotFound
from lumina.harness import trace, turns
from lumina.models import (
    Investigation,
    Redirect,
    RedirectKind,
    RedirectState,
    Turn,
    TurnKind,
    TurnStatus,
)
from lumina.services import people
from lumina.services.people import Caller


def message_id(r: Redirect) -> str:
    """The id of the message that the agent gets. It begins like those of the other messages of
    people, so that a compaction keeps it word for word."""
    return f"turn-{r.turn_id}-r-{r.id}"


# --- What people do ---------------------------------------------------------------------------


def send(
    db: Session,
    inv: Investigation,
    by: Caller,
    is_admin: bool,
    text: str,
    channel: str = "ui",
) -> Redirect | Turn:
    """A message for the working agent. When it doesn't work any more, or is being cancelled, the
    message starts the next turn, like any other."""
    _check_may(inv, by, is_admin)
    text = text.strip()
    if not text:
        raise Invalid("Write a message first.")
    if len(text) > turns.MAX_MESSAGE:
        raise Invalid(
            f"Messages are at most {turns.MAX_MESSAGE:,} characters. Upload long text as a file."
        )
    turn = _running(db, inv)
    if turn is None or turn.cancel_requested_by:
        return turns.post_message(db, inv, by, text, channel=channel)
    turns.check_may_go_on(db, inv)
    return _add(db, inv, turn, by, RedirectKind.message, text, channel)


def stop(
    db: Session, inv: Investigation, by: Caller, is_admin: bool, channel: str = "ui"
) -> Redirect:
    """Stop searching after the current step and write the report with what is there."""
    _check_may(inv, by, is_admin)
    turn = _running(db, inv)
    if turn is None:
        raise Conflict("LUMINA isn't working on this investigation right now.")
    if turn.cancel_requested_by:
        raise Conflict(f"{turn.cancel_requested_by} has cancelled this turn.")
    if by_whom := _stop_of(db, turn.id):
        raise Conflict(f"{by_whom} has pressed Stop already: LUMINA writes the report.")
    return _add(db, inv, turn, by, RedirectKind.stop, "", channel)


def take_back(
    db: Session, inv: Investigation, redirect_id: uuid.UUID, by: Caller, is_admin: bool
) -> Redirect:
    """Not after all: only while the agent hasn't read it."""
    _check_may(inv, by, is_admin)
    r = _waiting(db, inv, redirect_id)
    r.state, r.settled_at = RedirectState.taken_back, datetime.now(UTC)
    _tell(db, r, by=by.name)
    db.commit()
    trace.notify()
    return r


def dont_wait(
    db: Session, inv: Investigation, redirect_id: uuid.UUID, by: Caller, is_admin: bool
) -> Redirect:
    """The agent waits for its sub-agents, and that can take long. They stop after their own current
    step and hand in what they have; then the agent goes on and reads this."""
    _check_may(inv, by, is_admin)
    r = _waiting(db, inv, redirect_id)
    if not r.dont_wait:
        r.dont_wait = True
        _tell(db, r, state="dont_wait", by=by.name)
    db.commit()
    trace.notify()
    return r


def _check_may(inv: Investigation, by: Caller, is_admin: bool) -> None:
    """The same people who may cancel it (docs/15 A-10). Everyone else can write too, and the agent
    reads that after its turn."""
    if not is_admin and not people.started(inv, by):
        raise Conflict(
            f"Only {inv.started_by}, who started this investigation, or an admin can redirect "
            "LUMINA or stop it while it works."
        )


def _running(db: Session, inv: Investigation) -> Turn | None:
    """The turn at work, locked: it can't end before the caller commits."""
    return db.scalar(
        select(Turn)
        .where(Turn.investigation_id == inv.id, Turn.status == TurnStatus.running)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _waiting(db: Session, inv: Investigation, redirect_id: uuid.UUID) -> Redirect:
    r = db.scalar(
        select(Redirect)
        .where(Redirect.id == redirect_id, Redirect.investigation_id == inv.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if r is None:
        raise NotFound("Message not found.")
    if r.state == RedirectState.taken_back:
        raise Conflict("This was taken back already.")
    if r.state != RedirectState.waiting:
        raise Conflict(
            "LUMINA has read this already. Write another message to correct it."
            if r.kind == RedirectKind.message
            else "LUMINA has stopped searching already. To go on, write a message after this turn."
        )
    return r


def _add(
    db: Session,
    inv: Investigation,
    turn: Turn,
    by: Caller,
    kind: str,
    text: str,
    channel: str,
) -> Redirect:
    r = Redirect(
        investigation_id=inv.id,
        turn_id=turn.id,
        kind=kind,
        text=text,
        channel=channel,
        sent_by=by.name,
        sent_by_id=by.person_id,
    )
    db.add(r)
    db.flush()
    trace.add(
        db,
        inv.id,
        turn.id,
        "redirect",
        {"id": str(r.id), "kind": kind, "author": by.name, "text": text, "turn": turn.number},
    )
    db.commit()
    trace.notify()
    return r


def _tell(db: Session, r: Redirect, state: str = "", **more: Any) -> None:
    trace.add(
        db,
        r.investigation_id,
        r.turn_id,
        "redirect_state",
        {"id": str(r.id), "kind": r.kind, "state": state or r.state, **more},
    )


# --- What the working agent asks ----------------------------------------------------------------


def unread(sessions: sessionmaker[Session], turn_id: int, have: Collection[str]) -> list[Redirect]:
    """What the agent has to read now, in the order it was sent. ``have``: the ids of the messages
    it has. One that counts as read but isn't among them is given again: LUMINA stopped between the
    two."""
    given = (RedirectState.waiting, RedirectState.read)
    mine = select(Redirect).where(Redirect.turn_id == turn_id, Redirect.state.in_(given))
    with sessions() as db:
        if all(
            r.state == RedirectState.read and message_id(r) in have for r in db.scalars(mine).all()
        ):
            return []
        rows = db.scalars(
            mine.order_by(Redirect.created_at, Redirect.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
        new = [r for r in rows if message_id(r) not in have]
        if waiting := [r for r in new if r.state == RedirectState.waiting]:
            after = db.scalar(
                select(Investigation.tool_calls).where(
                    Investigation.id == waiting[0].investigation_id
                )
            )
            for r in waiting:
                r.state, r.settled_at = RedirectState.read, datetime.now(UTC)
                _tell(db, r, after=after)
        db.commit()
        for r in new:
            db.refresh(r)
        db.expunge_all()
    trace.notify()
    return new


def stopped_by(db: Session, turn_id: int) -> str:
    """Who stopped the search in this turn, once the agent has read it."""
    return _stop_of(db, turn_id, RedirectState.read)


def _stop_of(db: Session, turn_id: int, *states: str) -> str:
    return (
        db.scalar(
            select(Redirect.sent_by)
            .where(
                Redirect.turn_id == turn_id,
                Redirect.kind == RedirectKind.stop,
                Redirect.state.in_(states or (RedirectState.waiting, RedirectState.read)),
            )
            .limit(1)
        )
        or ""
    )


def stop_asked(sessions: sessionmaker[Session], turn_id: int) -> str:
    """Who pressed Stop in this turn, also while the agent hasn't read it."""
    with sessions() as db:
        return _stop_of(db, turn_id)


def hurry(sessions: sessionmaker[Session], turn_id: int) -> bool:
    """Should sub-agents stop now?"""
    with sessions() as db:
        return bool(
            db.scalar(
                select(
                    exists().where(
                        Redirect.turn_id == turn_id,
                        Redirect.state == RedirectState.waiting,
                        Redirect.dont_wait.is_(True),
                    )
                )
            )
        )


def last_stopped_by(db: Session, investigation_id: uuid.UUID) -> str:
    """Who stopped the search last in this investigation: a later report can still say what wasn't
    checked because of it."""
    return (
        db.scalar(
            select(Redirect.sent_by)
            .where(
                Redirect.investigation_id == investigation_id,
                Redirect.kind == RedirectKind.stop,
                Redirect.state == RedirectState.read,
            )
            .order_by(Redirect.created_at.desc())
            .limit(1)
        )
        or ""
    )


# --- Between two turns ---------------------------------------------------------------------------


def _left(db: Session, *where: Any) -> list[Redirect]:
    return list(
        db.scalars(
            select(Redirect)
            .where(Redirect.state == RedirectState.waiting, *where)
            .order_by(Redirect.created_at, Redirect.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )


def close(db: Session, inv: Investigation, turn: Turn) -> bool:
    """The agent is done with this turn. What it hasn't read starts the next one; is there any? The
    caller holds the turn's row and commits."""
    more = False
    for r in _left(db, Redirect.turn_id == turn.id):
        if r.kind == RedirectKind.stop:
            r.state, r.settled_at = RedirectState.not_needed, datetime.now(UTC)
            _tell(db, r)
            continue
        try:
            with db.begin_nested():
                by = Caller(r.sent_by, r.sent_by_id)
                new = turns.enqueue(db, inv, TurnKind.message, by, r.text, r.channel)
        except LuminaError:  # its model is gone: the next turn that someone starts reads it
            continue
        r.state, r.settled_at = RedirectState.next_turn, datetime.now(UTC)
        _tell(db, r, turn=new.number)
        more = True
    return more


def adopt(db: Session, turn: Turn) -> bool:
    """Messages of turns that ended before the agent read them are for this turn now. Is there
    something to read in it? The caller commits."""
    for r in _left(
        db, Redirect.investigation_id == turn.investigation_id, Redirect.turn_id != turn.id
    ):
        if r.kind == RedirectKind.stop:
            r.state, r.settled_at = RedirectState.not_needed, datetime.now(UTC)
            _tell(db, r)
            continue
        r.turn_id, r.dont_wait = turn.id, False
    db.flush()
    return bool(_left(db, Redirect.turn_id == turn.id))
