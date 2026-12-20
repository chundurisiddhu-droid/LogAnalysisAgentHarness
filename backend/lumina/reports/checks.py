"""The checks a report draft must pass before it becomes a report version (docs/09).

- every required section is filled and has its kind's shape;
- every cited line exists (``/inputs/<file>:<line>`` or ``:<first>-<last>``), every
  cited tool result (``#<n>``) exists; engineers' statements are cited as
  ``engineer: <who and what>``;
- a root cause labelled hypothesis says how to confirm it;
- no confidence scores anywhere (docs/10), and nothing is ruled out only because a log
  line is missing.

The cited lines are copied into the report (``excerpts``), so it stays readable and
checkable without the investigation's files.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lumina.reports import template

LINE_REF = re.compile(r"^(?P<path>/inputs/.+?):(?P<a>\d+)(?:-(?P<b>\d+))?$")
TOOL_REF = re.compile(r"^#(?P<n>\d+)$")
ENGINEER_REF = re.compile(r"^engineer:\s*\S.*$", re.IGNORECASE)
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

    @property
    def ok(self) -> bool:
        return not self.problems


class EvidenceReader:
    """Reads cited lines from the investigation's inputs and tool results."""

    def __init__(self, root: Path) -> None:
        self.root = root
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
        with target.open("r", encoding="utf-8", errors="replace", newline=None) as fh:
            for line in fh:
                out.append(line.rstrip("\n"))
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
                return f"{ref}: there is no tool result #{n}", None
            with f.open("r", encoding="utf-8", errors="replace") as fh:
                head = zip(range(TOOL_EXCERPT_LINES + 1), fh, strict=False)
                lines = [ln.rstrip("\n") for _, ln in head]
            return None, {
                "kind": "tool",
                "n": n,
                "lines": lines[:TOOL_EXCERPT_LINES],
                "cut": len(lines) > TOOL_EXCERPT_LINES,
            }
        if ENGINEER_REF.match(ref):
            return None, {"kind": "engineer", "text": ref.split(":", 1)[1].strip()}
        return (
            f"{ref!r} is not a reference. Use /inputs/<file>:<line>, "
            "/inputs/<file>:<first>-<last>, #<tool call number> or 'engineer: <who said what>'",
            None,
        )


def _walk_refs(value: Any) -> list[str]:
    out: list[str] = []
    if isinstance(value, dict):
        for k, v in value.items():
            if k == "refs" and isinstance(v, list):
                out.extend(str(r) for r in v)
            elif k == "ref" and isinstance(v, str):
                out.append(v)
            else:
                out.extend(_walk_refs(v))
    elif isinstance(value, list):
        for v in value:
            out.extend(_walk_refs(v))
    return out


def _strings(value: Any, where: str) -> list[tuple[str, str]]:
    if isinstance(value, str):
        return [(where, value)]
    if isinstance(value, dict):
        skip = ("refs", "ref")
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
    if section_id == "ruled_out" and isinstance(content, list):
        ruled_out_texts = [(f"ruled_out.{i}.why", r.get("why", "")) for i, r in enumerate(content)]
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


def check_section(section_id: str, content: Any, reader: EvidenceReader) -> tuple[Any, list[str]]:
    section = template.BY_ID.get(section_id)
    if section is None:
        ids = ", ".join(template.BY_ID)
        return None, [f"There is no section {section_id!r}. Sections: {ids}"]
    value, problems = section.validate(content)
    if problems:
        return None, problems
    problems = language_problems(section_id, value)
    for ref in dict.fromkeys(_walk_refs(value)):
        problem, _ = reader.check(ref)
        if problem:
            problems.append(f"{section_id}: {problem}")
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
    return value, problems


def check_draft(draft: dict[str, Any], reader: EvidenceReader) -> Checked:
    """Check a whole draft; on success also collect the excerpts of every cited reference."""
    content: dict[str, Any] = {}
    problems: list[str] = []
    for section in template.SECTIONS:
        if section.id not in draft or draft[section.id] in (None, "", []):
            if section.required:
                problems.append(f"{section.id}: required, not filled yet")
            continue
        value, section_problems = check_section(section.id, draft[section.id], reader)
        problems.extend(section_problems)
        if value is not None:
            content[section.id] = value
    for key in draft:
        if key not in template.BY_ID:
            problems.append(f"{key}: not a section of the template")
    checked = Checked(content=content, problems=problems)
    if checked.ok:
        for ref in dict.fromkeys(_walk_refs(content)):
            _, shown = reader.check(ref)
            if shown is not None:
                checked.excerpts[ref.strip()] = shown
    return checked
