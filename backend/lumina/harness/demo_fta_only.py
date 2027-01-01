"""The demo model's steps without a log of the failure (an FTA, or the one flow): read the ticket,
look its words up in the code graph (if there is one), ask which code it is about, build a small
tree from what turned up, have it checked and reviewed, and report. Like the rest of the demo it
decides nothing:
the reported failure is confirmed by the ticket's own title, every cause stays open.
"""

import re
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage

from lumina.harness.demo_fta import _ADDED, _call, _tasks, pairs, review_step

TICKET = "/inputs/ticket.md"
TITLE_REF = f"{TICKET}:1"
OUTSIDE = "A cause outside this software: hardware, the network or another system"
UNKNOWN = "A fault in the part of the software that the ticket describes"
_NODE = re.compile(r"(graph:\S+) · (function|class|method) (\S+)")


def _found(results: list[str]) -> list[tuple[str, str]]:
    """The first two (reference, name) of the graph searches."""
    seen: dict[str, str] = {}
    for text in results:
        for ref, _, name in _NODE.findall(text):
            if name not in seen.values():
                seen.setdefault(ref, name)
    return list(seen.items())[:2]


def _cause(name: str) -> str:
    return f"{name[:200]} doesn't do its part (which way, the demo model can't tell)"


def step(tool_names: list[str], title: str, turn: list[BaseMessage], n: int) -> AIMessage:
    done = pairs(turn)
    names = {name for name, _, _ in done}
    if "write_todos" not in names:
        return AIMessage(
            content="Demo model: there is no log of the failure, so it starts from the ticket"
            + (" and the code graph." if "graph_search" in tool_names else "."),
            tool_calls=[
                _call("write_todos", {"todos": _plan("pending")}, n),
                _call("read_file", {"file_path": TICKET}, n, 1),
                *(
                    [
                        _call(
                            "graph_search",
                            {
                                "query": title[:200],
                                "limit": 5,
                                "looking_for": "Code with the names that the ticket uses.",
                            },
                            n,
                            2,
                        )
                    ]
                    if "graph_search" in tool_names
                    else []
                ),
                # The one flow with only a good run
                *([_call("log_inventory", {}, n, 3)] if "log_inventory" in tool_names else []),
            ],
        )
    code = _found([r for name, _, r in done if name == "graph_search"])
    if code and "code_read" in tool_names and "code_read" not in names:
        return AIMessage(
            content="Demo model: reading the code that has the ticket's words.",
            tool_calls=[
                _call("code_read", {"where": ref}, n, i) for i, (ref, _) in enumerate(code)
            ],
        )
    if "ask_user" in tool_names and "ask_user" not in names:
        named = ", ".join(name for _, name in code)
        q = {
            "text": "Which class, function or component is this about?",
            "why": "Without logs only the names in the ticket lead to the code. "
            + (f"The first ones that match are {named}." if code else "None of them matches."),
            "options": [name for _, name in code] if len(code) > 1 else [],
            "multi_select": False,
            "allow_text": True,
            "assumption": f"It is about {named}." if code else "The ticket's own words.",
        }
        return AIMessage(content="", tool_calls=[_call("ask_user", {"questions": [q]}, n)])
    if "write_file" not in names:
        answer = next((r for name, _, r in done if name == "ask_user"), "No question was asked.")
        notes = (
            "# Findings (demo model)\n\nThere is no log of the failure. The demo model only "
            "collects names; it doesn't reason about them.\n\n"
            "## Code that matches the ticket's words\n\n"
            + ("\n".join(f"- {name} ({ref})" for ref, name in code) or "- none")
            + f"\n\n## Answers\n\n{answer}\n"
        )
        return AIMessage(
            content="",
            tool_calls=[
                _call("write_file", {"file_path": "/notes/findings.md", "content": notes}, n),
                _call("write_todos", {"todos": _plan("completed")}, n, 1),
            ],
        )
    tree = _tree_step(tool_names, title, code, done, n)
    if tree is not None:
        return tree
    ids = _ids(done)
    leading = ids.get(_cause(code[0][1]) if code else UNKNOWN, "")
    if "report_fill_section" not in names:
        return AIMessage(
            content="Demo model: filling the report template.",
            tool_calls=[
                _call("report_fill_section", {"section": k, "content": v}, n, i)
                for i, (k, v) in enumerate(_report(title, code, leading).items())
            ],
        )
    if "submit_report" not in names:
        return review_step(tool_names, turn, n) or AIMessage(
            content="", tool_calls=[_call("submit_report", {}, n)]
        )
    made = next((r for name, _, r in done if name == "submit_report"), "")
    report = f" {made.split('.')[0]}." if made.startswith("Report v") else ""
    where = f" in the code around {', '.join(name for _, name in code)}" if code else ""
    return AIMessage(
        content=(
            "**Demo model, no LLM.** There is no log of the failure, so I built a small fault "
            f"tree from the ticket{where}, had branch-checker label the first cause and the "
            f"reviewer look at it.{report}\n\nThe report names event {leading} as the cause to "
            "check first. A real model would now walk the expected path in the code, ask how each "
            "stage can fail, and say which log line decides each cause. Choose a model behind an "
            "LLM endpoint for a real investigation."
        )
    )


