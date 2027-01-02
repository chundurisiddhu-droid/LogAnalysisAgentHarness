"""The turn queue: who may start, continue, answer and cancel, and the worker threads.

Turns of one investigation run one at a time, in order (F-18). Up to ``agent_workers``
investigations run at once (NF-2: 6). A turn waiting for an answer holds no worker. The
queue is a PostgreSQL table, like the background jobs: it survives restarts; a turn cut
off by a restart is queued again and continues from its last step.
"""

import logging
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, exists, func, select, text
from sqlalchemy.orm import Session, aliased, sessionmaker

from lumina import logs
from lumina.config import Settings
from lumina.errors import Conflict, Invalid, NotFound
from lumina.harness import trace
from lumina.jobs import worker_name
from lumina.models import (
    Investigation,
    InvestigationStatus,
    LlmModel,
    ProjectStatus,
    Question,
    QuestionStatus,
    Turn,
    TurnKind,
    TurnStatus,
)
from lumina.services import people
from lumina.services.people import Caller

log = logging.getLogger("lumina.turns")

ACTIVE = {TurnStatus.queued, TurnStatus.running, TurnStatus.waiting}
MAX_ATTEMPTS = 3
CLAIM_LOCK = 4_242_001
POLL_SECONDS = 2.0
MAX_MESSAGE = 20_000

# Adds files to a turn (services/added_files.py), and says what the trace shows of them.
Attach = Callable[[Turn], list[dict[str, Any]]]

_wake = threading.Event()


def wake() -> None:
    _wake.set()


def sync_status(db: Session, inv: Investigation) -> None:
    """The investigation's status follows its turns."""
    db.flush()
    rows = db.execute(
        select(Turn.status, Turn.error).where(Turn.investigation_id == inv.id).order_by(Turn.number)
    ).all()
    statuses = [r[0] for r in rows]
    if not rows:
        return
    if TurnStatus.waiting in statuses:
        inv.status, inv.status_detail = InvestigationStatus.waiting, "Waiting for an answer."
    elif TurnStatus.running in statuses:
        inv.status, inv.status_detail = InvestigationStatus.running, "The agent is working."
    elif TurnStatus.queued in statuses:
        inv.status, inv.status_detail = InvestigationStatus.queued, "Waiting for a free agent slot."
    else:
        last, error = rows[-1]
        if last == TurnStatus.done:
            inv.status, inv.status_detail = InvestigationStatus.completed, "The agent replied."
        elif last == TurnStatus.cancelled:
            inv.status, inv.status_detail = InvestigationStatus.cancelled, error or "Cancelled."
        else:
            inv.status, inv.status_detail = InvestigationStatus.failed, error or "The turn failed."


def model_for(db: Session, inv: Investigation, model_id: uuid.UUID | None) -> LlmModel:
    """The model that was picked. Without a pick: the one the investigation used, or the project's
    default if an admin switched that one off since."""
    if model_id is not None:
        picked = db.get(LlmModel, model_id)
        if picked is None or not picked.enabled:
            raise Invalid("This model is no longer available. Pick another one.")
        return picked
    for known in (inv.model_id, inv.project.default_model_id):
        model = db.get(LlmModel, known) if known is not None else None
        if model is not None and model.enabled:
            return model
    raise Invalid("Pick a model: the one this investigation used is no longer available.")


def enqueue(
    db: Session,
    inv: Investigation,
    kind: str,
    by: Caller,
    message: str = "",
    channel: str = "ui",
    model_id: uuid.UUID | None = None,
    attach: Attach | None = None,
) -> Turn:
    """Add a turn (it runs after the caller commits; call :func:`wake` then)."""
    model = model_for(db, inv, model_id)
    if model.id != inv.model_id:
        inv.model_id, inv.model_name = model.id, model.name  # F-24: the model can change
    number = (
        db.scalar(select(func.max(Turn.number)).where(Turn.investigation_id == inv.id)) or 0
    ) + 1
    turn = Turn(
        investigation_id=inv.id,
        number=number,
        kind=kind,
        channel=channel,
        requested_by=by.name,
        requested_by_id=by.person_id,
        message=message,
        model_id=model.id,
        model_name=model.name,
    )
    db.add(turn)
    db.flush()
    if kind == TurnKind.message:
        said = {"role": "user", "author": by.name, "text": message, "turn": number}
        if attach is not None:
            said["files"] = attach(turn)
        trace.add(db, inv.id, turn.id, "message", said)
    trace.add(
        db,
        inv.id,
        turn.id,
        "turn_queued",
        {"number": number, "kind": kind, "by": by.name, "model": model.name},
    )
    sync_status(db, inv)
    return turn


