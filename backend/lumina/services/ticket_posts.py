"""Post a report's summary to its Jira or RTC ticket, as a comment (docs/06, F-43).

Only a person does this, never the agent, and only where the LUMINA Admin switched it on for the
connection. LUMINA writes each comment once and never changes or deletes one: a newer report says
that it replaces the older one.
"""

import logging
import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from lumina import audit, links
from lumina.config import Settings
from lumina.errors import Conflict
from lumina.files import archives
from lumina.harness import turns
from lumina.models import (
    Investigation,
    InvestigationFile,
    Report,
    Ticket,
    TicketPost,
    Tracker,
    Turn,
)
from lumina.reports import render, template
from lumina.schemas import TicketCommentIn
from lumina.services import added_files, trackers
from lumina.services.people import Caller
from lumina.trackers.base import CommentUnsure, LoginRefused, TrackerError
from lumina.trackers.comments import FOOT, Block, Line, Span, spans, to_text

log = logging.getLogger("lumina.ticket_posts")

SENDING, POSTED, UNSURE = "sending", "posted", "unsure"
# Longer than the slowest server may take: a comment still "sending" after this was cut off by a
# restart, so nobody can say whether it arrived.
SENDING_TOO_LONG = timedelta(hours=1)
MAIN, NEXT_STEPS, ASK_FOR_LOGS = "main", "next_steps", "ask_for_logs"
# A comment is for reading in the ticket, and Jira takes 32,767 characters: the rest is in the
# report.
MAX_TEXT = 3_000
MAX_ITEM = 600
MAX_ITEMS = 12
# Of an archive, that many of the files that were taken out of it are named.
MAX_NAMES = 5
MAX_NAME = 160


@dataclass(frozen=True)
class Part:
    part: str
    block: Block


@dataclass(frozen=True)
class Draft:
    tracker: Tracker
    ticket: Ticket
    parts: list[Part]
    replaces: int | None
    posted: TicketPost | None


# --- May this report be posted? -------------------------------------------------------------


def _target(db: Session, inv: Investigation) -> tuple[Tracker, Ticket] | None:
    """The connection and the ticket that a comment would go to. None when nobody can post for
    this investigation."""
    tracker = inv.project.tracker
    if tracker is None or not tracker.post_summaries:
        return None
    return trackers.ticket_to_change(db, inv)


def _still_written(db: Session, report: Report) -> bool:
    """The agent may still replace the report of a turn that is running."""
    turn = db.get(Turn, report.turn_id) if report.turn_id else None
    return turn is not None and turn.status in turns.ACTIVE


def post_to(db: Session, inv: Investigation, reports: Sequence[Report]) -> dict[uuid.UUID, str]:
    """Report -> "Jira" or "RTC", for the one version that can be posted: the latest."""
    if not reports:
        return {}
    latest = max(reports, key=lambda r: r.version)
    if latest.version != inv.report_version or _still_written(db, latest):
        return {}
    target = _target(db, inv)
    return {latest.id: trackers.LABELS[target[0].tracker_type]} if target else {}


def posts_of(db: Session, report_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, TicketPost]:
    """The last comment for each report version."""
    ids = list(report_ids)
    if not ids:
        return {}
    rows = db.scalars(
        select(TicketPost).where(TicketPost.report_id.in_(ids)).order_by(TicketPost.created_at)
    )
    return {post.report_id: post for post in rows}


def state_of(post: TicketPost) -> str:
    if post.state == SENDING and post.created_at < datetime.now(UTC) - SENDING_TOO_LONG:
        return UNSURE
    return post.state


# --- What the comment says ------------------------------------------------------------------


