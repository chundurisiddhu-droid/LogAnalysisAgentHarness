"""Runs: the same problem investigated again, usually with another model (docs/09 "Run again").

Each run is an investigation of its own, with its own conversation, notes, reports and cost, so
everything that works for an investigation works for it. The runs of one problem are a group. Its id
is the id of the first run, and an investigation with one run has none.

A new run starts from zero. It gets what the earlier one had: the ticket's text, the files, the code
graph (or another version of it, when people can choose one) and, unless someone doesn't want it,
what people wrote in the chat. It doesn't get what the earlier run found, so that it is a second
answer and not an echo.

Of the runs of a group exactly one stands for all of them (``run_stands``): the lists show it, and
the dashboard counts it. That is the first run until someone chooses another.
"""

import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lumina import jobs
from lumina.config import Settings
from lumina.errors import Conflict, Invalid
from lumina.fta.service import ADD_FTA_MESSAGE
from lumina.graphs import choice
from lumina.harness import trace, turns
from lumina.models import (
    AgentType,
    GraphVersion,
    Investigation,
    InvestigationFile,
    Question,
    QuestionStatus,
    Redirect,
    RedirectKind,
    RedirectState,
    Turn,
    TurnKind,
)
from lumina.reports.service import REVIEW_START
from lumina.services import flow, good_runs, investigations
from lumina.services.people import Caller


def hold(db: Session, inv: Investigation) -> uuid.UUID:
    """One at a time per group: starting a run, choosing one and deleting one. Until the caller
    commits. Returns the group's id, which the group may not have yet."""
    group = inv.run_group_id or inv.id
    db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(str(group), 0))))
    return group


def of(db: Session, inv: Investigation) -> list[Investigation]:
    """All runs, the first one first. Only this one if it was never run again."""
    if inv.run_group_id is None:
        return [inv]
    return list(
        db.scalars(
            select(Investigation)
            .where(Investigation.run_group_id == inv.run_group_id)
            .order_by(Investigation.run_number)
        ).unique()
    )


# --- What people wrote ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Said:
    """Something a person wrote in the chat of a run."""

    run: int
    author: str
    at: datetime
    text: str
    question: str = ""  # of the agent, that this answers

    def dump(self) -> dict[str, Any]:
        return {
            "run": self.run,
            "author": self.author,
            "at": self.at.isoformat(),
            "text": self.text,
            "question": self.question,
        }

    @staticmethod
    def load(item: dict[str, Any]) -> "Said":
        return Said(**{**item, "at": datetime.fromisoformat(item["at"])})


def _about_the_run(text: str) -> bool:
    """A review speaks of the findings of that run's report, and Add FTA is LUMINA's own text."""
    return text.startswith(REVIEW_START) or text == ADD_FTA_MESSAGE


def said(db: Session, inv: Investigation, until_turn: int | None = None) -> list[Said]:
    """What people wrote to this run, and what it had got from the run before. ``until_turn``: only
    what it had heard of in that turn."""
    n = inv.run_number
    turn_rows = db.scalars(select(Turn).where(Turn.investigation_id == inv.id)).all()
    known = {t.id for t in turn_rows if until_turn is None or t.number <= until_turn}
    own = [
        Said(n, t.requested_by, t.created_at, t.message.strip())
        for t in turn_rows
        if t.id in known and t.kind == TurnKind.message and not _about_the_run(t.message)
    ]
    # One that became a turn is among the turns.
    states = (RedirectState.read, RedirectState.waiting)
    own += [
        Said(n, r.sent_by, r.created_at, r.text.strip())
        for r in db.scalars(
            select(Redirect).where(
                Redirect.investigation_id == inv.id,
                Redirect.kind == RedirectKind.message,
                Redirect.state.in_(states),
            )
        )
        if r.turn_id in known
    ]
    for q in db.scalars(
        select(Question).where(
            Question.investigation_id == inv.id, Question.status == QuestionStatus.answered
        )
    ):
        if q.turn_id not in known:
            continue
        answers = (q.answer or {}).get("answers") or []
        for item, a in zip(q.questions.get("items") or [], answers, strict=False):
            text = ", ".join([*(a.get("choices") or []), *filter(None, [a.get("text")])])
            own.append(Said(n, q.answered_by or "", q.answered_at, text, item.get("text", "")))
    return passed_on(inv) + sorted((s for s in own if s.text), key=lambda s: s.at)


def passed_on(inv: Investigation) -> list[Said]:
    """What people had written to the run that this one was started from."""
    return [Said.load(s) for s in (inv.run_from or {}).get("said") or []]


# --- Starting one --------------------------------------------------------------------------------


@dataclass
class Plan:
    """What a new run would get."""

    number: int
    said: list[Said]
    graphs: list[GraphVersion]  # to choose from; empty when there is nothing to choose


def plan(db: Session, inv: Investigation) -> Plan:
    return Plan(
        number=of(db, inv)[-1].run_number + 1,
        said=said(db, inv),
        graphs=choice.for_next_run(db, inv),
    )


