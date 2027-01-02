"""LUMINA's MCP server (phase 8, docs/11): AI assistants such as Claude Code use LUMINA.

It is served at ``/mcp`` (Streamable HTTP, official MCP Python SDK) by the same process as
the web app and calls the same services. Every request needs a person's MCP key
(``Authorization: Bearer lmn_…``, mcp/keys.py); what the assistant does is recorded under that
person's name. There are no admin tools (M-2), and the agent never asks
questions on MCP turns: nobody may be there to answer (docs/09).
"""

import logging
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

import anyio
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from lumina import __version__, jobs, links, logs
from lumina import db as dbmod
from lumina.config import Settings
from lumina.errors import Invalid, LuminaError, NoAccess
from lumina.files import split_zip
from lumina.files.archives import SEPARATOR
from lumina.files.rules import Classifier, FileRules, attachment_hint
from lumina.graphs import choice
from lumina.graphs import service as graphs
from lumina.harness import redirects, trace, turns
from lumina.mcp import details, keys
from lumina.models import (
    AccessStatus,
    AgentType,
    DownloadStatus,
    Event,
    GraphVersion,
    InventoryStatus,
    Investigation,
    InvestigationFile,
    LlmModel,
    Project,
    ProjectStatus,
    RedirectKind,
    Ticket,
    TicketAttachment,
    Turn,
    Upload,
)
from lumina.reports import good_run
from lumina.reports import service as reports
from lumina.services import (
    access,
    added_files,
    feedback,
    flow,
    investigations,
    no_report,
    people,
    projects,
    stored_files,
    tickets,
    uploads,
)
from lumina.services import good_runs as good_runs_of
from lumina.services.file_tree import build_tree
from lumina.services.people import Caller
from lumina.trackers.comments import by_lumina

log = logging.getLogger(__name__)

CHANNEL = "mcp"
MAX_WAIT = 60  # seconds a tool may wait for news
MAX_TEXT = 4000  # characters of one message in a status answer
MAX_REPLY = 20_000  # the same for a reply that stands in place of a report
MAX_FILES = 300  # files listed per source
MAX_EVENTS = 60  # events in one status answer
MAX_UPLOAD_TEXT = 2 * 1024 * 1024
GoodRuns = Annotated[
    list[str] | None,
    Field(
        description="Logs of the same steps from a run that worked, to compare the others with: "
        "upload ids, attachment ids or names, or picks from list_files. They needn't be named in "
        "uploads, attachments or files too"
    ),
]
# Clients read these when they decide whether to ask the person before a tool runs. Without a hint
# they must assume that it may destroy something.
READS = {"readOnlyHint": True}
ADDS = {"readOnlyHint": False, "destructiveHint": False}
FETCHES = {**ADDS, "idempotentHint": True}

# Claude Code cuts this text, and that of each tool, after 2 KB (docs/11): what must not be missed
# comes first, and tests/test_mcp.py counts.
INSTRUCTIONS = """\
LUMINA investigates bugs from their logs: it reads a ticket's files (Jira or RTC), or files you \
upload, with the project's code graph, and writes one report with the cause and a fault tree. It \
runs for minutes: you start it and follow it.

Always:
- Findings are labelled Confirmed, Hypothesis or Ruled out (in fault trees also No data). Keep the \
labels and never add confidence scores. A cause isn't proven unless it says Confirmed.
- Give the person the link to the report.
- For what LUMINA already found, use get_investigation and search_investigations (mine=true: the \
person's own). They start nothing.

To investigate:
1. list_projects, then fetch_ticket. If the ticket was investigated before, show that and ask: \
start a new one, or continue one (send_message)?
2. Optional: list_files to pick files; upload_text or create_upload for local ones. A log of the \
same steps from a run that worked helps a lot: ask if there is one, and name it in good_runs.
3. start_investigation, also without logs. LUMINA picks the stages itself. Then get_status with \
wait_seconds=60 and the last `after`, until it is done.
4. get_report. Its `gaps` say which logs are missing: add them with send_message, and the same \
investigation goes on. review_report corrects labels.

While it works, the person who started it can redirect it (send_message with now=true), have the \
report written at once (stop_and_report) or end it without one (cancel_investigation). Another way \
to check, or no report: say it in `request`. Without a report the result is last_reply of \
get_status.

If an answer has `ask_the_person`, ask them, and pass on what they say with rate_root_cause. Never \
answer it yourself."""


# --- Who is calling ------------------------------------------------------------------------


@contextmanager
def _session(settings: Settings, ctx: Context) -> Iterator[tuple[Session, Caller]]:
    """A database session and the key's person; LUMINA's own errors become tool errors."""
    sessions = dbmod.get_sessionmaker()
    with sessions() as db:
        try:
            who = keys.check(db, (ctx.headers or {}).get("authorization"))
        except keys.KeyRefused as exc:
            raise ToolError(_refusal(exc, _base_url(settings, ctx))) from None
        people.set_caller(db, who)
        try:
            yield db, who
        except NoAccess as exc:
            db.rollback()
            raise ToolError(_no_access(exc, who, _base_url(settings, ctx))) from None
        except LuminaError as exc:
            db.rollback()
            raise ToolError(exc.message) from None
        except ToolError:
            raise
        except Exception:
            log.exception("An MCP tool crashed")
            raise


def _base_url(settings: Settings, ctx: Context) -> str:
    return links.base_url(settings, ctx.headers or {})


def _refusal(exc: keys.KeyRefused, base: str) -> str:
    return f"{exc} {base}{exc.page}" if exc.page else str(exc)


def _nobodys(base: str) -> str:
    """With project access on, a key that was made for a typed name opens nothing."""
    return _refusal(keys.KeyRefused(keys.NOBODYS), base)


def _no_access(exc: NoAccess, who: Caller, base: str) -> str:
    """The person can't click in an assistant, so it says where to ask for the project."""
    if who.person_id is None:
        return _nobodys(base)
    project = exc.project
    return (
        f"You don't have access to {project['name']} yet. Ask for it here: "
        f"{base}/projects/{project['key']} Once you have it, this works with the same MCP key."
    )


def _which_projects(db: Session, who: Caller, shown: int, base: str) -> dict[str, str]:
    """With project access on: why the list is short or empty, and where to ask for more."""
    if who.only_projects is None:
        return {}
    if who.person_id is None:
        return {"note": _nobodys(base)}
    if shown:
        return {"note": f"The projects that you have access to. Ask for others here: {base}"}
    waits = [
        c.project.name
        for c in access.mine(db, who).choices
        if c.request is not None and c.request.status == AccessStatus.waiting
    ]
    if waits:
        return {
            "note": "You have no project in LUMINA yet. You asked for "
            f"{', '.join(waits)}, and nobody has answered so far. See {base}"
        }
    return {"note": f"You have no project in LUMINA yet. Choose yours and ask for them: {base}"}


def _uuid(value: str, what: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value).strip())
    except ValueError:
        raise ToolError(f"{value!r} is not {what} id.") from None


def _project(db: Session, key: str) -> Project:
    project = projects.get_live_project_by_key(db, key.strip())
    if project.status == ProjectStatus.locked:
        reason = f": {project.locked_reason}" if project.locked_reason else ""
        raise ToolError(f"{project.name} is locked{reason}.")
    return project


def _model(db: Session, name: str | None) -> uuid.UUID | None:
    if not name:
        return None
    found = db.scalar(
        select(LlmModel).where(
            func.lower(LlmModel.name) == name.strip().lower(), LlmModel.enabled.is_(True)
        )
    )
    if found is None:
        names = db.scalars(select(LlmModel.name).where(LlmModel.enabled.is_(True))).all()
        raise ToolError(f"No model {name!r}. Models: {', '.join(names) or 'none'}.")
    return found.id


def _short(text: str | None, limit: int = MAX_TEXT) -> str:
    text = text or ""
    return text if len(text) <= limit else text[: limit - 1] + "…"


# --- Shapes ------------------------------------------------------------------------------


def _links(base: str, inv: Investigation) -> dict[str, str]:
    out = {"link": f"{base}/investigations/{inv.id}"}
    if inv.report_version:
        out["report_link"] = f"{base}/investigations/{inv.id}/report/{inv.report_version}"
    return out


