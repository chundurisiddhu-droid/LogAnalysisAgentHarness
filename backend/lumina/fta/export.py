"""A report's fault tree in the team's fault-tree JSON (format 1.0.0), for the team's own
viewer.

LUMINA's labels map onto the format's verdicts: confirmed is a confirmed failure, ruled out
is eliminated, and hypothesis, no data and not checked are all inconclusive there (the
format has no "hypothesis"). So nothing is lost, each node also carries ``luminaLabel`` and
``luminaSource``; a cut set that LUMINA calls suspect is an active suspect one. The file of a
cited line (``luminaFile``) and a stage's hand-over (``luminaIpc``) are extra fields too. The
format has no source for what the ticket says: such a node has no log coverage there, and
``luminaSource`` says ticket.
"""

import uuid
from datetime import datetime
from typing import Any

from lumina.reports.checks import LINE_REF

FORMAT_VERSION = "1.0.0"
TICKET = "/inputs/ticket.md:"  # cited like a log line, but it isn't one
PLATFORMS = ("linux", "android", "qnx", "hybrid")
NODE_TYPE = {
    "top": "TOP_EVENT",
    "intermediate": "INTERMEDIATE",
    "basic": "BASIC_EVENT",
    "undeveloped": "UNDEVELOPED",
}
GATE = {"or": "OR", "and": "AND", "pand": "PAND"}
CATEGORY = {
    "omission": "OMISSION",
    "commission": "COMMISSION",
    "timing": "TIMING_TIMEOUT",
    "sequence": "SEQUENCE_RACE",
    "value_state": "VALUE_STATE",
    "resource_ipc": "RESOURCE_IPC",
    "error_handling": "ERROR_HANDLING",
}
VERDICT = {"confirmed": "FAIL_CONFIRMED", "ruled_out": "PASS_ELIMINATED"}
SOURCE = {
    "log": "LOG_DIRECT",
    "good_run_diff": "IDEAL_LOG_DIFF",
    "code": "CODE_INSPECTION",
    "engineer": "ENGINEER_OVERRIDE",
    "derived": "BOOLEAN_PROPAGATED",
}
STAGE = {"healthy": "PASS_ELIMINATED", "diverged": "FAIL_CONFIRMED"}
CUT_SET = {"confirmed": "ACTIVE_CONFIRMED", "suspect": "ACTIVE_SUSPECT", "eliminated": "ELIMINATED"}
DISPOSITION = {
    "no_defect": "CONFIRMED_DEFECT_FREE",
    "fix_needed": "POTENTIAL_FIX_NEEDED",
    "more_logs": "NEED_MORE_LOGS",
}
LABEL_TEXT = {"hypothesis": "Hypothesis", "no_data": "No data", "open": "Not checked"}


def _node_id(ref: str) -> str:
    ref = ref.strip()
    if not ref.startswith("graph:"):
        return ""
    body = ref[len("graph:") :]
    head, _, tail = body.rpartition(":L")
    return head if head and tail.isdigit() else body


