"""LUMINA's report templates: their sections, the sections' kinds and their shapes.

The agent fills a draft section by section (``report_fill_section``) and submits it
(``submit_report``). Each section has a kind; the kind decides the shape the content
must have (a pydantic model below), how the checks treat it and how the HTML shows it.

Version 2 (phase 5) adds "Code involved", from the code graph. Version 3 adds the use case,
the component map, the sequence diagrams, the expected path with the failure fence, the
alternatives (they replace "Ruled out") and the verification plan. RCA + FTA (phase 7) has
its own template, ``lumina-rca-fta``: the same sections, a root cause that names its
fault-tree event, and the fault tree itself with the expected path, which LUMINA takes from
``/notes/fault-tree.json`` when the report is submitted (the agent doesn't fill them).
FTA on its own has ``lumina-fta``: the fault tree with its leading cause, and what to collect
to decide the causes that are still open. Nothing in it needs a log.

The one flow (docs/16) has the same parts: ``lumina-flow`` once the logs of the failure were
checked, with a root cause, and ``lumina-flow-no-logs`` before that, with a leading cause. So an
investigation can start without logs and go on with them, and an HTML template that shows the
reports of the older agents shows these too (``Template.like``).

This is what a report says. How it looks is ``render.py`` (LUMINA's own layout) or the
HTML template a LUMINA Admin uploaded (``layout.py``); both show the same content.
"""

import json
from dataclasses import dataclass, replace
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from lumina.fta import tree as ft

TEMPLATE_ID = "lumina-rca"
TEMPLATE_VERSION = "5"
RCA_FTA_TEMPLATE_VERSION = "4"
FTA_TEMPLATE_VERSION = "3"
FLOW_TEMPLATE_VERSION = "2"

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


class UseCase(_M):
    problem: Text
    result: Short
    scope: Text
    missing: str = Field(default="", max_length=4_000)
    steps: Annotated[list[Text], Field(max_length=30)] = []


class FailurePoint(_M):
    component: Short
    time: Short
    description: Text
    refs: Refs
    failure_class: ft.Category | None = None


class Component(_M):
    name: Short
    role: Text
    methods: Annotated[list[Short], Field(max_length=20)] = []
    source: str = Field(default="", max_length=600)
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
    kind: Literal["expected", "deviation", "failure"] | None = None


class SeqStep(BaseModel):
    """One message of a sequence diagram. Without refs it is drawn as not in the logs."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, populate_by_name=True)

    from_: Short = Field(alias="from")
    to: Short
    text: Short
    refs: Annotated[list[Ref], Field(max_length=10)] = []


class SeqObserved(SeqStep):
    refs: Annotated[list[Ref], Field(min_length=1, max_length=10)]
    failed: bool = False


class Sequence(_M):
    title: Short
    participants: Annotated[list[Short], Field(min_length=1, max_length=8)]
    steps: Annotated[list[SeqStep], Field(max_length=40)] = []
    expected: Annotated[list[SeqStep], Field(min_length=1, max_length=20)]
    observed: Annotated[list[SeqObserved], Field(min_length=1, max_length=20)]

    @model_validator(mode="after")
    def _known(self) -> "Sequence":
        names = set(self.participants)
        if len(names) != len(self.participants):
            raise ValueError("the participants repeat")
        for part in ("steps", "expected", "observed"):
            for i, st in enumerate(getattr(self, part)):
                for who in (st.from_, st.to):
                    if who not in names:
                        raise ValueError(f"{part}.{i}: {who!r} is not one of the participants")
        return self


class ExpectedPath(_M):
    stages: Annotated[list[ft.Stage], Field(min_length=1, max_length=40)]
    fence: ft.Fence | None = None


def _path(value: Any) -> Any:
    """The same rules as the fault tree's expected path (fault_tree_set_path)."""
    if not isinstance(value, dict) or set(value) - {"stages", "fence"}:
        return value  # the model says what is wrong
    stages = value.get("stages")
    fence = value.get("fence")
    if not isinstance(stages, list) or not all(isinstance(s, dict) for s in stages):
        return value
    if fence is not None and not isinstance(fence, dict):
        return value
    tree = ft.Tree()
    ft.set_path(tree, stages, fence)
    return {
        "stages": [s.model_dump(mode="json") for s in tree.stages],
        "fence": tree.fence.model_dump(mode="json") if tree.fence else None,
    }


