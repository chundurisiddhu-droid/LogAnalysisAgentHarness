"""Routes for a running investigation: chat, questions, cancel, the live trace, usage, files.

The trace is one ordered list of events (messages, model calls, tool calls and results,
plan, notes, questions, answers). The page loads it once and then follows the stream
(Server-Sent Events) from the last event it has.
"""

import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import func, select

from lumina import db as dbmod
from lumina import identity
from lumina.errors import Invalid, LuminaError, NotFound
from lumina.harness import redirects, trace, turns
from lumina.identity import AppSettings, Db, OptionalAdmin, OptionalCaller, User
from lumina.models import Investigation, ModelCall, Turn
from lumina.schemas import (
    AddedFileIn,
    AnswerIn,
    EventOut,
    EventsOut,
    MessageIn,
    RedirectIn,
    RedirectOut,
    RetryIn,
    SentOut,
    StartOut,
    StartStatusOut,
    TurnOut,
    UsageOut,
    UsageRow,
    WorkspaceEntry,
    WorkspaceFile,
)
from lumina.services import added_files, investigations, no_report, people, starting
from lumina.services.people import Caller

router = APIRouter(prefix="/api/v1/investigations", tags=["investigations"])

MAX_VIEW = 2 * 1024 * 1024
STREAM_SECONDS = 30 * 60
PING_SECONDS = 15


def _inv(db: Db, investigation_id: uuid.UUID) -> Investigation:
    return investigations.get_investigation(db, investigation_id)


@router.post("/{investigation_id}/messages", response_model=TurnOut, status_code=201)
def post_message(
    investigation_id: uuid.UUID, body: MessageIn, user: User, db: Db, settings: AppSettings
) -> TurnOut:
    inv = _inv(db, investigation_id)
    turn = added_files.send(db, settings, inv, user, body.text, _picks(body.files), body.model_id)
    return TurnOut.model_validate(turn)


def _picks(files: list[AddedFileIn]) -> list[investigations.FilePick]:
    return [investigations.FilePick(f.source, f.id, f.member, f.gap, f.good_run) for f in files]


@router.post("/{investigation_id}/retry", response_model=TurnOut | None, status_code=201)
def retry(investigation_id: uuid.UUID, body: RetryIn, user: User, db: Db) -> TurnOut | None:
    """The new turn, or null: then the input files are prepared again first."""
    turn = investigations.try_again(db, _inv(db, investigation_id), user, body.model_id)
    return TurnOut.model_validate(turn) if turn else None


def start_out(db: Db, settings: AppSettings, inv: Investigation) -> StartOut | None:
    view = starting.view(db, settings, inv)
    return StartOut.model_validate(view) if view else None


@router.get("/{investigation_id}/start", response_model=StartStatusOut)
def start_status(investigation_id: uuid.UUID, db: Db, settings: AppSettings) -> StartStatusOut:
    """How far the start is, without the rest of the investigation."""
    inv = _inv(db, investigation_id)
    return StartStatusOut(
        id=inv.id,
        ticket_key=inv.ticket_key,
        title=inv.title,
        status=inv.status,
        status_detail=inv.status_detail,
        agent=inv.agent,
        input_bytes=inv.input_bytes,
        start=start_out(db, settings, inv),
    )


@router.post("/{investigation_id}/questions/{question_id}/answer")
def answer(
    investigation_id: uuid.UUID,
    question_id: uuid.UUID,
    body: AnswerIn,
    user: User,
    db: Db,
    settings: AppSettings,
) -> dict[str, str]:
    q = added_files.answer(
        db,
        settings,
        _inv(db, investigation_id),
        question_id,
        user,
        [a.model_dump() for a in body.answers],
        body.skipped,
        _picks(body.files),
    )
    return {"status": q.status}


@router.post("/{investigation_id}/cancel")
def cancel(investigation_id: uuid.UUID, user: User, admin: OptionalAdmin, db: Db) -> dict[str, int]:
    count = turns.cancel(db, _inv(db, investigation_id), user, is_admin=admin is not None)
    return {"turns": count}


@router.post("/{investigation_id}/redirects", response_model=SentOut, status_code=201)
def redirect(
    investigation_id: uuid.UUID, body: RedirectIn, user: User, admin: OptionalAdmin, db: Db
) -> SentOut:
    """A message that the working agent reads after its current step."""
    sent = redirects.send(db, _inv(db, investigation_id), user, admin is not None, body.text)
    if isinstance(sent, Turn):
        return SentOut(turn=TurnOut.model_validate(sent))
    return SentOut(redirect=RedirectOut.model_validate(sent))


