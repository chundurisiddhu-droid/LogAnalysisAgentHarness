"""Fetching tickets and downloading their attachments (docs/06, T-4, F-17, F-30).

A zip that somebody split into parts is one item for people (:func:`shown`): one of its parts stands
for all of them, and its download gets them all and puts them together (files/split_zip.py)."""

import logging
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lumina import jobs
from lumina.config import Settings
from lumina.errors import Invalid, NotFound
from lumina.files import split_zip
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
# A split zip of 2 GB is a hundred downloads, so one that breaks off must not cost the others.
PART_TRIES = 3
PART_WAIT_SECONDS = 2.0


@dataclass
class Shown:
    """An attachment as people see it. ``att`` has its download."""

    att: TicketAttachment
    name: str
    # Of a split zip: all of them in order, ``att`` too. Empty for any other file.
    parts: list[TicketAttachment] = field(default_factory=list)

    @property
    def size(self) -> int | None:
        if not self.parts:
            return self.att.size
        return sum(p.size or 0 for p in self.parts) or None

    @property
    def created(self) -> datetime | None:
        """When the last part came."""
        return max((p.created for p in self.parts if p.created), default=self.att.created)

    def made_of(self) -> list[list[Any]] | None:
        return [[p.external_id, p.size] for p in self.parts] or None


def shown(ticket: Ticket) -> list[Shown]:
    """The attachments that are on the ticket, the parts of a split zip together as one."""
    present = [a for a in ticket.attachments if a.present]
    # Of two files with the same name the newer one counts. One that turned out to be complete
    # is no part of anything.
    never = datetime.min.replace(tzinfo=UTC)
    could = sorted((a for a in present if a.parts != []), key=lambda a: a.created or never)
    found: dict[Any, Shown] = {}
    inside: set[Any] = set()
    for group in split_zip.groups([a.filename for a in could]):
        parts = [could[i] for i in group.parts]
        lead = could[group.lead]
        found[lead.id] = Shown(lead, group.name, parts)
        inside.update(p.id for p in parts)
    return [
        found.get(a.id) or Shown(a, a.filename)
        for a in present
        if a.id in found or a.id not in inside
    ]


def shown_as(att: TicketAttachment) -> Shown:
    """What people see of this attachment: the whole zip, when it is a part of one."""
    for item in shown(att.ticket):
        if item.att.id == att.id or any(p.id == att.id for p in item.parts):
            return item
    return Shown(att, att.filename)  # no longer on the ticket


def _forget_incomplete(ticket: Ticket) -> None:
    """A split zip has to be downloaded again when other parts are there now, or when a release
    before 0.47.0 took the .zip for the whole file."""
    for item in shown(ticket):
        att = item.att
        if item.parts and att.sha256 and att.parts != item.made_of():
            att.download_status = DownloadStatus.none
            att.sha256 = None
            att.bytes_done = 0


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
        _forget_incomplete(ticket)
        return ticket

    adapter = trackers.adapter_for(settings, project)
    db.commit()  # the tracker can take long, and there are only a few connections to the database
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

    # Someone else may have fetched it at the same moment. And an issue that was moved in Jira
    # answers to its old key too, with its new one.
    db.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"{project.id} {data.key}", 0)))
    )
    ticket = db.scalar(
        select(Ticket)
        .where(Ticket.project_id == project.id, Ticket.key == data.key)
        .execution_options(populate_existing=True)
    )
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
            att.parts = None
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
    _forget_incomplete(ticket)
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


