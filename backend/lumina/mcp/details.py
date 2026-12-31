"""What the MCP tool ``get_investigation`` tells about an investigation LUMINA already did:
what was asked, the report with the lines it cites, the input files, the chat, the agent's
steps and its notes (docs/11).

Everything but the notes comes from the database, so it stays available when the
investigation's log files are cleaned up. Nothing here starts a turn or changes anything.
Long parts come in pages, so one answer fits an assistant's limit for a tool result.
"""

import json
import re
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session

from lumina.errors import Invalid, NotFound
from lumina.harness import trace
from lumina.harness.compaction import arg_text
from lumina.harness.report_tools import DRAFT
from lumina.harness.tools import format_answer
from lumina.models import (
    Event,
    Investigation,
    InvestigationFile,
    Project,
    Redirect,
    RedirectKind,
    RedirectState,
    Report,
    Ticket,
    TrackerType,
    Turn,
)
from lumina.reports import good_run, source, template
from lumina.reports.checks import CODE_PATH, walk_refs
from lumina.services import investigations, people
from lumina.trackers.base import TrackerError, parse_ref

Part = Literal["report", "evidence", "fault_tree", "files", "conversation", "steps", "notes"]

REPORT_PARTS = {"report", "evidence", "fault_tree"}  # reading one is a view of the report

PAGE = 16_000  # characters of one page of a part
REPORT_PAGE = 30_000  # the report's sections are worth more room
TOTAL = 60_000  # characters of one answer: a part that starts after this waits for its own call
MAX_MESSAGE = 8_000  # characters of one chat message
NOTE_PIECE = 12_000  # characters of a note in one item
RESULT = 300  # characters of a step's result
FAULT_TREE = "notes/fault-tree.json"

LINK = re.compile(r"/investigations/(?P<id>[0-9a-fA-F-]{36})(?:/report/(?P<version>\d+))?")
CHAT_EVENTS = (
    "message",
    "redirect",
    "question",
    "answer",
    "report",
    "agent_changed",
    "turn_finished",
)
# Which report sections come first when the evidence takes several pages.
EVIDENCE_ORDER = ("root_cause", "failure_point", "log_evidence", "expected_actual", "findings")


# --- Which investigation -------------------------------------------------------------------


def _readable(project: Project) -> bool:
    """Not one of a project that was deleted together with its reports (P-4)."""
    return project.deleted_at is None or bool(project.keep_reports)


def _ticket_key(ref: str, tracker: str) -> str | None:
    try:
        return parse_ref(ref, [], numeric=tracker == TrackerType.rtc)
    except TrackerError:
        return None


def find(
    db: Session, ref: str, project: Project | None
) -> tuple[Investigation, list[Investigation], int]:
    """The investigation meant by an id, a LUMINA link, or a ticket's key or link; the other
    investigations of the same ticket; and the report version a link names (else 0).

    A ticket can have several: the newest one with a report is meant, else the newest. Of the runs
    of one investigation, the one that stands for it (services/runs.py)."""
    ref = ref.strip()
    link = LINK.search(ref)
    version = int(link["version"] or 0) if link else 0
    try:
        inv_id = uuid.UUID(link["id"] if link else ref)
    except ValueError:
        inv_id = None
    if inv_id is not None:
        inv = investigations.get_investigation(db, inv_id)
        if not _readable(inv.project):
            raise NotFound("Investigation not found.")
        same = _of_ticket(db, [inv.project], inv.ticket_key) if inv.ticket_key else []
        return inv, [i for i in same if i.id != inv.id], version

    if project is not None:
        scope = [project]
    else:
        opened = select(Project).where(people.opens(db, Project.id))
        scope = [p for p in db.scalars(opened).unique() if _readable(p)]
    found: list[Investigation] = []
    for tracker in TrackerType:
        key = _ticket_key(ref, tracker)
        in_scope = [p for p in scope if p.tracker_type == tracker]
        if key and in_scope:
            found += _of_ticket(db, in_scope, key)
    if not found:
        where = f" in {project.key}" if project is not None else ""
        raise NotFound(
            f"LUMINA has no investigation of {ref!r}{where}. Give an investigation's id or link, "
            "or a ticket key or link; search_investigations finds investigations by words."
        )
    keys = sorted({i.project.key for i in found})
    if len(keys) > 1:
        raise Invalid(f"{ref} was investigated in several projects ({', '.join(keys)}): pass one.")
    found.sort(key=lambda i: i.created_at, reverse=True)
    inv = next((i for i in found if i.report_version), found[0])
    if inv.run_group_id is not None:
        runs = [i for i in found if i.run_group_id == inv.run_group_id and i.report_version]
        inv = next((i for i in runs if i.run_stands), inv)
    return inv, [i for i in found if i.id != inv.id], 0


