"""Report templates in LUMINA Admin: upload, preview, make live, go back (docs/19).

A template (``ReportLayout``) decides how new reports look. There is a live one for reports
with a log of the failure (kept under ``rca_fta``), for reports without one (``fta``) and for the
older agent RCA (``rca``): the parts of the one flow's reports are those of these agents
(``Template.like``). Without a live one, reports get LUMINA's own layout (``reports/render.py``).
A report is drawn once, when its version is made, so changing the live template never changes a
report that exists.
"""

import hashlib
import logging
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from lumina import audit
from lumina.errors import Conflict, Invalid, NotFound
from lumina.identity import AdminContext
from lumina.models import AppSetting, Report, ReportLayout
from lumina.reports import layout, render, sample

log = logging.getLogger("lumina.reports")

LIVE_KEY = "report_layouts"
BUILTIN = "LUMINA's own layout"


# -- which one is live ---------------------------------------------------------------------
def live_ids(db: Session) -> dict[str, uuid.UUID | None]:
    """Agent -> the template its new reports use; None is LUMINA's own layout."""
    row = db.get(AppSetting, LIVE_KEY)
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    out: dict[str, uuid.UUID | None] = {}
    for agent in layout.AGENTS:
        try:
            out[agent] = uuid.UUID(value[agent]) if value.get(agent) else None
        except (ValueError, TypeError):
            out[agent] = None
    return out


def label(row: ReportLayout) -> str:
    return f"template {row.number} ({row.filename})"


@dataclass
class Drawn:
    page: str
    scripts: bool = False
    layout_id: uuid.UUID | None = None
    label: str = ""
    problem: str = ""  # why the live template wasn't used


def draw(
    db: Session, content: dict[str, Any], excerpts: dict[str, Any], meta: render.Meta
) -> Drawn:
    """The report's page in the live template. A template that fails on this report never
    costs the report: it then gets LUMINA's own layout, and the trace says why."""
    row_id = live_ids(db).get(meta.template.like)
    row = db.get(ReportLayout, row_id) if row_id else None
    if row is None:
        return Drawn(render.render(content, excerpts, meta))
    try:
        page = layout.make(row.html, row.scripts, content, excerpts, meta)
    except Exception as exc:  # a template can fail in any way
        log.warning("Report %s could not be drawn", label(row), exc_info=True)
        return Drawn(
            render.render(content, excerpts, meta),
            problem=f"Report {label(row)} failed on this report ({str(exc)[:300]}), so it "
            f"has {BUILTIN}. A LUMINA Admin can upload a corrected template.",
        )
    return Drawn(page, row.scripts, row.id, label(row))


# -- LUMINA Admin ----------------------------------------------------------------------------
def list_layouts(db: Session) -> list[ReportLayout]:
    """Newest first, without the files."""
    return list(
        db.scalars(
            select(ReportLayout)
            .options(defer(ReportLayout.html))
            .order_by(ReportLayout.number.desc())
        )
    )


def get_layout(db: Session, number: int) -> ReportLayout:
    row = db.scalar(select(ReportLayout).where(ReportLayout.number == number))
    if row is None:
        raise NotFound(f"Report template {number} doesn't exist.")
    return row


def report_counts(db: Session) -> dict[uuid.UUID, int]:
    rows = db.execute(
        select(Report.layout_id, func.count())
        .where(Report.layout_id.is_not(None))
        .group_by(Report.layout_id)
    )
    return {r[0]: r[1] for r in rows}


@dataclass
class Uploaded:
    row: ReportLayout | None  # None: it has errors and wasn't saved
    errors: list[str] = field(default_factory=list)


def upload(db: Session, filename: str, data: bytes, who: AdminContext) -> Uploaded:
    """Check a template on made-up reports and save it. It isn't live yet."""
    if not data.strip():
        raise Invalid("The file is empty.")
    if len(data) > layout.MAX_BYTES:
        raise Invalid("The file is over 5 MB.")
    try:
        html = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise Invalid("The file isn't UTF-8 text. Save it as UTF-8 and upload it again.") from exc
    if "\x00" in html:
        raise Invalid("The file isn't an HTML file.")
    html = html.replace("\r\n", "\n")
    found = layout.check(html)
    if not found.ok:
        return Uploaded(None, found.errors)
    digest = hashlib.sha256(html.encode("utf-8")).hexdigest()
    same = db.scalar(select(ReportLayout.number).where(ReportLayout.sha256 == digest))
    if same is not None:
        raise Conflict(f"This file is already here: it is template {same}.")
    db.execute(select(func.pg_advisory_xact_lock(0x4C554D11)))  # one new number at a time
    row = ReportLayout(
        number=(db.scalar(select(func.max(ReportLayout.number))) or 0) + 1,
        filename=_filename(filename),
        html=html,
        sha256=digest,
        size=len(html.encode("utf-8")),
        scripts=found.scripts,
        checks={
            "warnings": found.warnings,
            "shows": found.shows,
            "leaves_out": found.leaves_out,
        },
        uploaded_by=who.actor,
    )
    db.add(row)
    db.flush()
    _audit(db, who, "report_layout.upload", row, f"Uploaded report {label(row)}")
    db.commit()
    return Uploaded(row)


