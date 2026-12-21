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
from lumina.harness import trace, turns
from lumina.models import (
    Investigation,
    InvestigationFile,
    Report,
    ReportView,
    Ticket,
    Turn,
)
from lumina.reports import render, template
from lumina.reports.checks import Checked

REVIEW_LABELS = set(template.LABEL_TEXT)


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
        report.template_id = template.TEMPLATE_ID
        report.template_version = template.TEMPLATE_VERSION
        report.content = checked.content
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
        files = db.scalars(
            select(InvestigationFile)
            .where(InvestigationFile.investigation_id == inv.id)
            .order_by(InvestigationFile.position)
        )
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
                }
                for f in files
            ],
            graph_label=graph_label,
            setup_label=setup_label(turn.config_versions),
        )
        page = render.render(checked.content, checked.excerpts, meta)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".html.tmp")
        tmp.write_text(page, encoding="utf-8")
        tmp.replace(path)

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
            },
        )
        db.commit()
        db.refresh(report)
        db.expunge(report)
    trace.notify()
    return report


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


def record_view(db: Session, report: Report, viewer: str, kind: str) -> None:
    db.add(ReportView(report_id=report.id, viewer=viewer, kind=kind))
    db.commit()


def labelled_items(report: Report) -> dict[str, tuple[str, str]]:
    """What an engineer can relabel: item id -> (title, label)."""
    items = {"root_cause": ("Root cause", report.content["root_cause"]["label"])}
    for f in report.content.get("findings", []):
        items[f"finding:{f['id']}"] = (f"Finding {f['id']}: {f['title']}", f["label"])
    return items


def review(
    db: Session,
    inv: Investigation,
    report: Report,
    by: str,
    changes: list[dict[str, Any]],
    comment: str,
    model_id: uuid.UUID | None = None,
) -> Turn:
    """An engineer's review of a report version goes to the agent as the next turn."""
    items = labelled_items(report)
    lines = []
    for change in changes:
        item, new = change["item"], change["label"]
        if item not in items:
            raise Invalid(f"Report v{report.version} has no {item!r}.")
        if new not in REVIEW_LABELS:
            raise Invalid(f"{new!r} is not a label.")
        title, old = items[item]
        if new == old:
            continue
        lines.append(
            f"- {title}: {template.LABEL_TEXT[old]} -> {template.LABEL_TEXT[new]}"
            + (f" ({change['why'].strip()})" if change.get("why", "").strip() else "")
        )
    comment = comment.strip()
    if not lines and not comment:
        raise Invalid("Change a label or write a comment first.")
    text = [f"Review of report v{report.version}:"]
    if lines:
        text += ["", "Labels I changed:", *lines]
    if comment:
        text += ["", comment]
    text += [
        "",
        "Check these against the evidence (cite me as 'engineer: ...' where my review is the "
        "evidence), update the report and submit the next version.",
    ]
    return turns.post_message(db, inv, by, "\n".join(text), model_id)