def _of_ticket(db: Session, scope: list[Project], key: str) -> list[Investigation]:
    return list(
        db.scalars(
            select(Investigation)
            .where(
                Investigation.project_id.in_([p.id for p in scope]),
                Investigation.ticket_key == key,
                Investigation.test_run.is_(False),
            )
            .order_by(Investigation.created_at.desc())
            .limit(50)
        ).unique()
    )


# --- Pages ---------------------------------------------------------------------------------


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, default=str))


def pages_of(items: list[Any], size: int = PAGE) -> list[list[Any]]:
    """The items in pages of about ``size`` characters; an item is never split."""
    pages: list[list[Any]] = [[]]
    used = 0
    for item in items:
        n = _size(item)
        if pages[-1] and used + n > size:
            pages.append([])
            used = 0
        pages[-1].append(item)
        used += n
    return pages


def _short(text: Any, limit: int) -> str:
    text = str(text or "")
    if len(text) <= limit:
        return text
    return text[:limit] + f"… ({len(text) - limit:,} more characters)"


# --- The parts -------------------------------------------------------------------------------


def _report_items(report: Report) -> list[tuple[str, Any]]:
    """The sections in the template's order (the database doesn't keep it)."""
    content = report.content or {}
    known = [s.id for s in template.by_template_id(report.template_id).sections]
    order = [k for k in known if k in content] + [k for k in content if k not in known]
    if (found := good_run.brief(content.get(good_run.KEY))) is not None:
        content = {**content, good_run.KEY: found}
    return [(k, content[k]) for k in order if k != "fault_tree"]


def _cited_by(report: Report) -> dict[str, list[str]]:
    """Every cited reference, the most important sections first, and what cites it."""
    content = report.content or {}
    out: dict[str, list[str]] = {}

    def cite(value: Any, who: str) -> None:
        for ref in walk_refs(value):
            users = out.setdefault(ref.strip(), [])
            if who not in users:
                users.append(who)

    first = [k for k in EVIDENCE_ORDER if k in content]
    rest = [k for k in content if k not in EVIDENCE_ORDER and k != "fault_tree"]
    for key in [*first, *rest]:
        if key == "findings":
            for f in content[key]:
                cite(f, f"finding:{f['id']}")
        elif key == "alternatives":
            for a in content[key]:
                cite(a, f"alternative:{a['id']}")
        elif key == source.GAP:
            for g in content[key]:
                cite(g, f"implementation_gap:{g['id']}")
        elif key == good_run.KEY:
            cite({"refs": good_run.refs_of(content[key])}, key)
        else:
            cite(content[key], key)
    tree = (content.get("fault_tree") or {}).get("tree") or {}
    for eid, event in (tree.get("events") or {}).items():
        cite(event, f"event:{eid}")
    return out


