"""LUMINA's default RCA report template: its sections, their kinds and their shapes.

The agent fills a draft section by section (``report_fill_section``) and submits it
(``submit_report``). Each section has a kind; the kind decides the shape the content
must have (a pydantic model below), how the checks treat it and how the HTML shows it.

Version 2 (phase 5) adds "Code involved", from the code graph. RCA + FTA (phase 7) has
its own template, ``lumina-rca-fta``: the same sections, a root cause that names its
fault-tree event, and the fault tree itself, which LUMINA takes from
``/notes/fault-tree.json`` when the report is submitted (the agent doesn't fill it).
Admins' own HTML templates (docs/16) are not in v1.
"""

import json
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

TEMPLATE_ID = "lumina-rca"
TEMPLATE_VERSION = "2"

Label = Literal["confirmed", "hypothesis", "ruled_out"]
RootLabel = Literal["confirmed", "hypothesis"]
LABEL_TEXT = {"confirmed": "Confirmed", "hypothesis": "Hypothesis", "ruled_out": "Ruled out"}

Ref = Annotated[str, Field(min_length=2, max_length=600)]
Refs = Annotated[list[Ref], Field(min_length=1, max_length=40)]
Text = Annotated[str, Field(min_length=1, max_length=8_000)]
Short = Annotated[str, Field(min_length=1, max_length=300)]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Evidence(_M):
    text: Text
    refs: Refs


class ExpectedActual(_M):
    expected: Text
    actual: Text
    refs: Refs


class FailurePoint(_M):
    component: Short
    time: Short
    description: Text
    refs: Refs


class RootCause(_M):
    statement: Text
    label: RootLabel
    evidence_for: Annotated[list[Evidence], Field(min_length=1, max_length=30)]
    evidence_against: Annotated[list[Evidence], Field(max_length=30)] = []
    how_to_confirm: str = Field(default="", max_length=4_000)


class RootCauseFta(RootCause):
    event: Annotated[str, Field(pattern=r"^E\d+$")]  # the basic event of the fault tree


class Finding(_M):
    id: Annotated[str, Field(min_length=1, max_length=16)]
    title: Short
    detail: Text
    label: Label
    refs: Refs


class TimelineEntry(_M):
    time: Short
    component: Short
    event: Text
    refs: Refs


class LogEvidence(_M):
    ref: Ref
    why: Text


class CodeItem(_M):
    ref: Ref  # graph:<node id>, or graph:<node id>:L<line> for a log statement
    role: Short
    why: Text


class CodeInvolved(_M):
    items: Annotated[list[CodeItem], Field(min_length=1, max_length=40)]
    # A call path through the graph, in order; every step must be an edge of the graph.
    path: Annotated[list[Ref], Field(max_length=20)] = []
    path_note: str = Field(default="", max_length=2_000)


class RuledOut(_M):
    what: Short
    why: Text
    refs: Refs


class NextStep(_M):
    action: Text
    owner: Short


class Gap(_M):
    missing: Text
    would_decide: Text


def _list(model: Any, min_items: int, max_items: int = 200) -> Any:
    return Annotated[list[model], Field(min_length=min_items, max_length=max_items)]


@dataclass(frozen=True)
class Section:
    id: str
    title: str
    kind: str
    required: bool
    guidance: str
    shape: Any  # a type for pydantic's TypeAdapter
    example: Any

    def validate(self, content: Any) -> tuple[Any, list[str]]:
        """The content in its normal form, and what is wrong with it."""
        try:
            value = TypeAdapter(self.shape).validate_python(content)
        except ValidationError as exc:
            return None, [_explain(self.id, e) for e in exc.errors()[:12]]
        return TypeAdapter(self.shape).dump_python(value, mode="json"), []


def _explain(section: str, err: Any) -> str:
    where = ".".join(str(p) for p in err.get("loc", ()))
    where = f"{section}.{where}" if where else section
    msg = err.get("msg", "invalid")
    if err.get("type") == "extra_forbidden":
        msg = "unknown field (remove it)"
    return f"{where}: {msg}"