def _hold(db: Session, inv: Investigation) -> None:
    """Hold the investigation's row until the caller commits, so its files can't be deleted
    under a turn that is about to start (services/deletion.py locks the same row)."""
    held = db.scalar(
        select(Investigation.id)
        .where(Investigation.id == inv.id)
        .with_for_update(key_share=True, of=Investigation)
    )
    if held is None:
        raise NotFound("Investigation not found.")
    db.refresh(inv)
    if inv.files_deleted_at is not None:
        from lumina.services.investigations import files_deleted_text  # noqa: PLC0415

        raise Conflict(files_deleted_text(inv))


def check_may_go_on(db: Session, inv: Investigation) -> None:
    """May this investigation go on? Holds its row until the caller commits."""
    _hold(db, inv)
    if inv.project.status == ProjectStatus.locked:
        raise Conflict(f"{inv.project.name} is locked. Reports stay readable.")
    if inv.status == InvestigationStatus.preparing:
        raise Conflict("The input files are still being prepared.")


def _check_open(db: Session, inv: Investigation) -> None:
    """May someone add a turn?"""
    check_may_go_on(db, inv)
    if not prepared(db, inv):
        raise Conflict("The input files were not prepared to the end. Press Try again first.")


def prepared(db: Session, inv: Investigation) -> bool:
    """Were its input files prepared to the end? The first turn is added in the same moment."""
    return bool(db.scalar(select(exists().where(Turn.investigation_id == inv.id))))


def open_question(db: Session, inv: Investigation) -> Question | None:
    return db.scalar(
        select(Question)
        .where(Question.investigation_id == inv.id, Question.status == QuestionStatus.open)
        .order_by(Question.created_at.desc())
    )


def post_message(
    db: Session,
    inv: Investigation,
    by: Caller,
    message: str,
    model_id: uuid.UUID | None = None,
    channel: str = "ui",
    attach: Attach | None = None,
) -> Turn:
    """Someone writes in the chat: a new turn, after any that are queued or running. Files can come
    with it (``services/added_files.py``), then also without a word."""
    _check_open(db, inv)
    message = message.strip()
    if not message and attach is None:
        raise Invalid("Write a message first.")
    if len(message) > MAX_MESSAGE:
        raise Invalid(
            f"Messages are at most {MAX_MESSAGE:,} characters. Upload long text as a file."
        )
    if open_question(db, inv) is not None:
        raise Conflict("The agent is waiting for an answer. Answer or skip its question first.")
    turn = enqueue(db, inv, TurnKind.message, by, message, channel, model_id, attach)
    db.commit()
    trace.notify()
    wake()
    return turn


def retry(db: Session, inv: Investigation, by: Caller, model_id: uuid.UUID | None = None) -> Turn:
    """The agent goes on where it stopped. ``services.investigations.try_again`` calls it when the
    input files are there."""
    _check_open(db, inv)
    if inv.status not in (InvestigationStatus.failed, InvestigationStatus.cancelled):
        raise Conflict("Only a failed or cancelled investigation can be tried again.")
    turn = enqueue(db, inv, TurnKind.retry, by, "", "ui", model_id)
    db.commit()
    trace.notify()
    wake()
    return turn


