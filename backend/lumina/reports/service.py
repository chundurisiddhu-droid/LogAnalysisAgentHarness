"""Report versions: making one from a checked draft, reading them, views and reviews.

A turn makes at most one version: if the agent submits again in the same turn, that
turn's version is replaced (same number). Versions of earlier turns never change.
"""

import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from lumina import __version__
from lumina.errors import Invalid, NotFound
from lumina.fta import export
from lumina.harness import redirects, trace, turns
from lumina.models import (
    Investigation,
    Report,
    ReportView,
    Ticket,
    Turn,
)
from lumina.reports import render, template
from lumina.reports.checks import Checked
from lumina.services import added_files, report_layouts
from lumina.services.people import Caller

REVIEW_LABELS = set(template.LABEL_TEXT)
EVENT_LABELS = {*REVIEW_LABELS, "no_data"}


def setup_label(record: Any) -> str:
    from lumina.agentsetup.service import label  # noqa: PLC0415

    return label(record) if isinstance(record, dict) else ""


def html_file(root: Path, version: int) -> Path:
    return root / "reports" / f"v{version}.html"


def make_version(
    sessions: sessionmaker[Session],
    root: Path,
    investigation_id: uuid.UUID,
    turn_id: int,
    checked: Checked,
    graph_version_id: uuid.UUID | None = None,
    graph_label: str = "",
) -> Report:
    """Turn a checked draft into the turn's report version, render it, record it."""
    with sessions() as db:
        inv = db.scalar(
            select(Investigation)
            .where(Investigation.id == investigation_id)
            .with_for_update(of=Investigation)
        )
        turn = db.get(Turn, turn_id)
        if inv is None or turn is None:
            raise NotFound("The investigation is gone.")
        report = db.scalar(
            select(Report).where(Report.investigation_id == inv.id, Report.turn_id == turn_id)
        )
        replaced = report is not None
        content = _with_stop(db, inv, checked.content)
        if report is None:
            last = db.scalar(
                select(func.max(Report.version)).where(Report.investigation_id == inv.id)
            )
            report = Report(investigation_id=inv.id, version=(last or 0) + 1)
            db.add(report)
        rc = checked.content["root_cause"]
        report.turn_id = turn_id
        report.turn_number = turn.number
        report.requested_by = turn.requested_by
        report.agent = inv.agent
        report.model_name = turn.model_name
        report.template_id = checked.template_id
        report.template_version = checked.template_version
        report.content = content
        report.excerpts = checked.excerpts
        report.root_cause_label = rc["label"]
        report.root_cause = rc["statement"]
        report.summary = checked.content["summary"]
        report.graph_version_id = graph_version_id
        report.graph_label = graph_label
        path = html_file(root, report.version)
        report.html_path = str(path.relative_to(root))
        db.flush()

        ticket = db.get(Ticket, inv.ticket_id) if inv.ticket_id else None
        # Files for a later turn may be waiting already; this report didn't see them.
        files = added_files.of_turn(db, inv.id, turn.number)
        meta = render.Meta(
            project_key=inv.project.key,
            project_name=inv.project.name,
            ticket_key=inv.ticket_key,
            ticket_url=ticket.url if ticket else None,
            title=inv.title,
            started_by=inv.started_by,
            started_at=inv.created_at,
            version=report.version,
            created_at=report.created_at or db.scalar(select(func.now())),
            agent=inv.agent,
            model_name=turn.model_name,
            turn_number=turn.number,
            requested_by=turn.requested_by,
            lumina_version=__version__,
            cost=float(inv.cost or 0),
            cost_missing=inv.cost_missing,
            input_tokens=inv.input_tokens,
            output_tokens=inv.output_tokens,
            inputs=[
                {
                    "path": f"/inputs/{f.input_path}",
                    "size": f.size,
                    "from": f.source_name,
                    "sha256": f.sha256,
                    "good_run": f.good_run,
                }
                for f in files
            ],
            graph_label=graph_label,
            setup_label=setup_label(turn.config_versions),
            template_id=checked.template_id,
            template_version=checked.template_version,
            analysis_id=export.analysis_id(
                inv.ticket_key or inv.project.key, inv.id, report.version
            ),
            graph_id=str(graph_version_id or ""),
        )
        drawn = report_layouts.draw(db, content, checked.excerpts, meta)
        report.layout_id = drawn.layout_id
        report.layout_label = drawn.label
        report.scripts = drawn.scripts
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".html.tmp")
        tmp.write_text(drawn.page, encoding="utf-8")
        tmp.replace(path)

        if drawn.problem:
            trace.add(db, inv.id, turn_id, "status", {"text": drawn.problem})
        latest = db.scalar(
            select(func.max(Report.version)).where(Report.investigation_id == inv.id)
        )
        if report.version == latest:
            inv.report_version = report.version
            inv.root_cause_label = report.root_cause_label
            inv.root_cause = report.root_cause
        trace.add(
            db,
            inv.id,
            turn_id,
            "report",
            {
                "version": report.version,
                "label": report.root_cause_label,
                "root_cause": render_short(report.root_cause),
                "summary": render_short(report.summary, 600),
                "replaced": replaced,
                **_not_checked(content),
            },
        )
        db.commit()
        db.refresh(report)
        db.expunge(report)
    trace.notify()
    return report


