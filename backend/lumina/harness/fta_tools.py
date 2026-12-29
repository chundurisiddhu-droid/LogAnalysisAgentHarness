"""The fault-tree tools of the investigations with a fault tree.

The main agent builds and labels the tree in ``/notes/fault-tree.json`` with the
``fault_tree_*`` tools and merges the sub-agents' results with ``merge_results``. Sub-agents
read the tree (``fault_tree_view``) and hand in a result file (``branch_result``,
``review_result``); they never edit the tree. Every cited reference is checked the way the
report checks it, and so is the wording (no confidence ratings, nothing ruled out only
because a line is missing).
"""

import contextlib
import json
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Annotated, Any

from langchain_core.tools import BaseTool, InjectedToolCallId, tool
from pydantic import ValidationError

from lumina.fta import results as fr
from lumina.fta import tree as ft
from lumina.harness import path_lines
from lumina.reports.checks import (
    ABSENCE,
    CONFIDENCE,
    ENGINEER_REF,
    LINE_REF,
    ONLY_CODE,
    OTHER_CODE,
    EvidenceReader,
)

MAIN_TOOLS = (
    "fault_tree_add_event",
    "fault_tree_update_event",
    "fault_tree_set_status",
    "fault_tree_remove_event",
    "fault_tree_set_path",
    "merge_results",
)
SUBAGENT_ONLY = ("branch_result", "review_result")
VIEW = "fault_tree_view"


def summary(tree: ft.Tree) -> dict[str, Any]:
    """What the trace says about the tree after a change (the page reloads it)."""
    labels: dict[str, int] = {}
    for e in tree.events.values():
        labels[e.label] = labels.get(e.label, 0) + 1
    return {
        "events": len(tree.events),
        "labels": labels,
        "conflicts": sum(1 for c in tree.conflicts if c.open),
    }


def _refs_problems(reader: EvidenceReader, refs: list[str], where: str) -> list[str]:
    out = []
    for ref in dict.fromkeys(r.strip() for r in refs if r and r.strip()):
        problem, _ = reader.check(ref)
        if problem:
            out.append(f"{where}: {problem}")
    return out


def _wording(label: str, reasoning: str, where: str) -> list[str]:
    out = []
    m = CONFIDENCE.search(reasoning or "")
    if m:
        out.append(
            f"{where}: {m.group(0)!r} reads as a confidence rating. LUMINA never rates "
            "confidence: give the label and the evidence."
        )
    if label == "ruled_out":
        m = ABSENCE.search(reasoning or "")
        if m:
            out.append(
                f"{where}: {m.group(0)!r} sounds like it is ruled out because a log line is "
                "missing. A missing line never rules anything out: cite a line that shows it "
                "didn't happen (or worked), or label it hypothesis or no data."
            )
    return out


def _in(ref: str, files: Collection[str]) -> bool:
    m = LINE_REF.match(ref.strip())
    return bool(m) and m["path"] in files


def _nothing_ran(
    label: str, source: str, refs: list[str], where: str, good_runs: Collection[str] = ()
) -> list[str]:
    """Without a log of the failure only the ticket or a person can show that something happened:
    the code graph shows what the code can do, and a good run what happens when it works."""
    if label != "confirmed" or source == "derived" or not refs:
        return []
    if any(
        (LINE_REF.match(r.strip()) and not _in(r, good_runs)) or ENGINEER_REF.match(r.strip())
        for r in refs
    ):
        return []
    what = (
        "no log of the failure. A good run shows what happens when it works, and the code graph"
        if good_runs
        else "no logs, and the code graph"
    )
    return [
        f"{where}: this investigation has {what} shows what the code can "
        "do, not what happened. Confirmed needs a line of the ticket (/inputs/ticket.md:<line>) "
        "or 'engineer: <who, what>'; without one it is a hypothesis."
    ]


def _by_code(
    reader: EvidenceReader, label: str, source: str, refs: list[str], where: str
) -> list[str]:
    """What code alone can't settle: that something happened, or, when the source code isn't the
    graph's, that it didn't."""
    if label == "confirmed" and source != "derived" and reader.only_code(refs):
        gap = " (a fault that the code shows belongs in implementation_gap)" if reader.code else ""
        return [f"{where}: {ONLY_CODE}{gap}."]
    if label == "ruled_out" and reader.other_code(refs):
        return [f"{where}: {OTHER_CODE}."]
    return []