def answer(
    db: Session,
    inv: Investigation,
    question_id: uuid.UUID,
    by: Caller,
    answers: list[dict[str, Any]],
    skipped: bool,
    attach: Attach | None = None,
) -> Question:
    """An answer (or a skip) to the agent's questions: the paused turn continues (H-1:
    anyone who can see the investigation may answer; their name is recorded). Files can be the
    answer, or a part of it."""
    _hold(db, inv)
    if attach is not None and inv.project.status == ProjectStatus.locked:
        raise Conflict(f"{inv.project.name} is locked. You can answer, but not add files.")
    q = db.get(Question, question_id)
    if q is None or q.investigation_id != inv.id:
        raise NotFound("Question not found.")
    if q.status != QuestionStatus.open:
        raise Conflict(f"This question was already {q.status} by {q.answered_by}.")
    turn = db.get(Turn, q.turn_id)
    if turn is None or turn.status != TurnStatus.waiting:
        raise Conflict("The turn that asked this is no longer waiting.")
    items = q.questions.get("items", [])
    clean: list[dict[str, Any]] = []
    if not skipped:
        for i, item in enumerate(items):
            a = answers[i] if i < len(answers) else {}
            choices = [c for c in (a.get("choices") or []) if c in (item.get("options") or [])]
            text_answer = str(a.get("text") or "").strip()[:4000]
            clean.append({"choices": choices, "text": text_answer})
        if not any(c["choices"] or c["text"] for c in clean) and attach is None:
            raise Invalid("Answer at least one question, add a file, or skip.")
    q.status = QuestionStatus.skipped if skipped else QuestionStatus.answered
    q.answer = {"answers": clean, "skipped": skipped, "by": by.name}
    if attach is not None:
        q.answer["files"] = attach(turn)
    q.answered_by, q.answered_by_id = by.name, by.person_id
    q.answered_at = datetime.now(UTC)
    turn.status = TurnStatus.queued
    turn.attempts = 0  # they count restarts in the middle of the work, and this is no restart
    turn.resume = {"question_id": str(q.id), "answer": q.answer}
    said = {"id": str(q.id), "by": by.name, "skipped": skipped, "answers": clean}
    if attach is not None:
        said["files"] = q.answer["files"]
    trace.add(db, inv.id, turn.id, "answer", said)
    sync_status(db, inv)
    db.commit()
    trace.notify()
    wake()
    return q