def _with_stop(db: Session, inv: Investigation, content: dict[str, Any]) -> dict[str, Any]:
    """The gaps that are there because someone stopped the search say who. The others are plain
    gaps: something the investigation doesn't have."""
    gaps = []
    by = ""
    for gap in content.get("gaps") or []:
        gap = dict(gap)
        if gap.pop("not_checked", False):
            by = by or redirects.last_stopped_by(db, inv.id)
            if by:
                gap["stopped_by"] = by
        if not gap.get("good_run"):
            gap.pop("good_run", None)
        gaps.append(gap)
    return {**content, "gaps": gaps} if gaps else content


def _not_checked(content: dict[str, Any]) -> dict[str, Any]:
    """For the report's card in the conversation: what a stop left out."""
    gaps = [g for g in content.get("gaps") or [] if g.get("stopped_by")]
    if not gaps:
        return {}
    return {
        "stopped_by": gaps[0]["stopped_by"],
        "not_checked": [render_short(g["missing"]) for g in gaps],
    }


def render_short(value: str, limit: int = 300) -> str:
    value = " ".join(value.split())
    return value if len(value) <= limit else value[: limit - 1] + "…"


def list_reports(db: Session, inv: Investigation) -> list[Report]:
    return list(
        db.scalars(select(Report).where(Report.investigation_id == inv.id).order_by(Report.version))
    )


def get_report(db: Session, inv: Investigation, version: int) -> Report:
    """Version ``n``, or the latest one for 0."""
    query = select(Report).where(Report.investigation_id == inv.id)
    if version:
        query = query.where(Report.version == version)
    else:
        query = query.order_by(Report.version.desc()).limit(1)
    report = db.scalar(query)
    if report is None:
        raise NotFound(
            "This investigation has no report yet."
            if not version
            else f"Report v{version} doesn't exist."
        )
    return report


def views_of(db: Session, report: Report, limit: int = 200) -> list[ReportView]:
    return list(
        db.scalars(
            select(ReportView)
            .where(ReportView.report_id == report.id)
            .order_by(ReportView.id.desc())
            .limit(limit)
        )
    )


