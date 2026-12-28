"""The fault tree of an investigation, and the fixed work done on it.

The tree lives in ``/notes/fault-tree.json``. Only the fault-tree tools and
``merge_results`` write it (sub-agents hand in results, they don't edit it). Everything
that has one right answer is code here, not the model's job: the changes are checked, the
minimal cut sets and their status are computed, the suspect path is derived, and what each
gate's children say is compared with the gate's own label.

Labels are LUMINA's evidence labels (docs/10): confirmed, hypothesis, ruled out, plus no
data for an event the inputs can't decide, and open for one not checked yet. No
probabilities, no confidence.
"""

import json
import re
import threading
from dataclasses import dataclass, field
from itertools import product
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

FILE = "notes/fault-tree.json"
SCHEMA = "lumina-fault-tree/1"

Kind = Literal["top", "intermediate", "basic", "undeveloped"]
Gate = Literal["or", "and", "pand"]
EventLabel = Literal["open", "confirmed", "hypothesis", "ruled_out", "no_data"]
Source = Literal["log", "good_run_diff", "code", "ticket", "engineer", "derived", "none"]
Category = Literal[
    "omission",
    "commission",
    "timing",
    "sequence",
    "value_state",
    "resource_ipc",
    "error_handling",
    "external",
]
StageStatus = Literal["healthy", "diverged", "no_data"]

KINDS = ("top", "intermediate", "basic", "undeveloped")
GATES = ("or", "and", "pand")
LABELS = ("confirmed", "hypothesis", "ruled_out", "no_data")
SOURCES = ("log", "good_run_diff", "code", "ticket", "engineer", "derived")
CATEGORIES = (
    "omission",
    "commission",
    "timing",
    "sequence",
    "value_state",
    "resource_ipc",
    "error_handling",
    "external",
)
LABEL_TEXT = {
    "open": "Not checked",
    "confirmed": "Confirmed",
    "hypothesis": "Hypothesis",
    "ruled_out": "Ruled out",
    "no_data": "No data",
}
SOURCE_TEXT = {
    "log": "log line",
    "good_run_diff": "good-run log diff",
    "code": "code",
    "ticket": "ticket",
    "engineer": "engineer",
    "derived": "from its causes",
    "none": "none",
}
GATE_TEXT = {"or": "OR", "and": "AND", "pand": "priority-AND"}
# The order of evidence merge_results applies (strongest first).
SOURCE_RANK = {
    "engineer": 6,
    "code": 5,
    "good_run_diff": 4,
    "log": 3,
    "ticket": 2,
    "derived": 1,
    "none": 0,
}
MAX_EVENTS = 400
MAX_CUT_SETS = 200
EVENT_ID = re.compile(r"^E\d+$")
STAGE_ID = re.compile(r"^S\d+$")


class TreeError(ValueError):
    """A change the tree can't take; the message goes back to the agent."""


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Event(_M):
    id: str
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=4_000)
    kind: Kind
    gate: Gate | None = None
    children: list[str] = []
    category: Category | None = None
    stage: str | None = None
    label: EventLabel = "open"
    source: Source = "none"
    refs: list[str] = []
    reasoning: str = Field(default="", max_length=6_000)
    would_decide: str = Field(default="", max_length=2_000)
    review_prompt: str = Field(default="", max_length=1_000)


class ExpectedLine(_M):
    """A log line that a step of the expected path should print. LUMINA counts it in the logs
    (``harness/path_lines.py``); None is a count that there is no log for, or that the text is
    too short for."""

    text: str = Field(min_length=1, max_length=600)  # the log statement, or the text itself
    statement: str = Field(default="", max_length=700)  # graph:<node id>:L<line>
    level: str = Field(default="", max_length=8)
    found: int | None = None  # lines in the logs with the problem
    when: str = Field(default="", max_length=200)  # the first and the last of them
    good: int | None = None  # lines in the good runs