@router.post("/{investigation_id}/stop", response_model=RedirectOut, status_code=201)
def stop(investigation_id: uuid.UUID, user: User, admin: OptionalAdmin, db: Db) -> RedirectOut:
    """Stop searching after the current step and write the report with what is there."""
    r = redirects.stop(db, _inv(db, investigation_id), user, admin is not None)
    return RedirectOut.model_validate(r)


@router.post("/{investigation_id}/write-report", response_model=TurnOut, status_code=201)
def write_report(investigation_id: uuid.UUID, body: RetryIn, user: User, db: Db) -> TurnOut:
    """The report of an investigation that ended without one because someone asked for none."""
    turn = no_report.write_now(db, _inv(db, investigation_id), user, body.model_id)
    return TurnOut.model_validate(turn)


@router.post("/{investigation_id}/redirects/{redirect_id}/take-back", response_model=RedirectOut)
def take_back(
    investigation_id: uuid.UUID,
    redirect_id: uuid.UUID,
    user: User,
    admin: OptionalAdmin,
    db: Db,
) -> RedirectOut:
    """As long as the agent hasn't read it."""
    inv = _inv(db, investigation_id)
    r = redirects.take_back(db, inv, redirect_id, user, admin is not None)
    return RedirectOut.model_validate(r)


@router.post("/{investigation_id}/redirects/{redirect_id}/dont-wait", response_model=RedirectOut)
def dont_wait(
    investigation_id: uuid.UUID,
    redirect_id: uuid.UUID,
    user: User,
    admin: OptionalAdmin,
    db: Db,
) -> RedirectOut:
    """Stop the sub-agents at work, so that the agent reads it soon."""
    inv = _inv(db, investigation_id)
    r = redirects.dont_wait(db, inv, redirect_id, user, admin is not None)
    return RedirectOut.model_validate(r)


@router.get("/{investigation_id}/events", response_model=EventsOut)
def events(
    investigation_id: uuid.UUID,
    db: Db,
    after: Annotated[int, Query(ge=0)] = 0,
) -> EventsOut:
    inv = _inv(db, investigation_id)
    rows = [EventOut.model_validate(e) for e in trace.events_after(db, inv.id, after, 5000)]
    return EventsOut(events=rows, last_id=rows[-1].id if rows else after)


@router.get("/{investigation_id}/stream")
async def stream(
    investigation_id: uuid.UUID, request: Request, who: OptionalCaller, after: int = 0
) -> StreamingResponse:
    """Server-Sent Events: every new event of the trace as it is recorded."""
    sessions = dbmod.get_sessionmaker()

    def check(who: Caller | None) -> uuid.UUID:
        with sessions() as db:
            people.set_caller(db, who)
            return _inv(db, investigation_id).id

    inv_id = await anyio.to_thread.run_sync(check, who)
    sent = request.headers.get("last-event-id", "")
    steps = trace.Follower(inv_id, int(sent[:18]) if sent.isdecimal() else after)

    def fetch() -> list[dict[str, Any]]:
        with sessions() as db:
            return [EventOut.model_validate(e).model_dump(mode="json") for e in steps.new(db)]

    def still_allowed() -> bool:
        """The answer stays open for half an hour. Someone who signed out, was blocked, lost
        their access to the project, or typed a name before company sign-in was switched on, must
        not go on reading that long."""
        try:
            check(identity.caller(request, None, request.headers.get("authorization")))
        except (HTTPException, LuminaError):
            return False
        return True

    async def gen() -> AsyncIterator[str]:
        started = anyio.current_time()
        seen = trace.current_version()
        pinged = asked = anyio.current_time()
        yield "retry: 2000\n\n"
        while anyio.current_time() - started < STREAM_SECONDS:
            if await request.is_disconnected():
                return
            if anyio.current_time() - asked > PING_SECONDS:
                asked = anyio.current_time()
                if not await anyio.to_thread.run_sync(still_allowed):
                    return
            rows = await anyio.to_thread.run_sync(fetch)
            for row in rows:
                yield f"id: {row['id']}\ndata: {json.dumps(row)}\n\n"
            if rows:
                continue
            if anyio.current_time() - pinged > PING_SECONDS:
                pinged = anyio.current_time()
                yield ": ping\n\n"
            seen = await trace.wait_for_change(seen, 2.0)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _usage_row(key: str, rows: list[ModelCall]) -> UsageRow:
    return UsageRow(
        key=key,
        calls=len(rows),
        input_tokens=sum(r.input_tokens for r in rows),
        cached_tokens=sum(r.cached_tokens for r in rows),
        output_tokens=sum(r.output_tokens for r in rows),
        reasoning_tokens=sum(r.reasoning_tokens for r in rows),
        cost=float(sum((r.cost for r in rows if r.cost is not None), start=0)),
        cost_missing=any(r.cost is None for r in rows),
    )


