"""Routes for report versions: list, read, the HTML (each view recorded), views, review.

There is no login (F-33), so the link to a report is the app's page for it,
``/investigations/<id>/report`` (latest) or ``/investigations/<id>/report/<n>``; whoever
opens it has typed a name, and that name is recorded with every view and download.
"""

import uuid

from fastapi import APIRouter
from fastapi.responses import Response

from lumina.api.intake import report_brief
from lumina.errors import NotFound
from lumina.graphs import service as graphs
from lumina.identity import AppSettings, Db, User
from lumina.models import GraphStatus, GraphVersion, Report
from lumina.reports import layout
from lumina.reports import service as reports
from lumina.schemas import ReportBrief, ReportOut, ReportViewOut, ReviewIn, ReviewItem, TurnOut
from lumina.services import investigations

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
    items = reports.list_reports(db, inv)
    counts = reports.view_counts(db, [r.id for r in items])
    return [report_brief(r, counts.get(r.id, 0)) for r in items]


@router.get("/{investigation_id}/reports/{version}", response_model=ReportOut)
def get_report(investigation_id: uuid.UUID, version: int, db: Db) -> ReportOut:
    """Version ``n``; 0 is the latest."""
    inv = investigations.get_investigation(db, investigation_id)
    report = reports.get_report(db, inv, version)
    views = reports.view_counts(db, [report.id]).get(report.id, 0)
    return ReportOut(
        **report_brief(report, views).model_dump(),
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
        name = f"lumina-{inv.ticket_key or inv.project.key}-v{report.version}.html"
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