def _clip(value: str, limit: int) -> str:
    value = re.sub(r"\n{3,}", "\n\n", value.strip())
    if len(value) <= limit:
        return value
    cut = value[: limit - 1]
    return (cut.rsplit(None, 1)[0] if " " in cut[limit // 2 :] else cut).rstrip() + "…"


def _paragraphs(value: str, limit: int = MAX_TEXT) -> list[Block]:
    parts = re.split(r"\n\s*\n", _clip(value, limit))
    return [Block("text", (spans(p.strip()),)) for p in parts if p.strip()]


def _items(values: Sequence[str]) -> Block:
    lines: list[Line] = [spans(" ".join(_clip(v, MAX_ITEM).split())) for v in values[:MAX_ITEMS]]
    if len(values) > MAX_ITEMS:
        lines.append((Span(f"{len(values) - MAX_ITEMS} more in the report"),))
    return Block("list", tuple(lines))


def _bold(value: str) -> Block:
    return Block("text", ((Span(value, bold=True),),))


def _head(report: Report) -> str:
    cause = render.CAUSE_TEXT.get(report.agent, "Root cause")
    if report.root_cause_label == "hypothesis":
        return f"Possible {cause.lower()} (Hypothesis, not proven yet)"
    return f"{cause} found ({template.LABEL_TEXT[report.root_cause_label]})"


def _names(files: Sequence[InvestigationFile]) -> Line:
    """What was taken from one attachment or upload, by the name that people know it by."""
    first = files[0]
    out = [_name(first.source_name)]
    if first.member:
        inside = [_name(f.member.replace(archives.SEPARATOR, "/")) for f in files[:MAX_NAMES]]
        out.append(Span(": "))
        for i, name in enumerate(inside):
            out += [Span(", "), name] if i else [name]
        if len(files) > MAX_NAMES:
            out.append(Span(f" and {len(files) - MAX_NAMES} more"))
    # As the agent heard it: somebody may have changed the mark since.
    good = sum(f.told_good_run for f in files)
    notes = []
    if good:
        notes.append("good run" if good == len(files) else f"{good} of them from a good run")
    if first.source == "upload":
        notes.append("uploaded in LUMINA")
    if notes:
        out.append(Span(f" ({'; '.join(notes)})"))
    return tuple(out)


def _name(value: str) -> Span:
    """A file name as it is: nothing in it is bold or a link."""
    return Span(_clip(" ".join(value.split()), MAX_NAME), code=True)


def _taken(files: Sequence[InvestigationFile], comments: int, graph: bool) -> list[Block]:
    """Which files the analysis is based on, so that people see what LUMINA didn't have.
    ``comments``: how many of the ticket's comments the agent read."""
    title = "Logs and files taken for this analysis"
    if not files:
        parts = ["the text of this ticket"]
        if comments:
            parts.append(f"{comments} of its comments")
        if graph:
            parts.append("the code")
        only = " and ".join(([", ".join(parts[:-1])] if parts[1:] else []) + parts[-1:])
        return [Block("text", ((Span(f"{title}:", bold=True), Span(f" none, only {only}.")),))]
    by_source: dict[tuple[str, uuid.UUID], list[InvestigationFile]] = {}
    for f in files:
        by_source.setdefault((f.source, f.source_id), []).append(f)
    groups = list(by_source.values())
    lines = [_names(g) for g in groups[:MAX_ITEMS]]
    if len(groups) > MAX_ITEMS:
        rest = sum(len(g) for g in groups[MAX_ITEMS:])
        lines.append((Span(f"{rest} more files, listed in the report"),))
    if comments:
        text = f"{comments} comments" if comments > 1 else "1 comment"
        lines.append((Span(f"{text} of this ticket"),))
    return [_bold(title), Block("list", tuple(lines))]


def _parts(
    report: Report,
    files: Sequence[InvestigationFile],
    comments: int,
    missing: Sequence[str],
    replaces: int | None,
    link: str,
    by: str,
    run: int | None = None,
    other_runs: Sequence[int] = (),
) -> list[Part]:
    """``run``: which one it is, when the investigation was run again. ``other_runs``: those whose
    summary is in the ticket too. LUMINA doesn't say which one is right."""
    content: dict[str, Any] = report.content
    main = [_bold(_head(report))]
    if replaces:
        text = f"This replaces the summary of report v{replaces}."
        main.append(Block("text", ((Span(text),),)))
    if other_runs:
        numbers = " and ".join(f"run {n}" for n in other_runs)
        text = (
            f"LUMINA investigated this ticket more than once. This is run {run}. Another comment "
            f"has the summary of {numbers}."
        )
        main.append(Block("text", ((Span(text),),)))
    main += _paragraphs(report.root_cause)
    main += _paragraphs(report.summary)
    confirm = str(content["root_cause"].get("how_to_confirm") or "").strip()
    hypothesis = report.root_cause_label == "hypothesis"
    if hypothesis and confirm:
        first, *more = _paragraphs(confirm)
        lead = Span("How to confirm it:", bold=True)
        main += [Block("text", ((lead, Span(" "), *first.lines[0]),)), *more]
    parts = [Part(MAIN, b) for b in main]

    steps = [str(s["action"]) for s in content.get("next_steps") or []]
    if steps:
        parts += [Part(NEXT_STEPS, _bold("Next steps")), Part(NEXT_STEPS, _items(steps))]
    if hypothesis and missing:
        ask = _bold("Please add to this ticket, if you have it")
        parts += [Part(ASK_FOR_LOGS, ask), Part(ASK_FOR_LOGS, _items(missing))]

    parts += [Part(MAIN, b) for b in _taken(files, comments, bool(report.graph_label))]

    which = f"run {run} with {report.model_name}, " if run else ""
    more_line = (
        Span("Open the full report", href=link),
        Span(f" (LUMINA, {which}report v{report.version})"),
    )
    foot = Span(f"{by} posted this from LUMINA. {FOOT}")
    return [*parts, Part(MAIN, Block("text", (more_line,))), Part(MAIN, Block("text", ((foot,),)))]


def _replaces(db: Session, report: Report, key: str) -> int | None:
    """The newest earlier version whose summary is in the ticket."""
    return db.scalar(
        select(Report.version)
        .join(TicketPost, TicketPost.report_id == Report.id)
        .where(
            Report.investigation_id == report.investigation_id,
            Report.version < report.version,
            TicketPost.ticket_key == key,
            TicketPost.state == POSTED,
        )
        .order_by(Report.version.desc())
        .limit(1)
    )


def _other_runs(db: Session, inv: Investigation, key: str) -> list[int]:
    """The other runs of the investigation whose summary is in the ticket."""
    if inv.run_group_id is None:
        return []
    return list(
        db.scalars(
            select(Investigation.run_number)
            .join(Report, Report.investigation_id == Investigation.id)
            .join(TicketPost, TicketPost.report_id == Report.id)
            .where(
                Investigation.run_group_id == inv.run_group_id,
                Investigation.id != inv.id,
                TicketPost.ticket_key == key,
                TicketPost.state == POSTED,
            )
            .distinct()
            .order_by(Investigation.run_number)
        )
    )


def draft(
    db: Session,
    settings: Settings,
    inv: Investigation,
    report: Report,
    by: Caller,
    headers: Mapping[str, str],
) -> Draft:
    """The comment as it would be posted now, in parts that the person can leave out."""
    target = _target(db, inv)
    if target is None:
        raise Conflict(
            "This report can't be posted to a ticket. It needs a Jira or RTC ticket, a project "
            "that isn't locked, and the switch for it in LUMINA Admin."
        )
    if report.version != inv.report_version:
        raise Conflict(f"There is a newer report, v{inv.report_version}. Post that one.")
    if _still_written(db, report):
        raise Conflict("The agent is still working on this report. Post it when the turn is over.")
    tracker, ticket = target
    replaces = _replaces(db, report, ticket.key)
    missing = [m.missing for m in added_files.missing(db, inv) if not m.files]
    link = links.report(links.base_url(settings, headers), inv.id, report.version)
    return Draft(
        tracker=tracker,
        ticket=ticket,
        parts=_parts(
            report,
            added_files.of_turn(db, inv.id, report.turn_number),
            len(inv.comment_ids or []),
            missing,
            replaces,
            link,
            by.name,
            run=inv.run_number if inv.run_group_id else None,
            other_runs=_other_runs(db, inv, ticket.key),
        ),
        replaces=replaces,
        posted=posts_of(db, [report.id]).get(report.id),
    )


# --- Posting --------------------------------------------------------------------------------


def post(
    db: Session,
    settings: Settings,
    inv: Investigation,
    report: Report,
    by: Caller,
    body: TicketCommentIn,
    headers: Mapping[str, str],
) -> TicketPost:
    """Write the comment. Its state is ``unsure`` when no clear answer came back."""
    # One at a time per report, so that two people don't post it at the same moment.
    db.execute(select(Report.id).where(Report.id == report.id).with_for_update())
    made = draft(db, settings, inv, report, by, headers)
    name = trackers.LABELS[made.tracker.tracker_type]
    if made.posted is not None:
        state, who = state_of(made.posted), made.posted.posted_by
        if state == SENDING:
            raise Conflict(f"{who} is posting it right now.")
        if not body.again:
            raise Conflict(
                f"{who} has posted this report to {name} already."
                if state == POSTED
                else f"{who} has tried to post this report, and {name} gave no clear answer. Look "
                "in the ticket before you post it again."
            )
    left_out = {
        NEXT_STEPS: not body.next_steps,
        ASK_FOR_LOGS: not body.ask_for_logs,
    }
    blocks = [p.block for p in made.parts if not left_out.get(p.part)]
    if body.note:
        blocks.insert(0, Block("text", ((Span(f"{by.name}: {body.note}"),),)))
    adapter = trackers.adapter_for(settings, inv.project)
    row = TicketPost(
        report_id=report.id,
        tracker_type=made.tracker.tracker_type,
        ticket_key=made.ticket.key,
        state=SENDING,
        text=to_text(blocks),
        url=made.ticket.url,
        posted_by=by.name,
        posted_by_id=by.person_id,
    )
    key, where = made.ticket.key, f"report v{report.version} of {inv.id} to {name}"
    db.add(row)
    db.commit()  # others see it, and no transaction stays open while the server answers
    try:
        comment = adapter.add_comment(key, blocks)
    except CommentUnsure as exc:
        log.warning("No clear answer to the comment for %s: %s", where, exc)
        row.state = UNSURE
    except TrackerError as exc:
        log.warning("Could not post %s: %s", where, exc)
        db.delete(row)
        db.commit()
        if isinstance(exc, LoginRefused):
            trackers.login_refused(db, inv.project_id, exc)
        raise trackers.TrackerUnavailable(str(exc)) from exc
    except Exception:
        # A fault of LUMINA's own, perhaps after the comment went out.
        row.state = UNSURE
        db.commit()
        raise
    else:
        row.state, row.comment_id, row.url = POSTED, comment.id[:64], comment.url
        trackers.login_worked(db, inv.project)
    finally:
        adapter.close()
    audit.record(
        db,
        actor=by.name,
        actor_role="user",
        action="report.posted",
        entity="investigation",
        entity_id=str(inv.id),
        summary=f"Posted the summary of report v{report.version} to {name} ticket {key}"
        + ("" if row.state == POSTED else f" ({name} gave no clear answer)"),
        after={"ticket": key, "comment": row.comment_id, "state": row.state},
    )
    db.commit()
    return row