@router.get("/{investigation_id}/usage", response_model=UsageOut)
def usage(investigation_id: uuid.UUID, db: Db) -> UsageOut:
    inv = _inv(db, investigation_id)
    calls = list(
        db.scalars(
            select(ModelCall).where(ModelCall.investigation_id == inv.id).order_by(ModelCall.id)
        )
    )
    numbers = dict(
        db.execute(select(Turn.id, Turn.number).where(Turn.investigation_id == inv.id)).all()
    )

    def group(key: Any) -> list[UsageRow]:
        out: dict[str, list[ModelCall]] = {}
        for c in calls:
            out.setdefault(key(c), []).append(c)
        return [_usage_row(k, v) for k, v in out.items()]

    return UsageOut(
        total=_usage_row("total", calls),
        turns=group(lambda c: f"Turn {numbers.get(c.turn_id, '?')}"),
        models=group(lambda c: c.model_name),
        agents=group(lambda c: c.agent_name),
    )


@router.get("/{investigation_id}/workspace", response_model=list[WorkspaceEntry])
def workspace_list(
    investigation_id: uuid.UUID, db: Db, settings: AppSettings, path: str = "/"
) -> list[WorkspaceEntry]:
    """The investigation's folder as the agent sees it (inputs, notes, history)."""
    inv = _inv(db, investigation_id)
    root = investigations.workspace(settings, inv.id)
    target = investigations.inside(root, path)
    if not target.is_dir():
        raise NotFound("No such folder.")
    out = []
    for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if child.name in investigations.HIDDEN or child.is_symlink():
            continue
        try:
            st = child.stat()
        except FileNotFoundError:  # the agent works in there: it was taken away just now
            continue
        rel = "/" + str(child.relative_to(root)).replace("\\", "/")
        out.append(
            WorkspaceEntry(
                path=rel,
                name=child.name,
                type="dir" if child.is_dir() else "file",
                size=0 if child.is_dir() else st.st_size,
                modified=datetime.fromtimestamp(st.st_mtime, UTC),
            )
        )
    return out


@router.get("/{investigation_id}/workspace/file", response_model=None)
def workspace_file(
    investigation_id: uuid.UUID,
    db: Db,
    settings: AppSettings,
    path: str,
    download: bool = False,
) -> WorkspaceFile | FileResponse:
    inv = _inv(db, investigation_id)
    root = investigations.workspace(settings, inv.id)
    target = investigations.inside(root, path)
    if not target.is_file():
        if inv.files_deleted_at is not None:
            raise NotFound(investigations.files_deleted_text(inv))
        raise NotFound("No such file.")
    if download:
        # Sent as it is, not compressed on the way (main.py): it can be gigabytes.
        return FileResponse(target, filename=target.name, media_type="application/octet-stream")
    size = target.stat().st_size
    with target.open("rb") as fh:
        raw = fh.read(MAX_VIEW)
    return WorkspaceFile(
        path=path,
        size=size,
        content=raw.decode("utf-8", errors="replace"),
        truncated=size > MAX_VIEW,
    )


@router.get("/{investigation_id}/notes", response_model=list[WorkspaceFile])
def notes(investigation_id: uuid.UUID, db: Db, settings: AppSettings) -> list[WorkspaceFile]:
    """All of the agent's notes, for the Notes tab."""
    inv = _inv(db, investigation_id)
    return [
        WorkspaceFile(path=n.path, size=n.size, content=n.content, truncated=n.truncated)
        for n in investigations.read_notes(investigations.workspace(settings, inv.id))
    ]


def count_active(db: Db) -> int:
    return (
        db.scalar(select(func.count()).select_from(Turn).where(Turn.status.in_(list(turns.ACTIVE))))
        or 0
    )


__all__ = ["router", "Invalid"]