def cancel(db: Session, inv: Investigation, by: Caller, is_admin: bool) -> int:
    """Stop the running turn and drop the queued ones (A-10: the starter or an admin)."""
    if not is_admin and not people.started(inv, by):
        raise Conflict(
            f"Only {inv.started_by}, who started this investigation, or an admin can cancel it."
        )
    # Locked, so that a turn a worker takes at this very moment is seen as running.
    active = db.scalars(
        select(Turn)
        .where(Turn.investigation_id == inv.id, Turn.status.in_(list(ACTIVE)))
        .order_by(Turn.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    if not active:
        if _cancel_preparing(db, inv, by):
            return 1
        if db.scalar(
            select(exists().where(Turn.investigation_id == inv.id, Turn.status.in_(list(ACTIVE))))
        ):  # the preparation ended just now: its turn is there
            return cancel(db, inv, by, is_admin)
        raise Conflict("Nothing is running.")
    now = datetime.now(UTC)
    for turn in active:
        if turn.status == TurnStatus.running:
            turn.cancel_requested_by = by.name  # the worker stops at its next step
        else:
            turn.status = TurnStatus.cancelled
            turn.error = f"Cancelled by {by.name}."
            turn.finished_at = now
            turn.resume = None
            trace.add(
                db,
                inv.id,
                turn.id,
                "turn_finished",
                {"number": turn.number, "status": TurnStatus.cancelled, "error": turn.error},
            )
    for q in db.scalars(
        select(Question).where(
            Question.investigation_id == inv.id, Question.status == QuestionStatus.open
        )
    ):
        q.status = QuestionStatus.skipped
        q.answered_by, q.answered_by_id = by.name, by.person_id
        q.answered_at = now
    trace.add(db, inv.id, None, "cancel_requested", {"by": by.name})
    sync_status(db, inv)
    db.commit()
    trace.notify()
    return len(active)


def _cancel_preparing(db: Session, inv: Investigation, by: Caller) -> bool:
    """Cancel while the input files are prepared. The worker sees it about a second later and takes
    away what it unpacked (services/investigations.py)."""
    db.execute(
        select(Investigation.id)
        .where(Investigation.id == inv.id)
        .with_for_update(key_share=True, of=Investigation)
    )
    db.refresh(inv)
    if inv.status != InvestigationStatus.preparing:
        db.rollback()
        return False
    inv.status, inv.status_detail = InvestigationStatus.cancelled, f"Cancelled by {by.name}."
    trace.add(db, inv.id, None, "cancel_requested", {"by": by.name})
    db.commit()
    trace.notify()
    return True


def can_run() -> Any:
    """Queued turns of investigations where nothing else runs or comes before."""
    other = aliased(Turn)
    busy = exists().where(
        other.investigation_id == Turn.investigation_id,
        other.id != Turn.id,
        other.status.in_([TurnStatus.running, TurnStatus.waiting]),
    )
    earlier = exists().where(
        other.investigation_id == Turn.investigation_id,
        other.number < Turn.number,
        other.status == TurnStatus.queued,
    )
    return and_(Turn.status == TurnStatus.queued, ~busy, ~earlier)


def busy(db: Session) -> int:
    """How many places are taken now."""
    count = select(func.count()).select_from(Turn).where(Turn.status == TurnStatus.running)
    return db.scalar(count) or 0


@dataclass
class Queue:
    """All places are taken: what a queued turn waits for."""

    places: int
    before: int  # how many are started before it
    seconds: float  # how long it has waited


def queue(db: Session, turn: Turn, places: int) -> Queue | None:
    """Why a queued turn doesn't start yet; nothing if a place is free (it starts in a moment)."""
    count = select(func.count()).select_from(Turn)
    running = busy(db)
    before = db.scalar(count.where(can_run(), Turn.id < turn.id)) or 0
    if running + before < places:
        return None
    waited = (datetime.now(UTC) - turn.created_at).total_seconds()
    return Queue(places=places, before=before, seconds=max(0.0, waited))


def claim(db: Session, worker: str) -> int | None:
    """Take the oldest queued turn of an investigation with nothing else running."""
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": CLAIM_LOCK})
    turn = db.scalar(
        select(Turn).where(can_run()).order_by(Turn.id).limit(1).with_for_update(skip_locked=True)
    )
    if turn is None:
        db.rollback()
        return None
    turn.status = TurnStatus.running
    turn.worker = worker
    turn.attempts += 1
    turn.started_at = turn.started_at or datetime.now(UTC)
    inv = db.get(Investigation, turn.investigation_id)
    if inv is not None:
        sync_status(db, inv)
    db.commit()
    trace.notify()
    return turn.id


def run_one(sessions: sessionmaker[Session], settings: Settings, worker: str = "") -> bool:
    from lumina.harness import runner  # noqa: PLC0415  (imports the agent libraries)

    with sessions() as db:
        turn_id = claim(db, worker or worker_name())
        turn = db.get(Turn, turn_id) if turn_id is not None else None
    if turn_id is None or turn is None:
        return False
    with logs.bind(investigation=turn.investigation_id, turn=turn.number, turn_id=turn_id):
        log.info(
            "Turn %s starts (%s, model %s, attempt %s)",
            turn.number,
            turn.kind,
            turn.model_name,
            turn.attempts,
        )
        try:
            runner.run_turn(sessions, settings, turn_id)
        except Exception as exc:
            # Without an end the page would say "The agent is working" until the next restart.
            log.exception("Turn %s stopped before the agent could run", turn.number)
            problem = f"The agent couldn't start. {type(exc).__name__}: {exc}"
            runner.finish(sessions, turn_id, TurnStatus.failed, error=problem[:2000])
    return True


def run_all(sessions: sessionmaker[Session], settings: Settings, limit: int = 100) -> int:
    """Run turns until none is left (tests)."""
    count = 0
    while count < limit and run_one(sessions, settings):
        count += 1
    return count


def recover(db: Session) -> int:
    """Queue again the turns that were running when LUMINA stopped. At start-up, before any worker
    runs."""
    count = 0
    for turn in db.scalars(select(Turn).where(Turn.status == TurnStatus.running)).all():
        kind: str = "status"
        data: dict[str, Any] = {
            "text": "LUMINA restarted during this turn; it continues from its last step."
        }
        if turn.attempts >= MAX_ATTEMPTS:
            turn.status = TurnStatus.failed
            turn.error = f"LUMINA stopped while this turn ran, {turn.attempts} times. Try again."
            turn.finished_at = datetime.now(UTC)
            turn.resume = None
            kind = "turn_finished"
            data = {"number": turn.number, "status": turn.status, "error": turn.error}
        else:
            turn.status = TurnStatus.queued
            turn.worker = ""
        trace.add(db, turn.investigation_id, turn.id, kind, data)
        inv = db.get(Investigation, turn.investigation_id)
        if inv is not None:
            sync_status(db, inv)
        count += 1
    db.commit()
    return count


class TurnWorkers:
    """Threads that run agent turns while the LUMINA process runs (NF-2: 6 at a time)."""

    def __init__(self, sessions: sessionmaker[Session], settings: Settings, count: int) -> None:
        self.sessions, self.settings, self.count = sessions, settings, count
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        for i in range(self.count):
            thread = threading.Thread(target=self._loop, name=f"lumina-agent-{i}", daemon=True)
            thread.start()
            self._threads.append(thread)

    def _loop(self) -> None:
        worker = worker_name()
        while not self._stop.is_set():
            try:
                ran = run_one(self.sessions, self.settings, worker)
            except Exception:
                log.exception("Agent worker error")
                ran = False
            if not ran:
                _wake.wait(POLL_SECONDS)
                _wake.clear()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        _wake.set()
        for thread in self._threads:
            thread.join(timeout)
