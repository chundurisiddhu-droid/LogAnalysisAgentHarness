"""Fetching tickets and downloading their attachments (docs/06, T-4, F-17, F-30)."""

import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from lumina import jobs
from lumina.config import Settings
from lumina.errors import Invalid, NotFound
from lumina.graphs import choice
from lumina.models import DownloadStatus, Project, Ticket, TicketAttachment
from lumina.services import people, stored_files, trackers
from lumina.trackers.base import (
    AttachmentData,
    LoginRefused,
    TicketNotFound,
    TrackerAdapter,
    TrackerError,
    parse_ref,
)

log = logging.getLogger("lumina.tickets")

PROGRESS_EVERY_SECONDS = 1.0


def get_ticket(db: Session, ticket_id: Any) -> Ticket:
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise NotFound("Ticket not found.")
    people.check_open(db, ticket.project_id)
    return ticket


def fetch(
    db: Session, settings: Settings, project: Project, ref: str, user: str, refresh: bool
) -> Ticket:
    """Fetch a ticket from the project's tracker and remember it (cached for a few minutes)."""
    try:
        key = parse_ref(ref, project.ticket_prefixes or [], numeric=project.tracker_type == "rtc")
    except TrackerError as exc:
        raise Invalid(str(exc)) from exc
    ticket = db.scalar(select(Ticket).where(Ticket.project_id == project.id, Ticket.key == key))
    fresh = datetime.now(UTC) - timedelta(seconds=settings.ticket_cache_seconds)
    # Asked for only when people can choose a version, so nothing changes while that is off.
    with_versions = choice.is_on(db)
    known = ticket is not None and (ticket.versions is not None or not with_versions)
    if ticket is not None and known and not refresh and ticket.fetched_at >= fresh:
        return ticket

    adapter = trackers.adapter_for(settings, project)
    try:
        data = adapter.fetch_ticket(key)
        versions = _versions(adapter, key) if with_versions else None
    except TicketNotFound as exc:
        raise NotFound(str(exc)) from exc
    except LoginRefused as exc:
        trackers.login_refused(db, project.id, exc)
        raise trackers.TrackerUnavailable(str(exc)) from exc
    except TrackerError as exc:
        raise trackers.TrackerUnavailable(str(exc)) from exc
    finally:
        adapter.close()
    trackers.login_worked(db, project)

    if ticket is None:
        ticket = Ticket(project_id=project.id, key=data.key)
        db.add(ticket)
    ticket.url = data.url
    ticket.summary = data.summary
    ticket.description = data.description
    ticket.status = data.status
    ticket.priority = data.priority
    ticket.component = data.component
    ticket.reporter = data.reporter
    ticket.created = data.created
    ticket.comments = [c.to_json() for c in data.comments]
    ticket.versions = versions
    ticket.fetched_at = datetime.now(UTC)
    ticket.fetched_by = user

    known = {a.external_id: a for a in ticket.attachments}
    seen = set()
    for position, item in enumerate(data.attachments):
        seen.add(item.id)
        att = known.get(item.id)
        if att is None:
            att = TicketAttachment(external_id=item.id, filename=item.filename)
            ticket.attachments.append(att)
        elif att.size is not None and item.size is not None and att.size != item.size:
            # Same id, different file: download it again when asked.
            att.download_status = DownloadStatus.none
            att.sha256 = None
        att.position = position
        att.filename = item.filename
        att.size = item.size
        att.mime_type = item.mime_type
        att.author = item.author
        att.created = item.created
        att.content_url = item.content_url
        att.present = True
    for att in ticket.attachments:
        if att.external_id not in seen:
            att.present = False
    db.flush()
    return ticket


def _versions(adapter: TrackerAdapter, key: str) -> list[str]:
    """The software versions that the ticket names. Nothing when the tracker can't say: the person
    chooses one, and the ticket is as good without."""
    try:
        return adapter.fetch_versions(key)
    except TrackerError as exc:
        log.warning("The software version of %s couldn't be read: %s", key, exc)
        return []


def request_downloads(db: Session, ticket: Ticket, attachment_ids: list[Any]) -> list[str]:
    """Queue downloads for these attachments. Already downloaded ones are reused (F-17)."""
    by_id = {str(a.id): a for a in ticket.attachments}
    queued = []
    for raw in attachment_ids:
        att = by_id.get(str(raw))
        if att is None:
            raise NotFound("That attachment is not on this ticket.")
        if not att.present:
            raise Invalid(f"{att.filename} is no longer on the ticket.")
        if att.download_status in (DownloadStatus.queued, DownloadStatus.downloading):
            continue
        if att.download_status == DownloadStatus.ready and att.stored is not None:
            continue
        att.download_status = DownloadStatus.queued
        att.bytes_done = 0
        att.download_error = ""
        jobs.enqueue(db, "download", {"attachment_id": str(att.id)})
        queued.append(str(att.id))
    return queued


def _download_failed(ctx: jobs.JobContext, payload: dict[str, Any], error: str) -> None:
    with ctx.sessions() as db:
        att = db.get(TicketAttachment, payload["attachment_id"])
        if att is not None:
            att.download_status = DownloadStatus.failed
            att.download_error = error
            db.commit()


@jobs.handler("download", on_failure=_download_failed)
def run_download(ctx: jobs.JobContext, payload: dict[str, Any]) -> None:
    settings = ctx.settings
    with ctx.sessions() as db:
        att = db.get(TicketAttachment, payload["attachment_id"])
        if att is None:
            return
        project = db.get(Project, att.ticket.project_id)
        assert project is not None
        adapter = trackers.adapter_for(settings, project)
        item = AttachmentData(
            id=att.external_id,
            filename=att.filename,
            size=att.size,
            mime_type=att.mime_type,
            content_url=att.content_url,
        )
        att.download_status = DownloadStatus.downloading
        db.commit()
        att_id, name, project_id = att.id, att.filename, project.id

    last = [0.0]

    def progress(done: int) -> None:
        now = time.monotonic()
        if now - last[0] < PROGRESS_EVERY_SECONDS:
            return
        last[0] = now
        with ctx.sessions() as s:
            row = s.get(TicketAttachment, att_id)
            if row is not None:
                row.bytes_done = done
                s.commit()

    writer = stored_files.HashingWriter(settings)
    try:
        adapter.download(item, writer, progress)  # type: ignore[arg-type]
        writer.close()
    except LoginRefused as exc:
        writer.discard()
        with ctx.sessions() as db:
            trackers.login_refused(db, project_id, exc)
        raise
    except BaseException:
        writer.discard()
        raise
    finally:
        adapter.close()

    with ctx.sessions() as db:
        stored = stored_files.store(db, settings, writer.path, writer.sha256, name)
        att = db.get(TicketAttachment, att_id)
        if att is None:
            return
        att.sha256 = stored.sha256
        att.bytes_done = writer.size
        if att.size is None:
            att.size = writer.size
        att.download_status = DownloadStatus.ready
        att.downloaded_at = datetime.now(UTC)
        db.commit()
    jobs.wake()