def _hits(refs: list[str], excerpts: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for ref in refs:
        if not LINE_REF.match(ref.strip()) or ref.strip().startswith(TICKET):
            continue
        ex = excerpts.get(ref.strip()) or {}
        for i, line in enumerate(ex.get("lines") or []):
            out.append(
                {
                    "lineNo": int(ex["first"]) + i,
                    "text": str(line)[:240],
                    "luminaFile": str(ex.get("path") or "").removeprefix("/inputs/"),
                }
            )
            if len(out) >= 5:
                return out
    return out


def _graph_ref(refs: list[str], excerpts: dict[str, Any]) -> dict[str, Any] | None:
    for ref in refs:
        if not ref.strip().startswith("graph:"):
            continue
        ex = excerpts.get(ref.strip()) or {}
        node = ex.get("node") or {}
        stmt = ex.get("statement") or {}
        out: dict[str, Any] = {"nodeId": str(node.get("id") or _node_id(ref))}
        if stmt.get("file") or node.get("file"):
            out["filePath"] = str(stmt.get("file") or node["file"])
        line = stmt.get("line") or node.get("line")
        if isinstance(line, int):
            out["lineStart"] = line
            out["lineEnd"] = line
        return out
    return None


def analysis_id(key: str, investigation_id: uuid.UUID, version: int) -> str:
    """The name of a report's tree in the team's format."""
    return f"{key}-{str(investigation_id)[:8]}-v{version}"


def to_team_format(
    fault_tree: dict[str, Any],
    excerpts: dict[str, Any],
    *,
    analysis_id: str,
    generated_at: datetime,
    problem: str,
    repo_ref: str = "",
    graph_id: str = "",
    reviews: dict[str, dict[str, Any]] | None = None,
    logs: bool = True,
) -> dict[str, Any]:
    """``reviews``: event id -> the engineer's review of it ({disposition, notes}).
    ``logs``: whether the investigation had log files (FTA can do without)."""
    tree = fault_tree.get("tree") or {}
    analysis = fault_tree.get("analysis") or {}
    events: dict[str, dict[str, Any]] = tree.get("events") or {}
    top = tree.get("top") or ""
    stages = tree.get("stages") or []
    fence = tree.get("fence") or {}
    reviews = reviews or {}
    order: list[str] = []

    def walk(eid: str, seen: frozenset[str]) -> None:
        if eid in events and eid not in seen:
            order.append(eid)
            for c in events[eid].get("children", []):
                walk(c, seen | {eid})

    walk(top, frozenset())

    def depth(eid: str, seen: frozenset[str]) -> int:
        e = events.get(eid)
        if e is None or eid in seen:
            return 0
        return 1 + max((depth(c, seen | {eid}) for c in e.get("children", [])), default=0)

    nodes = []
    for eid in order:
        e = events[eid]
        label = e.get("label") or "open"
        refs = e.get("refs") or []
        description = e.get("description") or ""
        if label in LABEL_TEXT:
            description = f"LUMINA: {LABEL_TEXT[label]}. {description}".strip()
        if e.get("category") == "external":
            description = f"{description} (LUMINA category: external)".strip()
        source = e.get("source") or "none"
        node: dict[str, Any] = {
            "id": eid,
            "title": e.get("title") or "",
            "description": description,
            "nodeType": NODE_TYPE.get(e.get("kind") or "basic", "BASIC_EVENT"),
            "gateType": GATE.get(e.get("gate") or "", "NONE"),
            "childrenIds": [c for c in e.get("children", []) if c in events],
            "stageRef": e.get("stage"),
            "sftaCategory": CATEGORY.get(e.get("category") or ""),
            "graphifyRef": _graph_ref(refs, excerpts),
            "verdict": VERDICT.get(label, "INCONCLUSIVE_UNINSTRUMENTED"),
            "verdictSource": (
                "NO_LOG_COVERAGE"
                if label in ("no_data", "open")
                else SOURCE.get(source, "NO_LOG_COVERAGE")
            ),
            "evidence": {
                "failLogHits": _hits(refs, excerpts),
                "idealLogHits": [],
                "codeObservation": (e.get("reasoning") or "")[:400] or None,
            },
            "reviewPrompt": e.get("review_prompt") or None,
            "engineerReview": {
                "disposition": DISPOSITION.get(
                    (reviews.get(eid) or {}).get("disposition") or "", "UNREVIEWED"
                ),
                "notes": (reviews.get(eid) or {}).get("notes") or "",
            },
            "luminaLabel": label,
            "luminaSource": source,
        }
        if e.get("would_decide"):
            node["luminaWouldDecide"] = e["would_decide"]
        nodes.append(node)

    call_tree = []
    for i, st in enumerate(stages, start=1):
        call_tree.append(
            {
                "stageId": st["id"],
                "order": i,
                "component": st.get("component") or "",
                "functionName": st.get("function") or "",
                "signature": "",
                "returnType": "",
                "graphifyNodeId": _node_id(st.get("graph_ref") or ""),
                "ipcBoundary": None,
                "luminaIpc": st.get("ipc") or "",
                "stageVerdict": STAGE.get(st.get("status") or "", "INCONCLUSIVE_UNINSTRUMENTED"),
            }
        )

    position = {eid: i for i, eid in enumerate(order)}
    cut_sets = []
    for i, cs in enumerate(analysis.get("cut_sets") or [], start=1):
        ids = list(cs.get("events") or [])
        ordered = sorted(ids, key=lambda x: position.get(x, 10**9))
        cut_sets.append(
            {
                "mcsId": f"MCS{i}",
                "order": max(1, len(ids)),
                "basicEventIds": ids,
                "status": CUT_SET.get(cs.get("status") or "", "ACTIVE_SUSPECT"),
                "isCommonCause": False,
                "orderConstraints": (
                    [[a, b] for a, b in zip(ordered, ordered[1:], strict=False)]
                    if cs.get("ordered")
                    else []
                ),
                "truncated": bool(analysis.get("truncated")),
                "priorityRank": i,
                "rationale": f"LUMINA: {cs.get('status', 'suspect')}.",
            }
        )

    window = None
    if fence.get("last_healthy") or fence.get("first_divergent") or fence.get("summary"):
        window = {
            "lastHealthyStageId": fence.get("last_healthy") or "",
            "firstDivergentStageId": fence.get("first_divergent") or "",
            "failTimestampStart": fence.get("window_start") or "",
            "failTimestampEnd": fence.get("window_end") or "",
            "summary": fence.get("summary") or "",
        }
    platform = (tree.get("platform") or "").strip().lower()
    good_run = any((e.get("source") == "good_run_diff") for e in events.values())
    return {
        "schemaVersion": FORMAT_VERSION,
        "metadata": {
            "analysisId": analysis_id,
            "generatedAt": generated_at.isoformat(),
            "targetPlatform": platform if platform in PLATFORMS else "hybrid",
            "repoRef": repo_ref,
            "graphifyCacheHash": graph_id,
            "problemStatement": problem,
            "topEventTitle": (events.get(top) or {}).get("title", ""),
            "mcsTruncated": bool(analysis.get("truncated")),
            "treeDepth": depth(top, frozenset()),
            "logContext": {
                "hasFailureLog": logs,
                "hasIdealLog": good_run,
                "failureLogPartial": False,
                "logFormat": "mixed",
                "divergenceWindow": window,
            },
        },
        "callTree": call_tree,
        "rootNodeId": top,
        "nodes": nodes,
        "minimalCutSets": cut_sets,
    }