def start(
    db: Session,
    settings: Settings,
    source: Investigation,
    by: Caller,
    model_id: uuid.UUID | None,
    with_chat: bool = True,
    agent: str | None = None,
    graph_version_id: uuid.UUID | None = None,
) -> Investigation:
    """Investigate the problem of ``source`` again, from the start. Commits. The files are linked
    from where that run has them (``investigations._prepare``), so nothing is fetched again. It is
    the one flow, unless the project lets people pick an older ``agent`` to compare with it."""
    if source.test_run:
        raise Invalid("A test run can't be run again. Run the investigation it copies again.")
    if source.project.deleted_at is not None:
        raise Conflict(f"{source.project.name} was deleted.")
    group = hold(db, source)
    turns.check_may_go_on(db, source)
    if not turns.prepared(db, source):
        raise Conflict("The input files were not prepared to the end. Press Try again first.")
    model = turns.model_for(db, source, model_id)
    agent = flow.agent_for(source.project, agent)
    if not source.files and agent not in (AgentType.flow, AgentType.fta):
        raise Invalid("There are no log files. RCA and RCA + FTA can't work without them.")
    good_runs.check(source.files, agent)
    graph_id, logs_versions = choice.for_run(db, source, graph_version_id)
    source.run_group_id = group
    db.flush()
    number = of(db, source)[-1].run_number + 1
    heard = said(db, source) if with_chat else []
    inv = Investigation(
        project_id=source.project_id,
        ticket_id=source.ticket_id,
        ticket_key=source.ticket_key,
        title=source.title,
        description=source.description,
        additional_request=source.additional_request,
        agent=agent,
        model_id=model.id,
        model_name=model.name,
        comment_ids=list(source.comment_ids or []),
        started_by=by.name,
        started_by_id=by.person_id,
        graph_version_id=graph_id,
        logs_versions=logs_versions,
        run_group_id=group,
        run_number=number,
        run_stands=False,
        run_from={
            "id": str(source.id),
            "run": source.run_number,
            "ticket": investigations.ticket_text(settings, source),
            "said": [s.dump() for s in heard],
        },
    )
    for f in source.files:
        inv.files.append(
            InvestigationFile(
                position=f.position,
                source=f.source,
                source_id=f.source_id,
                source_name=f.source_name,
                sha256=f.sha256,
                member=f.member,
                size=f.size,
                input_path=f.input_path,
                why=f.why,
                good_run=f.good_run,
            )
        )
    inv.input_bytes = sum(f.size for f in inv.files)
    db.add(inv)
    db.flush()
    investigations.begin(db, inv)
    trace.add(
        db,
        source.id,
        None,
        "run_started",
        {"id": str(inv.id), "number": number, "by": by.name, "model": model.name},
    )
    db.commit()
    jobs.wake()
    trace.notify()
    return inv


# --- Which run stands for the group --------------------------------------------------------------


def use(db: Session, inv: Investigation, by: Caller) -> None:
    """From now on the lists and the dashboard show this run. Commits."""
    hold(db, inv)
    db.refresh(inv)
    runs = of(db, inv)
    if len(runs) == 1:
        raise Conflict("This investigation has only one run.")
    if inv.report_version is None:
        raise Conflict(f"Run {inv.run_number} has no report yet.")
    if inv.run_stands:
        return
    for run in runs:
        run.run_stands = run.id == inv.id
    trace.add(db, inv.id, None, "run_used", {"number": inv.run_number, "by": by.name})
    db.commit()
    trace.notify()


def after_delete(db: Session, group: uuid.UUID, gone: Collection[uuid.UUID]) -> None:
    """Some runs of this group are being deleted. If the one that stood for it is among them,
    another takes its place: the first with a report, else the first. The caller holds the group and
    commits."""
    left = list(
        db.scalars(
            select(Investigation)
            .where(Investigation.run_group_id == group, Investigation.id.not_in(gone))
            .order_by(Investigation.run_number)
        ).unique()
    )
    if left and not any(r.run_stands for r in left):
        next((r for r in left if r.report_version), left[0]).run_stands = True


# --- For lists -----------------------------------------------------------------------------------


@dataclass
class Group:
    """What a list says about the runs of an investigation."""

    count: int
    ids: list[uuid.UUID]
    started_by: str  # the first run
    started_at: datetime
    # The newest run that is at work now, if any: the lists show its status.
    active_id: uuid.UUID | None = None
    active_status: str | None = None


def group(db: Session, inv: Investigation) -> Group | None:
    """Nothing for an investigation with one run."""
    if inv.run_group_id is None:
        return None
    rows = db.execute(
        select(
            Investigation.id,
            Investigation.started_by,
            Investigation.created_at,
            Investigation.status,
        )
        .where(Investigation.run_group_id == inv.run_group_id)
        .order_by(Investigation.run_number)
    ).all()
    if len(rows) < 2:
        return None
    active = next((r for r in reversed(rows) if r.status in investigations.ACTIVE), None)
    return Group(
        count=len(rows),
        ids=[r.id for r in rows],
        started_by=rows[0].started_by,
        started_at=rows[0].created_at,
        active_id=active.id if active else None,
        active_status=active.status if active else None,
    )
