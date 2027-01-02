"""LUMINA Admin routes for report templates (docs/19): the page "Report template"."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool

from lumina.db import let_go
from lumina.identity import Admin, Db
from lumina.models import ReportLayout
from lumina.reports import layout
from lumina.schemas import (
    ReportLayoutLiveIn,
    ReportLayoutOut,
    ReportLayoutPage,
    ReportLayoutPreview,
    ReportLayoutUploaded,
)
from lumina.services import report_layouts as layouts

router = APIRouter(prefix="/api/v1/admin/report-layouts", tags=["report templates"])

Agent = Literal["rca", "rca_fta", "fta"]


def _out(
    row: ReportLayout, live: dict[str, uuid.UUID | None], counts: dict[uuid.UUID, int]
) -> ReportLayoutOut:
    checks = row.checks or {}
    return ReportLayoutOut(
        number=row.number,
        filename=row.filename,
        size=row.size,
        scripts=row.scripts,
        warnings=checks.get("warnings") or [],
        shows=checks.get("shows") or [],
        leaves_out=checks.get("leaves_out") or [],
        uploaded_by=row.uploaded_by,
        created_at=row.created_at,
        live_for=[a for a, i in live.items() if i == row.id],
        reports=counts.get(row.id, 0),
    )


def _page(db: Db) -> ReportLayoutPage:
    live, counts = layouts.live_ids(db), layouts.report_counts(db)
    rows = layouts.list_layouts(db)
    numbers = {r.id: r.number for r in rows}
    return ReportLayoutPage(
        live={a: numbers.get(i) if i else None for a, i in live.items()},
        layouts=[_out(r, live, counts) for r in rows],
    )


@router.get("", response_model=ReportLayoutPage)
def list_layouts(_: Admin, db: Db) -> ReportLayoutPage:
    return _page(db)


@router.post("", response_model=ReportLayoutUploaded)
async def upload(
    request: Request, admin: Admin, db: Db, name: Annotated[str, Query(max_length=400)]
) -> ReportLayoutUploaded:
    """Upload an HTML template (raw bytes). One with errors isn't saved; they are listed."""
    await let_go(db)
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > layout.MAX_BYTES:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE, "The file is over 5 MB, too large for a report."
            )

    def save() -> ReportLayoutUploaded:
        done = layouts.upload(db, name, bytes(data), admin)
        saved = _out(done.row, layouts.live_ids(db), {}) if done.row else None
        return ReportLayoutUploaded(layout=saved, errors=done.errors)

    return await run_in_threadpool(save)


@router.put("/live", response_model=ReportLayoutPage)
def set_live(body: ReportLayoutLiveIn, admin: Admin, db: Db) -> ReportLayoutPage:
    """Choose what new reports of a kind look like; ``number`` null is LUMINA's own layout."""
    layouts.set_live(db, body.agent, body.number, admin)
    return _page(db)


@router.get("/preview", response_model=ReportLayoutPreview)
def preview(
    _: Admin, db: Db, agent: Agent = "rca_fta", number: int | None = None, small: bool = False
) -> ReportLayoutPreview:
    """A made-up report in a template (without ``number``: in LUMINA's own layout)."""
    drawn = layouts.preview(db, number, agent, small)
    return ReportLayoutPreview(html=drawn.page, scripts=drawn.scripts, label=drawn.label)


@router.get("/{number}/file")
def download(number: int, _: Admin, db: Db) -> Response:
    """The template as it was uploaded."""
    row = layouts.get_layout(db, number)
    return Response(
        row.html.encode("utf-8"),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="report-template-{number}.html"',
            "Cache-Control": "no-store",
        },
    )


@router.delete("/{number}", response_model=ReportLayoutPage)
def delete(number: int, admin: Admin, db: Db) -> ReportLayoutPage:
    layouts.delete(db, number, admin)
    return _page(db)