def _plan(status: str) -> list[dict[str, str]]:
    items = [
        "Read the ticket and find the code it is about",
        "Build the fault tree",
        "Check and label the causes",
        "Report what to collect",
    ]
    first = "in_progress" if status == "pending" else status
    return [{"content": c, "status": first if i == 0 else status} for i, c in enumerate(items)]


def _ids(done: list[tuple[str, dict[str, Any], str]]) -> dict[str, str]:
    return {
        a.get("title", ""): m.group(1)
        for name, a, r in done
        if name == "fault_tree_add_event" and (m := _ADDED.search(r))
    }


def _tree_step(
    tool_names: list[str],
    title: str,
    code: list[tuple[str, str]],
    done: list[tuple[str, dict[str, Any], str]],
    n: int,
) -> AIMessage | None:
    """The next fault-tree step, or None when the tree is done."""
    names = {name for name, _, _ in done}
    ids = _ids(done)
    top_title = title[:280] or "The reported problem"
    if not ids:
        return AIMessage(
            content="Demo model: starting the fault tree with the reported failure.",
            tool_calls=[_call("fault_tree_add_event", {"title": top_title, "gate": "or"}, n)],
        )
    top = next(iter(ids.values()))
    causes = [_cause(name) for _, name in code] or [UNKNOWN]
    if len(ids) == 1:
        calls = [
            _call(
                "fault_tree_add_event",
                {
                    "title": cause,
                    "parent": top,
                    "kind": "basic",
                    "category": "commission",
                    "stage": f"S{i + 1}" if code else None,
                    "description": "Demo model: its name matches a word of the ticket."
                    if code
                    else "Demo model: the ticket names no code that it could look up.",
                },
                n,
                i,
            )
            for i, cause in enumerate(causes)
        ]
        calls.append(
            _call(
                "fault_tree_add_event",
                {
                    "title": OUTSIDE,
                    "parent": top,
                    "kind": "undeveloped",
                    "category": "external",
                    "description": "Neither the ticket nor the code can show it.",
                },
                n,
                len(calls),
            )
        )
        return AIMessage(content="", tool_calls=calls)
    if code and "fault_tree_set_path" not in names:
        stages = [
            {
                "id": f"S{i}",
                "component": name.split(".", 1)[0],
                "function": name,
                "graph_ref": ref,
                "status": "no_data",
                "note": "Demo model: the order isn't checked.",
            }
            for i, (ref, name) in enumerate(code, start=1)
        ]
        return AIMessage(
            content="", tool_calls=[_call("fault_tree_set_path", {"stages": stages}, n)]
        )
    first = ids.get(causes[0], "")
    checked = bool(_tasks(done, "branch-checker"))
    if "task" in tool_names and first and not checked:
        brief = (
            f"Check the branch of event {first} ({causes[0]}) under the top event {top} "
            f"({title[:120]}). There is no log of the failure. The failure is in "
            f"{TITLE_REF}. Hand in your labels with branch_result."
        )
        return AIMessage(
            content="Demo model: handing the first cause to branch-checker.",
            tool_calls=[
                _call("task", {"description": brief, "subagent_type": "branch-checker"}, n)
            ],
        )
    if checked and "merge_results" not in names:
        return AIMessage(content="", tool_calls=[_call("merge_results", {}, n)])
    if "fault_tree_set_status" in names:
        return None
    labels: list[dict[str, Any]] = [
        {
            "event": top,
            "label": "confirmed",
            "source": "ticket",
            "refs": [TITLE_REF],
            "reasoning": "It is the failure that the ticket reports.",
        }
    ]
    for (ref, _), cause in zip([*code, ("", "")], causes, strict=False):
        if cause in ids and not (checked and ids[cause] == first):
            labels.append(
                {
                    "event": ids[cause],
                    "label": "hypothesis",
                    "source": "code" if ref else "ticket",
                    "refs": [ref or TITLE_REF],
                    "reasoning": "Demo model: only its name speaks for it; nothing shows what ran.",
                    "would_decide": "A log of the failure with the lines that this code prints.",
                }
            )
    if OUTSIDE in ids:
        labels.append(
            {
                "event": ids[OUTSIDE],
                "label": "no_data",
                "source": "ticket",
                "reasoning": "The ticket says nothing about it.",
                "would_decide": "Hardware diagnostics or a network capture from the time of the "
                "failure.",
            }
        )
    return AIMessage(
        content="Demo model: labelling the events.",
        tool_calls=[_call("fault_tree_set_status", a, n, i) for i, a in enumerate(labels)],
    )


