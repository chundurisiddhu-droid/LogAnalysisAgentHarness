"""The demo model's fault-tree steps (phase 7): a small fault tree built with the real tools,
one branch handed to branch-checker, merged, labelled, reviewed by reviewer, and a report
on the combined template. Like the rest of the demo it decides nothing: every event stays a
hypothesis or no data, and the demo reviewer never approves.
"""

import json
import re
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

_ADDED = re.compile(r"Added (E\d+)\.")
_EVENT = re.compile(r"\b(E\d+)\b")
_REF = re.compile(r"(/inputs/[^\s()]+:\d+)")
_GROUP = re.compile(
    r"(\d[\d,]*) × \[(\w)\] ([^\n]+)\n\s+first ([^(\n]+?) \((/inputs/[^()\s]+):(\d+)\)"
)
OUTSIDE = "A cause outside the logs: hardware, the network or another system"


# With hypotheses in the tree something is always missing, also when there is a good run.
CODE_GAP = {
    "missing": "The code path that prints the error lines: the demo model doesn't read code.",
    "would_decide": "Whether one of the error groups causes the failure.",
}


def _call(name: str, args: dict[str, Any], n: int, i: int = 0) -> dict[str, Any]:
    return {"name": name, "args": args, "id": f"demo-{n}-{i}-{name}", "type": "tool_call"}


def pairs(turn: list[BaseMessage]) -> list[tuple[str, dict[str, Any], str]]:
    """(tool name, args, result) of every tool call in this turn, in order."""
    results = {m.tool_call_id: result_text(m) for m in turn if isinstance(m, ToolMessage)}
    out = []
    for m in turn:
        if isinstance(m, AIMessage):
            for c in m.tool_calls:
                out.append((c["name"], c["args"], results.get(c.get("id") or "", "")))
    return out


def result_text(message: ToolMessage) -> str:
    """The result itself, without the number LUMINA puts before it."""
    return re.sub(r"^\[tool result #\d+\]\n", "", str(message.content))


def _tasks(done: list[tuple[str, dict[str, Any], str]], who: str) -> list[str]:
    return [r for name, a, r in done if name == "task" and a.get("subagent_type") == who]


def checked(turn: list[BaseMessage]) -> bool:
    """Did branch-checker look at a branch in this turn?"""
    return bool(_tasks(pairs(turn), "branch-checker"))


def groups(text: str) -> list[tuple[str, ...]]:
    return _GROUP.findall(text)[:3]


def printed(signature: str) -> str:
    """The constant part of an error group, as a line that a step should print."""
    text = signature.split(":", 1)[-1].strip()
    # What differs from line to line stands there as <n>, <hex> and so on.
    parts = [p.strip() for p in re.split(r"<[^<>]*>", text)]
    longest = max(parts, key=len, default="")
    return longest[:200] if len(longest) >= 6 else ""


