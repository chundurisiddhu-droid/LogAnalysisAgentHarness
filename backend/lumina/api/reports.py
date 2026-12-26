"""Routes for report versions: list, read, the HTML (each view recorded), views, review.

There is no login (F-33), so the link to a report is the app's page for it,
``/investigations/<id>/report`` (latest) or ``/investigations/<id>/report/<n>``; whoever
opens it has typed a name, and that name is recorded with every view and download.
"""

import uuid

from fastapi import APIRouter, Request
from fastapi.responses import Response

from lumina.api.intake import report_briefs, ticket_post_out, ticket_tag_out
from lumina.errors import NotFound
from lumina.graphs import service as graphs
from lumina.identity import AppSettings, Db, User
from lumina.models import GraphStatus, GraphVersion, Report
from lumina.reports import layout
from lumina.reports import service as reports
from lumina.schemas import (
    CommentBlockOut,
    CommentSpanOut,
    ReportBrief,
    ReportOut,
    ReportViewOut,
    ReviewIn,
    ReviewItem,
    TicketCommentIn,
    TicketCommentOut,
    TicketPostOut,
    TicketTagOut,
    TurnOut,
)
from lumina.services import investigations, ticket_posts, ticket_tags, trackers

router = APIRouter(prefix="/api/v1/investigations", tags=["reports"])

# What the report's frame may do; the page's iframe has the same list (ReportPage.tsx). There
# is no allow-same-origin, so a template's scripts can't reach LUMINA or the reader's name.
SANDBOX = "allow-popups allow-popups-to-escape-sandbox allow-downloads"


def report_csp(scripts: bool) -> str:
    """A report loads nothing from anywhere. Only an uploaded template can have scripts."""
    flags = f"allow-scripts {SANDBOX}" if scripts else SANDBOX
    return f"{layout.csp(scripts)}; frame-ancestors 'self'; sandbox {flags}"


@router.get("/{investigation_id}/reports", response_model=list[ReportBrief])
def list_reports(investigation_id: uuid.UUID, db: Db) -> list[ReportBrief]:
    inv = investigations.get_investigation(db, investigation_id)
    return report_briefs(db, inv)


@router.get("/{investigation_id}/reports/{version}", response_model=ReportOut)
def get_report(investigation_id: uuid.UUID, version: int, db: Db) -> ReportOut:
    """Version ``n``; 0 is the latest."""
    inv = investigations.get_investigation(db, investigation_id)
    report = reports.get_report(db, inv, version)
    return ReportOut(
        **report_briefs(db, inv, [report])[0].model_dump(),
        template_id=report.template_id,
        template_version=report.template_version,
        content=report.content,
        items=[
            ReviewItem(item=k, title=title, label=label)
            for k, (title, label) in reports.labelled_items(report).items()
        ],
        graph_replaced=_graph_replaced(db, report),
        layout_label=report.layout_label,
        scripts=report.scripts,
    )


def _graph_replaced(db: Db, report: Report) -> str:
    """F-3: say so when the graph this report cited was deleted; its nodes stay copied."""
    if report.graph_version_id is None:
        return ""
    version = db.get(GraphVersion, report.graph_version_id)
    if version is None or version.status != GraphStatus.deleted:
        return ""
    current = graphs.live(db, version.project_id)
    when = version.deleted_at.date().isoformat() if version.deleted_at else "?"
    text = f"Graph v{version.number}, which this report cites, was deleted on {when}."
    if current is not None:
        text += f" The project now uses {graphs.label(current)}."
    return text + " The code shown here was copied into the report when it was made."


