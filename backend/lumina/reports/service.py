"""Report versions: making one from a checked draft, reading them, views and reviews.

A turn makes at most one version: if the agent submits again in the same turn, that
turn's version is replaced (same number). Versions of earlier turns never change.
"""

import uuid
from dataclasses import dataclass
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
    ModelCall,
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
REVIEW_START = "Review of report v"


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

        meta = _meta(db, inv, report, turn, Usage.so_far(inv))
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


@dataclass(frozen=True)
class Usage:
    """Tokens and cost of an investigation up to some point."""

    cost: float
    cost_missing: bool
    input_tokens: int
    output_tokens: int

    @staticmethod
    def so_far(inv: Investigation) -> "Usage":
        cost = float(inv.cost or 0)
        return Usage(cost, inv.cost_missing, inv.input_tokens, inv.output_tokens)


def usage_until(db: Session, inv: Investigation, turn_number: int) -> Usage:
    """What the turns up to this one took."""
    row = db.execute(
        select(
            func.coalesce(func.sum(ModelCall.cost), 0),
            func.count().filter(ModelCall.cost.is_(None)),
            func.coalesce(func.sum(ModelCall.input_tokens), 0),
            func.coalesce(func.sum(ModelCall.output_tokens), 0),
        )
        .join(Turn, Turn.id == ModelCall.turn_id)
        .where(ModelCall.investigation_id == inv.id, Turn.number <= turn_number)
    ).one()
    return Usage(float(row[0]), row[1] > 0, int(row[2]), int(row[3]))


def _meta(
    db: Session, inv: Investigation, report: Report, turn: Turn | None, usage: Usage
) -> render.Meta:
    """What the layouts show about a report, beside its sections."""
    ticket = db.get(Ticket, inv.ticket_id) if inv.ticket_id else None
    # Files for a later turn may be waiting already; this report didn't see them.
    files = added_files.of_turn(db, inv.id, report.turn_number)
    return render.Meta(
        project_key=inv.project.key,
        project_name=inv.project.name,
        ticket_key=inv.ticket_key,
        ticket_url=ticket.url if ticket else None,
        title=inv.title,
        started_by=inv.started_by,
        started_at=inv.created_at,
        version=report.version,
        created_at=report.created_at,
        agent=report.agent,
        model_name=report.model_name,
        turn_number=report.turn_number,
        requested_by=report.requested_by,
        lumina_version=__version__,
        cost=usage.cost,
        cost_missing=usage.cost_missing,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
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
        graph_label=report.graph_label,
        setup_label=setup_label(turn.config_versions) if turn else "",
        template_id=report.template_id,
        template_version=report.template_version,
        analysis_id=export.analysis_id(inv.ticket_key or inv.project.key, inv.id, report.version),
        graph_id=str(report.graph_version_id or ""),
    )


def own_layout(db: Session, root: Path, inv: Investigation, report: Report) -> str:
    """The report in LUMINA's own layout, whatever template it was made with: that one fits half a
    window, for two reports side by side."""
    path = root / report.html_path
    if report.layout_id is None and not report.layout_label and path.is_file():
        return path.read_text(encoding="utf-8")
    turn = db.get(Turn, report.turn_id) if report.turn_id else None
    meta = _meta(db, inv, report, turn, usage_until(db, inv, report.turn_number))
    return render.render(report.content, report.excerpts, meta)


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
        for flag in ("good_run", "left_out"):
            if not gap.get(flag):
                gap.pop(flag, None)
        gaps.append(gap)
    return {**content, "gaps": gaps} if gaps else content


def _not_checked(content: dict[str, Any]) -> dict[str, Any]:
    """For the report's card in the conversation: what a stop left out, and what a request did."""
    all_gaps = content.get("gaps") or []
    out: dict[str, Any] = {}
    if gaps := [g for g in all_gaps if g.get("stopped_by")]:
        out["stopped_by"] = gaps[0]["stopped_by"]
        out["not_checked"] = [render_short(g["missing"]) for g in gaps]
    if gaps := [g for g in all_gaps if g.get("left_out") and not g.get("stopped_by")]:
        out["left_out"] = [render_short(g["missing"]) for g in gaps]
    return out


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


def download_name(inv: Investigation, report: Report) -> str:
    """The name of a downloaded report, without its ending. Each run's reports begin at v1, so
    the name says which run it is. The web app has the same rule (DownloadReport.tsx)."""
    run = f"-run{inv.run_number}" if inv.run_number > 1 else ""
    return f"lumina-{inv.ticket_key or inv.project.key}{run}-v{report.version}"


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
    cause = template.by_template_id(report.template_id).cause_title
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
    text = [f"{REVIEW_START}{report.version}:"]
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