class Alternative(_M):
    id: Annotated[str, Field(min_length=1, max_length=16)]
    hypothesis: Text
    label: Literal["hypothesis", "ruled_out"]
    evidence_for: Annotated[list[Evidence], Field(max_length=20)] = []
    evidence_against: Annotated[list[Evidence], Field(max_length=20)] = []
    would_decide: str = Field(default="", max_length=4_000)

    @model_validator(mode="after")
    def _shown(self) -> "Alternative":
        if self.label == "ruled_out" and not self.evidence_against:
            raise ValueError("ruled_out needs evidence_against: what shows that it didn't happen")
        if self.label == "hypothesis" and not (self.evidence_for and self.would_decide):
            raise ValueError("an open hypothesis needs evidence_for and would_decide")
        return self


class LogEvidence(_M):
    ref: Ref
    why: Text


class CodeItem(_M):
    ref: Ref  # graph:<node id>, graph:<node id>:L<line> for a log statement, or code:<path>:<line>
    role: Short
    why: Text


class CodeInvolved(_M):
    items: Annotated[list[CodeItem], Field(min_length=1, max_length=40)]
    # A call path through the graph, in order; every step must be an edge of the graph.
    path: Annotated[list[Ref], Field(max_length=20)] = []
    path_note: str = Field(default="", max_length=2_000)


class ShouldDo(_M):
    text: Text
    refs: Annotated[list[Ref], Field(max_length=20)] = []


class Happened(_M):
    answer: Literal["yes", "not_known"]
    text: str = Field(default="", max_length=2_000)
    refs: Annotated[list[Ref], Field(max_length=20)] = []


class CodeGap(_M):
    """A place where the code doesn't do what it should. LUMINA adds the label."""

    id: Annotated[str, Field(min_length=1, max_length=16)]
    statement: Text
    should: ShouldDo
    does: Evidence
    happened: Happened


class NextStep(_M):
    action: Text
    owner: Short
    priority: Literal["P1", "P2", "P3"] | None = None
    validation: str = Field(default="", max_length=4_000)


class VerificationStep(_M):
    step: Text
    expected: Text


class Verification(_M):
    steps: Annotated[list[VerificationStep], Field(min_length=1, max_length=30)]
    notes: str = Field(default="", max_length=4_000)


class Gap(_M):
    missing: Text
    would_decide: Text
    # A log of a run that worked is missing: the web app offers to add one.
    good_run: bool = False
    # Someone stopped the search before the agent looked at this. Not in the guidance: LUMINA tells
    # the agent when it happens (prompt.STOP), and puts in who it was (reports/service.py).
    not_checked: bool = False
    # An engineer asked the agent to leave this alone. Not in the guidance either: it is with the
    # rules for requests (prompt.REQUESTS).
    left_out: bool = False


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
    source: bool = False  # only in investigations with the source code

    def validate(self, content: Any) -> tuple[Any, list[str]]:
        """The content in its normal form, and what is wrong with it."""
        try:
            value = TypeAdapter(self.shape).validate_python(content)
        except ValidationError as exc:
            return None, [_explain(self.id, e) for e in exc.errors()[:12]]
        return TypeAdapter(self.shape).dump_python(value, mode="json", by_alias=True), []