def _brief(base: str, inv: Investigation) -> dict[str, Any]:
    return {
        "id": str(inv.id),
        "project": inv.project.key,
        "ticket": inv.ticket_key,
        "title": inv.title,
        "status": inv.status,
        "agent": inv.agent,
        "model": inv.model_name,
        "started_by": inv.started_by,
        "started_at": inv.created_at.isoformat(),
        "report_version": inv.report_version,
        "root_cause_label": inv.root_cause_label,
        "root_cause": _short(inv.root_cause, 600) if inv.root_cause else None,
        **_stages(inv),
        **_run(inv),
        **_files_deleted(inv),
        **_links(base, inv),
    }


def _software_versions(
    versions: list[GraphVersion] | None, default: GraphVersion | None
) -> dict[str, Any]:
    """Only for a project in which people can choose the software version (graphs/choice.py)."""
    if not versions:
        return {}
    return {
        "software_versions": [
            {
                "software_version": v.software_version or _unnamed(v),
                "code_graph": graphs.label(v),
                "default": default is not None and v.id == default.id,
            }
            for v in versions
        ]
    }


def _unnamed(version: GraphVersion) -> str:
    """How a graph without a software version is named to choose it."""
    return f"v{version.number}"


def _graph_of(db: Session, project: Project, software: str | None) -> uuid.UUID | None:
    """The graph of the software version that was named. None: LUMINA picks it."""
    if not software or not software.strip() or not choice.is_on(db):
        return None
    versions = choice.offered(db, project.id)
    found = choice.find([software], versions) or next(
        (v for v in versions if _unnamed(v) == choice.key(software)), None
    )
    if found is None:
        names = ", ".join(v.software_version or _unnamed(v) for v in versions) or "none"
        raise ToolError(f"LUMINA has no code graph of {software!r}. It has: {names}.")
    return found.id


def _code_of(db: Session, inv: Investigation) -> dict[str, Any]:
    """Which code the agent works with, when people can choose it."""
    version = db.get(GraphVersion, inv.graph_version_id) if inv.graph_version_id else None
    if version is None or inv.logs_versions is None:
        return {}
    other = choice.other_software(inv.logs_versions, version)
    note = f"The logs are from {other}, and LUMINA has no code of it, or another one was chosen."
    return {"code_graph": graphs.label(version), **({"code_graph_note": note} if other else {})}


def _stages(inv: Investigation) -> dict[str, Any]:
    """Which stages of the one flow run with the files it has, and why one is left out."""
    stages = [s.title if s.runs else f"Left out: {s.title}. {s.note}" for s in flow.of(inv)]
    return {"stages": stages} if stages else {}  # none: an older agent


def _run(inv: Investigation) -> dict[str, Any]:
    """Only for an investigation that was run more than once: which run this is, and whether it is
    the one that LUMINA's lists show."""
    if inv.run_group_id is None:
        return {}
    return {"run": inv.run_number, "run_used": inv.run_stands}


def _files_deleted(inv: Investigation) -> dict[str, Any]:
    """Only for an investigation whose log files were deleted: it can't be continued."""
    if inv.files_deleted_at is None:
        return {}
    return {
        "files_deleted_at": inv.files_deleted_at.isoformat(),
        "files_deleted_by": inv.files_deleted_by,
        "can_continue": False,
    }


def _attachment(item: tickets.Shown, rules: FileRules) -> dict[str, Any]:
    hint = attachment_hint(item.name, rules)
    return {
        "id": str(item.att.id),
        "filename": item.name,
        # LUMINA downloads all parts and puts them together: nobody has to name them.
        **({"split_into": [p.filename for p in item.parts]} if item.parts else {}),
        "size": item.size,
        "kind": hint.tag,
        "suggested": hint.suggested,
        "usable": not hint.locked,
    }


def _pick_name(source: str, top: str, member: str) -> str:
    folder = "ticket" if source == "attachment" else "uploads"
    return f"{folder}/{top}" + (f"/{member.replace(SEPARATOR, '/')}" if member else "")


def _flatten(node: dict[str, Any], out: list[dict[str, Any]]) -> None:
    if node["type"] == "file":
        out.append(node)
        return
    for child in node["children"]:
        _flatten(child, out)


class _Source:
    """One attachment or upload, and the files LUMINA can see in it."""

    def __init__(self, source: str, item_id: uuid.UUID, name: str, top: str) -> None:
        self.source, self.id, self.name, self.top = source, item_id, name, top
        self.state, self.error = "waiting", ""
        self.files: list[dict[str, Any]] = []

    def load(self, settings: Settings, stored: Any, rules: FileRules) -> None:
        if stored is None:
            return
        if stored.inventory_status in (InventoryStatus.pending, InventoryStatus.working):
            self.state = "looking inside"
            return
        if stored.inventory_status == InventoryStatus.failed:
            self.state, self.error = "failed", stored.inventory_error
            return
        tree = build_tree(
            self.name, stored_files.read_inventory(settings, stored.sha256), Classifier(rules)
        )
        if tree is None:
            self.state, self.error = "failed", "The file list is missing. Download it again."
            return
        self.state = "ready"
        found: list[dict[str, Any]] = []
        _flatten(tree, found)
        for f in found:
            self.files.append(
                {
                    "pick": _pick_name(self.source, self.top, f["id"]),
                    "member": f["id"],
                    "size": f["size"],
                    "suggested": bool(f["ticked"]),
                    "usable": not f["locked"],
                    "why": f["why_text"],
                }
            )

    def public(self, limit: int, text: str = "") -> dict[str, Any]:
        files = [f for f in self.files if text.lower() in f["pick"].lower()]
        files.sort(key=lambda f: (not f["suggested"], f["pick"]))
        shown = [{k: v for k, v in f.items() if k != "member"} for f in files[:limit]]
        out: dict[str, Any] = {
            "source": self.source,
            "id": str(self.id),
            "name": self.name,
            "state": self.state,
            "files": shown,
        }
        if self.error:
            out["error"] = self.error
        if len(files) > limit:
            out["more"] = f"{len(files) - limit} more files; pass `filter` to narrow the list."
        return out


def _unique(name: str, used: set[str]) -> str:
    candidate, n = name, 2
    while candidate.lower() in used:
        stem, dot, ext = name.partition(".")
        candidate = f"{stem} ({n}){dot}{ext}"
        n += 1
    used.add(candidate.lower())
    return candidate


def _sources(
    db: Session,
    settings: Settings,
    project: Project,
    ticket: Ticket | None,
    attachments: list[TicketAttachment],
    ups: list[Upload],
) -> list[_Source]:
    rules = FileRules.from_json(project.file_rules)
    used: dict[str, set[str]] = {"ticket": set(), "uploads": set()}
    out = []
    for att in attachments:
        name = tickets.shown_as(att).name
        src = _Source("attachment", att.id, name, _unique(name, used["ticket"]))
        if att.download_status == DownloadStatus.failed:
            src.state, src.error = "failed", att.download_error
        elif att.download_status == DownloadStatus.ready:
            src.load(settings, att.stored, rules)
        else:
            src.state = "downloading"
        out.append(src)
    for up in ups:
        src = _Source("upload", up.id, up.filename, _unique(up.filename, used["uploads"]))
        if up.status == "ready":
            src.load(settings, up.stored, rules)
        elif up.status in ("failed", "removed"):
            src.state, src.error = "failed", up.error or "The upload failed or was removed."
        else:
            src.state = "uploading" if up.status == "receiving" else "processing"
        out.append(src)
    return out


def _attachments(
    db: Session, project: Project, ticket: Ticket | None, wanted: list[str] | None
) -> list[TicketAttachment]:
    """The ticket's attachments by id or file name; by default the suggested ones. A split zip has
    the name and id of any of its parts."""
    if ticket is None:
        if wanted:
            raise ToolError("Attachments need a ticket: pass `ticket` too.")
        return []
    present = tickets.shown(ticket)
    if not wanted:
        rules = FileRules.from_json(project.file_rules)
        return [i.att for i in present if attachment_hint(i.name, rules).suggested]
    out = []
    for raw in wanted:
        raw = str(raw).strip()
        match = [i.att for i in present if raw in _ids(i)] or [
            i.att for i in present if raw.lower() in _names(i)
        ]
        if not match:
            raise ToolError(f"{raw!r} is not an attachment of {ticket.key}.")
        out.extend(m for m in match if m not in out)
    return out


