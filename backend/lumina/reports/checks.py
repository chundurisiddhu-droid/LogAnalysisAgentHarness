"""The checks a report draft must pass before it becomes a report version (docs/09).

- every required section is filled and has its kind's shape;
- every cited line exists (``/inputs/<file>:<line>`` or ``:<first>-<last>``), every
  cited tool result (``#<n>``) exists and is one that can show something (not a failed call,
  nor one that only writes), every cited code node (``graph:<node id>``, or
  ``graph:<node id>:L<line>`` for a log statement) is in the investigation's code graph;
  engineers' statements are cited as ``engineer: <who and what>``;
- each step of the "Code involved" call path is an edge of the graph;
- a root cause labelled hypothesis says how to confirm it;
- no confidence scores anywhere (docs/10), and nothing is ruled out only because a log
  line is missing.

The cited lines and code nodes are copied into the report (``excerpts``), so it stays
readable and checkable without the investigation's files or its graph (F-3).
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lumina.graphs.query import GraphIndex
from lumina.harness.trace import ToolCall
from lumina.reports import template

LINE_REF = re.compile(r"^(?P<path>/inputs/.+?):(?P<a>\d+)(?:-(?P<b>\d+))?$")
TOOL_REF = re.compile(r"^#(?P<n>\d+)$")
ENGINEER_REF = re.compile(r"^engineer:\s*\S.*$", re.IGNORECASE)
GRAPH_REF = re.compile(r"^graph:\S+$")
CODE_PATH = "code-path"  # the excerpt key of the checked call path
# Calls that write, plan or report: their result can't be evidence, so a citation of one is a
# wrong number.
NO_EVIDENCE = frozenset(
    {
        "write_file",
        "edit_file",
        "write_todos",
        "compact_context",
        "report_fill_section",
        "report_clear_section",
        "submit_report",
        "fault_tree_add_event",
        "fault_tree_update_event",
        "fault_tree_set_status",
        "fault_tree_remove_event",
        "fault_tree_set_path",
        "branch_result",
        "review_result",
        "compare_findings",
        "skip_good_run",
    }
)
NUMBERS = "Each result starts with its own number: [tool result #n]"
MAX_RANGE = 200
EXCERPT_LINES = 40
TOOL_EXCERPT_LINES = 25

CONFIDENCE = re.compile(
    r"\bconfiden(?:ce|t)\b|\blikelihood\b|\bprobability\b"
    r"|\b(?:high|medium|low|moderate)(?:ly)?[- ](?:likely|probable|certain|confidence)\b"
    r"|\b\d{1,3}(?:\.\d+)?\s?%\s*(?:sure|certain|likely|probable|chance)"
    r"|\b(?:sure|certain|likely|chance)\D{0,12}\b\d{1,3}(?:\.\d+)?\s?%",
    re.IGNORECASE,
)
ABSENCE = re.compile(
    r"\b(?:no|not|never|missing|absent|absence of|lack of|without)\b[^.;]{0,40}"
    r"\b(?:log|logs|logged|line|lines|message|messages|entry|entries|trace|print(?:ed)?)\b"
    r"|\bnot (?:seen|found|present|logged|observed|shown) in the logs?\b",
    re.IGNORECASE,
)


@dataclass
class Checked:
    content: dict[str, Any]
    problems: list[str]
    excerpts: dict[str, Any] = field(default_factory=dict)
    template_id: str = template.TEMPLATE_ID
    template_version: str = template.TEMPLATE_VERSION

    @property
    def ok(self) -> bool:
        return not self.problems


class EvidenceReader:
    """Reads cited lines from the investigation's inputs and tool results, and cited code
    nodes from its graph version (if it has one). ``unread`` says whether the decision
    model hid a tool result that the agent never opened: that one can't be cited. ``call``
    says which tool call has a number, from the trace."""

    def __init__(
        self,
        root: Path,
        graph: GraphIndex | None = None,
        graph_label: str = "",
        unread: Callable[[int], bool] | None = None,
        call: Callable[[int], ToolCall | None] | None = None,
    ) -> None:
        self.root = root
        self.unread = unread
        self.call = call
        self.graph = graph
        self.graph_label = graph_label
        self._files: dict[str, list[str] | None] = {}

    def _lines(self, path: str, upto: int) -> list[str] | None:
        cached = self._files.get(path)
        if cached is not None and len(cached) >= upto:
            return cached
        inputs = (self.root / "inputs").resolve()
        target = (self.root / path.lstrip("/")).resolve()
        if not target.is_relative_to(inputs) or not target.is_file():
            self._files[path] = None
            return None
        out: list[str] = []
        # A line ends at "\n" only, as in the log index: a log saved on Windows may have "\r\r\n".
        with target.open("r", encoding="utf-8", errors="replace", newline="\n") as fh:
            for line in fh:
                out.append(line.rstrip("\r\n"))
                if len(out) >= upto + EXCERPT_LINES:
                    break
        self._files[path] = out
        return out

    def check(self, ref: str) -> tuple[str | None, dict[str, Any] | None]:
        """A problem with the reference, or what it shows."""
        ref = ref.strip()
        m = LINE_REF.match(ref)
        if m:
            path, a = m["path"], int(m["a"])
            b = int(m["b"] or a)
            if a < 1 or b < a:
                return f"{ref}: the line range is wrong", None
            if b - a >= MAX_RANGE:
                return f"{ref}: cite at most {MAX_RANGE} lines at a time", None
            lines = self._lines(path, b)
            if lines is None:
                return f"{ref}: no such input file", None
            if b > len(lines):
                return f"{ref}: the file has only {len(lines)} lines", None
            shown = lines[a - 1 : min(b, a - 1 + EXCERPT_LINES)]
            return None, {
                "kind": "lines",
                "path": path,
                "first": a,
                "last": b,
                "lines": shown,
                "cut": b - a + 1 > len(shown),
            }
        m = TOOL_REF.match(ref)
        if m:
            n = int(m["n"])
            f = self.root / "history" / "tool-results" / f"{n}.txt"
            if not f.is_file():
                return f"{ref}: there is no tool result #{n}. {NUMBERS}", None
            call = self.call(n) if self.call is not None else None
            if call is not None and call.failed:
                return f"{ref}: that call failed ({call.text()}), so it shows nothing", None
            if call is not None and call.name in NO_EVIDENCE:
                return (
                    f"{ref} is a {call.name} call, which shows nothing about the bug. {NUMBERS}",
                    None,
                )
            if self.unread is not None and self.unread(n):
                return (
                    f"{ref}: you got only a note for this result (nothing relevant in it) and "
                    f'never opened it. Read it first: read_file("/history/tool-results/{n}.txt")',
                    None,
                )
            with f.open("r", encoding="utf-8", errors="replace") as fh:
                head = zip(range(TOOL_EXCERPT_LINES + 1), fh, strict=False)
                lines = [ln.rstrip("\n") for _, ln in head]
            return None, {
                "kind": "tool",
                "n": n,
                "tool": call.name if call is not None else "",
                "lines": lines[:TOOL_EXCERPT_LINES],
                "cut": len(lines) > TOOL_EXCERPT_LINES,
            }
        if ENGINEER_REF.match(ref):
            return None, {"kind": "engineer", "text": ref.split(":", 1)[1].strip()}
        if GRAPH_REF.match(ref):
            if self.graph is None:
                return f"{ref}: this investigation has no code graph", None
            node, stmt, problem = self.graph.resolve(ref)
            if problem or node is None:
                return f"{ref}: {problem}", None
            return None, {
                "kind": "code",
                "graph": self.graph_label,
                "node": node.brief(),
                "statement": stmt.brief() if stmt else None,
            }
        return (
            f"{ref!r} is not a reference. Use /inputs/<file>:<line>, "
            "/inputs/<file>:<first>-<last>, #<tool call number>, graph:<node id> "
            "(graph:<node id>:L<line> for a log statement) or 'engineer: <who said what>'",
            None,
        )

    def cited_calls(self, refs: Iterable[str]) -> str:
        """Which calls the ``#n`` among these references are, so that a wrong number shows."""
        if self.call is None:
            return ""
        numbers = {int(m["n"]) for r in refs if (m := TOOL_REF.match(r.strip()))}
        calls = [c for n in sorted(numbers) if (c := self.call(n)) is not None]
        return "".join(f"\nCited: {c.text()}" for c in calls)

    def path_steps(self, refs: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
        """The edges between consecutive nodes of a call path, or what is wrong."""
        problems: list[str] = []
        steps: list[dict[str, Any]] = []
        if self.graph is None:
            return [], ["code_involved.path: this investigation has no code graph"]
        nodes = []
        for i, ref in enumerate(refs):
            node, _, problem = self.graph.resolve(ref)
            if node is None:
                problems.append(f"code_involved.path.{i}: {ref}: {problem}")
            nodes.append(node)
        if problems:
            return [], problems
        for i, (a, b) in enumerate(zip(nodes, nodes[1:], strict=False)):
            assert a is not None and b is not None
            edge = self.graph.edge_between(a, b)
            if edge is None:
                problems.append(
                    f"code_involved.path.{i}-{i + 1}: no edge joins {a.title} and {b.title} in "
                    "the graph. Use graph_path to find the real steps, or drop the path."
                )
                continue
            steps.append(
                {
                    "from": a.brief(),
                    "to": b.brief(),
                    "relation": edge.rel,
                    "confidence": edge.conf,
                    "reversed": edge.src.n != a.n,
                }
            )
        return steps, problems


def walk_refs(value: Any) -> list[str]:
    out: list[str] = []
    if isinstance(value, dict):
        for k, v in value.items():
            if k == "refs" and isinstance(v, list):
                out.extend(str(r) for r in v)
            elif k in ("ref", "graph_ref") and isinstance(v, str):
                if v.strip():
                    out.append(v)
            else:
                out.extend(walk_refs(v))
    elif isinstance(value, list):
        for v in value:
            out.extend(walk_refs(v))
    return out


def _strings(value: Any, where: str) -> list[tuple[str, str]]:
    if isinstance(value, str):
        return [(where, value)]
    if isinstance(value, dict):
        skip = ("refs", "ref", "path", "graph_ref", "source")
        return [s for k, v in value.items() if k not in skip for s in _strings(v, f"{where}.{k}")]
    if isinstance(value, list):
        return [s for i, v in enumerate(value) for s in _strings(v, f"{where}.{i}")]
    return []


def language_problems(section_id: str, content: Any) -> list[str]:
    problems = []
    for where, text in _strings(content, section_id):
        m = CONFIDENCE.search(text)
        if m:
            problems.append(
                f"{where}: {m.group(0)!r} reads as a confidence rating. LUMINA never rates "
                "confidence: give the label, the evidence for and against, and how to confirm."
            )
    ruled_out_texts: list[tuple[str, str]] = []
    if section_id == "alternatives" and isinstance(content, list):
        ruled_out_texts = [
            (f"alternatives.{i}.evidence_against.{j}", e.get("text", ""))
            for i, a in enumerate(content)
            if a.get("label") == "ruled_out"
            for j, e in enumerate(a.get("evidence_against") or [])
        ]
    if section_id == "findings" and isinstance(content, list):
        ruled_out_texts = [
            (f"findings.{i}.detail", f.get("detail", ""))
            for i, f in enumerate(content)
            if f.get("label") == "ruled_out"
        ]
    for where, text in ruled_out_texts:
        m = ABSENCE.search(text)
        if m:
            problems.append(
                f"{where}: {m.group(0)!r} sounds like it is ruled out because a log line is "
                "missing. A missing line never rules anything out: cite a line that shows it "
                "didn't happen (or worked), or label it hypothesis."
            )
    return problems


def check_section(
    section_id: str,
    content: Any,
    reader: EvidenceReader,
    tpl: template.Template = template.RCA,
) -> tuple[Any, list[str]]:
    by_id = tpl.by_id
    section = by_id.get(section_id)
    if section is None:
        if section_id in template.RETIRED:
            return None, [f"{section_id} {template.RETIRED[section_id]}"]
        if section_id in tpl.ignored:
            return None, [f"{section_id}: not a section here; the fault tree has it"]
        ids = ", ".join(by_id)
        return None, [f"There is no section {section_id!r}. Sections: {ids}"]
    value, problems = section.validate(content)
    if problems:
        return None, problems
    problems = language_problems(section_id, value)
    for ref in dict.fromkeys(walk_refs(value)):
        problem, _ = reader.check(ref)
        if problem:
            problems.append(f"{section_id}: {problem}")
    if section_id == "code_involved":
        for i, item in enumerate(value["items"]):
            if not GRAPH_REF.match(item["ref"].strip()):
                problems.append(
                    f"code_involved.items.{i}.ref: cite code as graph:<node id> "
                    "(graph:<node id>:L<line> for a log statement)"
                )
        if value.get("path"):
            if len(value["path"]) < 2:
                problems.append("code_involved.path: a path has at least two nodes")
            else:
                problems.extend(reader.path_steps([r.strip() for r in value["path"]])[1])
    if section_id == "log_evidence":
        for i, item in enumerate(value):
            if not LINE_REF.match(item["ref"].strip()):
                problems.append(
                    f"log_evidence.{i}.ref: give a log line or range, /inputs/<file>:<line>"
                )
    if (
        section_id == "root_cause"
        and value["label"] == "hypothesis"
        and not value["how_to_confirm"].strip()
    ):
        problems.append("root_cause.how_to_confirm: say how to confirm a hypothesis")
    if section_id in ("findings", "alternatives"):
        ids = [item["id"] for item in value]
        if len(set(ids)) != len(ids):
            problems.append(f"{section_id}: the ids repeat; give each its own")
    return value, problems


def check_draft(
    draft: dict[str, Any], reader: EvidenceReader, tpl: template.Template = template.RCA
) -> Checked:
    """Check a whole draft; on success also collect the excerpts of every cited reference."""
    content: dict[str, Any] = {}
    problems: list[str] = []
    by_id = tpl.by_id
    for section in tpl.sections:
        if section.id not in draft or draft[section.id] in (None, "", []):
            if section.required:
                problems.append(f"{section.id}: required, not filled yet")
            continue
        value, section_problems = check_section(section.id, draft[section.id], reader, tpl)
        problems.extend(section_problems)
        if value is not None:
            content[section.id] = value
    for key in draft:
        if key in by_id or key in tpl.ignored:
            continue
        if key in template.RETIRED:
            problems.append(f"{key} {template.RETIRED[key]}")
        else:
            problems.append(f"{key}: not a section of the template")
    checked = Checked(
        content=content, problems=problems, template_id=tpl.id, template_version=tpl.version
    )
    if checked.ok:
        for ref in dict.fromkeys(walk_refs(content)):
            _, shown = reader.check(ref)
            if shown is not None:
                checked.excerpts[ref.strip()] = shown
        code = content.get("code_involved") or {}
        if code.get("path"):
            steps, _ = reader.path_steps([r.strip() for r in code["path"]])
            checked.excerpts[CODE_PATH] = {"kind": "path", "steps": steps}
    return checked