# -- the main agent ------------------------------------------------------------------------
def tree_step(
    tool_names: list[str],
    title: str,
    error_groups: str,
    turn: list[BaseMessage],
    n: int,
) -> tuple[AIMessage | None, str | None]:
    """The next fault-tree step, or None when the tree is done; and the root-cause event."""
    done = pairs(turn)
    found = groups(error_groups)
    if not found:
        return None, None
    added = [(a, r) for name, a, r in done if name == "fault_tree_add_event"]
    ids = {a.get("title"): m.group(1) for a, r in added if (m := _ADDED.search(r))}
    first = found[0]
    ref = f"{first[4]}:{first[5]}"
    if not added:
        return (
            AIMessage(
                content="Demo model: starting the fault tree with the observed failure.",
                tool_calls=[
                    _call(
                        "fault_tree_add_event",
                        {"title": title[:280] or "The reported problem", "gate": "or"},
                        n,
                    )
                ],
            ),
            None,
        )
    top = next(iter(ids.values()), None)
    if top is None:
        return None, None
    titles = [f"[{lv}] {sig.strip()[:110]}" for (_, lv, sig, _, _, _) in found]
    if len(added) == 1:
        calls = [
            _call(
                "fault_tree_add_event",
                {
                    "title": t,
                    "parent": top,
                    "kind": "basic",
                    "stage": "S1" if i == 0 else None,
                    "description": "Demo model: an error group of the logs as a possible cause.",
                },
                n,
                i,
            )
            for i, t in enumerate(titles)
        ]
        calls.append(
            _call(
                "fault_tree_add_event",
                {
                    "title": OUTSIDE,
                    "parent": top,
                    "kind": "undeveloped",
                    "category": "external",
                    "description": "The logs of this investigation can't show it.",
                },
                n,
                len(calls),
            )
        )
        return AIMessage(content="", tool_calls=calls), None
    first_id = ids.get(titles[0])
    names = {name for name, _, _ in done}
    if "fault_tree_set_path" not in names:
        component = first[2].split(":", 1)[0].strip()[:80] or "unknown"
        stage = {
            "id": "S1",
            "component": component,
            "function": "(not known: the demo model doesn't read the code)",
            "status": "diverged",
            "refs": [ref],
            "note": "Demo model: the first line of the most frequent error group.",
            "lines": [text] if (text := printed(first[2])) else [],
        }
        fence = {
            "first_divergent": "S1",
            "window_start": first[3].strip(),
            "summary": "Demo model: placed at the first line of the most frequent error group.",
        }
        return (
            AIMessage(
                content="",
                tool_calls=[_call("fault_tree_set_path", {"stages": [stage], "fence": fence}, n)],
            ),
            first_id,
        )
    checked = bool(_tasks(done, "branch-checker"))
    if "task" in tool_names and not checked and first_id:
        brief = (
            f"Check the branch of event {first_id} ({titles[0]}) under the top event {top} "
            f"({title[:120]}). The failure fence is at stage S1, at {ref}. Read the lines "
            "around it and hand in your labels with branch_result."
        )
        return (
            AIMessage(
                content="Demo model: handing the first branch to branch-checker.",
                tool_calls=[
                    _call("task", {"description": brief, "subagent_type": "branch-checker"}, n)
                ],
            ),
            first_id,
        )
    if checked and "merge_results" not in names:
        return AIMessage(content="", tool_calls=[_call("merge_results", {}, n)]), first_id
    if "fault_tree_set_status" not in names:
        calls = []
        for (_, _, _, _, p, ln), t in zip(found, titles, strict=False):
            eid = ids.get(t)
            if eid is None or (checked and eid == first_id):
                continue
            calls.append(
                _call(
                    "fault_tree_set_status",
                    {
                        "event": eid,
                        "label": "hypothesis",
                        "source": "log",
                        "refs": [f"{p}:{ln}"],
                        "reasoning": "Demo model: this error group is in the logs; nothing here "
                        "shows whether it causes the failure.",
                        "would_decide": "A good-run log of the same scenario, or a real model's "
                        "check of the code path.",
                    },
                    n,
                    len(calls),
                )
            )
        outside = ids.get(OUTSIDE)
        if outside:
            calls.append(
                _call(
                    "fault_tree_set_status",
                    {
                        "event": outside,
                        "label": "no_data",
                        "source": "log",
                        "reasoning": "The input logs cover only the software.",
                        "would_decide": "Hardware diagnostics or network captures from the time "
                        "of the failure.",
                    },
                    n,
                    len(calls),
                )
            )
        calls.append(
            _call(
                "fault_tree_set_status",
                {
                    "event": top,
                    "label": "hypothesis",
                    "source": "derived",
                    "reasoning": "Its causes are hypotheses or have no data.",
                },
                n,
                len(calls),
            )
        )
        return AIMessage(content="Demo model: labelling the events.", tool_calls=calls), first_id
    return None, first_id


def review_step(tool_names: list[str], turn: list[BaseMessage], n: int) -> AIMessage | None:
    """Run the reviewer once before submitting, when there is one."""
    if "task" not in tool_names or _tasks(pairs(turn), "reviewer"):
        return None
    brief = (
        "Review the fault tree (fault_tree_view) and the report draft "
        "(/notes/report-draft.json) before it is submitted; hand in review_result."
    )
    return AIMessage(
        content="Demo model: asking the reviewer before submitting.",
        tool_calls=[_call("task", {"description": brief, "subagent_type": "reviewer"}, n)],
    )


def root_event(turn: list[BaseMessage]) -> str | None:
    """The event the demo names as the root cause: the first error group's (from the
    branch check or the labels)."""
    for name, a, _ in pairs(turn):
        if name == "task" and a.get("subagent_type") == "branch-checker":
            m = re.search(r"event (E\d+)", a.get("description", ""))
            if m:
                return m.group(1)
    return None