def _ids(item: tickets.Shown) -> set[str]:
    return {str(a.id) for a in (item.att, *item.parts)}


def _names(item: tickets.Shown) -> set[str]:
    return {item.name.lower(), *(p.filename.lower() for p in item.parts)}


def _uploads(db: Session, project: Project, wanted: list[str] | None) -> list[Upload]:
    out = []
    for raw in wanted or []:
        up = db.get(Upload, _uuid(raw, "an upload"))
        if up is None or up.project_id != project.id:
            raise ToolError(f"Upload {raw} is not in {project.key}.")
        out.append(up)
    return out


def _with_good_runs(
    db: Session,
    project: Project,
    ticket: Ticket | None,
    good_runs: list[str] | None,
    atts: list[TicketAttachment],
    ups: list[Upload],
) -> None:
    """A good run is part of the investigation, also when only ``good_runs`` names it."""
    for raw in good_runs or []:
        name = raw.strip()
        try:
            up = db.get(Upload, uuid.UUID(name))
        except ValueError:
            up = None
        if up is not None and up.project_id == project.id:
            if up not in ups:
                ups.append(up)
            continue
        for item in tickets.shown(ticket) if ticket else []:
            if name.lower() in _ids(item) | _names(item) and item.att not in atts:
                atts.append(item.att)


def _good(
    found: list[_Source], picks: list[investigations.FilePick], good_runs: list[str] | None
) -> list[investigations.FilePick]:
    """The picks, with those marked that people named as a good run. A file that is only named there
    is picked too."""
    out = {(p.source, p.id, p.member): p for p in picks}
    for raw in good_runs or []:
        name = raw.strip().strip("/").removeprefix("inputs/").lower()
        whole = [s for s in found if name in (str(s.id), s.name.lower())]
        hits = [k for k in out if any(k[:2] == (s.source, s.id) for s in whole)]
        if whole and not hits:
            hits = [
                (s.source, s.id, f["member"])
                for s in whole
                for f in s.files
                if f["suggested"] and f["usable"]
            ]
        if not whole:
            hits = [
                (s.source, s.id, f["member"])
                for s in found
                for f in s.files
                if f["pick"].lower() == name
            ]
        if not hits:
            raise ToolError(
                f"good_runs: {raw!r} is none of the files. Name an upload id, an attachment or a "
                "pick from list_files."
            )
        for key in hits:
            out[key] = replace(out.get(key) or investigations.FilePick(*key), good_run=True)
    return list(out.values())


def _ticket(db: Session, project: Project, ref: str | None) -> Ticket | None:
    if not ref:
        return None
    ticket = db.scalar(
        select(Ticket).where(Ticket.project_id == project.id, Ticket.key == ref.strip().upper())
    )
    if ticket is None:
        try:
            ticket = db.get(Ticket, uuid.UUID(ref.strip()))
        except ValueError:
            ticket = None
    if ticket is None or ticket.project_id != project.id:
        raise ToolError(f"Fetch {ref} first with fetch_ticket.")
    return ticket


def _collect(
    db: Session,
    settings: Settings,
    project: Project,
    ticket: Ticket | None,
    attachments: list[TicketAttachment],
    ups: list[Upload],
) -> list[_Source]:
    """Ask for the downloads that are missing; the files LUMINA can see so far."""
    missing = [
        a.id
        for a in attachments
        if a.download_status
        not in (DownloadStatus.ready, DownloadStatus.queued, DownloadStatus.downloading)
    ]
    if ticket is not None and missing:
        tickets.request_downloads(db, settings, ticket, missing)
        db.commit()
        jobs.wake()
    return _sources(db, settings, project, ticket, attachments, ups)


def _not_ready(busy: list[_Source], tool: str) -> dict[str, Any]:
    return {
        "outcome": "files_not_ready",
        "waiting_for": [f"{s.name} ({s.state})" for s in busy],
        "next": f"Call {tool} again with the same arguments.",
    }


def _check_failed(found: list[_Source]) -> None:
    failed = [s for s in found if s.state == "failed"]
    if failed:
        raise ToolError(
            "These files can't be used: "
            + "; ".join(f"{s.name}: {s.error or 'failed'}" for s in failed)
        )


def _busy(found: list[_Source]) -> list[_Source]:
    return [s for s in found if s.state not in ("ready", "failed")]


async def _until(seconds: int, attempt: Callable[[bool], dict[str, Any] | None]) -> dict[str, Any]:
    """Run ``attempt`` in a worker thread once a second until it answers; its last call
    (``final=True``) must answer. Waiting in between holds no thread."""
    deadline = anyio.current_time() + max(0, min(seconds, MAX_WAIT))
    while True:
        final = anyio.current_time() >= deadline
        out = await anyio.to_thread.run_sync(attempt, final)
        if out is not None:
            return out
        await anyio.sleep(1)
        logs.waited(1)


# --- Events -------------------------------------------------------------------------------

SHOWN_EVENTS = {
    "message",
    "redirect",
    "redirect_state",
    "plan",
    "question",
    "answer",
    "report",
    "status",
    "turn_queued",
    "turn_started",
    "turn_finished",
    "compaction",
    "agent_changed",
    "cancel_requested",
    "files_added",
    "run_started",
    "run_used",
    "good_run",
    "good_run_marked",
    "source",
    no_report.KIND,
}


def _added(data: dict[str, Any]) -> dict[str, Any]:
    """The files that came with a message or an answer."""
    files = data.get("files") or []
    names = [f["path"] if "path" in f else f"and {f.get('more')} more" for f in files]
    return {"files": names} if names else {}


def _event(kind: str, data: dict[str, Any]) -> dict[str, Any] | None:
    if kind == "message":
        who = "LUMINA" if data.get("role") == "agent" else data.get("author", "")
        return {"from": who, "text": _short(data.get("text")), **_added(data)}
    if kind == "redirect":
        stop = data.get("kind") == RedirectKind.stop
        text = "Stop and write the report." if stop else _short(data.get("text"))
        return {"id": data.get("id"), "from": data.get("author", ""), "text": text}
    if kind == "redirect_state":
        return {"id": data.get("id"), "state": data.get("state")}
    if kind == "plan":
        todos = data.get("todos") or []
        return {"plan": [f"[{t.get('status', '')}] {t.get('content', '')}" for t in todos]}
    if kind == "question":
        items = (data.get("questions") or [])[:4]
        return {"questions": [i.get("text", "") for i in items]}
    if kind == "report":
        return {
            "version": data.get("version"),
            "label": data.get("label"),
            "root_cause": data.get("root_cause"),
        }
    if kind == "turn_finished":
        return {
            "turn": data.get("number"),
            "status": data.get("status"),
            "error": data.get("error") or "",
        }
    if kind in ("turn_queued", "turn_started"):
        return {"turn": data.get("number"), "by": data.get("by", "")}
    if kind in ("status", "files_added"):
        return {"text": _short(data.get("text"), 600)}
    if kind == "good_run":  # what the comparison with a good run showed
        if skipped := data.get("skipped"):
            return {"not_compared": skipped.get("path"), "reason": _short(skipped.get("reason"))}
        first = data.get("first") or {}
        return {
            "good_run": (data.get("good") or {}).get("path"),
            "compared": (data.get("problem") or {}).get("path"),
            "first_difference": first.get("title") or "",
            "summary": _short(data.get("summary")),
        }
    if kind == "good_run_marked":
        return {"by": data.get("by"), "good_run": data.get("good_run"), "files": data.get("files")}
    if kind == "source":  # from now on the agent has the source code, or hasn't any more
        if off := data.get("off"):
            return {"source_code": "off", "reason": _short(off)}
        return {"source_code": "on", "code_graph": data.get("graph"), "fits": data.get("fits")}
    if kind == no_report.KIND:  # someone asked for none: the reply is the result
        return {"by": data.get("by"), "words": data.get("words")}
    if kind == "compaction":
        return {"number": data.get("number"), "kind": data.get("kind")}
    if kind == "agent_changed":
        return {"from": data.get("from"), "to": data.get("to"), "by": data.get("by")}
    if kind == "answer":
        return {"by": data.get("by", ""), **_added(data)}
    if kind == "run_started":
        return {k: data.get(k) for k in ("id", "number", "by", "model")}
    if kind == "run_used":
        return {k: data.get(k) for k in ("number", "by")}
    return {}


