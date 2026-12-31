"""Was the root cause right? (docs/07 "Root cause feedback", F-46)

Nobody knows that when the report is new. So LUMINA asks later: when someone starts a new
investigation, about the last one they started. Anyone can also answer in the report at any time.
Only LUMINA Admins, and the Project Admins of the project, see what people answered.

Of an investigation the last answer counts, and the report version it was given for. The results are
numbers of investigations, never percentages. When one was run again with another model, each run's
report can be right or wrong, so each counts; LUMINA itself asks only about the one people use.
"""

import uuid
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session, aliased

from lumina.errors import Forbidden, Invalid, NotFound
from lumina.models import (
    AgentType,
    FeedbackAnswer,
    FeedbackQuestion,
    Investigation,
    Project,
    Report,
    Turn,
    Verdict,
)
from lumina.services import people
from lumina.services.investigations import ACTIVE
from lumina.services.people import Caller

LATER, SKIP = "later", "skip"
PLACES = ("question", "report", "mcp")

# When LUMINA asks. The cause is rarely known at once, and nobody should feel nagged.
REPORT_AGE = timedelta(days=3)
ONCE_IN = timedelta(days=1)  # for one person, about whatever investigation
LATER_MEANS = timedelta(days=7)  # after "Don't know yet"
MOST_TIMES = 3  # about one investigation: once, and at most twice again

MONTHS = 6  # that the chart shows


def _now() -> datetime:
    return datetime.now(UTC)


# --- The question ---------------------------------------------------------------------------------


def question(db: Session, who: Caller) -> tuple[Investigation, Report] | None:
    """What to ask this person before they start a new investigation, or None. Changes nothing: the
    page calls :func:`asked` when it shows the question."""
    mine = people.started_by(who)
    last_asked = db.scalar(
        select(func.max(FeedbackQuestion.asked_at))
        .join(Investigation, Investigation.id == FeedbackQuestion.investigation_id)
        .where(mine)
    )
    now = _now()
    if last_asked is not None and last_asked > now - ONCE_IN:
        return None
    found = db.execute(
        select(Investigation, Report)
        .join(Project, Project.id == Investigation.project_id)
        .join(
            Report,
            and_(
                Report.investigation_id == Investigation.id,
                Report.version == Investigation.report_version,
            ),
        )
        .where(
            mine,
            Investigation.test_run.is_(False),
            Investigation.run_stands.is_(True),  # of several runs, the one people use
            Investigation.status.not_in(ACTIVE),  # someone is still at it
            Report.created_at <= now - REPORT_AGE,
            Project.deleted_at.is_(None),
            people.opens(db, Investigation.project_id),
        )
        .order_by(Investigation.created_at.desc())
        .limit(1)
    ).first()
    # Only the last one: whoever skipped it isn't asked about the ones before.
    if found is None or not _open(db, found[0].id, now):
        return None
    return found[0], found[1]


def _open(db: Session, investigation_id: uuid.UUID, now: datetime) -> bool:
    """May LUMINA still ask about this one?"""
    answered = select(FeedbackAnswer.id).where(FeedbackAnswer.investigation_id == investigation_id)
    if db.scalar(answered.limit(1)) is not None:
        return False
    before = db.get(FeedbackQuestion, investigation_id)
    if before is None:
        return True
    if before.reply == SKIP or before.times >= MOST_TIMES:
        return False
    waits = before.reply == LATER and before.replied_at is not None
    return not (waits and before.replied_at > now - LATER_MEANS)


def _hold(db: Session, inv: Investigation) -> None:
    """One change of an investigation's feedback at a time: two tabs can be open."""
    db.execute(
        select(Investigation.id)
        .where(Investigation.id == inv.id)
        .with_for_update(key_share=True, of=Investigation)
    )


def _its_starter(inv: Investigation, who: Caller) -> None:
    if not people.started(inv, who):
        raise Forbidden(f"LUMINA asks only {inv.started_by}, who started this investigation.")


def asked(db: Session, inv: Investigation, who: Caller) -> None:
    """The question is on the person's screen."""
    _its_starter(inv, who)
    _hold(db, inv)
    row = _row(db, inv)
    if row.reply != SKIP:  # else another tab was quicker
        row.times += 1
        row.asked_at = _now()
        row.reply = row.replied_at = None
    db.commit()


def put_off(db: Session, inv: Investigation, who: Caller, reply: str) -> None:
    """The person clicked "Don't know yet" or Skip."""
    if reply not in (LATER, SKIP):
        raise Invalid("Answer with later or skip.")
    _its_starter(inv, who)
    _hold(db, inv)
    row = _row(db, inv)
    row.reply, row.replied_at = reply, _now()
    db.commit()