def _excerpt(ex: dict[str, Any]) -> dict[str, Any]:
    kind = ex.get("kind")
    if kind == "lines":
        first, lines = int(ex["first"]), ex["lines"]
        out = {"text": "\n".join(f"{first + i} │ {line}" for i, line in enumerate(lines))}
        if ex.get("cut"):
            total = int(ex["last"]) - first + 1
            out["note"] = f"The report keeps the first {len(lines)} of these {total} lines."
        return out
    if kind == "tool":
        out = {"tool": ex.get("tool") or "", "text": "\n".join(ex["lines"])}
        if ex.get("cut"):
            out["note"] = "The report keeps the start of this result."
        return out
    if kind == "engineer":
        return {"text": ex.get("text", "")}
    if kind == "source":
        start = int(ex["start"])
        out = {"text": "\n".join(f"{start + i} │ {line}" for i, line in enumerate(ex["lines"]))}
        out |= {"function": ex["function"]} if ex["function"] else {}
        if ex["cut"]:
            out["note"] = "The report keeps the first of these lines."
        return out
    if kind == "code":
        return {k: ex[k] for k in ("graph", "node", "statement") if ex.get(k)}
    if kind == "path":
        return {
            "steps": [
                f"{s['from']['name']} → {s['to']['name']} ({s['relation']})" for s in ex["steps"]
            ]
        }
    return {k: v for k, v in ex.items() if k != "kind"}


def _evidence_items(report: Report) -> list[dict[str, Any]]:
    excerpts = report.excerpts or {}
    cited = _cited_by(report)
    order = [r for r in cited if r in excerpts] + [r for r in excerpts if r not in cited]
    return [
        {
            "ref": ref,
            "cited_by": cited.get(ref) or (["code_involved"] if ref == CODE_PATH else []),
            **_excerpt(excerpts[ref]),
        }
        for ref in order
    ]


def _tree_items(report: Report) -> list[dict[str, Any]]:
    tree = ((report.content or {}).get("fault_tree") or {}).get("tree") or {}
    reviews = tree.get("reviews") or {}
    keep = ("title", "description", "kind", "gate", "children", "label", "source", "refs")
    out = []
    for eid, e in (tree.get("events") or {}).items():
        item = {"id": eid, **{k: e[k] for k in keep if e.get(k)}}
        for k in ("reasoning", "would_decide"):
            if e.get(k):
                item[k] = e[k]
        if reviews.get(eid):
            item["engineer_review"] = reviews[eid]
        out.append(item)
    return out


def _tree_head(report: Report, link: str) -> dict[str, Any]:
    ft = (report.content or {}).get("fault_tree") or {}
    tree, analysis, review = ft.get("tree") or {}, ft.get("analysis") or {}, ft.get("review")
    return {
        "top": tree.get("top"),
        "root_cause_event": (report.content.get("root_cause") or {}).get("event"),
        "suspect_path": analysis.get("suspect_path") or [],
        "cut_sets": [
            {"events": c.get("events"), "status": c.get("status")}
            for c in (analysis.get("cut_sets") or [])[:50]
        ],
        "fence": tree.get("fence"),
        "reviewer": review,
        "json": link,
    }


def _file_items(db: Session, inv: Investigation) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(InvestigationFile)
        .where(InvestigationFile.investigation_id == inv.id)
        .order_by(InvestigationFile.position)
    )
    numbers = _turn_numbers(db, inv)
    out = []
    for f in rows:
        item = {"path": f"/inputs/{f.input_path}", "size": f.size, "from": f.source_name}
        if f.turn_id is not None:
            item |= {"added_by": f.added_by, "added_in_turn": numbers.get(f.turn_id)}
            if f.gap:
                item["for_gap"] = f.gap
        if f.good_run:
            item["good_run"] = True
        out.append(item)
    return out


def _turn_numbers(db: Session, inv: Investigation) -> dict[int, int]:
    rows = db.execute(select(Turn.id, Turn.number).where(Turn.investigation_id == inv.id))
    return {r[0]: r[1] for r in rows}


def _chat_where(inv: Investigation) -> Any:
    ended_badly = Event.data["status"].as_string().in_(("failed", "cancelled"))
    # Not what was taken back, nor what became a message of the next turn.
    counts = (
        Event.data["id"]
        .as_string()
        .in_(
            select(cast(Redirect.id, String)).where(
                Redirect.investigation_id == inv.id,
                Redirect.state.in_((RedirectState.waiting, RedirectState.read)),
            )
        )
    )
    return (
        Event.investigation_id == inv.id,
        Event.kind.in_(CHAT_EVENTS),
        or_(Event.kind != "turn_finished", ended_badly),
        or_(Event.kind != "redirect", counts),
    )