def _events(db: Session, inv: Investigation, after: int) -> tuple[list[dict[str, Any]], int, int]:
    rows = trace.events_after(db, inv.id, after, 5000)
    shown, tools = [], 0
    for e in rows:
        if e.kind == "tool_call":
            tools += 1
        if e.kind not in SHOWN_EVENTS:
            continue
        item = _event(e.kind, dict(e.data or {}))
        if item is None:
            continue
        shown.append({"n": e.id, "kind": e.kind, **item})
    last = rows[-1].id if rows else after
    return shown[-MAX_EVENTS:], tools, last


ACTIVE = ("preparing", "queued", "running", "waiting")


def _status(db: Session, base: str, inv: Investigation, after: int) -> dict[str, Any]:
    events, tools, last = _events(db, inv, after)
    turn_rows = db.scalars(
        select(Turn).where(Turn.investigation_id == inv.id).order_by(Turn.number.desc()).limit(5)
    ).all()
    out: dict[str, Any] = {
        **_brief(base, inv),
        "status_detail": inv.status_detail,
        "done": inv.status not in ACTIVE,
        "turns": [
            {
                "number": t.number,
                "kind": t.kind,
                "status": t.status,
                "by": t.requested_by,
                "via": t.channel,
                "error": t.error,
            }
            for t in reversed(turn_rows)
        ],
        "events": events,
        "tool_calls_since": tools,
        "after": last,
        "cost": float(inv.cost or 0),
    }
    question = turns.open_question(db, inv)
    if question is not None:
        out["question"] = (
            "The agent asked a question in the web app (a turn started there). Answer it on "
            f"the investigation page: {out['link']}"
        )
    if out["done"]:
        reply = _last_reply(db, inv)
        unwanted = no_report.said_so(db, inv)  # then the reply has the whole analysis
        if reply:
            out["last_reply"] = _short(reply, MAX_REPLY if unwanted else MAX_TEXT)
        if inv.report_version:
            out["next"] = "Read the result with get_report."
        elif unwanted:
            out["next"] = (
                "No report, as asked: last_reply is the result. If the person wants the report "
                f"after all, call send_message with the text '{no_report.WRITE_NOW}'"
            )
        else:
            out["next"] = "No report yet."
    else:
        out["next"] = f"Call get_status again with after={last} and wait_seconds=60."
    return out


# --- The server ---------------------------------------------------------------------------