# -- the sub-agents ------------------------------------------------------------------------
def subagent_step(role: str, brief: str, turn: list[BaseMessage], n: int) -> AIMessage:
    done = pairs(turn)
    names = {name for name, _, _ in done}
    m = re.search(r"event (E\d+)", brief)
    event = m.group(1) if m else ""
    if "fault_tree_view" not in names:
        args = {"event": event} if role == "branch-checker" and event else {}
        return AIMessage(content="", tool_calls=[_call("fault_tree_view", args, n)])
    if role == "branch-checker":
        if "branch_result" not in names:
            ref = _REF.search(brief)
            no_logs = "There is no log of the failure" in brief
            label = {
                "event": event,
                "label": "hypothesis",
                "source": "ticket" if no_logs else "log",
                "refs": [ref.group(1)] if ref else [],
                "reasoning": "Demo model: the ticket is the only evidence it looked at; nothing "
                "shows what ran."
                if no_logs
                else "Demo model: the error group's first line is the only evidence it "
                "looked at; nothing shows that it causes the failure.",
                "would_decide": "A log of the failure with the lines that this code prints."
                if no_logs
                else "A good-run log of the same scenario, or the code path that prints the line.",
            }
            return AIMessage(
                content="",
                tool_calls=[
                    _call(
                        "branch_result",
                        {
                            "event": event,
                            "status": "partial",
                            "summary": "Demo model: labelled the branch from "
                            + ("the ticket." if no_logs else "its first log line."),
                            "labels": [label],
                            "not_checked": [
                                "Other files and the code path: the demo model reads only the "
                                "cited line."
                            ],
                        },
                        n,
                    )
                ],
            )
        result = next((r for name, _, r in done if name == "branch_result"), "")
        return AIMessage(
            content=f"Demo branch check of {event or 'the branch'}: 1 event labelled Hypothesis. "
            f"{result.split(' End now')[0]}"
        )
    if "read_file" not in names:
        return AIMessage(
            content="",
            tool_calls=[_call("read_file", {"file_path": "/notes/report-draft.json"}, n)],
        )
    if "review_result" not in names:
        return AIMessage(
            content="",
            tool_calls=[
                _call(
                    "review_result",
                    {
                        "approved": False,
                        "summary": "Demo review: the demo model can't judge evidence, so it "
                        "doesn't approve. A real model, or an engineer, must check the tree.",
                        "issues": [
                            {
                                "about": "root_cause",
                                "problem": "Nothing shows what caused the failure: the cause "
                                "named here is a hypothesis that the demo model didn't check.",
                                "owner": "main agent",
                            }
                        ],
                    },
                    n,
                )
            ],
        )
    return AIMessage(content="Demo review: not approved; one open point on the root cause.")


# -- an engineer's review of events ---------------------------------------------------------
_EVENT_CHANGE = re.compile(
    r"^- Event (E\d+): .*: ([A-Z][a-z]+(?: [a-z]+)?) -> ([A-Z][a-z]+(?: [a-z]+)?)", re.M
)
_LABELS = {
    "Confirmed": "confirmed",
    "Hypothesis": "hypothesis",
    "Ruled out": "ruled_out",
    "No data": "no_data",
}


_RC_CHANGE = re.compile(r"^- (?:Root|Leading) cause: [A-Z][a-z]+ -> (Confirmed|Hypothesis)", re.M)


def event_changes(human: str, rc_event: str | None = None) -> list[tuple[str, str, str]]:
    """(event, new label, label text) from a review message. A new root-cause label goes
    to its event too, so the two stay the same."""
    out = []
    for m in _EVENT_CHANGE.finditer(human):
        new = _LABELS.get(m.group(3))
        if new:
            out.append((m.group(1), new, m.group(3)))
    rc = _RC_CHANGE.search(human)
    if rc and rc_event and not any(e == rc_event for e, _, _ in out):
        out.append((rc_event, _LABELS[rc.group(1)], rc.group(1)))
    return out


def review_events(
    human: str, who: str, cite: str, n: int, rc_event: str | None = None
) -> list[dict[str, Any]]:
    calls = []
    for i, (eid, new, text) in enumerate(event_changes(human, rc_event)):
        args: dict[str, Any] = {
            "event": eid,
            "label": new,
            "source": "engineer",
            "refs": [cite],
            "reasoning": f"{who} reviewed it as {text} in the review of the report.",
        }
        if new in ("no_data", "hypothesis"):
            args["would_decide"] = "What the engineer's review asks for."
        calls.append(_call("fault_tree_set_status", args, n, i))
    return calls


def dumps(value: Any) -> str:
    return json.dumps(value)