def _row(db: Session, inv: Investigation) -> FeedbackQuestion:
    row = db.get(FeedbackQuestion, inv.id, populate_existing=True)
    if row is None:
        row = FeedbackQuestion(investigation_id=inv.id, times=0, asked_at=_now())
        db.add(row)
    return row


# --- Answers --------------------------------------------------------------------------------------


def _by(answer: FeedbackAnswer) -> Caller:
    return Caller(answer.answered_by, answer.answered_by_id)


def answers_of(db: Session, investigation_id: uuid.UUID) -> list[FeedbackAnswer]:
    """What people said about an investigation, the last answer first."""
    return list(
        db.scalars(
            select(FeedbackAnswer)
            .where(FeedbackAnswer.investigation_id == investigation_id)
            .order_by(FeedbackAnswer.answered_at.desc(), FeedbackAnswer.id)
        )
    )


def own(db: Session, inv: Investigation, who: Caller | None) -> list[FeedbackAnswer]:
    """This person's own answers. Nobody but an admin sees the others."""
    return [a for a in answers_of(db, inv.id) if people.same(_by(a), who)]


def answer(
    db: Session,
    inv: Investigation,
    report: Report,
    who: Caller,
    verdict: str,
    comment: str,
    place: str,
) -> FeedbackAnswer:
    """Save what this person says about this report version, or change what they said before."""
    if verdict not in {v.value for v in Verdict} or place not in PLACES:
        raise Invalid("Answer with right, partly or wrong.")
    if inv.test_run:
        raise Invalid("This is a test run of an agent setup. It doesn't count.")
    _hold(db, inv)
    found = next((a for a in own(db, inv, who) if a.report_id == report.id), None)
    if found is None:
        found = FeedbackAnswer(investigation_id=inv.id, report_id=report.id)
        db.add(found)
    found.verdict = verdict
    found.comment = "" if verdict == Verdict.right else comment.strip()
    found.place = place
    found.answered_by, found.answered_by_id = who.name, who.person_id
    found.answered_at = _now()
    db.commit()
    return found


# --- Results, for admins --------------------------------------------------------------------------


@dataclass
class Filters:
    project_id: uuid.UUID | None = None  # None: all projects
    days: int | None = None  # reports made in the last days


# What the results can be split by, and where it is.
SPLITS: dict[str, Any] = {
    "project": Project.key,
    "model": Report.model_name,
    "label": Report.root_cause_label,
    "agent": Report.agent,
}
LABELS = ("confirmed", "hypothesis")


@dataclass
class Group:
    """How many root causes were right, for one project, model, label, agent or month."""

    value: str
    name: str
    right: int = 0
    partly: int = 0
    wrong: int = 0

    @property
    def answered(self) -> int:
        return self.right + self.partly + self.wrong


@dataclass
class Results:
    reports: int = 0  # investigations with a report
    right: int = 0
    partly: int = 0
    wrong: int = 0
    # Why the others have no answer.
    later: int = 0
    skipped: int = 0
    no_reply: int = 0  # asked, and the page was closed
    not_asked: int = 0
    months: list[Group] = field(default_factory=list)  # by the month of the report, oldest first
    months_before: bool = False  # there are answers for older reports than the chart shows
    by: dict[str, list[Group]] = field(default_factory=dict)


@dataclass
class Item:
    """An investigation with an answer: the last one, and the report version it is about."""

    investigation: Investigation
    report: Report
    answer: FeedbackAnswer


def _last_answer() -> Any:
    """The answer that counts for each investigation."""
    last = (
        select(FeedbackAnswer)
        .ext(distinct_on(FeedbackAnswer.investigation_id))
        .order_by(
            FeedbackAnswer.investigation_id, FeedbackAnswer.answered_at.desc(), FeedbackAnswer.id
        )
        .subquery()
    )
    return aliased(FeedbackAnswer, last)


def _with_reports(f: Filters, last: Any, *columns: Any) -> Select:
    """Every investigation with a report, its last answer if it has one, and the report version
    that counts: the one that answer is about, else the latest. Another run of an investigation
    is in it only with an answer, because LUMINA never asks about it."""
    counts = or_(
        Report.id == last.report_id,
        and_(last.id.is_(None), Report.version == Investigation.report_version),
    )
    query = (
        select(*columns)
        .select_from(Investigation)
        .join(Project, Project.id == Investigation.project_id)
        .outerjoin(last, last.investigation_id == Investigation.id)
        .join(Report, and_(Report.investigation_id == Investigation.id, counts))
        .where(
            Investigation.test_run.is_(False),
            Project.deleted_at.is_(None),
            or_(Investigation.run_stands.is_(True), last.id.is_not(None)),
        )
    )
    if f.project_id is not None:
        query = query.where(Investigation.project_id == f.project_id)
    if f.days:
        query = query.where(Report.created_at >= _now() - timedelta(days=f.days))
    return query