def set_live(db: Session, agent: str, number: int | None, who: AdminContext) -> None:
    """New reports of this kind use template ``number``; None is LUMINA's own layout."""
    _known(agent)
    row = get_layout(db, number) if number is not None else None
    if row is not None:
        # This release may give a template other content than the one it was uploaded to.
        found = layout.check(row.html)
        if not found.ok:
            raise Conflict(
                f"Report {label(row)} doesn't work with this release: {' '.join(found.errors[:3])}"
            )
        if agent in found.fails:
            raise Conflict(_cant_show(row, agent, found.fails[agent][0]))
    before = {a: str(i) if i else None for a, i in live_ids(db).items()}
    after = {**before, agent: str(row.id) if row else None}
    if after == before:
        return
    setting = db.get(AppSetting, LIVE_KEY)
    if setting is None:
        db.add(AppSetting(key=LIVE_KEY, value=after))
    else:
        setting.value = after
    name = label(row) if row else BUILTIN
    audit.record(
        db,
        actor=who.actor,
        actor_role=who.role,
        action="report_layout.live",
        entity="settings",
        entity_id=LIVE_KEY,
        summary=f"New {layout.KINDS[agent]} use {name}",
        before=before,
        after=after,
    )
    db.commit()


def delete(db: Session, number: int, who: AdminContext) -> None:
    """Remove a template that isn't live. Reports made with it stay as they are."""
    row = get_layout(db, number)
    live = [layout.KINDS[a] for a, i in live_ids(db).items() if i == row.id]
    if live:
        raise Conflict(
            f"Report {label(row)} is live for {' and '.join(live)}. Choose another one first."
        )
    _audit(db, who, "report_layout.delete", row, f"Deleted report {label(row)}")
    db.delete(row)
    db.commit()


def preview(db: Session, number: int | None, agent: str, small: bool) -> Drawn:
    """A made-up report in a template, or in LUMINA's own layout (None)."""
    _known(agent)
    content, excerpts, meta = sample.report(agent, small)
    if number is None:
        return Drawn(render.render(content, excerpts, meta), label=BUILTIN)
    row = get_layout(db, number)
    try:
        page = layout.make(row.html, row.scripts, content, excerpts, meta)
    except Exception as exc:
        raise Conflict(_cant_show(row, agent, str(exc))) from exc
    return Drawn(page, row.scripts, row.id, label(row))


def example(db: Session) -> Drawn:
    """A made-up report as this LUMINA's reports look now, for the user guide."""
    layout_id = live_ids(db)["rca_fta"]
    row = db.get(ReportLayout, layout_id) if layout_id else None
    try:
        return preview(db, row.number if row else None, "rca_fta", False)
    except Conflict:
        return preview(db, None, "rca_fta", False)


def _known(agent: str) -> None:
    if agent not in layout.AGENTS:
        raise Invalid(f"The agent is one of: {', '.join(layout.AGENTS)}.")


def _cant_show(row: ReportLayout, agent: str, why: str) -> str:
    return (
        f"Report {label(row)} can't show {layout.KINDS[agent]}: {why}. "
        f"docs/19-report-template.md says what each kind of report has."
    )


def _filename(name: str) -> str:
    """The file's own name, without folders or control characters."""
    name = re.split(r"[\\/]", name)[-1]
    name = " ".join("".join(c if c.isprintable() else " " for c in name).split())
    return name[:200] or "template.html"


def _audit(db: Session, who: AdminContext, action: str, row: ReportLayout, summary: str) -> None:
    audit.record(
        db,
        actor=who.actor,
        actor_role=who.role,
        action=action,
        entity="report_layout",
        entity_id=str(row.id),
        summary=summary,
        after={
            "number": row.number,
            "filename": row.filename,
            "sha256": row.sha256,
            "size": row.size,
        },
    )