def _explain(section: str, err: Any) -> str:
    where = ".".join(str(p) for p in err.get("loc", ()))
    where = f"{section}.{where}" if where else section
    msg = err.get("msg", "invalid")
    if err.get("type") == "extra_forbidden":
        msg = "unknown field (remove it)"
    if err.get("type") == "value_error":
        msg = msg.removeprefix("Value error, ")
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
        "use_case",
        "Use case",
        "use_case",
        True,
        "The setting of the bug. problem: the bug as reported. result: what was observed, in one "
        "line. scope: which logs there are and the time they cover. missing: what isn't there, "
        "for example a log of a good run. steps: what the user did, from the ticket (leave it "
        "empty if the ticket doesn't say).",
        UseCase,
        {
            "problem": "...",
            "result": "...",
            "scope": "...",
            "missing": "...",
            "steps": ["..."],
        },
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
        "Where and when it first went wrong: component, time, what happened, the line(s). "
        "failure_class: " + ", ".join(ft.CATEGORIES) + ".",
        FailurePoint,
        {
            "component": "ConnMgr",
            "time": "12-10 13:39:18.804",
            "description": "...",
            "refs": ["/inputs/a.log:92"],
            "failure_class": "timing",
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
        "implementation_gap",
        "Implementation gap",
        "implementation_gap",
        False,
        "Only when the source code shows one: a place where the code doesn't do what it should "
        "(an answer that nobody looks at, a missing case, a wrong limit, an order that isn't "
        "kept). Not a matter of style, and not what you didn't read. should: what it should do, "
        "from the ticket, a comment in the code, a skill or a doc, with refs where there are any. "
        "does: what the code does, with the lines that show it (code:<path>:<line>). happened: "
        "yes when a log, the ticket or an engineer shows that it happened in this failure, with "
        "those refs; else not_known, and text says what would show it. The one that has to do "
        "with the cause comes first. LUMINA adds the label.",
        _list(CodeGap, 0, 10),
        [
            {
                "id": "G1",
                "statement": "...",
                "should": {"text": "...", "refs": ["/inputs/ticket.md:12"]},
                "does": {"text": "...", "refs": ["code:<path>:<first>-<last>"]},
                "happened": {"answer": "yes", "text": "...", "refs": ["/inputs/a.log:92"]},
            }
        ],
        source=True,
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
        "The events that matter, in order, across components, each with its line(s) and its "
        "kind: expected (as it should be), deviation (the first signs) or failure.",
        _list(TimelineEntry, 1),
        [
            {
                "time": "13:39:18.804",
                "component": "ConnMgr",
                "event": "...",
                "refs": ["/inputs/a.log:92"],
                "kind": "failure",
            }
        ],
    ),
    Section(
        "sequences",
        "Expected and observed sequence",
        "sequences",
        True,
        "Who calls or messages whom, for a sequence diagram; LUMINA draws it. One diagram is "
        "usually enough. steps: what went as expected, up to the point where it went wrong. "
        "expected: what should have followed. observed: what the logs show instead, each step "
        "with its line(s), and failed: true where it broke. A step without refs is drawn as "
        "not in the logs. from and to are names from participants.",
        _list(Sequence, 1, 6),
        [
            {
                "title": "...",
                "participants": ["ConnMgr", "Modem"],
                "steps": [
                    {
                        "from": "ConnMgr",
                        "to": "Modem",
                        "text": "request link",
                        "refs": ["/inputs/a.log:90"],
                    }
                ],
                "expected": [{"from": "Modem", "to": "ConnMgr", "text": "link up"}],
                "observed": [
                    {
                        "from": "Modem",
                        "to": "ConnMgr",
                        "text": "no carrier",
                        "failed": True,
                        "refs": ["/inputs/a.log:92"],
                    }
                ],
            }
        ],
    ),
    Section(
        "expected_path",
        "Call chain and failure fence",
        "expected_path",
        True,
        "The stages the feature should pass, in order, from the trigger to the result: "
        "component, function, graph_ref with a code graph, ipc if it crosses processes, status "
        "(healthy and diverged cite the lines that show it; otherwise no_data), refs, note. "
        "fence: the last healthy stage, the first divergent one, the time window, and what is "
        "and isn't known about that boundary.",
        Annotated[ExpectedPath, BeforeValidator(_path)],
        {
            "stages": [
                {
                    "id": "S1",
                    "component": "ConnMgr",
                    "function": "requestLink",
                    "status": "healthy",
                    "refs": ["/inputs/a.log:90"],
                    "note": "...",
                }
            ],
            "fence": {
                "last_healthy": "S1",
                "first_divergent": "S2",
                "window_start": "13:39:18.100",
                "window_end": "13:39:18.804",
                "summary": "...",
            },
        },
    ),
    Section(
        "component_map",
        "Component map",
        "component_map",
        True,
        "The components that take part, each with its role in this bug, the methods or messages "
        "that matter, where its source is (path, if known) and a line or code node that shows it.",
        _list(Component, 1, 30),
        [
            {
                "name": "ConnMgr",
                "role": "...",
                "methods": ["requestLink"],
                "source": "net/ConnMgr.cpp",
                "refs": ["/inputs/a.log:90"],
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
        "graph:<node id>:L<line> for a log statement; lines of the source code as "
        "code:<path>:<first>-<last>), each with its role and why; and "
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
        "alternatives",
        "Alternative hypotheses",
        "alternatives",
        False,
        "Other causes you checked, and errors that turned out to be unrelated, each with an id "
        "(A1, A2...), the evidence for and against, and a label: ruled_out (evidence_against "
        "shows that it didn't happen; a missing log line never does) or hypothesis (still open: "
        "would_decide says what would settle it).",
        _list(Alternative, 0, 40),
        [
            {
                "id": "A1",
                "hypothesis": "...",
                "label": "ruled_out",
                "evidence_for": [{"text": "...", "refs": ["/inputs/a.log:40"]}],
                "evidence_against": [{"text": "...", "refs": ["/inputs/a.log:44"]}],
                "would_decide": "",
            }
        ],
    ),
    Section(
        "next_steps",
        "Recommended next steps",
        "next_steps",
        True,
        "Fixes and further checks, most urgent first: the action, the component, file or team "
        "it concerns, priority P1 (now) to P3 (later), and how to tell that it worked.",
        _list(NextStep, 1),
        [{"action": "...", "owner": "ConnMgr", "priority": "P1", "validation": "..."}],
    ),
    Section(
        "verification",
        "Verification plan",
        "verification",
        True,
        "How to prove the cause and the fix: steps in order, each with what should be seen. "
        "notes: limits of this analysis that a reader must know. LUMINA adds the tools, the "
        "model and the versions itself.",
        Verification,
        {"steps": [{"step": "...", "expected": "..."}], "notes": "..."},
    ),
    Section(
        "gaps",
        "Gaps",
        "gaps",
        False,
        "Missing logs or data, and what each would decide. good_run: true when a log of the same "
        "steps from a run that worked would decide it.",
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
# Sections of earlier versions that a draft may still hold, and what to do about them.
RETIRED = {
    "ruled_out": "is now part of alternatives (label ruled_out): move what still matters there, "
    "then remove it with report_clear_section"
}


@dataclass(frozen=True)
class Template:
    id: str
    version: str
    sections: tuple[Section, ...]
    note: str = ""
    # Sections of the other agent's template that a draft may hold; they are left out.
    ignored: tuple[str, ...] = ()
    # The older agent whose reports have the same parts: rca, rca_fta or fta.
    like: str = "rca"

    @property
    def cause_title(self) -> str:
        """Root cause, or Leading cause where no log could show what happened."""
        return self.by_id["root_cause"].title

    @property
    def by_id(self) -> dict[str, Section]:
        return {s.id: s for s in self.sections}

    def guide(self, source: bool = False) -> str:
        """The template as the agent sees it in its system prompt. ``source``: whether it can read
        the source code."""
        lines = [
            f"Template {self.id} v{self.version}. Sections (id, kind, required) and what "
            "goes in each, with the shape of its content:"
        ]
        for s in self.sections:
            if s.source and not source:
                continue
            req = "required" if s.required else "optional"
            lines.append(f"- {s.id} ({req}): {s.guidance}\n  Shape: {json.dumps(s.example)}")
        if self.note:
            lines.append(self.note)
        return "\n".join(lines)


RCA = Template(TEMPLATE_ID, TEMPLATE_VERSION, SECTIONS)

_rc = BY_ID["root_cause"]
RCA_FTA = Template(
    "lumina-rca-fta",
    RCA_FTA_TEMPLATE_VERSION,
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
        if s.id != "expected_path"
    ),
    ignored=("expected_path",),
    note=(
        "The fault tree is not a section you fill: LUMINA copies /notes/fault-tree.json into "
        "the report when you submit (the expected path and fence, the tree, the events, the "
        "minimal cut sets and the reviewer's open points). submit_report refuses a tree with "
        "events not checked or other errors, and an RCA + FTA report without a review from "
        "this turn when the reviewer can run."
    ),
    like="rca_fta",
)

_TICKET = "/inputs/ticket.md:12"
_CODE = "graph:<node id>"
# The sections of an FTA report. The others aren't in it: the fault tree has the causes, the
# alternatives and the failure fence.
_FTA: tuple[Section, ...] = (
    replace(
        BY_ID["summary"],
        guidance="2-5 sentences anyone can understand: what goes wrong, how the software could "
        "cause it, the leading cause with its label, and what would decide it. If there were "
        "no logs, say that the causes come from the ticket and the code.",
        example="After ignition ON the uplink stays down. The code allows three causes ...",
    ),
    replace(
        BY_ID["use_case"],
        guidance="The setting of the bug. problem: the bug as reported. result: what was "
        "observed, in one line. scope: what the analysis is based on: the ticket, the code "
        "graph, and which logs, or that there are none. missing: what isn't there. steps: what "
        "the user did, from the ticket (leave it empty if the ticket doesn't say).",
    ),
    replace(
        BY_ID["expected_actual"],
        guidance="What should have happened and what happened instead, from the ticket, the "
        "user's request and the logs if there are any. Cite the ticket's lines.",
        example={"expected": "...", "actual": "...", "refs": [_TICKET]},
    ),
    replace(
        BY_ID["root_cause"],
        title="Leading cause",
        guidance="The cause to check first, labelled hypothesis, or confirmed when it is "
        "proven, with evidence for and against and how to confirm it (required for a "
        "hypothesis). statement: the cause, and why it comes first. event: the basic or "
        "undeveloped event of the fault tree it is (E<n>): on an active minimal cut set, with "
        "the same label, and sharing at least one piece of evidence with evidence_for.",
        shape=RootCauseFta,
        example={
            "statement": "...",
            "label": "hypothesis",
            "evidence_for": [{"text": "...", "refs": [_TICKET, _CODE]}],
            "evidence_against": [],
            "how_to_confirm": "...",
            "event": "E7",
        },
    ),
    replace(
        BY_ID["component_map"],
        required=False,
        guidance="The components that take part, each with its role in this failure, the methods "
        "or messages that matter, where its source is (path, if known) and a code node or line "
        "that shows it.",
        example=[
            {
                "name": "ConnMgr",
                "role": "...",
                "methods": ["requestLink"],
                "source": "net/ConnMgr.cpp",
                "refs": [_CODE],
            }
        ],
    ),
    BY_ID["implementation_gap"],
    BY_ID["code_involved"],
    replace(
        BY_ID["timeline"],
        required=False,
        guidance="Only when logs or the ticket give times: the events that matter, in order, "
        "each with its line(s) and its kind: expected, deviation or failure.",
    ),
    replace(
        BY_ID["sequences"],
        required=False,
        guidance="Only when logs show what happened: who calls or messages whom, for a sequence "
        "diagram that LUMINA draws. steps: what went as expected. expected: what should have "
        "followed. observed: what the logs show instead, each step with its line(s), and "
        "failed: true where it broke. from and to are names from participants. Without logs "
        "leave it out: the expected path of the fault tree shows what should happen.",
    ),
    replace(
        BY_ID["log_evidence"],
        required=False,
        guidance="Only with logs: the key log excerpts (path:line or path:first-last, at most "
        "200 lines) and why each matters. LUMINA copies the lines into the report.",
    ),
    replace(
        BY_ID["gaps"],
        title="Logs and data to collect",
        guidance="What would decide the open causes, the most useful first. missing: the log "
        "statement, component and level, the data or the test. would_decide: which events "
        "(E<n>) it decides, and what each outcome means. Required while a cause of the tree is "
        "a hypothesis or has no data. good_run: true when a log of the same steps from a run that "
        "worked would decide it.",
        example=[
            {
                "missing": "Log of ConnMgr at level debug, the line 'reuse session'",
                "would_decide": "E7: the line right before the failure confirms it; ...",
            }
        ],
    ),
    replace(
        BY_ID["next_steps"],
        guidance="What to do now, most urgent first: checks, logs to collect, and fixes that are "
        "right whatever the cause is; each with the component, file or team it concerns, "
        "priority P1 (now) to P3 (later), and how to tell that it worked.",
    ),
    replace(
        BY_ID["verification"],
        guidance="How to prove the leading cause and tell it from the others: steps in order, "
        "each with what should be seen. notes: limits of this analysis that a reader must know. "
        "LUMINA adds the tools, the model and the versions itself.",
    ),
    BY_ID["assumptions"],
)
FTA = Template(
    "lumina-fta",
    FTA_TEMPLATE_VERSION,
    _FTA,
    ignored=("expected_path",),
    note=(
        "The fault tree is not a section you fill: LUMINA copies /notes/fault-tree.json into "
        "the report when you submit (the expected path, the tree, the events, the minimal cut "
        "sets and the reviewer's open points). submit_report refuses a tree with events not "
        "checked or other errors, and an FTA report without a review from this turn when the "
        "reviewer can run."
    ),
    like="fta",
)

_FLOW_NOTE = (
    "The expected path and the fault tree are not sections you fill: LUMINA copies "
    "/notes/fault-tree.json into the report when you submit (the path with its expected log lines "
    "and their counts, the fence, the tree, the events, the minimal cut sets and the reviewer's "
    "open points), and says which stages ran. submit_report refuses a tree with events not checked "
    "or other errors, and a report without a review from this turn when the reviewer can run."
)
_gaps = replace(
    FTA.by_id["gaps"],
    guidance=FTA.by_id["gaps"].guidance.replace(
        "Required while a cause of the tree is a hypothesis or has no data.",
        "Required while a cause of the tree is a hypothesis or has no data, unless the root cause "
        "is confirmed.",
    ),
)
FLOW = Template(
    "lumina-flow",
    FLOW_TEMPLATE_VERSION,
    tuple(_gaps if s.id == "gaps" else s for s in RCA_FTA.sections),
    ignored=("expected_path",),
    note=_FLOW_NOTE,
    like="rca_fta",
)
FLOW_NO_LOGS = Template(
    "lumina-flow-no-logs",
    FLOW_TEMPLATE_VERSION,
    _FTA,
    # A draft can have them when a log turned out to be a good run.
    ignored=("expected_path", "failure_point", "findings", "alternatives"),
    note=_FLOW_NOTE,
    like="fta",
)
TEMPLATES = {t.id: t for t in (RCA, RCA_FTA, FTA, FLOW, FLOW_NO_LOGS)}
_BY_AGENT = {"rca": RCA, "rca_fta": RCA_FTA, "fta": FTA, "flow": FLOW}


def for_agent(agent: str, failure: bool = True) -> Template:
    """``failure``: whether there is a log of the run with the problem (the one flow)."""
    if agent == "flow" and not failure:
        return FLOW_NO_LOGS
    return _BY_AGENT.get(agent, RCA)


def by_template_id(template_id: str | None) -> Template:
    return TEMPLATES.get(template_id or "", RCA)


def guide() -> str:
    """The RCA template as the agent sees it in its system prompt."""
    return RCA.guide()
