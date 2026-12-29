"""The fault tree in a report (every template but ``lumina-rca``).

At submit LUMINA checks the tree and the root cause against each other and copies the
tree, its analysis and the turn's review into the report content (``fault_tree``), with the
excerpts of every reference the tree cites, so the report stays readable on its own.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from lumina.fta import results as fr
from lumina.fta import tree as ft
from lumina.reports.checks import Checked, EvidenceReader

KEY = "fault_tree"


def tree_refs(tree: ft.Tree) -> list[str]:
    refs: list[str] = []
    for s in tree.stages:
        refs.extend(s.refs)
        refs.extend(s.good_refs)
        if s.graph_ref:
            refs.append(s.graph_ref)
    for e in tree.events.values():
        refs.extend(e.refs)
    return list(dict.fromkeys(r.strip() for r in refs if r and r.strip()))


def root_cause_problems(tree: ft.Tree, analysis: ft.Analysis, rc: dict[str, Any]) -> list[str]:
    event_id = (rc.get("event") or "").strip()
    if not event_id:
        return ["root_cause.event: name the fault-tree event the root cause is (E<n>)"]
    event = tree.events.get(event_id)
    if event is None:
        return [f"root_cause.event: there is no event {event_id} in the fault tree"]
    out = []
    if event.kind not in ("basic", "undeveloped"):
        out.append(
            f"root_cause.event: {event_id} is {event.kind}; the root cause is a basic or "
            "undeveloped event (a leaf of the tree)"
        )
    if event.label != rc["label"]:
        out.append(
            f"root_cause.event: {event_id} is {ft.LABEL_TEXT[event.label]} in the tree but the "
            f"root cause says {ft.LABEL_TEXT.get(rc['label'], rc['label'])}: make them agree"
        )
    active = [c for c in analysis.cut_sets if c.status != "eliminated" and event_id in c.events]
    if not active:
        out.append(
            f"root_cause.event: {event_id} is not in an active minimal cut set (fault_tree_view "
            "lists them): pick an event of one, or fix the tree"
        )
    if event.refs:
        cited = {r.strip() for ev in rc.get("evidence_for", []) for r in ev.get("refs", [])}
        if not cited & {r.strip() for r in event.refs}:
            out.append(
                f"root_cause.evidence_for: cite at least one piece of the evidence of {event_id} "
                f"({', '.join(event.refs[:4])})"
            )
    return out


def attach_fault_tree(
    root: Path,
    reader: EvidenceReader,
    *,
    turn: int,
    review_required: bool,
    needs_gaps: Callable[[str], bool] = lambda label: False,
    recount: Callable[[ft.Tree], bool] | None = None,
) -> Callable[[Checked], list[str]]:
    """The ``attach`` of the report tools for a report with a fault tree. ``needs_gaps`` says for
    the label of the root cause if the report has to say what to collect while a cause is open.
    ``recount`` brings the counts of the path's expected lines up to date, for example after new
    files."""

    def attach(checked: Checked) -> list[str]:
        with ft.lock_for(root):
            tree = ft.load(root)
            if recount is not None and recount(tree):
                ft.save(root, tree)
        rc = checked.content["root_cause"]
        analysis = ft.analyse(tree, (rc.get("event") or "").strip() or None)
        problems = [f"fault tree: {e}" for e in analysis.errors]
        if tree.top is not None:
            problems += root_cause_problems(tree, analysis, rc)
        if needs_gaps(rc["label"]) and not checked.content.get("gaps"):
            undecided = [
                e.id
                for e in tree.events.values()
                if not e.children and e.label in ("hypothesis", "no_data")
            ]
            if undecided:
                problems.append(
                    "gaps: say what to collect to decide the open causes "
                    f"({', '.join(undecided[:12])}{', …' if len(undecided) > 12 else ''})"
                )
        turn_reviews = fr.reviews(root, turn)
        if review_required and not turn_reviews:
            problems.append(
                "review: run the reviewer sub-agent (task, subagent_type reviewer) on the tree "
                "and the draft first; it hands in review_result. Fix what it finds, or say in "
                "the report why you disagree."
            )
        if problems:
            return problems
        review = turn_reviews[-1] if turn_reviews else None
        checked.content[KEY] = {
            "tree": tree.dump(),
            "analysis": analysis.dump(),
            "review": review.model_dump(mode="json") if review else None,
        }
        for ref in tree_refs(tree):
            if ref in checked.excerpts:
                continue
            _, shown = reader.check(ref)
            if shown is not None:
                checked.excerpts[ref] = shown
        return []

    return attach