def build(settings: Settings) -> MCPServer:
    mcp = MCPServer(
        "LUMINA",
        title="LUMINA",
        description="Investigates bugs from their logs and the code, and writes one report with "
        "the cause and a fault tree.",
        instructions=INSTRUCTIONS,
        version=__version__,
        log_level=None,  # LUMINA's own logging stays as it is
    )

    @mcp.tool(title="List the projects", annotations=READS)
    def list_projects(ctx: Context) -> dict[str, Any]:
        """The projects you can investigate in, with their model and code graph.
        Start here: every other tool needs a project key."""
        with _session(settings, ctx) as (db, user):
            items = projects.list_projects(db)
            live = graphs.live_by_project(db, [p.id for p in items])
            several = choice.by_project(db, live)
            models = db.scalars(
                select(LlmModel.name).where(LlmModel.enabled.is_(True)).order_by(LlmModel.name)
            ).all()
            return {
                "you": user.name,
                "projects": [
                    {
                        "key": p.key,
                        "name": p.name,
                        "tracker": p.tracker_type,
                        "default_model": p.default_model.name
                        if p.default_model and p.default_model.enabled
                        else None,
                        "code_graph": graphs.label(live[p.id]) if p.id in live else None,
                        **_software_versions(several.get(p.id), live.get(p.id)),
                        "locked": p.status == ProjectStatus.locked,
                        "locked_reason": p.locked_reason or "",
                    }
                    for p in items
                ],
                "models": list(models),
                **_which_projects(db, user, len(items), _base_url(settings, ctx)),
            }

    @mcp.tool(title="Fetch a ticket", annotations=FETCHES)
    def fetch_ticket(
        ctx: Context,
        project: Annotated[str, Field(description="Project key, e.g. SUZ")],
        ticket: Annotated[str, Field(description="Ticket key (SUZ-4821) or its link")],
        refresh: Annotated[
            bool, Field(description="Fetch again even if fetched minutes ago")
        ] = False,
    ) -> dict[str, Any]:
        """Fetch a ticket from the project's tracker (Jira or RTC): summary, description,
        comments, attachments (with the ones LUMINA suggests) and earlier investigations of
        it (get_investigation has their details). If there are earlier ones, ask the person
        whether to start a new investigation or continue one before starting."""
        with _session(settings, ctx) as (db, user):
            proj = _project(db, project)
            t = tickets.fetch(db, settings, proj, ticket, user.name, refresh)
            db.commit()
            base = _base_url(settings, ctx)
            rules = FileRules.from_json(proj.file_rules)
            previous = investigations.previous_for_ticket(db, proj, t.key)
            return {
                "key": t.key,
                "url": t.url,
                "summary": t.summary,
                "description": _short(t.description, 20_000),
                "status": t.status,
                "priority": t.priority,
                "component": t.component,
                "reporter": t.reporter,
                **({"software_versions": t.versions} if t.versions and choice.is_on(db) else {}),
                "comments": [
                    {
                        "id": str(c.get("id")),
                        "author": c.get("author", ""),
                        "text": _short(c.get("body") or "", 1500),
                        # The summary of an earlier report, not something a person saw.
                        **({"by_lumina": True} if by_lumina(c.get("body") or "") else {}),
                    }
                    for c in (t.comments or [])
                ],
                "attachments": [_attachment(i, rules) for i in tickets.shown(t)],
                "earlier_investigations": [_brief(base, i) for i in previous],
            }

    @mcp.tool(title="List the log files", annotations=FETCHES)
    async def list_files(
        ctx: Context,
        project: Annotated[str, Field(description="Project key")],
        ticket: Annotated[str | None, Field(description="Ticket key, fetched before")] = None,
        attachments: Annotated[
            list[str] | None,
            Field(description="Attachment ids or file names; default: the suggested ones"),
        ] = None,
        uploads: Annotated[list[str] | None, Field(description="Upload ids")] = None,
        filter: Annotated[str, Field(description="Only files whose path contains this")] = "",
        wait_seconds: Annotated[
            int, Field(ge=0, le=MAX_WAIT, description="Wait this long for downloads")
        ] = 30,
    ) -> dict[str, Any]:
        """Download attachments (if needed) and list the files in them and in uploads,
        archives opened. Each file has a `pick` to pass to start_investigation or
        send_message; `suggested` ones are what LUMINA would use by default."""

        def attempt(final: bool) -> dict[str, Any] | None:
            with _session(settings, ctx) as (db, _user):
                proj = _project(db, project)
                t = _ticket(db, proj, ticket)
                atts = _attachments(db, proj, t, attachments)
                ups = _uploads(db, proj, uploads)
                if not atts and not ups:
                    raise ToolError("Nothing to list: name attachments or uploads.")
                found = _collect(db, settings, proj, t, atts, ups)
                ready = not _busy(found)
                if not ready and not final:
                    return None
                return {
                    "ready": ready,
                    "sources": [s.public(MAX_FILES, filter) for s in found],
                    "next": "Pass the picks you want to start_investigation or send_message "
                    "(or none for the suggested files)."
                    if ready
                    else "Still downloading or looking inside: call list_files again.",
                }

        return await _until(wait_seconds, attempt)

    @mcp.tool(title="Upload a small text file", annotations=ADDS)
    def upload_text(
        ctx: Context,
        project: Annotated[str, Field(description="Project key")],
        filename: Annotated[str, Field(description="File name, e.g. device.log")],
        text: Annotated[str, Field(description="The file's text, at most 2 MB")],
    ) -> dict[str, Any]:
        """Upload a small text file (a log you have at hand), for a new investigation or to
        add it to one that exists. For big or binary files use create_upload."""
        data = text.encode("utf-8")
        if len(data) > MAX_UPLOAD_TEXT:
            raise ToolError("That is more than 2 MB: use create_upload and curl.")
        with _session(settings, ctx) as (db, user):
            proj = _project(db, project)
            up = uploads.create(db, settings, proj, filename, len(data), user.name)
            db.flush()
            path = uploads.part_path(settings, up.id)
            with open(path, "r+b") as f:
                f.write(data)
            up.received = len(data)
            uploads.complete(db, up)
            db.commit()
            jobs.wake()
            return {
                "upload_id": str(up.id),
                "filename": up.filename,
                "size": up.size,
                "next": "Pass the upload id in `uploads` of start_investigation, or of "
                "send_message to add the file to an investigation that exists.",
            }

    @mcp.tool(title="Upload a file", annotations=ADDS)
    def create_upload(
        ctx: Context,
        project: Annotated[str, Field(description="Project key")],
        filename: Annotated[str, Field(description="File name as it should appear")],
        size: Annotated[int, Field(ge=0, description="Exact size in bytes")],
        parts: Annotated[
            dict[str, int] | None,
            Field(
                description="Only for a zip split into parts (x.001, x.002, x.zip or x.z01, "
                "x.zip): the name and exact size of every part. filename is then x.zip, size the "
                "sum"
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Start an upload of a local file (any size, archives too). Run the returned curl
        commands, `on_windows` those for Windows. Then use the upload id in start_investigation, or
        in send_message to add the file to an investigation that exists."""
        with _session(settings, ctx) as (db, user):
            proj = _project(db, project)
            names = split_zip.in_order(list(parts or {}))
            if len(names) != len(parts or {}):
                raise ToolError("`parts` has files that are not parts of the split zip.")
            pieces = [(n, (parts or {})[n]) for n in names]
            up = uploads.create(db, settings, proj, filename, size, user.name, pieces)
            db.commit()
            base = _base_url(settings, ctx)
            url = f"{base}/api/v1/uploads/{up.id}"
            # With company sign-in on, curl has no sign-in: the address itself is the proof.
            key = ""
            if people.sign_in_required(db):
                key = f"key={uploads.link_key(settings, up.id)}"
            puts, offset = [], 0
            for name, n in pieces or [(filename, size)]:
                puts.append((name, f"{url}?offset={offset}" + (f"&{key}" if key else "")))
                offset += n
            done = f"{url}/complete" + (f"?{key}" if key else "")
            look = url + (f"?{key}" if key else "")
            return {
                "upload_id": str(up.id),
                # -T sends the file while it reads it; --data-binary loads all of it into memory.
                **{
                    system: [
                        *(f'{curl} -sf -T "<path to {name}>" "{put}"' for name, put in puts),
                        f'{curl} -sf -X POST "{done}"',
                    ]
                    for system, curl in (("commands", "curl"), ("on_windows", "curl.exe"))
                },
                "note": f'If one is cut off, GET "{look}" to see `received`, and send '
                "the rest from there: with offset=<received>."
                + (" The parts have to arrive in this order, one after the other." * bool(pieces)),
            }

    @mcp.tool(title="Start an investigation", annotations=ADDS)
    async def start_investigation(
        ctx: Context,
        project: Annotated[str, Field(description="Project key")],
        ticket: Annotated[str | None, Field(description="Ticket key, fetched before")] = None,
        description: Annotated[
            str, Field(description="The bug; default: the ticket's summary and description")
        ] = "",
        attachments: Annotated[
            list[str] | None,
            Field(
                description="Attachment ids or names; default: the suggested ones. An empty "
                "list starts without files"
            ),
        ] = None,
        uploads: Annotated[list[str] | None, Field(description="Upload ids")] = None,
        files: Annotated[
            list[str] | None,
            Field(description="Picks from list_files; default: the suggested files"),
        ] = None,
        good_runs: GoodRuns = None,
        comments: Annotated[
            list[str] | Literal["none", "all"],
            Field(description="Ticket comments to give the agent: none, all, or their ids"),
        ] = "none",
        request: Annotated[
            str,
            Field(
                description="An instruction that the agent follows: what to look at first, "
                "another way to check, what not to use, the expected behaviour, or 'no report, "
                "just the analysis' (then last_reply of get_status is the result)"
            ),
        ] = "",
        model: Annotated[
            str | None, Field(description="Model name; default: the project's")
        ] = None,
        software_version: Annotated[
            str | None,
            Field(
                description="The software the logs are from. Only for a project with "
                "software_versions in list_projects: one of those. Leave it out to take the "
                "ticket's, or the default if LUMINA has no code of it"
            ),
        ] = None,
        mode: Annotated[
            Literal["ask", "new"],
            Field(
                description="ask: if the ticket was investigated before, return those "
                "instead of starting. new: start anyway."
            ),
        ] = "ask",
        wait_seconds: Annotated[
            int, Field(ge=0, le=MAX_WAIT, description="Wait this long for downloads")
        ] = 60,
    ) -> dict[str, Any]:
        """Start an investigation of a ticket, with its logs, with uploaded files, or without
        any. LUMINA picks the stages from what there is and answers with them. It runs in the
        background: follow it with get_status. The agent asks no questions over MCP; it states
        its assumptions in the report instead."""

        def attempt(final: bool) -> dict[str, Any] | None:
            with _session(settings, ctx) as (db, user):
                proj = _project(db, project)
                base = _base_url(settings, ctx)
                t = _ticket(db, proj, ticket)
                if t is not None and mode == "ask":
                    previous = investigations.previous_for_ticket(db, proj, t.key)
                    if previous:
                        return {
                            "outcome": "already_investigated",
                            "earlier_investigations": [_brief(base, i) for i in previous],
                            "next": "Ask the person: start a new investigation (call again with "
                            "mode='new') or continue an earlier one (send_message with its id). "
                            "get_investigation shows what an earlier one found.",
                        }
                atts = (
                    _attachments(db, proj, t, attachments)
                    if attachments is None or attachments
                    else []
                )
                ups = _uploads(db, proj, uploads)
                _with_good_runs(db, proj, t, good_runs, atts, ups)
                unsure = attachments is None and t is not None and t.attachments
                if unsure and not atts and not ups:
                    raise ToolError(
                        "LUMINA suggests none of the ticket's attachments. Name the ones with "
                        "the logs, or pass attachments=[] to start without logs."
                    )
                found = _collect(db, settings, proj, t, atts, ups)
                busy = _busy(found)
                if busy and not final:
                    return None
                if busy:
                    return _not_ready(busy, "start_investigation")
                if not files:
                    _check_failed(found)
                # Files were named, so a start without any would not be what was asked for.
                picks = _good(found, _choose(found, files, needed=bool(found)), good_runs)
                if description.strip():
                    text = description
                elif t is not None:
                    text = "\n\n".join(x for x in (t.summary, t.description) if x)
                else:
                    raise ToolError("Describe the bug: there is no ticket to take it from.")
                comment_ids = _comment_ids(t, comments)
                inv = investigations.create(
                    db,
                    settings,
                    project=proj,
                    user=user,
                    ticket_id=t.id if t else None,
                    description=text,
                    additional_request=request,
                    agent=AgentType.flow,
                    model_id=_model(db, model),
                    comment_ids=comment_ids,
                    files=picks,
                    started_via=CHANNEL,
                    graph_version_id=_graph_of(db, proj, software_version),
                )
                db.commit()
                jobs.wake()
                files_used = db.scalars(
                    select(InvestigationFile.input_path)
                    .where(InvestigationFile.investigation_id == inv.id)
                    .order_by(InvestigationFile.position)
                ).all()
                return {
                    "outcome": "started",
                    **_brief(base, inv),
                    **_code_of(db, inv),
                    "files": list(files_used),
                    "next": "Follow it with get_status(investigation_id, wait_seconds=60).",
                    **_was_it_right(db, user, base),
                }

        return await _until(wait_seconds, attempt)

    @mcp.tool(title="See how far it is", annotations=READS)
    async def get_status(
        ctx: Context,
        investigation_id: Annotated[str, Field(description="The investigation's id")],
        after: Annotated[
            int, Field(ge=0, description="Only events after this number (from the last call)")
        ] = 0,
        wait_seconds: Annotated[
            int, Field(ge=0, le=MAX_WAIT, description="Wait this long for something new")
        ] = 0,
    ) -> dict[str, Any]:
        """Where an investigation is: status, the agent's messages, plan, reports and
        errors since `after`, and its last reply once it is done."""
        inv_id = _uuid(investigation_id, "an investigation")

        def attempt(final: bool) -> dict[str, Any] | None:
            with _session(settings, ctx) as (db, _user):
                inv = investigations.get_investigation(db, inv_id)
                newest = db.scalar(
                    select(func.max(Event.id)).where(
                        Event.investigation_id == inv.id, Event.kind.in_(SHOWN_EVENTS)
                    )
                )
                if (newest or 0) <= after and inv.status in ACTIVE and not final:
                    return None
                return _status(db, _base_url(settings, ctx), inv, after)

        return await _until(wait_seconds, attempt)

    @mcp.tool(title="Read the report", annotations=READS)
    def get_report(
        ctx: Context,
        investigation_id: Annotated[str, Field(description="The investigation's id")],
        version: Annotated[int, Field(ge=0, description="Report version; 0 = the latest")] = 0,
        full: Annotated[bool, Field(description="The whole report content as JSON")] = False,
    ) -> dict[str, Any]:
        """A report: root cause with its label, summary, findings, what to do next, and the
        link to the HTML report. `items` names what review_report can relabel. `gaps` says
        which logs or data are missing: add them with send_message."""
        inv_id = _uuid(investigation_id, "an investigation")
        with _session(settings, ctx) as (db, user):
            inv = investigations.get_investigation(db, inv_id)
            report = reports.get_report(db, inv, version)
            reports.record_view(db, report, user, "mcp")
            db.commit()
            base = _base_url(settings, ctx)
            content = report.content or {}
            out: dict[str, Any] = {
                "investigation_id": str(inv.id),
                "version": report.version,
                "latest_version": inv.report_version,
                "template": f"{report.template_id} v{report.template_version}",
                "root_cause_label": report.root_cause_label,
                "root_cause": report.root_cause,
                "summary": report.summary,
                "made_by": report.requested_by,
                "made_at": report.created_at.isoformat(),
                "link": f"{base}/investigations/{inv.id}/report/{report.version}",
                "items": [
                    {"item": k, "title": title, "label": label}
                    for k, (title, label) in reports.labelled_items(report).items()
                ],
            }
            if full:
                out["content"] = content
            else:
                for key in ("next_steps", "gaps", "assumptions"):
                    if content.get(key):
                        out[key] = content[key]
                if compared := good_run.brief(content.get(good_run.KEY)):
                    out["good_run"] = compared
                tree = content.get("fault_tree")
                if tree:
                    analysis = tree.get("analysis") or {}
                    out["fault_tree"] = {
                        "events": len((tree.get("tree") or {}).get("events") or {}),
                        "cut_sets": analysis.get("cut_sets"),
                        "json": f"{base}/api/v1/investigations/{inv.id}/reports/"
                        f"{report.version}/fault-tree.json",
                    }
            return out

    @mcp.tool(title="Read an earlier investigation", annotations=READS)
    def get_investigation(
        ctx: Context,
        investigation: Annotated[
            str,
            Field(
                description="The investigation's id or LUMINA link, or a ticket key or link: "
                "then its newest investigation with a report"
            ),
        ],
        project: Annotated[
            str | None,
            Field(description="Project key, if several projects have a ticket with this key"),
        ] = None,
        include: Annotated[
            list[details.Part] | None,
            Field(
                description="Parts to return. report: all its sections; evidence: the log "
                "lines, code and results it cites; fault_tree: its events; files: the input "
                "files; conversation: the chat, questions and answers; steps: every tool call "
                "of the agent; notes: the agent's own notes. Default: report, evidence, "
                "fault_tree if there is one, files"
            ),
        ] = None,
        version: Annotated[int, Field(ge=0, description="Report version; 0 = the latest")] = 0,
        page: Annotated[int, Field(ge=1, description="Page of the parts that have several")] = 1,
    ) -> dict[str, Any]:
        """The details of an investigation LUMINA already did, without starting anything: what
        was asked, the report with the log lines it cites, the input files and, on request,
        the chat, the agent's steps and its notes. `available` counts what there is. Long
        parts come in pages. Works for finished, failed and cancelled ones."""
        with _session(settings, ctx) as (db, user):
            proj = projects.get_live_project_by_key(db, project.strip()) if project else None
            inv, others, linked = details.find(db, investigation, proj)
            version = version or linked
            has_report = bool(version or inv.report_version)
            report = reports.get_report(db, inv, version) if has_report else None
            wanted = include or details.default_parts(report)
            base = _base_url(settings, ctx)
            root = investigations.workspace(settings, inv.id)
            tree_link = ""
            if report is not None:
                report_url = f"{base}/api/v1/investigations/{inv.id}/reports/{report.version}"
                tree_link = f"{report_url}/fault-tree.json"
            shown = details.parts(db, inv, report, root, wanted, page, tree_link)
            out: dict[str, Any] = _brief(base, inv)
            if report is not None:
                # The report shown, which may be an older one than the investigation's latest.
                out |= {
                    "report_version": report.version,
                    "latest_version": inv.report_version,
                    "root_cause_label": report.root_cause_label,
                    "root_cause": _short(report.root_cause, 600),
                    "report_link": f"{base}/investigations/{inv.id}/report/{report.version}",
                }
            if page == 1:
                out |= {
                    "status_detail": inv.status_detail,
                    "ticket_link": details.ticket_link(db, inv),
                    "description": _short(inv.description, 6000),
                    "request": _short(inv.additional_request),
                    "code_graph": report.graph_label if report is not None else "",
                    "cost": float(inv.cost or 0),
                    "report_versions": [
                        {
                            "version": r.version,
                            "made_at": r.created_at.isoformat(),
                            "asked_by": r.requested_by,
                            "agent": r.agent,
                            "model": r.model_name,
                            "root_cause_label": r.root_cause_label,
                            "root_cause": _short(r.root_cause, 300),
                        }
                        for r in reports.list_reports(db, inv)
                    ],
                    "available": details.available(db, inv, report, root),
                    "other_investigations": [
                        {
                            "id": str(i.id),
                            "status": i.status,
                            "model": i.model_name,
                            **_run(i),
                            "started_by": i.started_by,
                            "started_at": i.created_at.isoformat(),
                            "root_cause_label": i.root_cause_label,
                            "root_cause": _short(i.root_cause, 300) if i.root_cause else None,
                        }
                        for i in others[:10]
                    ],
                }
            out |= shown
            out["next"] = _details_next(inv, shown, page)
            if report is not None and page == 1 and details.REPORT_PARTS & shown.keys():
                reports.record_view(db, report, user, "mcp")
            return out

    @mcp.tool(title="Continue an investigation", annotations=ADDS)
    async def send_message(
        ctx: Context,
        investigation_id: Annotated[str, Field(description="The investigation's id")],
        text: Annotated[
            str,
            Field(
                description="A follow-up, what you know, or a correction. With files: what they "
                "are and what to look for"
            ),
        ] = "",
        uploads: Annotated[
            list[str] | None, Field(description="Upload ids of files to add")
        ] = None,
        attachments: Annotated[
            list[str] | None,
            Field(
                description="Attachments of its ticket to add, ids or names (fetch_ticket with "
                "refresh=true shows new ones)"
            ),
        ] = None,
        files: Annotated[
            list[str] | None,
            Field(
                description="Picks from list_files, called with the same uploads and "
                "attachments; default: the suggested files"
            ),
        ] = None,
        good_runs: GoodRuns = None,
        gap: Annotated[
            str,
            Field(
                description="If the files are what the report misses: the `missing` text of that "
                "item of get_report's `gaps`, word for word"
            ),
        ] = "",
        model: Annotated[str | None, Field(description="Switch to this model")] = None,
        now: Annotated[
            bool,
            Field(
                description="While it works: the agent reads this after its current step, not "
                "after its turn, and changes direction. Only text, and only for the person who "
                "started the investigation"
            ),
        ] = False,
        wait_seconds: Annotated[
            int, Field(ge=0, le=MAX_WAIT, description="Wait this long for the files")
        ] = 60,
    ) -> dict[str, Any]:
        """Continue an investigation: the agent works on your message as its next turn
        (after any running one) and updates the report. Log files can come with it: the
        agent reads them next to the ones it has. good_runs also takes the paths
        (/inputs/...) of files that it has already. Follow it with get_status."""
        inv_id = _uuid(investigation_id, "an investigation")
        if now and (uploads or attachments or files or good_runs or model):
            raise ToolError(
                "Files and another model come with a new turn: send them without now, or only "
                "the text with it."
            )

        def redirect(db: Session, inv: Investigation, user: Caller) -> dict[str, Any]:
            after = _last_event(db, inv)
            sent = redirects.send(db, inv, user, False, text, CHANNEL)
            more = f"Call get_status with after={after} and wait_seconds=60."
            if isinstance(sent, Turn):  # it doesn't work any more: the next turn, as without now
                return _sent(sent, after)
            return {
                "outcome": "waiting",
                "id": str(sent.id),
                "after": after,
                "next": f"The agent reads it after its current step. {more}",
            }

        def attempt(final: bool) -> dict[str, Any] | None:
            with _session(settings, ctx) as (db, user):
                inv = investigations.get_investigation(db, inv_id)
                if now:
                    return redirect(db, inv, user)
                picks: list[investigations.FilePick] = []
                here = {good_runs_of.path_of(f) for f in inv.files}
                known = [g for g in good_runs or [] if g.strip() in here]
                new_good = [g for g in good_runs or [] if g not in known]
                if uploads or attachments or new_good:
                    turns.check_may_go_on(db, inv)
                    t = db.get(Ticket, inv.ticket_id) if inv.ticket_id else None
                    atts = _attachments(db, inv.project, t, attachments) if attachments else []
                    ups = _uploads(db, inv.project, uploads)
                    _with_good_runs(db, inv.project, t, new_good, atts, ups)
                    found = _collect(db, settings, inv.project, t, atts, ups)
                    busy = _busy(found)
                    if busy and not final:
                        return None
                    if busy:
                        return _not_ready(busy, "send_message")
                    if not files:
                        _check_failed(found)
                    have = {(f.source, f.source_id, f.member) for f in inv.files}
                    picks = [
                        replace(p, gap=gap.strip())
                        for p in _good(found, _choose(found, files), new_good)
                        if files or (p.source, p.id, p.member) not in have
                    ]
                    if not picks:
                        raise ToolError("These files are in the investigation already.")
                elif files:
                    raise ToolError("Name the uploads or attachments that these files are in.")
                after = _last_event(db, inv)
                if known and not text.strip() and not picks:
                    raise ToolError("Say in text what the agent should do with the good run.")
                if known:
                    good_runs_of.mark(db, inv, user, [g.strip() for g in known], True)
                turn = added_files.send(
                    db, settings, inv, user, text, picks, _model(db, model), CHANNEL
                )
                out = _sent(turn, after)
                added = [f"/inputs/{f.input_path}" for f in inv.files if f.turn_id == turn.id]
                return {**out, "files": added} if added else out

        return await _until(wait_seconds, attempt)

    @mcp.tool(title="Correct labels in the report", annotations=ADDS)
    def review_report(
        ctx: Context,
        investigation_id: Annotated[str, Field(description="The investigation's id")],
        version: Annotated[int, Field(ge=1, description="The report version you reviewed")],
        changes: Annotated[
            list[dict[str, str]] | None,
            Field(
                description="Label changes: {item, label, why}; item from get_report's "
                "items; label confirmed, hypothesis or ruled_out (no_data for fault-tree "
                "events, which also take disposition no_defect, fix_needed or more_logs, "
                "and notes)"
            ),
        ] = None,
        comment: Annotated[str, Field(description="Anything else for the agent")] = "",
    ) -> dict[str, Any]:
        """An engineer's review of a report: changed labels and a comment go to the agent,
        which checks them against the evidence and writes the next report version."""
        inv_id = _uuid(investigation_id, "an investigation")
        with _session(settings, ctx) as (db, user):
            inv = investigations.get_investigation(db, inv_id)
            report = reports.get_report(db, inv, version)
            after = _last_event(db, inv)
            clean = [
                {
                    "item": str(c.get("item", "")),
                    "label": str(c.get("label", "")),
                    "why": str(c.get("why", "")),
                    "disposition": c.get("disposition") or None,
                    "notes": str(c.get("notes", "")),
                }
                for c in changes or []
            ]
            turn = reports.review(
                db,
                inv,
                report,
                user,
                clean,
                comment,
                None,
                investigations.workspace(settings, inv.id),
                CHANNEL,
            )
            return {
                "turn": turn.number,
                "after": after,
                "next": f"Call get_status with after={after} and wait_seconds=60.",
            }

    @mcp.tool(title="Stop, and write the report", annotations=ADDS)
    def stop_and_report(
        ctx: Context,
        investigation_id: Annotated[str, Field(description="The investigation's id")],
    ) -> dict[str, Any]:
        """Stop the search of a working agent after its current step: it writes the report with
        what it has, and says in `gaps` what it didn't check. Only the person who started the
        investigation can do this. Follow it with get_status."""
        inv_id = _uuid(investigation_id, "an investigation")
        with _session(settings, ctx) as (db, user):
            inv = investigations.get_investigation(db, inv_id)
            after = _last_event(db, inv)
            redirects.stop(db, inv, user, False, CHANNEL)
            return {
                "outcome": "stopping",
                "after": after,
                "next": f"Call get_status with after={after} and wait_seconds=60.",
            }

    @mcp.tool(
        title="Cancel an investigation",
        annotations={"readOnlyHint": False, "destructiveHint": True},
    )
    def cancel_investigation(
        ctx: Context,
        investigation_id: Annotated[str, Field(description="The investigation's id")],
    ) -> dict[str, Any]:
        """Stop the running turn and drop queued ones, without a report (stop_and_report writes
        one). Only the person who started the investigation can cancel it."""
        inv_id = _uuid(investigation_id, "an investigation")
        with _session(settings, ctx) as (db, user):
            inv = investigations.get_investigation(db, inv_id)
            count = turns.cancel(db, inv, user, is_admin=False)
            return {"cancelled_turns": count}

    @mcp.tool(title="Rate the root cause", annotations=FETCHES)
    def rate_root_cause(
        ctx: Context,
        investigation_id: Annotated[str, Field(description="The investigation's id")],
        verdict: Annotated[
            Literal["right", "partly", "wrong", "not_known_yet"],
            Field(description="What the person said. not_known_yet: LUMINA asks again later"),
        ],
        comment: Annotated[
            str,
            Field(
                description="For partly and wrong: what the cause really was, or what was "
                "missing, in the person's own words"
            ),
        ] = "",
        version: Annotated[int, Field(ge=0, description="Report version; 0 = the latest")] = 0,
    ) -> dict[str, Any]:
        """Save if the root cause of a report was right, once the person knows the real one. Only
        the person can say that: ask them, and never answer from what you think or read. They can
        say it at any time, and change it later."""
        inv_id = _uuid(investigation_id, "an investigation")
        with _session(settings, ctx) as (db, user):
            inv = investigations.get_investigation(db, inv_id)
            if verdict == "not_known_yet":
                feedback.put_off(db, inv, user, feedback.LATER)
                return {"saved": verdict, "next": "Tell the person that LUMINA asks again later."}
            report = reports.get_report(db, inv, version)
            feedback.answer(db, inv, report, user, verdict, comment, CHANNEL)
            return {"saved": verdict, "version": report.version}

    @mcp.tool(title="Search investigations", annotations=READS)
    def search_investigations(
        ctx: Context,
        text: Annotated[str, Field(description="Words in the title, ticket or root cause")] = "",
        project: Annotated[str | None, Field(description="Project key")] = None,
        status: Annotated[
            Literal["active", "completed", "failed", "cancelled"] | None,
            Field(description="Only this status"),
        ] = None,
        label: Annotated[
            Literal["confirmed", "hypothesis", "none"] | None,
            Field(description="Root cause label; none = no report yet"),
        ] = None,
        mine: Annotated[
            bool, Field(description="Only those that the person of this MCP key started")
        ] = False,
        started_by: Annotated[str | None, Field(description="Another person's name")] = None,
        days: Annotated[int | None, Field(ge=1, le=3650, description="Last N days")] = None,
        limit: Annotated[int, Field(ge=1, le=50)] = 20,
    ) -> dict[str, Any]:
        """Find investigations (newest first), e.g. earlier ones of a similar bug, or the person's
        own with mine=true. Read one with get_investigation."""
        with _session(settings, ctx) as (db, user):
            proj = projects.get_live_project_by_key(db, project) if project else None
            rows, total = investigations.search(
                db,
                investigations.Filters(
                    q=text[:200],
                    project=proj,
                    status=status,
                    label=label,
                    started_by=started_by,
                    mine=user if mine else None,
                    days=days,
                ),
                limit=limit,
                offset=0,
            )
            base = _base_url(settings, ctx)
            return {"total": total, "investigations": [_brief(base, r) for r in rows]}

    @mcp.prompt()
    def investigate(project: str, ticket: str) -> str:
        """Investigate a ticket with LUMINA and bring back the report."""
        return (
            f"Use LUMINA to investigate ticket {ticket} in project {project}. Fetch the "
            "ticket first. If it was investigated before, show me those investigations and "
            "ask whether to start a new one or continue one. Then start it, follow it with "
            "get_status until it is done, and give me the root cause with its label, the "
            "summary, the next steps and the report link."
        )

    return mcp


def _details_next(inv: Investigation, shown: dict[str, Any], page: int) -> str:
    """What the assistant can do after ``get_investigation``."""
    out = []
    if inv.status in ACTIVE:
        out.append("It is still running: follow it with get_status.")
    more = [k for k, v in shown.items() if isinstance(v, dict) and v.get("pages", 0) > page]
    if more:
        out.append(f"More of {', '.join(more)}: call again with include={more}, page={page + 1}.")
    if shown.get("not_shown"):
        out.append(
            f"This answer was full: call again with include={shown['not_shown']}, page={page}."
        )
    if inv.files_deleted_at is not None:
        out.append(
            "Its log files were deleted, so it can't be continued (send_message is refused): "
            "start_investigation with mode='new' looks into the ticket again."
        )
    else:
        out.append("To ask about it or continue it, use send_message with its id.")
    return " ".join(out)


def _last_reply(db: Session, inv: Investigation) -> str:
    """The agent's latest reply in the chat."""
    rows = db.scalars(
        select(Event)
        .where(Event.investigation_id == inv.id, Event.kind == "message")
        .order_by(Event.id.desc())
        .limit(50)
    )
    for e in rows:
        if (e.data or {}).get("role") == "agent":
            return str((e.data or {}).get("text") or "")
    return ""


def _was_it_right(db: Session, who: Caller, base: str) -> dict[str, Any]:
    """The question that the web app asks before a new investigation, by the same rules: about the
    last one with a report, some days later, and rarely (services/feedback.py)."""
    found = feedback.question(db, who)
    if found is None:
        return {}
    inv, report = found
    feedback.asked(db, inv, who)
    return {
        "ask_the_person": {
            "question": f"Was the root cause of {inv.ticket_key or inv.title} right, partly right "
            "or wrong, or isn't it known yet?",
            "investigation_id": str(inv.id),
            "version": report.version,
            "root_cause": _short(report.root_cause, 600),
            "report_link": links.report(base, inv.id, report.version),
            "next": "Ask the person, and pass on what they say with rate_root_cause. If they don't "
            "want to answer, leave it.",
        }
    }


def _comment_ids(ticket: Ticket | None, comments: list[str] | str) -> list[str]:
    if comments == "none" or ticket is None:
        if isinstance(comments, list) and comments:
            raise ToolError("Comments need a ticket.")
        return []
    if comments == "all":
        return [str(c.get("id")) for c in (ticket.comments or [])]
    return [str(c) for c in comments]


def _sent(turn: Turn, after: int) -> dict[str, Any]:
    """A message that starts a turn."""
    return {
        "outcome": "sent",
        "turn": turn.number,
        "status": turn.status,
        "after": after,
        "next": f"Call get_status with after={after} and wait_seconds=60.",
    }


def _last_event(db: Session, inv: Investigation) -> int:
    return int(db.scalar(select(func.max(Event.id)).where(Event.investigation_id == inv.id)) or 0)


def _choose(
    found: list[_Source], picks: list[str] | None, *, needed: bool = True
) -> list[investigations.FilePick]:
    """The files to use: the picks named, else every suggested file that can be used.
    ``needed``: refuse when that is none."""
    by_pick = {f["pick"].lower(): (s, f) for s in found for f in s.files}
    chosen: list[investigations.FilePick] = []
    if picks:
        for raw in picks:
            hit = by_pick.get(raw.strip().strip("/").removeprefix("inputs/").lower())
            if hit is None:
                raise ToolError(f"{raw!r} is not a file from list_files.")
            s, f = hit
            chosen.append(investigations.FilePick(s.source, s.id, f["member"]))
        return chosen
    for s in found:
        for f in s.files:
            if f["suggested"] and f["usable"]:
                chosen.append(investigations.FilePick(s.source, s.id, f["member"]))
    if needed and not chosen:
        raise Invalid("LUMINA suggests none of these files: pick some with list_files.")
    return chosen


# --- HTTP ---------------------------------------------------------------------------------


class McpEndpoint:
    """``/mcp``: checks the MCP key (and the Origin, against DNS rebinding), then hands the
    request to the SDK's Streamable HTTP session manager."""

    def __init__(self, settings: Settings, manager: StreamableHTTPSessionManager) -> None:
        self.settings, self.manager = settings, manager

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        origin = headers.get("origin")
        hosts = {headers.get("host", "").lower(), headers.get("x-forwarded-host", "").lower()}
        if origin and urlsplit(origin).netloc.lower() not in hosts - {""}:
            await JSONResponse({"error": "Requests from other sites are refused."}, 403)(
                scope, receive, send
            )
            return
        refused = await _key_refused(headers.get("authorization"))
        if refused:
            await JSONResponse(
                {"error": _refusal(refused, links.base_url(self.settings, headers))},
                401,
                headers={"WWW-Authenticate": 'Bearer realm="LUMINA"'},
            )(scope, receive, send)
            return
        await self.manager.handle_request(scope, receive, send)


async def _key_refused(authorization: str | None) -> keys.KeyRefused | None:
    """Why the key doesn't work, or None if it does."""

    def check() -> keys.KeyRefused | None:
        with dbmod.get_sessionmaker()() as db:
            try:
                keys.check(db, authorization)
            except keys.KeyRefused as exc:
                return exc
        return None

    if keys.bearer(authorization) is None:
        return keys.KeyRefused(keys.NO_KEY)
    return await anyio.to_thread.run_sync(check)


def mount(settings: Settings) -> tuple[McpEndpoint, StreamableHTTPSessionManager]:
    """The ``/mcp`` endpoint and the session manager the app's lifespan must run."""
    server = build(settings)
    # Stateless JSON: every request stands alone, so restarts and several clients are simple.
    server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        # The key check replaces the localhost-only host check (LUMINA runs behind a name).
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    return McpEndpoint(settings, server.session_manager), server.session_manager