def _chat_items(db: Session, inv: Investigation) -> list[dict[str, Any]]:
    """The chat as people saw it: messages, questions and answers, report versions, and turns
    that failed or were cancelled."""
    numbers = _turn_numbers(db, inv)
    asked: dict[str, list[dict[str, Any]]] = {}
    out = []
    for e in db.scalars(select(Event).where(*_chat_where(inv)).order_by(Event.id)):
        d = dict(e.data or {})
        item: dict[str, Any] = {"at": e.created_at.isoformat(), "kind": e.kind}
        if e.turn_id in numbers:
            item["turn"] = numbers[e.turn_id]
        if e.kind == "message":
            item["from"] = "LUMINA" if d.get("role") == "agent" else d.get("author", "")
            item["text"] = _short(d.get("text"), MAX_MESSAGE)
            if d.get("files"):
                item["files"] = [f["path"] for f in d["files"] if "path" in f]
        elif e.kind == "redirect":  # while the agent worked
            item["from"] = d.get("author", "")
            stop = d.get("kind") == RedirectKind.stop
            item["text"] = "Stop and write the report." if stop else _short(d["text"], MAX_MESSAGE)
        elif e.kind == "question":
            items = d.get("questions") or []
            asked[str(d.get("id"))] = items
            item["from"] = "LUMINA"
            item["text"] = "\n".join(
                f"- {q.get('text', '')}"
                + (f" ({' / '.join(q['options'])})" if q.get("options") else "")
                for q in items
            )
        elif e.kind == "answer":
            item["from"] = d.get("by", "")
            item["text"] = _short(format_answer(asked.get(str(d.get("id"))) or [], d), MAX_MESSAGE)
        elif e.kind == "report":
            item["text"] = f"Report v{d.get('version')} ({d.get('label')}): {d.get('root_cause')}"
        elif e.kind == "agent_changed":
            item["from"] = d.get("by", "")
            item["text"] = f"Changed the agent from {d.get('from')} to {d.get('to')}."
        else:
            item["text"] = f"Turn {d.get('status')}: {d.get('error') or 'no reason given'}"
        out.append(item)
    return out


def _step_items(db: Session, inv: Investigation) -> list[dict[str, Any]]:
    numbers = _turn_numbers(db, inv)
    out = []
    for c in trace.tool_calls(db, inv.id):
        item: dict[str, Any] = {
            "n": c.n,
            "turn": numbers.get(c.turn_id or 0),
            "tool": c.name,
            "args": arg_text(c.args),
            "result": c.result.strip()[:RESULT] + ("…" if len(c.result.strip()) > RESULT else ""),
        }
        if c.agent != "main":
            item["sub_agent"] = c.agent
        if c.failed:
            item["failed"] = True
        if c.hidden:
            item["note"] = "The decision model gave the agent only a note at first."
        out.append(item)
    return out


def _skipped(report: Report | None) -> tuple[str, ...]:
    """The agent's working copies of the report and the tree: the report has both."""
    return (f"/{DRAFT}", f"/{FAULT_TREE}") if report is not None else ()


def _notes(root: Path, report: Report | None) -> Iterator[investigations.Note]:
    skip = _skipped(report)
    return (n for n in investigations.read_notes(root) if n.path not in skip)


def _note_items(root: Path, report: Report | None) -> list[dict[str, Any]]:
    out = []
    for note in _notes(root, report):
        pieces = [
            note.content[i : i + NOTE_PIECE] for i in range(0, len(note.content), NOTE_PIECE)
        ] or [""]
        for i, piece in enumerate(pieces, 1):
            item: dict[str, Any] = {"path": note.path, "text": piece}
            if len(pieces) > 1:
                item["piece"] = f"{i} of {len(pieces)}"
            if note.truncated and i == len(pieces):
                item["note"] = f"The file has {note.size:,} bytes; this is its start."
            out.append(item)
    return out