class Stage(_M):
    id: str
    component: str = Field(min_length=1, max_length=200)
    function: str = Field(min_length=1, max_length=300)
    graph_ref: str = Field(default="", max_length=600)
    ipc: str = Field(default="", max_length=300)
    status: StageStatus = "no_data"
    refs: list[str] = []
    note: str = Field(default="", max_length=2_000)
    lines: list[ExpectedLine] = []  # what the step should print (since 0.37)
    good_refs: list[str] = []  # lines of a good run that show the step (since 0.37)

    def seen(self, side: Literal["found", "good"]) -> tuple[int, int] | None:
        """How many of its expected lines a log has, of how many that were counted there."""
        counts = [n for ln in self.lines if (n := getattr(ln, side)) is not None]
        return (sum(1 for n in counts if n), len(counts)) if counts else None


class Fence(_M):
    last_healthy: str | None = None
    first_divergent: str | None = None
    window_start: str = Field(default="", max_length=80)
    window_end: str = Field(default="", max_length=80)
    summary: str = Field(default="", max_length=2_000)


class Conflict(_M):
    event: str
    kept: str  # label (source)
    other: str  # label (source), and who said it
    note: str = ""
    open: bool = True


class EngineerReview(_M):
    """An engineer's disposition of an event, from the review of a report (phase 7)."""

    disposition: Literal["no_defect", "fix_needed", "more_logs"] | None = None
    notes: str = Field(default="", max_length=2_000)
    by: str = ""
    report: int = 0


DISPOSITIONS = ("no_defect", "fix_needed", "more_logs")
DISPOSITION_TEXT = {
    "no_defect": "no defect",
    "fix_needed": "fix needed",
    "more_logs": "more logs needed",
}


class Tree(_M):
    schema_: str = Field(default=SCHEMA, alias="schema")
    platform: str = ""
    top: str | None = None
    events: dict[str, Event] = {}
    stages: list[Stage] = []
    fence: Fence | None = None
    conflicts: list[Conflict] = []
    merged: list[str] = []  # result files merge_results applied
    reviews: dict[str, EngineerReview] = {}  # event id -> the latest engineer review
    next_id: int = 1

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    def dump(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True)


# -- storage -------------------------------------------------------------------------------
_locks: dict[str, threading.Lock] = {}
_locks_lock = threading.Lock()


def lock_for(root: Path) -> threading.Lock:
    """One lock per workspace: the agent's tool calls can run in parallel."""
    key = str(root.resolve())
    with _locks_lock:
        return _locks.setdefault(key, threading.Lock())


def path_of(root: Path) -> Path:
    return root / FILE


def load(root: Path) -> Tree:
    path = path_of(root)
    if not path.is_file():
        return Tree()
    try:
        return Tree.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, ValidationError):
        return Tree()