def _good_run_refs(stage: dict[str, Any], where: str, good_runs: Collection[str]) -> list[str]:
    """A step's status is about the failure, so a good run can't show it."""
    refs = [str(r) for r in stage.get("refs") or []]
    out = []
    if refs and all(_in(r, good_runs) for r in refs) and stage.get("status") != "no_data":
        out.append(
            f"{where}: refs has only lines of the good run. They show how the step looks when it "
            "works, not what happened in the failure: put them into good_refs, and cite the "
            "logs with the problem for the status, or set no_data."
        )
    wrong = [r for r in stage.get("good_refs") or [] if not _in(str(r), good_runs)]
    if wrong:
        out.append(f"{where}: good_refs takes lines of a good run, and {wrong[0]} isn't one.")
    return out


def _as_list(value: Any) -> Any:
    if isinstance(value, str):
        with contextlib.suppress(ValueError):
            return json.loads(value)
    return value


def make_fta_tools(
    root: Path,
    reader: EvidenceReader,
    *,
    turn_number: int,
    on_change: Callable[[ft.Tree], None] | None = None,
    logs: bool = True,
    lines: path_lines.PathLines | None = None,
) -> tuple[list[BaseTool], list[BaseTool]]:
    """(the main agent's tools, the tools only sub-agents get). Both lists hold
    fault_tree_view. ``logs``: whether the investigation has a log of the failure. ``lines``
    finds what the steps of the expected path print, and counts it in the logs."""
    steps = lines or path_lines.PathLines(None, None)
    lock = ft.lock_for(root)

    def changed(tree: ft.Tree) -> None:
        ft.save(root, tree)
        if on_change is not None:
            on_change(tree)

    def after(tree: ft.Tree, text: str) -> str:
        a = ft.analyse(tree)
        tail = []
        if a.cut_sets:
            active = [c for c in a.cut_sets if c.status != "eliminated"]
            tail.append(f"{len(a.cut_sets)} minimal cut sets, {len(active)} still active.")
        open_n = sum(1 for e in tree.events.values() if e.label == "open")
        if open_n:
            tail.append(f"{open_n} events not checked yet.")
        return text + (" " + " ".join(tail) if tail else "")

    @tool(parse_docstring=True)
    def fault_tree_view(
        event: str | None = None, tool_call_id: Annotated[str, InjectedToolCallId] = ""
    ) -> str:
        """Show the fault tree (/notes/fault-tree.json): events with their gates, labels,
        evidence, reasoning and what would decide them, the expected path, the failure fence,
        the minimal cut sets (computed), the suspect path, and what still blocks a report.

        Args:
            event: Show only this event's branch (E<n>), with every text whole and the open
                conflicts. Leave it out for the whole tree, with long texts cut.
        """
        with lock:
            tree = ft.load(root)
        try:
            return ft.view(tree, event or None)
        except ft.TreeError as exc:
            return f"Error: {exc}"

    @tool(parse_docstring=True)
    def fault_tree_add_event(
        title: str,
        kind: str = "basic",
        parent: str | None = None,
        gate: str | None = None,
        category: str | None = None,
        stage: str | None = None,
        description: str = "",
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Add an event to the fault tree. Without a parent it is the top event: the
        observed failure (one per tree).

        Args:
            title: What happened, as a fault: "Uplink stays down after ignition ON".
            kind: intermediate (has causes below it), basic (the logs or code can decide it)
                or undeveloped (not enough knowledge or data to go further). The top event
                is "top".
            parent: The event this one is a cause of (E<n>).
            gate: For the top and intermediate events, how the causes combine: or (any one
                is enough), and (all are needed) or pand (all, in this order).
            category: omission, commission, timing, sequence, value_state, resource_ipc,
                error_handling or external.
            stage: The stage of the expected path it belongs to (S1, S2…).
            description: More detail: what would show it in the logs or code.
        """
        with lock:
            tree = ft.load(root)
            try:
                event_id, note = ft.add_event(
                    tree,
                    parent=parent,
                    title=title,
                    kind=kind,
                    gate=gate,
                    category=category,
                    stage=stage,
                    description=description,
                )
            except ft.TreeError as exc:
                return f"Error: {exc}"
            changed(tree)
            return after(tree, f"Added {event_id}.{note}")

    @tool(parse_docstring=True)
    def fault_tree_update_event(
        event: str,
        title: str | None = None,
        description: str | None = None,
        kind: str | None = None,
        gate: str | None = None,
        parent: str | None = None,
        category: str | None = None,
        stage: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Change an event: its title, description, kind, gate, category or stage, or move
        it under another parent. Labels change only with fault_tree_set_status.

        Args:
            event: The event (E<n>).
            title: A new title.
            description: A new description.
            kind: intermediate, basic or undeveloped.
            gate: or, and or pand.
            parent: Move the event (and its branch) under this event.
            category: The category (see fault_tree_add_event); empty to clear it.
            stage: The stage of the expected path (S<n>); empty to clear it.
        """
        with lock:
            tree = ft.load(root)
            try:
                what = ft.update_event(
                    tree,
                    event,
                    title=title,
                    description=description,
                    kind=kind,
                    gate=gate,
                    parent=parent,
                    category=category,
                    stage=stage,
                )
            except ft.TreeError as exc:
                return f"Error: {exc}"
            changed(tree)
            return after(tree, f"Changed {event.strip()}: {what}.")

    @tool(parse_docstring=True)
    def fault_tree_set_status(
        event: str,
        label: str,
        source: str,
        reasoning: str,
        refs: list[str] | None = None,
        would_decide: str = "",
        review_prompt: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Label an event with what the evidence shows.

        Labels: confirmed (cited proof that it happened), hypothesis (fits, not proven),
        ruled_out (cited proof that it didn't happen, or that it worked), no_data (the
        inputs can't decide it; say what would). A missing log line never rules an event
        out. For a top or intermediate event you may use source "derived": its label then
        follows from its causes through its gate, and LUMINA checks that it does.

        Args:
            event: The event (E<n>).
            label: confirmed, hypothesis, ruled_out or no_data.
            source: Where the proof comes from: log, good_run_diff (a good run's log
                compared with the failing one), code, ticket (what a line of
                /inputs/ticket.md says), engineer, or derived.
            reasoning: Why the evidence gives this label, in a few sentences.
            refs: The evidence: /inputs/<file>:<line> or :<first>-<last>, #<tool call>,
                graph:<node id>, or 'engineer: <who said what>'.
            would_decide: For no_data or hypothesis: the log, level or data that would
                decide it.
            review_prompt: A question for the engineer reviewing this event, if any.
        """
        refs = [str(r) for r in (_as_list(refs) or [])]
        problems = _refs_problems(reader, refs, event) + _wording(label, reasoning, event)
        kind, proof = label.strip().lower(), source.strip().lower()
        nothing = [] if logs else _nothing_ran(kind, proof, refs, event, steps.good_runs())
        problems += nothing or _by_code(reader, kind, proof, refs, event)
        if problems:
            return "Error: the label was not set.\n- " + "\n- ".join(problems)
        with lock:
            tree = ft.load(root)
            try:
                e = ft.set_status(
                    tree,
                    event,
                    label=label,
                    source=source,
                    refs=refs,
                    reasoning=reasoning,
                    would_decide=would_decide,
                    review_prompt=review_prompt,
                )
            except ft.TreeError as exc:
                return f"Error: {exc}"
            changed(tree)
            d = ft.derive(tree, e.id)
            hint = (
                f" Note: its causes say {ft.LABEL_TEXT[d]}."
                if d and d not in ("open", e.label)
                else ""
            )
            text = after(tree, f"{e.id} is {ft.LABEL_TEXT[e.label]}.{hint}")
            return text + reader.cited_calls(refs)

    @tool(parse_docstring=True)
    def fault_tree_remove_event(
        event: str, tool_call_id: Annotated[str, InjectedToolCallId] = ""
    ) -> str:
        """Remove an event and everything under it (not the top event). Prefer labelling a
        cause ruled out, with its evidence, to removing it: the report shows what was
        checked.

        Args:
            event: The event (E<n>).
        """
        with lock:
            tree = ft.load(root)
            try:
                gone = ft.remove_event(tree, event)
            except ft.TreeError as exc:
                return f"Error: {exc}"
            changed(tree)
            return after(tree, f"Removed {', '.join(gone)}.")

    @tool(parse_docstring=True)
    def fault_tree_set_path(
        stages: list[dict[str, Any]],
        fence: dict[str, Any] | None = None,
        platform: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Set the expected path (what should have happened, stage by stage) and the
        failure fence (the last healthy stage and the first one that went wrong). Replaces
        the path set before.

        Args:
            stages: In order. Each: {"id": "S1", "component": "...", "function": "...",
                "graph_ref": "graph:<node id>" (if there is a code graph), "ipc": "how it
                hands over to the next stage, if across processes", "status": "healthy",
                "diverged" or "no_data", "refs": [lines that show the status], "note": "...",
                "lines": [the log statements that show this step, as graph:<node id>:L<line>,
                or their text], "good_refs": [lines of a good run that show it]}. Leave lines
                out and LUMINA takes the log statements of graph_ref. It counts them in the
                logs and in the good run, and tells you.
            fence: {"last_healthy": "S2", "first_divergent": "S3", "window_start": "time",
                "window_end": "time", "summary": "..."}.
            platform: The platform, for example linux, android, qnx or hybrid.
        """
        stages = _as_list(stages)
        fence = _as_list(fence)
        if not isinstance(stages, list) or not all(isinstance(s, dict) for s in stages):
            return "Error: stages is a list of objects (see the description)."
        problems = []
        for i, s in enumerate(stages, start=1):
            refs = [str(r) for r in (s.get("refs") or [])]
            graph_ref = str(s.get("graph_ref") or "").strip()
            good = [str(r) for r in (s.get("good_refs") or [])]
            cited = refs + good + ([graph_ref] if graph_ref else [])
            wrong = _refs_problems(reader, cited, f"S{i}")
            wrong += _good_run_refs(s, f"S{i}", steps.good_runs())
            printed, problem = steps.expected(s)
            if problem:
                wrong.append(f"S{i}: {problem}")
            stages[i - 1] = {**s, "lines": printed}
            problems += wrong
        if problems:
            return "Error: the path was not set.\n- " + "\n- ".join(problems)
        steps.count([ln for s in stages for ln in s["lines"]])
        with lock:
            tree = ft.load(root)
            try:
                ft.set_path(tree, stages, fence if isinstance(fence, dict) else None, platform)
            except ft.TreeError as exc:
                return f"Error: {exc}"
            changed(tree)
        where = ""
        if tree.fence and tree.fence.first_divergent:
            where = (
                f" Fence: after {tree.fence.last_healthy or '?'}, at {tree.fence.first_divergent}."
            )
        return f"Set the expected path: {len(tree.stages)} stages.{where}" + path_lines.told(tree)

    @tool
    def merge_results(tool_call_id: Annotated[str, InjectedToolCallId] = "") -> str:
        """Merge the branch results the sub-agents handed in (/notes/subagents/) into the
        fault tree: new events are added, labels applied in a fixed order of evidence
        (engineer, code, good-run diff, log, ticket), and every disagreement is kept as a
        conflict for you or the reviewer to settle. Results already merged are skipped.
        """
        with lock:
            tree = ft.load(root)
            rep = fr.merge(root, tree)
            if rep.files or rep.problems:
                changed(tree)
        return after(tree, rep.text())

    @tool(parse_docstring=True)
    def branch_result(
        event: str,
        status: str,
        summary: str,
        labels: list[dict[str, Any]] | None = None,
        new_events: list[dict[str, Any]] | None = None,
        not_checked: list[str] | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Hand in your result for one branch of the fault tree. The main agent merges it;
        you don't edit the tree. Call it once at the end (again only to correct it).

        Args:
            event: The event whose branch you checked (E<n>).
            status: complete (everything in scope checked) or partial.
            summary: What you found, in a few sentences.
            labels: Your labels, each {"event": "E<n>" or the ref of a new event,
                "label": "confirmed" | "hypothesis" | "ruled_out" | "no_data",
                "source": "log" | "good_run_diff" | "code" | "ticket" | "engineer",
                "refs": [...], "reasoning": "...", "would_decide": "..." (for no_data and
                hypothesis)}.
            new_events: Causes to add, each {"ref": "n1", "parent": "E<n>" or another
                new event's ref, "title": "...", "kind": "intermediate" | "basic" |
                "undeveloped", "gate": "or" | "and" | "pand" (intermediate only),
                "category": "...", "stage": "S<n>", "description": "..."}.
            not_checked: What you did not get to, so "found nothing" and "didn't check"
                look different.
        """
        data = {
            "event": event.strip(),
            "status": (status or "").strip().lower(),
            "summary": summary,
            "labels": _as_list(labels) or [],
            "new_events": _as_list(new_events) or [],
            "not_checked": _as_list(not_checked) or [],
        }
        try:
            result = fr.BranchResult.model_validate(data)
        except ValidationError as exc:
            return "Error: the result was not saved.\n- " + "\n- ".join(
                _explain(e) for e in exc.errors()[:12]
            )
        with lock:
            tree = ft.load(root)
        problems = []
        if result.event not in tree.events:
            problems.append(f"There is no event {result.event} in the tree (fault_tree_view).")
        new_refs = {ne.ref for ne in result.new_events}
        for ne in result.new_events:
            if ne.parent not in tree.events and ne.parent not in new_refs:
                problems.append(f"new event {ne.ref}: no parent {ne.parent}")
        for lp in result.labels:
            where = f"label of {lp.event}"
            if lp.event not in tree.events and lp.event not in new_refs:
                problems.append(f"{where}: no such event or new event")
            if lp.label in ("confirmed", "ruled_out") and not lp.refs:
                problems.append(f"{where}: {ft.LABEL_TEXT[lp.label]} needs cited proof (refs)")
            if lp.label == "no_data" and not lp.would_decide.strip():
                problems.append(f"{where}: say what would decide it (would_decide)")
            problems += _refs_problems(reader, lp.refs, where)
            problems += _wording(lp.label, lp.reasoning, where)
            nothing = (
                [] if logs else _nothing_ran(lp.label, lp.source, lp.refs, where, steps.good_runs())
            )
            problems += nothing or _by_code(reader, lp.label, lp.source, lp.refs, where)
        if problems:
            return "Error: the result was not saved.\n- " + "\n- ".join(problems)
        path = fr.save_branch(root, result)
        return (
            f"Saved /{path.relative_to(root).as_posix()}. End now with a short summary; the "
            "main agent merges it." + reader.cited_calls(r for lp in result.labels for r in lp.refs)
        )

    @tool(parse_docstring=True)
    def review_result(
        approved: bool,
        summary: str,
        issues: list[dict[str, Any]] | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Hand in your review of the fault tree and the report draft.

        Args:
            approved: true only if nothing below needs fixing before the report goes out.
            summary: Your verdict in a few sentences.
            issues: Each {"about": "E<n>", a section id or "root_cause", "problem": "what is
                wrong and the evidence", "owner": "main agent" or the sub-agent to re-run}.
        """
        data = {
            "approved": bool(approved),
            "summary": summary,
            "issues": _as_list(issues) or [],
            "turn": turn_number,
        }
        try:
            review = fr.Review.model_validate(data)
        except ValidationError as exc:
            return "Error: the review was not saved.\n- " + "\n- ".join(
                _explain(e) for e in exc.errors()[:12]
            )
        if review.approved and review.issues:
            return "Error: approved means no issues are left. Set approved false or drop them."
        path = fr.save_review(root, review)
        return f"Saved /{path.relative_to(root).as_posix()}. End now with your verdict."

    view_tool = fault_tree_view
    main = [
        view_tool,
        fault_tree_add_event,
        fault_tree_update_event,
        fault_tree_set_status,
        fault_tree_remove_event,
        fault_tree_set_path,
        merge_results,
    ]
    sub = [branch_result, review_result]
    return main, sub


def _explain(err: Any) -> str:
    where = ".".join(str(p) for p in err.get("loc", ()))
    msg = err.get("msg", "invalid")
    if err.get("type") == "extra_forbidden":
        msg = "unknown field (remove it)"
    return f"{where}: {msg}" if where else msg