def view_counts(db: Session, report_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not report_ids:
        return {}
    rows = db.execute(
        select(ReportView.report_id, func.count())
        .where(ReportView.report_id.in_(report_ids))
        .group_by(ReportView.report_id)
    )
    return {r[0]: r[1] for r in rows}


def record_view(db: Session, report: Report, viewer: Caller, kind: str) -> None:
    db.add(
        ReportView(report_id=report.id, viewer=viewer.name, viewer_id=viewer.person_id, kind=kind)
    )
    db.commit()


def labelled_items(report: Report) -> dict[str, tuple[str, str]]:
    """What an engineer can relabel: item id -> (title, label)."""
    cause = render.CAUSE_TEXT.get(report.agent, "Root cause")
    items = {"root_cause": (cause, report.content["root_cause"]["label"])}
    for f in report.content.get("findings", []):
        items[f"finding:{f['id']}"] = (f"Finding {f['id']}: {f['title']}", f["label"])
    for a in report.content.get("alternatives") or []:
        title = render_short(a["hypothesis"], 160)
        items[f"alternative:{a['id']}"] = (f"Alternative {a['id']}: {title}", a["label"])
    tree = (report.content.get("fault_tree") or {}).get("tree") or {}
    for eid, e in (tree.get("events") or {}).items():
        items[f"event:{eid}"] = (f"Event {eid}: {e.get('title', '')}", e.get("label", "open"))
    return items


def _record_dispositions(
    root: Path | None, report: Report, by: str, dispositions: dict[str, dict[str, Any]]
) -> None:
    """Keep engineers' dispositions of events in the fault tree, for the next report and
    the team-format download."""
    if root is None or not dispositions:
        return
    from lumina.fta import tree as ft  # noqa: PLC0415

    with ft.lock_for(root):
        tree = ft.load(root)
        for eid, d in dispositions.items():
            if eid in tree.events:
                tree.reviews[eid] = ft.EngineerReview(
                    disposition=d.get("disposition"),
                    notes=(d.get("notes") or "").strip()[:2_000],
                    by=by,
                    report=report.version,
                )
        ft.save(root, tree)


def review(
    db: Session,
    inv: Investigation,
    report: Report,
    by: Caller,
    changes: list[dict[str, Any]],
    comment: str,
    model_id: uuid.UUID | None = None,
    root: Path | None = None,
    channel: str = "ui",
) -> Turn:
    """An engineer's review of a report version goes to the agent as the next turn."""
    from lumina.fta.tree import DISPOSITION_TEXT  # noqa: PLC0415

    items = labelled_items(report)
    lines = []
    event_lines = []
    dispositions: dict[str, dict[str, Any]] = {}
    for change in changes:
        item, new = change["item"], change["label"]
        if item not in items:
            raise Invalid(f"Report v{report.version} has no {item!r}.")
        is_event = item.startswith("event:")
        if new not in (EVENT_LABELS if is_event else REVIEW_LABELS):
            raise Invalid(f"{new!r} is not a label.")
        title, old = items[item]
        why = (change.get("why") or "").strip()
        disposition = change.get("disposition") or None
        notes = (change.get("notes") or "").strip()
        if not is_event and (disposition or notes):
            raise Invalid("A disposition and notes are for fault-tree events only.")
        if new == old and not disposition and not notes:
            continue
        text = (
            f"- {title}: {_label_text(old)} -> {_label_text(new)}"
            if new != old
            else f"- {title}: {_label_text(old)} (label kept)"
        )
        if why:
            text += f" ({why})"
        if disposition:
            text += f". Disposition: {DISPOSITION_TEXT.get(disposition, disposition)}"
        if notes:
            text += f". Notes: {notes}"
        if is_event:
            event_lines.append(text)
            if disposition or notes:
                dispositions[item.split(":", 1)[1]] = {"disposition": disposition, "notes": notes}
        else:
            lines.append(text)
    comment = comment.strip()
    if not lines and not event_lines and not comment:
        raise Invalid("Change a label or write a comment first.")
    text = [f"Review of report v{report.version}:"]
    if lines:
        text += ["", "Labels I changed:", *lines]
    if event_lines:
        text += ["", "Fault-tree events I reviewed:", *event_lines]
    if comment:
        text += ["", comment]
    text += [
        "",
        "Check these against the evidence (cite me as 'engineer: ...' where my review is the "
        "evidence), update the report and submit the next version.",
    ]
    turn = turns.post_message(db, inv, by, "\n".join(text), model_id, channel)
    _record_dispositions(root, report, by.name, dispositions)
    return turn


def _label_text(label: str) -> str:
    from lumina.fta.tree import LABEL_TEXT  # noqa: PLC0415

    return template.LABEL_TEXT.get(label) or LABEL_TEXT.get(label, label)
