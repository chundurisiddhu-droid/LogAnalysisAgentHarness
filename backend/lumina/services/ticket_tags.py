"""The tag on Jira and RTC tickets whose analysis is done (docs/06, F-47).

Each project has its own tag, set in LUMINA Admin, or none. Either LUMINA adds it by itself when a
report is ready, or a person presses *Add tag*. Both look at the ticket first: when the tag is there
already, for example from report v1, nothing is written. A ticket gets no tag from an analysis that
someone stopped or cancelled, or that failed. LUMINA never takes a tag away.
"""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from lumina import audit, jobs
from lumina.config import Settings
from lumina.errors import Conflict, LuminaError
from lumina.harness import redirects, turns
from lumina.models import (
    Investigation,
    Report,
    Ticket,
    TicketTag,
    Tracker,
    Turn,
    TurnKind,
    TurnStatus,
)
from lumina.services import projects, trackers
from lumina.services.people import Caller
from lumina.trackers.base import LoginRefused, TrackerError

log = logging.getLogger("lumina.ticket_tags")

OPEN, ADDING, ADDED, THERE, FAILED, STOPPED = (
    "open",
    "adding",
    "added",
    "there",
    "failed",
    "stopped",
)
DONE = (ADDED, THERE)
JOB = "ticket_tag"
# LUMINA was stopped too often while it tried: nothing is on its way any more.
ADDING_TOO_LONG = timedelta(hours=1)
CUT_OFF = "LUMINA was stopped before it could add it."


@dataclass(frozen=True)
class Shown:
    """What people see of the tag at a report."""

    state: str  # as in schemas.TicketTagOut
    tracker_type: str
    ticket_key: str
    tag: str
    url: str = ""
    by: str = ""
    at: datetime | None = None
    error: str = ""


@dataclass(frozen=True)
class End:
    """How the analysis behind a report ended."""

    turn: Turn | None  # the turn that brought it to its end
    stopped_by: str = ""


# --- Is the analysis done? ------------------------------------------------------------------


def _end(db: Session, report: Report) -> End | None:
    """None: it isn't done. The agent works on it, or its turn failed or was cancelled. After *Try
    again* another turn brings the same analysis to its end."""
    if report.turn_id is None:
        return End(None)
    seen = []
    for turn in db.scalars(
        select(Turn)
        .where(Turn.investigation_id == report.investigation_id, Turn.number >= report.turn_number)
        .order_by(Turn.number)
    ):
        if seen and turn.kind != TurnKind.retry:
            return None
        seen.append(turn)
        if turn.status in turns.ACTIVE:
            return None
        if turn.status == TurnStatus.done:
            stopped = (redirects.stopped_by(db, t.id) for t in seen)
            return End(turn, next((by for by in stopped if by), ""))
    return None


def _target(db: Session, inv: Investigation) -> tuple[Tracker, Ticket, str] | None:
    """Where the tag would go, and the tag. None when this ticket gets none."""
    tag = inv.project.ticket_tag
    found = trackers.ticket_to_change(db, inv) if tag else None
    return (*found, tag) if found else None


# --- What people see ------------------------------------------------------------------------


def shown(db: Session, inv: Investigation, reports: Sequence[Report]) -> dict[uuid.UUID, Shown]:
    """Report -> what to say about the tag there. Only the latest report has a button."""
    if not reports:
        return {}
    versions = {
        r.id: r.version for r in db.scalars(select(Report).where(Report.investigation_id == inv.id))
    }
    rows = {
        row.report_id: row
        for row in db.scalars(
            select(TicketTag)
            .where(TicketTag.report_id.in_(versions))
            .execution_options(populate_existing=True)
        )
    }
    out = {r.id: _of_row(rows[r.id]) for r in reports if r.id in rows and rows[r.id].state in DONE}
    latest = max(reports, key=lambda r: r.version)
    if latest.id in out or latest.version != inv.report_version:
        return out
    target = _target(db, inv)
    if target is None:
        return out
    tracker, ticket, tag = target
    row = rows.get(latest.id)
    if row is not None and row.state == ADDING and row.at > datetime.now(UTC) - ADDING_TOO_LONG:
        return {**out, latest.id: _of_row(row)}
    # An earlier version put the same tag on the ticket: it is there, whoever asks.
    before = [
        r
        for i, r in rows.items()
        if i != latest.id and r.state in DONE and (r.ticket_key, r.tag) == (ticket.key, tag)
    ]
    end = _end(db, latest)
    if row is None and before:
        return {**out, latest.id: _of_row(max(before, key=lambda r: versions[r.report_id]))}
    if end is None:
        return out
    if end.stopped_by:
        now = Shown(STOPPED, tracker.tracker_type, ticket.key, tag, by=end.stopped_by)
    elif row is not None:
        now = _of_row(row, FAILED, row.error or CUT_OFF)
    else:
        now = Shown(OPEN, tracker.tracker_type, ticket.key, tag, ticket.url)
    return {**out, latest.id: now}


def _of_row(row: TicketTag, state: str = "", error: str = "") -> Shown:
    return Shown(
        state or row.state,
        row.tracker_type,
        row.ticket_key,
        row.tag,
        row.url,
        row.added_by,
        row.at,
        error,
    )


# --- Adding it ------------------------------------------------------------------------------