def request_downloads(
    db: Session, settings: Settings, ticket: Ticket, attachment_ids: list[Any]
) -> list[str]:
    """Queue downloads for these attachments. Already downloaded ones are reused (F-17). Any part of
    a split zip stands for all of it."""
    by_id = {str(a.id): a for a in ticket.attachments}
    queued = []
    for raw in attachment_ids:
        att = by_id.get(str(raw))
        if att is None:
            raise NotFound("That attachment is not on this ticket.")
        if not att.present:
            raise Invalid(f"{att.filename} is no longer on the ticket.")
        item = shown_as(att)
        att = item.att
        if att.download_status in (DownloadStatus.queued, DownloadStatus.downloading):
            continue
        if att.download_status == DownloadStatus.ready and att.stored is not None:
            if stored_files.look_again(db, settings, att.stored, item.name):
                queued.append(str(att.id))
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
        item = shown_as(att)
        files = [_data(a) for a in item.parts or [att]]
        split = bool(item.parts)
        made_of = item.made_of()
        att.download_status = DownloadStatus.downloading
        att.bytes_done = 0
        db.commit()
        att_id, name, project_id = att.id, item.name, project.id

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
        if split and not _download_parts(settings, adapter, name, files, writer, progress):
            # The .zip is complete, and only that one was downloaded.
            made_of = []
        elif not split:
            adapter.download(files[0], writer, progress)  # type: ignore[arg-type]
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
        att.parts = made_of
        att.bytes_done = writer.size
        if att.size is None and not made_of:
            att.size = writer.size
        att.download_status = DownloadStatus.ready
        att.downloaded_at = datetime.now(UTC)
        db.commit()
    jobs.wake()


def _data(att: TicketAttachment) -> AttachmentData:
    return AttachmentData(
        id=att.external_id,
        filename=att.filename,
        size=att.size,
        mime_type=att.mime_type,
        content_url=att.content_url,
    )


def _download_parts(
    settings: Settings,
    adapter: TrackerAdapter,
    name: str,
    files: list[AttachmentData],
    out: stored_files.HashingWriter,
    progress: Callable[[int], None],
) -> bool:
    """Download the parts of a split zip and write the whole zip to ``out``. The .zip comes first,
    because it says how many parts there are: if one isn't on the ticket, nobody waits for the
    others. False: the .zip is complete without them, and ``out`` has just that one."""
    pieces: list[split_zip.Piece] = []
    done = 0

    def get(item: AttachmentData) -> split_zip.Piece:
        nonlocal done
        piece = _download_part(settings, adapter, item, lambda n: progress(done + n))
        pieces.append(piece)
        done += piece.size
        return piece

    try:
        before = None
        for item in files:
            if split_zip.number_of(item.filename) is None:
                last = get(item)
                try:
                    before = split_zip.parts_before(last)
                except split_zip.NotSplit:
                    split_zip.copy(last, out)
                    return False
        for item in split_zip.needed(files, before, lambda f: f.filename):
            get(item)
        # Each part goes as soon as it is copied, so that the disk never holds all of it twice.
        split_zip.join(name, pieces, out, done=lambda p: p.path.unlink(missing_ok=True))
        return True
    except split_zip.PartMissing as exc:
        raise split_zip.SplitError(f"{exc} {split_zip.ALL_NEEDED}") from exc
    finally:
        for piece in pieces:
            with suppress(OSError):
                piece.path.unlink(missing_ok=True)


def _download_part(
    settings: Settings,
    adapter: TrackerAdapter,
    item: AttachmentData,
    progress: Callable[[int], None],
) -> split_zip.Piece:
    for attempt in range(1, PART_TRIES + 1):
        writer = stored_files.HashingWriter(settings)
        try:
            adapter.download(item, writer, progress)  # type: ignore[arg-type]
            writer.close()
            return split_zip.Piece(item.filename, writer.path, writer.size)
        except TrackerError as exc:
            writer.discard()
            if attempt == PART_TRIES or not isinstance(exc.__cause__, httpx.HTTPError):
                raise  # the server said no, and will say it again
            log.warning("%s: %s Trying again.", item.filename, exc)
            time.sleep(PART_WAIT_SECONDS * attempt)
        except BaseException:
            writer.discard()
            raise
    raise AssertionError("unreachable")