def _report(title: str, code: list[tuple[str, str]], leading: str) -> dict[str, Any]:
    named = ", ".join(name for _, name in code)
    refs = [code[0][0]] if code else [TITLE_REF]
    out: dict[str, Any] = {
        "summary": f"Demo report, made without an LLM and without a log of the failure, for: "
        f"{title[:200].rstrip('.')}. "
        + (f"The code that the ticket's words lead to is {named}. " if code else "")
        + "Every cause is a **Hypothesis** or has no data; a log of the failure would decide "
        "them.",
        "use_case": {
            "problem": title[:2_000],
            "result": "As described in the ticket",
            "scope": f"The ticket{' and the code graph' if code else ''}. No log of the failure.",
            "missing": "A log of the failure.",
            "steps": [],
        },
        "expected_actual": {
            "expected": "As described in the ticket.",
            "actual": title[:2_000],
            "refs": [TITLE_REF],
        },
        "root_cause": {
            "event": leading,
            "statement": (f"Something in {code[0][1]} goes wrong" if code else UNKNOWN)
            + ". The demo model can't say what.",
            "label": "hypothesis",
            "evidence_for": [
                {
                    "text": "Its name matches a word of the ticket." if code else "The ticket.",
                    "refs": [*refs, *([TITLE_REF] if code else [])],
                }
            ],
            "evidence_against": [],
            "how_to_confirm": "Run the investigation with a model behind an LLM endpoint, or "
            "collect a log of the failure.",
        },
        "gaps": [
            {
                "missing": "A log of the failure"
                + (f", with the lines that {named} print." if code else "."),
                "would_decide": f"{leading or 'The causes'}: whether this code ran, and how it "
                "ended.",
            }
        ],
        "next_steps": [
            {
                "action": "Run this investigation with a real model.",
                "owner": "LUMINA Admin",
                "priority": "P1",
                "validation": "The next report version names a model other than the demo.",
            }
        ],
        "verification": {
            "steps": [
                {
                    "step": "Reproduce the failure and collect its log.",
                    "expected": "The log shows which of the causes happened.",
                }
            ],
            "notes": "The demo model only matches names; it doesn't analyse anything.",
        },
        "assumptions": ["Demo model: the first name that matches is taken as the suspect."],
    }
    if code:
        out["code_involved"] = {
            "items": [
                {
                    "ref": ref,
                    "role": "matches the ticket's words",
                    "why": f"The demo model found {name} by its name and didn't check it.",
                }
                for ref, name in code
            ]
        }
    return out
