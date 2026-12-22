"""Sub-agent results (phase 7): a branch check or a review, each in its own file under
/notes/subagents/. Sub-agents never edit the fault tree; ``merge`` applies branch results in
a fixed order of evidence and records every disagreement as a conflict instead of
overwriting silently.
"""

import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from lumina.fta import tree as ft

DIR = "notes/subagents"
_counter_lock = threading.Lock()


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LabelProposal(_M):
    event: str = Field(min_length=1, max_length=40)  # E<n>, or a new event's ref
    label: Literal["confirmed", "hypothesis", "ruled_out", "no_data"]
    source: Literal["log", "good_run_diff", "code", "ticket", "engineer"]
    refs: list[str] = []
    reasoning: str = Field(min_length=1, max_length=6_000)
    would_decide: str = Field(default="", max_length=2_000)


class NewEvent(_M):
    ref: str = Field(min_length=1, max_length=40)  # its name inside this result, e.g. n1
    parent: str = Field(min_length=1, max_length=40)  # E<n>, or the ref of another new event
    title: str = Field(min_length=1, max_length=300)
    kind: Literal["intermediate", "basic", "undeveloped"] = "basic"
    gate: Literal["or", "and", "pand"] | None = None
    category: str | None = None
    stage: str | None = None
    description: str = Field(default="", max_length=4_000)


class BranchResult(_M):
    event: str
    status: Literal["complete", "partial"]
    summary: str = Field(default="", max_length=4_000)
    new_events: list[NewEvent] = []
    labels: list[LabelProposal] = []
    not_checked: list[str] = []


class Issue(_M):
    about: str = Field(min_length=1, max_length=200)  # an event id, a section, "root_cause"…
    problem: str = Field(min_length=1, max_length=3_000)
    owner: str = Field(default="", max_length=120)  # who should fix it: main agent, a sub-agent


class Review(_M):
    approved: bool
    summary: str = Field(default="", max_length=4_000)
    issues: list[Issue] = []
    turn: int = 0


def _dir(root: Path) -> Path:
    d = root / DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def _next_name(root: Path, prefix: str) -> Path:
    with _counter_lock:
        d = _dir(root)
        nums = [
            int(m.group(1))
            for p in d.glob("*.json")
            if (m := re.match(r"^(?:branch|review)-.*?(\d+)\.json$", p.name))
        ]
        n = max(nums, default=0) + 1
        path = d / f"{prefix}-{n:03d}.json"
        path.write_text("{}", encoding="utf-8")  # claim the name
        return path


def save_branch(root: Path, result: BranchResult) -> Path:
    path = _next_name(root, f"branch-{result.event}")
    path.write_text(json.dumps(result.model_dump(mode="json"), indent=2), encoding="utf-8")
    return path


def save_review(root: Path, review: Review) -> Path:
    path = _next_name(root, f"review-t{review.turn}")
    path.write_text(json.dumps(review.model_dump(mode="json"), indent=2), encoding="utf-8")
    return path


def _load(path: Path, model: type[BaseModel]) -> Any:
    try:
        return model.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, ValidationError):
        return None


def branch_files(root: Path) -> list[Path]:
    d = root / DIR
    return (
        sorted(d.glob("branch-*.json"), key=lambda p: p.name.rsplit("-", 1)[-1])
        if d.is_dir()
        else []
    )


def reviews(root: Path, turn: int | None = None) -> list[Review]:
    d = root / DIR
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("review-*.json"), key=lambda p: p.name.rsplit("-", 1)[-1]):
        r = _load(p, Review)
        if r is not None and (turn is None or r.turn == turn):
            out.append(r)
    return out


@dataclass
class MergeReport:
    files: list[str] = field(default_factory=list)
    created: dict[str, str] = field(default_factory=dict)  # "<file>:<ref>" -> E<n>
    applied: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    partial: list[str] = field(default_factory=list)
    not_checked: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def text(self) -> str:
        if not self.files:
            return "No new sub-agent results to merge."
        out = [f"Merged {len(self.files)} result(s): {', '.join(self.files)}."]
        if self.created:
            out.append(
                "New events: " + ", ".join(sorted(set(self.created.values()), key=ft._num)) + "."
            )
        if self.applied:
            out.append("Labels: " + "; ".join(self.applied) + ".")
        if self.conflicts:
            out.append(
                "Conflicts (the stronger evidence is kept; settle each with "
                "fault_tree_set_status or leave it for the reviewer): "
                + "; ".join(self.conflicts)
                + "."
            )
        if self.partial:
            out.append("Partial (not finished): " + ", ".join(self.partial) + ".")
        if self.not_checked:
            out.append("Not checked: " + "; ".join(self.not_checked[:20]) + ".")
        if self.problems:
            out.append("Skipped: " + "; ".join(self.problems) + ".")
        return " ".join(out)