def save(root: Path, tree: Tree) -> None:
    path = path_of(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(tree.dump(), indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


# -- reading the tree ----------------------------------------------------------------------
def parents(tree: Tree) -> dict[str, str]:
    return {c: e.id for e in tree.events.values() for c in e.children}


def descendants(tree: Tree, event_id: str) -> list[str]:
    out: list[str] = []
    stack = list(tree.events[event_id].children) if event_id in tree.events else []
    seen: set[str] = set()
    while stack:
        cur = stack.pop()
        if cur in seen or cur not in tree.events:
            continue
        seen.add(cur)
        out.append(cur)
        stack.extend(tree.events[cur].children)
    return out


def path_to(tree: Tree, event_id: str) -> list[str]:
    """Event ids from the top event down to ``event_id`` (empty if it isn't under the top)."""
    up = parents(tree)
    chain = [event_id]
    seen = {event_id}
    while chain[-1] in up:
        nxt = up[chain[-1]]
        if nxt in seen:
            return []
        seen.add(nxt)
        chain.append(nxt)
    chain.reverse()
    return chain if chain and chain[0] == tree.top else []


def depth(tree: Tree) -> int:
    if tree.top is None:
        return 0

    def d(eid: str, seen: frozenset[str]) -> int:
        e = tree.events.get(eid)
        if e is None or eid in seen:
            return 0
        return 1 + max((d(c, seen | {eid}) for c in e.children), default=0)

    return d(tree.top, frozenset())


# -- changes (each raises TreeError with a message for the agent) ---------------------------
def _need(tree: Tree, event_id: str) -> Event:
    event = tree.events.get(event_id.strip())
    if event is None:
        known = ", ".join(list(tree.events)[:40]) or "none yet"
        raise TreeError(f"There is no event {event_id!r}. Events: {known}.")
    return event


def _choice(value: str | None, allowed: tuple[str, ...], what: str) -> str | None:
    if value is None or value == "":
        return None
    v = value.strip().lower().replace("-", "_").replace(" ", "_")
    if v == "priority_and":
        v = "pand"
    if v not in allowed:
        raise TreeError(f"{what} is one of: {', '.join(allowed)} (got {value!r}).")
    return v


def _stage(tree: Tree, stage: str | None) -> str | None:
    if not stage:
        return None
    s = stage.strip().upper()
    if not STAGE_ID.match(s):
        raise TreeError(f"A stage is S1, S2… from the expected path (got {stage!r}).")
    return s


def add_event(
    tree: Tree,
    *,
    parent: str | None,
    title: str,
    kind: str,
    gate: str | None = None,
    category: str | None = None,
    stage: str | None = None,
    description: str = "",
) -> tuple[str, str]:
    """Add an event; (its id, a note). No parent: the top event (one per tree)."""
    if len(tree.events) >= MAX_EVENTS:
        raise TreeError(f"The tree has {MAX_EVENTS} events, the most it can hold.")
    note = ""
    k = _choice(kind, KINDS, "kind") or "basic"
    g = _choice(gate, GATES, "gate")
    if not parent or not parent.strip():
        if tree.top is not None:
            raise TreeError(
                f"The tree already has its top event {tree.top}. Give the new event a parent."
            )
        k = "top"
        g = g or "or"
    else:
        if k == "top":
            raise TreeError("Only the event without a parent is the top event.")
        p = _need(tree, parent)
        if p.kind in ("basic", "undeveloped"):
            raise TreeError(
                f"{p.id} is a {p.kind} event: it has no causes in the tree. Make it "
                "intermediate first (fault_tree_update_event), then add causes under it."
            )
        if p.gate is None:
            p.gate = "or"
            note = f" {p.id} had no gate; it is OR now: change it if all its causes are needed."
    if k in ("basic", "undeveloped") and g:
        g = None
    event_id = f"E{tree.next_id}"
    event = Event(
        id=event_id,
        title=title,
        description=description,
        kind=k,  # type: ignore[arg-type]
        gate=g,  # type: ignore[arg-type]
        category=_choice(category, CATEGORIES, "category"),  # type: ignore[arg-type]
        stage=_stage(tree, stage),
    )
    tree.events[event_id] = event
    tree.next_id += 1
    if k == "top":
        tree.top = event_id
    else:
        tree.events[parent.strip()].children.append(event_id)  # type: ignore[union-attr]
    return event_id, note


def update_event(
    tree: Tree,
    event_id: str,
    *,
    title: str | None = None,
    description: str | None = None,
    kind: str | None = None,
    gate: str | None = None,
    parent: str | None = None,
    category: str | None = None,
    stage: str | None = None,
) -> str:
    event = _need(tree, event_id)
    changed: list[str] = []
    if title is not None and title.strip():
        event.title = title.strip()[:300]
        changed.append("title")
    if description is not None:
        event.description = description.strip()[:4_000]
        changed.append("description")
    if kind:
        k = _choice(kind, KINDS, "kind")
        if k == "top" and event.id != tree.top:
            raise TreeError("Only the event without a parent is the top event.")
        if event.id == tree.top and k != "top":
            raise TreeError("The top event stays the top event.")
        if k in ("basic", "undeveloped") and event.children:
            raise TreeError(
                f"{event.id} has causes under it ({', '.join(event.children)}); remove or move "
                "them before you make it a leaf."
            )
        event.kind = k  # type: ignore[assignment]
        if k in ("basic", "undeveloped"):
            event.gate = None
        changed.append("kind")
    if gate:
        g = _choice(gate, GATES, "gate")
        if event.kind in ("basic", "undeveloped"):
            raise TreeError(f"{event.id} is a {event.kind} event: it has no gate.")
        event.gate = g  # type: ignore[assignment]
        changed.append("gate")
    if category is not None:
        event.category = _choice(category, CATEGORIES, "category")  # type: ignore[assignment]
        changed.append("category")
    if stage is not None:
        event.stage = _stage(tree, stage)
        changed.append("stage")
    if parent:
        new_parent = _need(tree, parent)
        if event.id == tree.top:
            raise TreeError("The top event has no parent.")
        if new_parent.id == event.id or new_parent.id in descendants(tree, event.id):
            raise TreeError(f"{new_parent.id} is under {event.id}: that would make a loop.")
        if new_parent.kind in ("basic", "undeveloped"):
            raise TreeError(f"{new_parent.id} is a {new_parent.kind} event: it has no causes.")
        old = parents(tree).get(event.id)
        if old:
            tree.events[old].children.remove(event.id)
        new_parent.children.append(event.id)
        if new_parent.gate is None:
            new_parent.gate = "or"
        changed.append(f"moved under {new_parent.id}")
    if not changed:
        raise TreeError("Nothing to change: give at least one field.")
    return ", ".join(changed)


def set_status(
    tree: Tree,
    event_id: str,
    *,
    label: str,
    source: str,
    refs: list[str],
    reasoning: str,
    would_decide: str = "",
    review_prompt: str | None = None,
) -> Event:
    """Label an event. The caller checks the references exist and the wording."""
    event = _need(tree, event_id)
    lab = _choice(label, LABELS, "label")
    src = _choice(source, SOURCES, "source") or "none"
    refs = [r.strip() for r in refs if r and r.strip()]
    problems = label_problems(event, lab or "", src, refs, reasoning, would_decide, tree)
    if problems:
        raise TreeError(" ".join(problems))
    event.label = lab  # type: ignore[assignment]
    event.source = src  # type: ignore[assignment]
    event.refs = refs[:40]
    event.reasoning = reasoning.strip()[:6_000]
    event.would_decide = would_decide.strip()[:2_000]
    if review_prompt is not None:
        event.review_prompt = review_prompt.strip()[:1_000]
    for c in tree.conflicts:
        if c.event == event.id and c.open:
            c.open = False
            c.note = (c.note + " " if c.note else "") + f"Settled: {LABEL_TEXT[event.label]}."
    return event


def label_problems(
    event: Event,
    label: str,
    source: str,
    refs: list[str],
    reasoning: str,
    would_decide: str,
    tree: Tree,
) -> list[str]:
    problems = []
    if not reasoning.strip():
        problems.append("Say why (reasoning).")
    if label in ("confirmed", "ruled_out"):
        if source == "derived":
            derived = derive(tree, event.id)
            if not event.children:
                problems.append(f"{event.id} has no causes in the tree to derive its label from.")
            elif derived != label:
                problems.append(
                    f"Its causes say {LABEL_TEXT.get(derived or 'open', derived)}, not "
                    f"{LABEL_TEXT[label]}: cite direct evidence instead."
                )
        elif not refs:
            problems.append(
                f"{LABEL_TEXT[label]} needs cited proof: a log line /inputs/<file>:<line>, a "
                "tool result #n, a code node graph:<id>, or 'engineer: <who, what>'."
            )
        if source == "none":
            problems.append(
                "Give the source of the proof: log, good_run_diff, code, ticket or engineer."
            )
    if label == "no_data" and not would_decide.strip():
        problems.append("For no data, say what log or data would decide it (would_decide).")
    return problems


def remove_event(tree: Tree, event_id: str) -> list[str]:
    event = _need(tree, event_id)
    if event.id == tree.top:
        raise TreeError("The top event can't be removed; change its title instead.")
    gone = [event.id, *descendants(tree, event.id)]
    up = parents(tree).get(event.id)
    if up:
        tree.events[up].children.remove(event.id)
    for eid in gone:
        tree.events.pop(eid, None)
    tree.conflicts = [c for c in tree.conflicts if c.event not in gone]
    return gone


def set_path(
    tree: Tree,
    stages: list[dict[str, Any]],
    fence: dict[str, Any] | None,
    platform: str | None = None,
) -> None:
    """The expected path (stages S1..Sn) and the failure fence."""
    out: list[Stage] = []
    for i, raw in enumerate(stages, start=1):
        data = dict(raw)
        data["id"] = (str(data.get("id") or f"S{i}")).strip().upper()
        if not STAGE_ID.match(data["id"]):
            raise TreeError(f"Stage ids are S1, S2… (got {data['id']!r}).")
        data["status"] = (
            _choice(data.get("status"), ("healthy", "diverged", "no_data"), "stage status")
            or "no_data"
        )
        try:
            out.append(Stage.model_validate(data))
        except ValidationError as exc:
            raise TreeError(f"Stage {i}: {_first_error(exc)}") from None
    ids = [s.id for s in out]
    if len(set(ids)) != len(ids):
        raise TreeError("Stage ids repeat.")
    f = None
    if fence:
        try:
            f = Fence.model_validate(fence)
        except ValidationError as exc:
            raise TreeError(f"Fence: {_first_error(exc)}") from None
        for key in ("last_healthy", "first_divergent"):
            value = getattr(f, key)
            if value and value.upper() not in ids:
                raise TreeError(f"fence.{key} {value!r} is not one of the stages.")
            if value:
                setattr(f, key, value.upper())
        if (
            f.last_healthy
            and f.first_divergent
            and ids.index(f.last_healthy) >= ids.index(f.first_divergent)
        ):
            raise TreeError("The last healthy stage comes before the first divergent one.")
    for s in out:
        if s.status in ("healthy", "diverged") and not s.refs:
            raise TreeError(
                f"{s.id} is {s.status}: cite the line(s) that show it (refs). Without them "
                "it is no_data."
            )
    tree.stages = out
    tree.fence = f
    if platform is not None:
        tree.platform = platform.strip()[:40]


def gone(tree: Tree) -> list[str]:
    """The steps whose expected lines are in the good run and not in the logs with the problem,
    in the order of the path. The first of them is where to look, not a proof."""
    return [
        s.id
        for s in tree.stages
        if (g := s.seen("good")) and g[0] and (f := s.seen("found")) and not f[0]
    ]


def _first_error(exc: ValidationError) -> str:
    err = exc.errors()[0]
    where = ".".join(str(p) for p in err.get("loc", ()))
    return f"{where}: {err.get('msg', 'invalid')}"


# -- the fixed work ------------------------------------------------------------------------
def derive(tree: Tree, event_id: str) -> str | None:
    """What an event's causes say about it, through its gate (None for a leaf)."""
    event = tree.events.get(event_id)
    if event is None or not event.children:
        return None
    kids = [tree.events[c].label for c in event.children if c in tree.events]
    if not kids:
        return None
    if event.gate in ("and", "pand"):
        if any(k == "ruled_out" for k in kids):
            return "ruled_out"
        if all(k == "confirmed" for k in kids):
            return "confirmed"
    else:
        if any(k == "confirmed" for k in kids):
            return "confirmed"
        if all(k == "ruled_out" for k in kids):
            return "ruled_out"
    if any(k == "open" for k in kids):
        return "open"
    if any(k in ("hypothesis", "confirmed") for k in kids):
        return "hypothesis"
    return "no_data"


@dataclass
class CutSet:
    events: list[str]  # basic or undeveloped events
    via: list[str]  # the intermediate events it goes through
    ordered: bool  # goes through a priority-AND gate: the events must happen in order
    status: str = "suspect"  # confirmed | suspect | eliminated

    def dump(self) -> dict[str, Any]:
        return {
            "events": self.events,
            "via": self.via,
            "ordered": self.ordered,
            "status": self.status,
        }


@dataclass
class Analysis:
    cut_sets: list[CutSet] = field(default_factory=list)
    truncated: bool = False
    suspect_path: list[str] = field(default_factory=list)
    derived: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def dump(self) -> dict[str, Any]:
        return {
            "cut_sets": [c.dump() for c in self.cut_sets],
            "truncated": self.truncated,
            "suspect_path": self.suspect_path,
            "derived": self.derived,
            "errors": self.errors,
            "warnings": self.warnings,
        }


def cut_sets(tree: Tree) -> tuple[list[CutSet], bool]:
    """Minimal cut sets (top-down expansion), with each set's status from the labels."""
    if tree.top is None:
        return [], False
    truncated = False

    def expand(eid: str, seen: frozenset[str]) -> list[tuple[frozenset[str], frozenset[str], bool]]:
        nonlocal truncated
        e = tree.events.get(eid)
        if e is None or eid in seen:
            return []
        if not e.children or e.kind in ("basic", "undeveloped"):
            return [(frozenset({eid}), frozenset(), False)]
        parts = [expand(c, seen | {eid}) for c in e.children if c in tree.events]
        parts = [p for p in parts if p]
        if not parts:
            return [(frozenset({eid}), frozenset(), False)]
        here = frozenset({eid}) if eid != tree.top else frozenset()
        out: list[tuple[frozenset[str], frozenset[str], bool]] = []
        if e.gate in ("and", "pand"):
            for combo in product(*parts):
                if len(out) >= MAX_CUT_SETS * 4:
                    truncated = True
                    break
                basics = frozenset().union(*(c[0] for c in combo))
                via = here.union(*(c[1] for c in combo))
                out.append((basics, via, e.gate == "pand" or any(c[2] for c in combo)))
        else:
            for p in parts:
                out.extend((b, here | v, o) for b, v, o in p)
        return out

    raw = expand(tree.top, frozenset())
    # Minimal: drop a set that holds another one.
    raw.sort(key=lambda x: (len(x[0]), sorted(x[0])))
    kept: list[tuple[frozenset[str], frozenset[str], bool]] = []
    for basics, via, ordered in raw:
        if any(k[0] <= basics for k in kept):
            continue
        kept.append((basics, via, ordered))
        if len(kept) >= MAX_CUT_SETS:
            truncated = True
            break
    sets = []
    for basics, via, ordered in kept:
        labels = [tree.events[e].label for e in [*basics, *via] if e in tree.events]
        if any(lab == "ruled_out" for lab in labels):
            status = "eliminated"
        elif all(tree.events[e].label == "confirmed" for e in basics):
            status = "confirmed"
        else:
            status = "suspect"
        sets.append(
            CutSet(
                events=sorted(basics, key=_num),
                via=sorted(via, key=_num),
                ordered=ordered,
                status=status,
            )
        )
    rank = {"confirmed": 0, "suspect": 1, "eliminated": 2}
    sets.sort(key=lambda c: (rank[c.status], len(c.events), [_num(e) for e in c.events]))
    return sets, truncated


def _num(event_id: str) -> int:
    return int(event_id[1:]) if EVENT_ID.match(event_id) else 10**9


def suspect_path(tree: Tree, sets: list[CutSet], root_cause: str | None = None) -> list[str]:
    """From the top event down to the root cause event, or else to the first event of the
    first active cut set."""
    if root_cause and root_cause in tree.events:
        return path_to(tree, root_cause)
    for cs in sets:
        if cs.status != "eliminated" and cs.events:
            return path_to(tree, cs.events[0])
    return []


def analyse(tree: Tree, root_cause: str | None = None) -> Analysis:
    a = Analysis()
    a.cut_sets, a.truncated = cut_sets(tree)
    a.suspect_path = suspect_path(tree, a.cut_sets, root_cause)
    for eid in tree.events:
        d = derive(tree, eid)
        if d is not None:
            a.derived[eid] = d
    a.errors, a.warnings = structure_problems(tree, a.derived)
    return a


def structure_problems(tree: Tree, derived: dict[str, str]) -> tuple[list[str], list[str]]:
    """(errors that block a report, warnings the agent sees)."""
    errors: list[str] = []
    warnings: list[str] = []
    if tree.top is None:
        return ["The fault tree has no top event yet (fault_tree_add_event without a parent)."], []
    reachable = {tree.top, *descendants(tree, tree.top)}
    for e in tree.events.values():
        where = f"{e.id} ({e.title[:60]})"
        if e.id not in reachable:
            errors.append(f"{where} is not under the top event.")
        missing = [c for c in e.children if c not in tree.events]
        if missing:
            errors.append(f"{where} lists causes that don't exist: {', '.join(missing)}.")
        if e.children and e.gate is None:
            errors.append(f"{where} has causes but no gate.")
        if e.kind in ("top", "intermediate") and not e.children:
            errors.append(
                f"{where} is {e.kind} but has no causes: break it down, or make it basic "
                "(the logs can show it) or undeveloped (not enough knowledge to go further)."
            )
        if e.label == "open":
            errors.append(f"{where} is not checked yet: label it, or remove it.")
        if e.label in ("confirmed", "ruled_out") and not e.refs and e.source != "derived":
            errors.append(f"{where} is {LABEL_TEXT[e.label]} without cited proof.")
        if e.label == "no_data" and not e.would_decide:
            errors.append(f"{where} is no data: say what would decide it.")
        d = derived.get(e.id)
        if (
            d in ("confirmed", "ruled_out")
            and e.label in ("confirmed", "ruled_out")
            and d != e.label
        ):
            errors.append(
                f"{where} is {LABEL_TEXT[e.label]}, but its causes through its "
                f"{GATE_TEXT.get(e.gate or 'or')} gate say {LABEL_TEXT[d]}."
            )
        if e.stage and tree.stages and e.stage not in {s.id for s in tree.stages}:
            warnings.append(f"{where} points to stage {e.stage}, which isn't on the path.")
    for c in tree.conflicts:
        if c.open:
            warnings.append(
                f"Conflict on {c.event}: kept {c.kept}; {c.other}. Settle it with "
                "fault_tree_set_status, or leave it for the reviewer."
            )
    return errors, warnings


# -- the compact view the agent reads ------------------------------------------------------
SHORT_TEXT = 200  # characters of a reasoning in the whole tree; one branch has them whole


def _ev_line(e: Event, derived: dict[str, str], whole: bool) -> str:
    gate = f", {GATE_TEXT[e.gate]}" if e.gate else ""
    cat = f", {e.category}" if e.category else ""
    stage = f", {e.stage}" if e.stage else ""
    lab = LABEL_TEXT[e.label]
    if e.label != "open":
        refs = e.refs if whole else e.refs[:3]
        more = f" and {len(e.refs) - len(refs)} more" if len(e.refs) > len(refs) else ""
        lab += f" ({SOURCE_TEXT[e.source]}"
        lab += f": {', '.join(refs)}{more}" if refs else ""
        lab += ")"
    d = derived.get(e.id)
    hint = f" · causes say {LABEL_TEXT[d]}" if d and d != e.label else ""
    return f"{e.id} [{e.kind}{gate}{cat}{stage}] {e.title} — {lab}{hint}"


def _ev_notes(tree: Tree, e: Event, whole: bool) -> list[str]:
    """What is behind an event's label: the reviewer checks these against the evidence."""
    review = tree.reviews.get(e.id)
    said = ""
    if review is not None and (review.disposition or review.notes):
        what = DISPOSITION_TEXT.get(review.disposition or "", "a note")
        said = f"{review.by or 'an engineer'} on report v{review.report}: {what}"
        said += f". {review.notes}" if review.notes else ""
    rows = [
        ("about", e.description if whole else ""),
        ("why", e.reasoning),
        ("would decide it", e.would_decide),
        ("for the engineer", e.review_prompt if whole else ""),
        ("engineer", said),
    ]
    if whole:
        rows += [
            ("open conflict", f"kept {c.kept}; {c.other}" + (f" ({c.note})" if c.note else ""))
            for c in tree.conflicts
            if c.open and c.event == e.id
        ]
    out = []
    for name, value in rows:
        text = " ".join(value.split())
        if text and not whole and len(text) > SHORT_TEXT:
            text = text[:SHORT_TEXT].rsplit(" ", 1)[0] + "…"
        if text:
            out.append(f"{name}: {text}")
    return out


def view(tree: Tree, event_id: str | None = None, analysis: Analysis | None = None) -> str:
    """The tree as the agents read it. The whole tree has the start of every reasoning; one
    event's branch has everything, with its open conflicts."""
    if tree.top is None:
        return (
            "The fault tree is empty. Start it with fault_tree_add_event (no parent): the top "
            "event, the observed failure."
        )
    a = analysis or analyse(tree)
    start = event_id.strip() if event_id else tree.top
    if start not in tree.events:
        raise TreeError(f"There is no event {start!r}.")
    whole = event_id is not None
    lines: list[str] = []

    def walk(eid: str, indent: int, seen: frozenset[str]) -> None:
        e = tree.events.get(eid)
        if e is None or eid in seen:
            return
        lines.append("  " * indent + _ev_line(e, a.derived, whole))
        lines.extend("  " * indent + "     " + note for note in _ev_notes(tree, e, whole))
        for c in e.children:
            walk(c, indent + 1, seen | {eid})

    walk(start, 0, frozenset())
    head = (
        f"Fault tree: {len(tree.events)} events, "
        f"{sum(1 for e in tree.events.values() if e.label == 'open')} not checked, "
        f"{sum(1 for c in tree.conflicts if c.open)} open conflicts."
    )
    if any(line.endswith("…") for line in lines) and not whole:
        head += ' Texts that end in … are cut: fault_tree_view(event="E<n>") has them whole.'
    out = [head, *lines]
    if event_id is None:
        if tree.stages:
            out.append(
                "Expected path: "
                + " → ".join(
                    f"{s.id} {s.component}.{s.function} ({s.status}{_seen(s)})" for s in tree.stages
                )
            )
        if tree.fence and (tree.fence.last_healthy or tree.fence.first_divergent):
            out.append(
                f"Failure fence: after {tree.fence.last_healthy or '?'}, at "
                f"{tree.fence.first_divergent or '?'}"
                + (
                    f" ({tree.fence.window_start} – {tree.fence.window_end})"
                    if tree.fence.window_start
                    else ""
                )
            )
        if a.cut_sets:
            shown = ", ".join(
                "{"
                + ", ".join(cs.events)
                + "}"
                + (" in order" if cs.ordered else "")
                + f" {cs.status}"
                for cs in a.cut_sets[:12]
            )
            more = f" … {len(a.cut_sets) - 12} more" if len(a.cut_sets) > 12 else ""
            out.append(f"Minimal cut sets: {shown}{more}")
        if a.suspect_path:
            out.append("Suspect path: " + " → ".join(a.suspect_path))
        if a.errors:
            out.append("Before a report: " + _some(a.errors, 12))
        if a.warnings:
            out.append("Notes: " + _some(a.warnings, 8))
    return "\n".join(out)


def _seen(stage: Stage) -> str:
    said = [
        f"{got[0]} of {got[1]} expected lines in the {where}"
        for side, where in (("found", "logs"), ("good", "good run"))
        if (got := stage.seen(side)) is not None  # type: ignore[arg-type]
    ]
    return f"; {', '.join(said)}" if said else ""


def _some(texts: list[str], limit: int) -> str:
    more = f" (And {len(texts) - limit} more.)" if len(texts) > limit else ""
    return " ".join(texts[:limit]) + more