def _save(db: Session, report: Report, **values: Any) -> None:
    """What came of it. Somebody else may have been faster by a moment: then the tag is there, and
    who added it stays as it is."""
    values = {"error": "", "added_by": "", "added_by_id": None, "at": datetime.now(UTC), **values}
    row = insert(TicketTag).values(report_id=report.id, **values)
    same = and_(
        TicketTag.state.in_(DONE),
        TicketTag.tag == row.excluded.tag,
        TicketTag.ticket_key == row.excluded.ticket_key,
    )
    db.execute(
        row.on_conflict_do_update(
            index_elements=[TicketTag.report_id],
            set_=values,
            where=or_(row.excluded.state == ADDED, ~same),
        )
    )
    db.commit()


def add(
    db: Session, settings: Settings, inv: Investigation, report: Report, by: Caller | None
) -> str:
    """Look at the ticket and add the tag if it isn't there. ``by`` None: LUMINA does it by itself.
    Returns the state, which people see at the report: *added*, *there* or *failed*."""
    target = _target(db, inv)
    if target is None:
        raise Conflict(
            "This ticket gets no tag. It needs a Jira or RTC ticket, a project that isn't locked, "
            "and a tag for the project in LUMINA Admin."
        )
    if report.version != inv.report_version:
        raise Conflict(f"There is a newer report, v{inv.report_version}. Add the tag there.")
    end = _end(db, report)
    if end is None:
        raise Conflict("The analysis isn't done: the agent is still working on it, or it failed.")
    if end.stopped_by:
        raise Conflict(f"No tag: {end.stopped_by} stopped this analysis before it was done.")
    tracker, ticket, tag = target
    name = trackers.LABELS[tracker.tracker_type]
    what = {
        "tracker_type": tracker.tracker_type,
        "ticket_key": ticket.key,
        "tag": tag,
        "url": ticket.url,
    }
    who = {"added_by": by.name, "added_by_id": by.person_id} if by else {}
    adapter = None
    db.commit()  # no transaction stays open while the server answers
    try:
        adapter = trackers.adapter_for(settings, inv.project)
        new = adapter.add_tag(ticket.key, tag)
    except (TrackerError, LuminaError) as exc:
        log.warning("Could not add the tag of report v%s to %s: %s", report.version, name, exc)
        _save(db, report, **what, state=FAILED, error=str(exc))
        if isinstance(exc, LoginRefused):
            trackers.login_refused(db, inv.project_id, exc)
        return FAILED
    finally:
        if adapter is not None:
            adapter.close()
    trackers.login_worked(db, inv.project)
    _save(db, report, **what, **who, state=ADDED if new else THERE)
    if new:
        audit.record(
            db,
            actor=by.name if by else "LUMINA",
            actor_role="user" if by else "system",
            action="ticket.tagged",
            entity="investigation",
            entity_id=str(inv.id),
            summary=f"Added the tag {tag} to {name} ticket {ticket.key} (report v{report.version})",
            after={"ticket": ticket.key, "tag": tag},
        )
        db.commit()
    return ADDED if new else THERE


# --- By itself ------------------------------------------------------------------------------


def turn_done(db: Session, inv: Investigation, turn: Turn) -> bool:
    """A turn ended well. If it brought the analysis behind the latest report to its end, and the
    project wants the tag at once, a job adds it. The caller commits, and wakes the jobs if there
    is one."""
    if not inv.project.auto_tag:
        return False
    target = _target(db, inv)
    report = db.scalar(
        select(Report).where(
            Report.investigation_id == inv.id, Report.version == inv.report_version
        )
    )
    if target is None or report is None or db.get(TicketTag, report.id) is not None:
        return False
    end = _end(db, report)
    if end is None or end.stopped_by or end.turn is None or end.turn.id != turn.id:
        return False
    tracker, ticket, tag = target
    db.add(
        TicketTag(
            report_id=report.id,
            tracker_type=tracker.tracker_type,
            ticket_key=ticket.key,
            tag=tag,
            state=ADDING,
            url=ticket.url,
        )
    )
    jobs.enqueue(db, JOB, {"investigation_id": str(inv.id), "report_id": str(report.id)})
    return True


def _failed(ctx: jobs.JobContext, payload: dict[str, Any], message: str) -> None:
    """A fault of LUMINA's own."""
    with ctx.sessions() as db:
        row = db.get(TicketTag, uuid.UUID(payload["report_id"]))
        if row is not None and row.state == ADDING:
            row.state, row.error = FAILED, message
            db.commit()


@jobs.handler(JOB, on_failure=_failed)
def _add(ctx: jobs.JobContext, payload: dict[str, Any]) -> None:
    with ctx.sessions() as db:
        row = db.get(TicketTag, uuid.UUID(payload["report_id"]))
        if row is None or row.state != ADDING:  # deleted meanwhile, or a person was faster
            return
        report = db.get_one(Report, row.report_id)
        inv = db.get_one(Investigation, report.investigation_id)
        try:
            add(db, ctx.settings, inv, report, None)
        except Conflict:
            # The project was locked, its tag taken away, or there is a newer report by now.
            db.delete(row)
            db.commit()


# --- LUMINA Admin ---------------------------------------------------------------------------


def check(db: Session, settings: Settings, project_id: uuid.UUID) -> tuple[bool, str]:
    """May the service account add the project's tag? As far as the server says it in advance."""
    project = projects.get_project(db, project_id)
    if not project.ticket_tag:
        return True, "LUMINA adds no tag to the tickets of this project."
    try:
        adapter = trackers.adapter_for(settings, project)
        try:
            return True, adapter.tag_check(sorted(project.ticket_prefixes or []))
        finally:
            adapter.close()
    except (LuminaError, TrackerError) as exc:
        return False, str(exc)