def merge(root: Path, tree: ft.Tree) -> MergeReport:
    """Apply every branch result not merged yet. The caller holds the tree's lock and
    saves the tree."""
    rep = MergeReport()
    pending = [p for p in branch_files(root) if p.name not in tree.merged]
    proposals: list[tuple[int, int, str, LabelProposal, str]] = []
    order = 0
    for path in pending:
        result = _load(path, BranchResult)
        tree.merged.append(path.name)
        if result is None:
            rep.problems.append(f"{path.name} is not a valid result")
            continue
        rep.files.append(path.name)
        if result.status == "partial":
            rep.partial.append(f"{result.event} ({path.name})")
        rep.not_checked.extend(f"{result.event}: {x}" for x in result.not_checked)
        names: dict[str, str] = {}
        for ne in result.new_events:
            parent = names.get(ne.parent, ne.parent)
            try:
                new_id, _ = ft.add_event(
                    tree,
                    parent=parent,
                    title=ne.title,
                    kind=ne.kind,
                    gate=ne.gate,
                    category=ne.category,
                    stage=ne.stage,
                    description=ne.description,
                )
            except ft.TreeError as exc:
                rep.problems.append(f"new event {ne.ref} of {path.name}: {exc}")
                continue
            names[ne.ref] = new_id
            rep.created[f"{path.name}:{ne.ref}"] = new_id
        for lp in result.labels:
            target = names.get(lp.event, lp.event)
            order += 1
            proposals.append((-ft.SOURCE_RANK[lp.source], order, target, lp, path.name))
    # Strongest evidence first: engineer, code, good-run diff, log, ticket.
    for _, _, target, lp, name in sorted(proposals, key=lambda x: (x[0], x[1])):
        event = tree.events.get(target)
        if event is None:
            rep.problems.append(f"{name}: no event {target}")
            continue
        new_rank = ft.SOURCE_RANK[lp.source]
        old_rank = ft.SOURCE_RANK.get(event.source, 0)
        said = f"{ft.LABEL_TEXT[lp.label]} ({ft.SOURCE_TEXT[lp.source]}, {name})"
        if event.label == "open":
            _apply(event, lp)
            rep.applied.append(f"{event.id} {ft.LABEL_TEXT[lp.label]}")
        elif event.label == lp.label:
            for r in lp.refs:
                if r not in event.refs:
                    event.refs.append(r)
            if new_rank > old_rank:
                event.source = lp.source
            rep.applied.append(f"{event.id} {ft.LABEL_TEXT[lp.label]} (more evidence)")
        else:
            kept_before = f"{ft.LABEL_TEXT[event.label]} ({ft.SOURCE_TEXT[event.source]})"
            if new_rank > old_rank:
                tree.conflicts.append(
                    ft.Conflict(
                        event=event.id,
                        kept=said,
                        other=f"before: {kept_before}",
                        note="Replaced by stronger evidence. " + _why(event.reasoning, event.refs),
                    )
                )
                _apply(event, lp)
            else:
                tree.conflicts.append(
                    ft.Conflict(
                        event=event.id,
                        kept=kept_before,
                        other=f"also said: {said}",
                        note=_why(lp.reasoning, lp.refs),
                    )
                )
            rep.conflicts.append(f"{event.id}: {kept_before} vs {said}")
    return rep


def _why(reasoning: str, refs: list[str]) -> str:
    """The side of a conflict that isn't on the event itself, so it can be weighed."""
    cited = f" Cited: {', '.join(refs[:5])}." if refs else ""
    return f"Its reason: {reasoning.strip()[:1_000] or 'none given.'}{cited}"


def _apply(event: ft.Event, lp: LabelProposal) -> None:
    event.label = lp.label  # type: ignore[assignment]
    event.source = lp.source  # type: ignore[assignment]
    event.refs = list(dict.fromkeys(lp.refs))[:40]
    event.reasoning = lp.reasoning
    event.would_decide = lp.would_decide