@router.get("/{investigation_id}/reports/{version}/html")
def report_html(
    investigation_id: uuid.UUID,
    version: int,
    user: User,
    db: Db,
    settings: AppSettings,
    download: bool = False,
    own: bool = False,
) -> Response:
    """The report as it was made. ``own``: in LUMINA's own layout instead, which has no scripts."""
    inv = investigations.get_investigation(db, investigation_id)
    report = reports.get_report(db, inv, version)
    root = investigations.workspace(settings, inv.id)
    if own:
        page = reports.own_layout(db, root, inv, report)
        reports.record_view(db, report, user, "view")
        headers = {"Content-Security-Policy": report_csp(False), "Cache-Control": "no-store"}
        return Response(page, media_type="text/html; charset=utf-8", headers=headers)
    path = root / report.html_path
    if not path.is_file():
        raise NotFound("The report file is missing from the central folder.")
    reports.record_view(db, report, user, "download" if download else "view")
    headers = {"Content-Security-Policy": report_csp(report.scripts), "Cache-Control": "no-store"}
    if download:
        name = f"{reports.download_name(inv, report)}.html"
        headers["Content-Disposition"] = f'attachment; filename="{name}"'
    return Response(path.read_bytes(), media_type="text/html; charset=utf-8", headers=headers)


@router.get("/{investigation_id}/reports/{version}/views", response_model=list[ReportViewOut])
def report_views(investigation_id: uuid.UUID, version: int, db: Db) -> list[ReportViewOut]:
    inv = investigations.get_investigation(db, investigation_id)
    report = reports.get_report(db, inv, version)
    return [ReportViewOut.model_validate(v) for v in reports.views_of(db, report)]


@router.post(
    "/{investigation_id}/reports/{version}/review", response_model=TurnOut, status_code=201
)
def review(
    investigation_id: uuid.UUID,
    version: int,
    body: ReviewIn,
    user: User,
    db: Db,
    settings: AppSettings,
) -> TurnOut:
    """An engineer's label changes and comment go to the agent as the next turn."""
    inv = investigations.get_investigation(db, investigation_id)
    report = reports.get_report(db, inv, version)
    turn = reports.review(
        db,
        inv,
        report,
        user,
        [c.model_dump() for c in body.changes],
        body.comment,
        body.model_id,
        investigations.workspace(settings, inv.id),
    )
    return TurnOut.model_validate(turn)


@router.get("/{investigation_id}/reports/{version}/ticket-comment", response_model=TicketCommentOut)
def ticket_comment(
    investigation_id: uuid.UUID,
    version: int,
    request: Request,
    user: User,
    db: Db,
    settings: AppSettings,
) -> TicketCommentOut:
    """The summary as it would go to the Jira or RTC ticket. Nothing is posted yet."""
    inv = investigations.get_investigation(db, investigation_id)
    report = reports.get_report(db, inv, version)
    made = ticket_posts.draft(db, settings, inv, report, user, request.headers)
    return TicketCommentOut(
        tracker=trackers.LABELS[made.tracker.tracker_type],
        ticket_key=made.ticket.key,
        by=user.name,
        label=report.root_cause_label,
        blocks=[
            CommentBlockOut(
                part=p.part,
                kind=p.block.kind,
                lines=[[CommentSpanOut.model_validate(s) for s in line] for line in p.block.lines],
            )
            for p in made.parts
        ],
        replaces=made.replaces,
        posted=ticket_post_out(made.posted) if made.posted else None,
    )


@router.post("/{investigation_id}/reports/{version}/ticket-comment", response_model=TicketPostOut)
def post_ticket_comment(
    investigation_id: uuid.UUID,
    version: int,
    body: TicketCommentIn,
    request: Request,
    user: User,
    db: Db,
    settings: AppSettings,
) -> TicketPostOut:
    """Write it to the ticket. 502 when the tracker refused it: nothing was posted then. With
    ``state`` *unsure* nobody can say whether it arrived."""
    inv = investigations.get_investigation(db, investigation_id)
    report = reports.get_report(db, inv, version)
    return ticket_post_out(
        ticket_posts.post(db, settings, inv, report, user, body, request.headers)
    )


@router.post("/{investigation_id}/reports/{version}/ticket-tag", response_model=TicketTagOut)
def add_ticket_tag(
    investigation_id: uuid.UUID, version: int, user: User, db: Db, settings: AppSettings
) -> TicketTagOut:
    """Add the project's tag to the Jira or RTC ticket, if it isn't there. When the tracker refuses
    it, ``state`` is *failed*, with the reason in ``error``."""
    inv = investigations.get_investigation(db, investigation_id)
    report = reports.get_report(db, inv, version)
    ticket_tags.add(db, settings, inv, report, user)
    return ticket_tag_out(ticket_tags.shown(db, inv, [report])[report.id])