SECTIONS: tuple[Section, ...] = (
    Section(
        "summary",
        "Summary",
        "text",
        True,
        "2-4 sentences anyone can understand: what went wrong, the root cause and its label.",
        Annotated[str, Field(min_length=20, max_length=3_000)],
        "After ignition ON the uplink stays down because ...",
    ),
    Section(
        "expected_actual",
        "Expected and actual behaviour",
        "expected_actual",
        True,
        "What should have happened (from the ticket and the user's request) and what the logs "
        "show happened instead.",
        ExpectedActual,
        {"expected": "...", "actual": "...", "refs": ["/inputs/a.log:120"]},
    ),
    Section(
        "failure_point",
        "Failure point",
        "failure_point",
        True,
        "Where and when it first went wrong: component, time, what happened, the line(s).",
        FailurePoint,
        {
            "component": "ConnMgr",
            "time": "12-10 13:39:18.804",
            "description": "...",
            "refs": ["/inputs/a.log:92"],
        },
    ),
    Section(
        "root_cause",
        "Root cause",
        "root_cause",
        True,
        "The cause, labelled confirmed or hypothesis, with evidence for and against and how to "
        "confirm it (required for a hypothesis).",
        RootCause,
        {
            "statement": "...",
            "label": "hypothesis",
            "evidence_for": [{"text": "...", "refs": ["/inputs/a.log:92"]}],
            "evidence_against": [],
            "how_to_confirm": "...",
        },
    ),
    Section(
        "findings",
        "Findings",
        "findings",
        True,
        "Each fact or hypothesis that matters, with an id (F1, F2...), a label and its lines. "
        "Include alternatives you checked.",
        _list(Finding, 1),
        [
            {
                "id": "F1",
                "title": "...",
                "detail": "...",
                "label": "confirmed",
                "refs": ["/inputs/a.log:92-95"],
            }
        ],
    ),
    Section(
        "timeline",
        "Timeline",
        "timeline",
        True,
        "The events that matter, in order, across components, each with its line(s).",
        _list(TimelineEntry, 1),
        [
            {
                "time": "13:39:18.804",
                "component": "ConnMgr",
                "event": "...",
                "refs": ["/inputs/a.log:92"],
            }
        ],
    ),
    Section(
        "log_evidence",
        "Log lines involved",
        "log_evidence",
        True,
        "The key log excerpts (path:line or path:first-last, at most 200 lines) and why each "
        "matters. LUMINA copies the lines into the report.",
        _list(LogEvidence, 1, 60),
        [{"ref": "/inputs/a.log:90-96", "why": "..."}],
    ),
    Section(
        "code_involved",
        "Code involved",
        "code_involved",
        False,
        "From the code graph, when the project has one: the functions and log statements that "
        "matter (cite them as the graph tools print them: graph:<node id>, and "
        "graph:<node id>:L<line> for a log statement), each with its role and why; and "
        "optionally the call path that connects them, in order (each step must be an edge in "
        "the graph). LUMINA copies the nodes into the report.",
        CodeInvolved,
        {
            "items": [
                {
                    "ref": "graph:<node id>:L<line>",
                    "role": "prints the failing line",
                    "why": "...",
                }
            ],
            "path": ["graph:<caller id>", "graph:<node id>"],
            "path_note": "...",
        },
    ),
    Section(
        "ruled_out",
        "Ruled out",
        "ruled_out",
        False,
        "Errors or causes that are unrelated, and the evidence that rules each out. A missing "
        "log line never rules anything out.",
        _list(RuledOut, 0),
        [{"what": "...", "why": "...", "refs": ["/inputs/a.log:40"]}],
    ),
    Section(
        "next_steps",
        "Recommended next steps",
        "next_steps",
        True,
        "Actions, and the component or team that owns each.",
        _list(NextStep, 1),
        [{"action": "...", "owner": "ConnMgr"}],
    ),
    Section(
        "gaps",
        "Gaps",
        "gaps",
        False,
        "Missing logs or data, and what each would decide.",
        _list(Gap, 0),
        [{"missing": "...", "would_decide": "..."}],
    ),
    Section(
        "assumptions",
        "Assumptions",
        "list",
        False,
        "What you assumed, especially for skipped questions or turns nobody could answer.",
        _list(Annotated[str, Field(min_length=1, max_length=2_000)], 0),
        ["..."],
    ),
)

BY_ID = {s.id: s for s in SECTIONS}


@dataclass(frozen=True)
class Template:
    id: str
    version: str
    sections: tuple[Section, ...]
    note: str = ""

    @property
    def by_id(self) -> dict[str, Section]:
        return {s.id: s for s in self.sections}

    def guide(self) -> str:
        """The template as the agent sees it in its system prompt."""
        lines = [
            f"Template {self.id} v{self.version}. Sections (id, kind, required) and what "
            "goes in each, with the shape of its content:"
        ]
        for s in self.sections:
            req = "required" if s.required else "optional"
            lines.append(f"- {s.id} ({req}): {s.guidance}\n  Shape: {json.dumps(s.example)}")
        if self.note:
            lines.append(self.note)
        return "\n".join(lines)


RCA = Template(TEMPLATE_ID, TEMPLATE_VERSION, SECTIONS)

_rc = BY_ID["root_cause"]
RCA_FTA = Template(
    "lumina-rca-fta",
    "1",
    tuple(
        Section(
            "root_cause",
            _rc.title,
            _rc.kind,
            True,
            "The cause, labelled confirmed or hypothesis, with evidence for and against and how "
            "to confirm it (required for a hypothesis). event: the basic or undeveloped event of "
            "the fault tree it is (E<n>): on an active minimal cut set, with the same label, and "
            "sharing at least one piece of evidence with evidence_for.",
            RootCauseFta,
            {**_rc.example, "event": "E7"},
        )
        if s.id == "root_cause"
        else s
        for s in SECTIONS
    ),
    note=(
        "The fault tree is not a section you fill: LUMINA copies /notes/fault-tree.json into "
        "the report when you submit (the expected path and fence, the tree, the events, the "
        "minimal cut sets and the reviewer's open points). submit_report refuses a tree with "
        "events not checked or other errors, and an RCA + FTA report without a review from "
        "this turn when the reviewer can run."
    ),
)
TEMPLATES = {t.id: t for t in (RCA, RCA_FTA)}


def for_agent(agent: str) -> Template:
    return RCA_FTA if agent == "rca_fta" else RCA


def by_template_id(template_id: str | None) -> Template:
    return TEMPLATES.get(template_id or "", RCA)


def guide() -> str:
    """The RCA template as the agent sees it in its system prompt."""
    return RCA.guide()