def _wrote_notes(db: Session, inv: Investigation, report: Report | None) -> bool:
    query = select(Event.id).where(
        Event.investigation_id == inv.id,
        Event.kind == "notes",
        Event.data["path"].as_string().not_in(_skipped(report)),
    )
    return db.scalar(query.limit(1)) is not None


# --- The answer ------------------------------------------------------------------------------


def available(
    db: Session, inv: Investigation, report: Report | None, root: Path
) -> dict[str, int | str]:
    """How much there is of each part, so the assistant knows what it can ask for."""

    def count(model: Any, *where: Any) -> int:
        return int(db.scalar(select(func.count()).select_from(model).where(*where)) or 0)

    out: dict[str, int | str] = {}
    if report is not None:
        out["evidence"] = len(report.excerpts or {})
        events = len(_tree_items(report))
        if events:
            out["fault_tree"] = events
    out["files"] = count(InvestigationFile, InvestigationFile.investigation_id == inv.id)
    out["conversation"] = count(Event, *_chat_where(inv))
    out["steps"] = inv.tool_calls
    out["notes"] = sum(1 for _ in _notes(root, report))
    return out


def default_parts(report: Report | None) -> list[Part]:
    if report is None:
        return ["conversation", "files"]
    if (report.content or {}).get("fault_tree"):
        return ["report", "evidence", "fault_tree", "files"]
    return ["report", "evidence", "files"]


def parts(
    db: Session,
    inv: Investigation,
    report: Report | None,
    root: Path,
    wanted: list[Part],
    page: int,
    tree_link: str,
) -> dict[str, Any]:
    """The parts asked for, each with its page ``page``; parts that no longer fit this
    answer are named in ``not_shown``."""
    build: dict[str, Callable[[], list[Any]]] = {
        "files": lambda: _file_items(db, inv),
        "conversation": lambda: _chat_items(db, inv),
        "steps": lambda: _step_items(db, inv),
        "notes": lambda: _note_items(root, report),
    }
    if report is not None:
        build["report"] = lambda: _report_items(report)
        build["evidence"] = lambda: _evidence_items(report)
        build["fault_tree"] = lambda: _tree_items(report)

    out: dict[str, Any] = {}
    not_shown: list[str] = []
    used = most = 0
    for part in dict.fromkeys(wanted):
        if used > TOTAL:
            not_shown.append(part)
            continue
        items = build[part]() if part in build else []
        if not items:
            out[part] = {"note": _nothing(db, inv, report, part)}
            most = max(most, 1)
            continue
        paged = pages_of(items, REPORT_PAGE if part == "report" else PAGE)
        most = max(most, len(paged))
        if page > len(paged):
            out[part] = {"note": f"No page {page}: this part ends on page {len(paged)}."}
            continue
        shown = paged[page - 1]
        body: dict[str, Any] = {"page": page, "pages": len(paged)}
        if part == "report":
            body["sections"] = dict(shown)
        else:
            if part == "fault_tree" and page == 1 and report is not None:
                body.update(_tree_head(report, tree_link))
            body["total"] = len(items)
            body["items"] = shown
        out[part] = body
        used += _size(body)
    if page > most:
        raise Invalid(f"There is no page {page}: the last one is {most}.")
    if not_shown:
        out["not_shown"] = not_shown
    return out


def _nothing(db: Session, inv: Investigation, report: Report | None, part: str) -> str:
    """Why a part is empty: never there, or gone."""
    if report is None and part in REPORT_PARTS:
        return "This investigation has no report."
    if part == "fault_tree":
        return "This report has no fault tree (agent RCA)."
    if part == "notes" and _wrote_notes(db, inv, report):
        return "The agent's notes are no longer on the server. The report keeps what it cited."
    return "None."


def ticket_link(db: Session, inv: Investigation) -> str | None:
    ticket = db.get(Ticket, inv.ticket_id) if inv.ticket_id else None
    return (ticket.url or None) if ticket is not None else None