def results(db: Session, f: Filters) -> Results:
    last = _last_answer()
    asked_about = FeedbackQuestion.investigation_id == Investigation.id
    query = _with_reports(
        f,
        last,
        last.verdict,
        Report.created_at,
        FeedbackQuestion.times,
        FeedbackQuestion.reply,
        Project.name,
        *SPLITS.values(),
    ).outerjoin(FeedbackQuestion, asked_about)
    out = Results()
    months: dict[str, Counter[str]] = {}
    groups: dict[str, dict[str, Group]] = {split: {} for split in SPLITS}
    for verdict, made, times, reply, project_name, *values in db.execute(query):
        out.reports += 1
        if verdict is None:
            _count_open(out, times, reply)
            continue
        setattr(out, verdict, getattr(out, verdict) + 1)
        months.setdefault(f"{made.astimezone(UTC):%Y-%m}", Counter())[verdict] += 1
        for split, value in zip(SPLITS, values, strict=True):
            name = project_name if split == "project" else value
            group = groups[split].setdefault(value, Group(value, name))
            setattr(group, verdict, getattr(group, verdict) + 1)
    out.by = {
        "project": _most_first(groups["project"].values()),
        "model": _most_first(groups["model"].values()),
        "label": _in_order(groups["label"], LABELS),
        "agent": _in_order(groups["agent"], [a.value for a in AgentType]),
    }
    out.months = [
        Group(m, m, n["right"], n["partly"], n["wrong"])
        for m, n in ((m, months.get(m, Counter())) for m in _last_months(months))
    ]
    out.months_before = bool(months) and min(months) < out.months[0].value
    return out


def _count_open(out: Results, times: int | None, reply: str | None) -> None:
    if times is None:
        out.not_asked += 1
    elif reply == SKIP:
        out.skipped += 1
    elif reply == LATER:
        out.later += 1
    else:
        out.no_reply += 1


def _most_first(groups: Iterable[Group]) -> list[Group]:
    return sorted(groups, key=lambda g: (-g.answered, g.name.lower()))


def _in_order(groups: dict[str, Group], order: Iterable[str]) -> list[Group]:
    return [groups[value] for value in order if value in groups]


def _last_months(found: Iterable[str]) -> list[str]:
    """The last months with an answer, ``YYYY-MM``, and those between them."""
    known = sorted(found)
    if not known:
        return []
    year, month = map(int, known[-1].split("-"))
    out: list[str] = []
    while len(out) < MONTHS and (not out or out[0] > known[0]):
        out.insert(0, f"{year}-{month:02}")
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    return out


def answered(
    db: Session,
    f: Filters,
    verdicts: Iterable[str],
    split: str | None = None,
    value: str = "",
    limit: int = 50,
    offset: int = 0,
) -> list[Item]:
    """The investigations with one of these answers, the newest answer first. ``split`` and
    ``value`` keep one group of the results."""
    last = _last_answer()
    query = _with_reports(f, last, Investigation, Report, last).where(
        last.verdict.in_(list(verdicts))
    )
    if split is not None:
        if split not in SPLITS:
            raise Invalid("Choose project, model, label or agent.")
        query = query.where(SPLITS[split] == value)
    rows = db.execute(
        query.order_by(last.answered_at.desc(), Investigation.id).limit(limit).offset(offset)
    ).unique()
    return [Item(inv, report, ans) for inv, report, ans in rows]


def one(db: Session, project_id: uuid.UUID | None, investigation_id: uuid.UUID) -> Item:
    """An investigation with an answer, for someone who may see this project, or all."""
    last = _last_answer()
    query = _with_reports(Filters(project_id), last, Investigation, Report, last)
    row = db.execute(
        query.where(Investigation.id == investigation_id, last.id.is_not(None))
    ).first()
    if row is None:
        raise NotFound("Nobody has answered for this investigation.")
    return Item(*row)


def setup_versions(db: Session, report: Report) -> dict[str, Any]:
    """The agent setup the report was made with: ``{"global": 3, "project": 5}``."""
    turn = db.get(Turn, report.turn_id) if report.turn_id else None
    record = turn.config_versions if turn is not None else None
    return record if isinstance(record, dict) else {}
