"""The made-up FTA report of ``sample.py``: the same bug before anyone collected a log, so the
tree comes from the ticket and the code graph (``small``: from the ticket alone)."""

from typing import Any

from lumina.fta import tree as ft
from lumina.reports import template

TICKET = "/inputs/ticket.md"
LINES = {
    5: "Photos I take in flight mode never show up in the album, also not when the phone is "
    "online again.",
    7: "It happens when the phone was in my pocket for an hour or more. When I open the app "
    "right after landing, the photos are uploaded.",
    9: "Expected: the photos are uploaded within a minute after the phone is online.",
    14: "Comment (Kim): the app shows no error, the photos are just gone from the queue.",
}
STORE = "graph:token_store_get"
CACHED = "graph:token_store_get:L46"
WORKER = "graph:upload_worker_run"


def _refs(*numbers: int) -> list[str]:
    return [f"{TICKET}:{n}" for n in numbers]


def excerpts() -> dict[str, Any]:
    return {
        f"{TICKET}:{n}": {
            "kind": "lines",
            "path": TICKET,
            "first": n,
            "last": n,
            "lines": [line],
            "cut": False,
        }
        for n, line in LINES.items()
    }


def content(small: bool) -> dict[str, Any]:
    """The sections and the fault tree, as the agent would fill them."""
    graph = not small
    tree, leading = _tree(graph)
    out: dict[str, Any] = {
        "summary": "Photos taken offline are never uploaded when the phone slept for an hour or "
        "more. There are no logs yet, so the causes come from the ticket"
        + (" and the code" if graph else "")
        + ". The leading cause, a **Hypothesis**, is a login token that expired during the "
        "sleep. One log of the wake-up would decide it.",
        "use_case": {
            "problem": "Photos taken without a connection don't appear in the album, also not "
            "after the phone is online again.",
            "result": "The waiting photos leave the queue and are not in the album",
            "scope": "The ticket and its comments"
            + (", and the code graph of release 4.2. " if graph else ". ")
            + "No logs.",
            "missing": "A log of the phone from the wake-up on.",
            "steps": []
            if small
            else [
                "Take three photos in flight mode.",
                "Leave the phone alone for an hour.",
                "Turn flight mode off and unlock the phone.",
            ],
        },
        "expected_actual": {
            "expected": "The photos are uploaded within a minute after the phone is online.",
            "actual": "They leave the queue without an error and never appear in the album.",
            "refs": _refs(5, 9, 14),
        },
        "root_cause": {
            "event": leading,
            "statement": "The upload uses a login token that expired while the phone slept, and "
            "the server refuses it. It comes first because it explains why only a long sleep "
            "loses photos.",
            "label": "hypothesis",
            "evidence_for": [
                {
                    "text": "It happens after an hour or more, not right after landing.",
                    "refs": _refs(7),
                },
                *(
                    [
                        {
                            "text": "`TokenStore.get` has a path that returns the cached token.",
                            "refs": [CACHED],
                        }
                    ]
                    if graph
                    else []
                ),
            ],
            "evidence_against": [],
            "how_to_confirm": "Look for `use cached token` right before a refused upload in a "
            "log of the wake-up.",
        },
        "gaps": [
            {
                "missing": "The phone's log from the wake-up on, with TokenStore at level debug.",
                "would_decide": f"{leading}: `use cached token` with an age over an hour, then a "
                "refused upload, confirms it. A renewal before the upload rules it out.",
            }
        ],
        "next_steps": [
            {
                "action": "Collect a log of a wake-up after an hour in flight mode.",
                "owner": "Test team",
                "priority": "P1",
                "validation": "" if small else "The log has lines of TokenStore and UploadWorker.",
            }
        ],
        "verification": {
            "steps": [
                {
                    "step": "Make a token valid for 60 s and wake the phone after two minutes.",
                    "expected": "The photos are lost, as in the ticket.",
                }
            ],
            "notes": ""
            if small
            else "Nothing here shows what ran, so the causes of the failed upload stay open.",
        },
        "fault_tree": {
            "tree": tree.dump(),
            "analysis": ft.analyse(tree, leading).dump(),
            "review": None
            if small
            else {
                "approved": True,
                "summary": "The causes are concrete, and one log decides most of them.",
                "issues": [],
            },
        },
    }
    if graph:
        out["component_map"] = [
            {
                "name": "TokenStore",
                "role": "Keeps the login token.",
                "methods": ["get", "renew"],
                "source": "",
                "refs": [STORE],
            },
            {
                "name": "UploadWorker",
                "role": "Sends the photos and empties the queue.",
                "methods": ["run", "send"],
                "source": "",
                "refs": [WORKER],
            },
        ]
        out["code_involved"] = {
            "items": [
                {
                    "ref": CACHED,
                    "role": "the line to look for",
                    "why": "It is printed when the token isn't renewed.",
                }
            ],
            "path": [WORKER, STORE],
            "path_note": "The worker asks for the token once per batch.",
        }
        out["assumptions"] = ["The app version of the ticket is release 4.2."]
    for section in template.for_agent("fta").sections:
        if section.id in out:
            out[section.id], problems = section.validate(out[section.id])
            assert not problems, problems
    return out


def _tree(graph: bool) -> tuple[ft.Tree, str]:
    tree = ft.Tree()
    if graph:
        ft.set_path(
            tree,
            [
                {"id": "S1", "component": "SyncScheduler", "function": "onWakeUp"},
                {
                    "id": "S2",
                    "component": "TokenStore",
                    "function": "get",
                    "graph_ref": STORE,
                    "note": "Renews a token that is too old.",
                    "lines": [ft.ExpectedLine(text="read token, age=%d s", level="D")],
                },
                {
                    "id": "S3",
                    "component": "UploadWorker",
                    "function": "run",
                    "graph_ref": WORKER,
                    "ipc": "HTTPS to the photo server",
                    "lines": [ft.ExpectedLine(text="HTTP %d for id=%d", level="E")],
                },
                {
                    "id": "S4",
                    "component": "UploadWorker",
                    "function": "markUploaded",
                    "status": "diverged",
                    "refs": _refs(14),
                    "note": "The photos leave the queue without being uploaded.",
                },
            ],
            None,
            "android",
        )

    def add(parent: str | None, title: str, kind: str, **more: Any) -> str:
        if not graph:
            more.pop("stage", None)
        return ft.add_event(tree, parent=parent, title=title, kind=kind, **more)[0]

    top = add(None, "Photos taken offline are lost after a long sleep", "top", gate="and")
    refused = add(top, "The upload after the wake-up fails", "intermediate", gate="or")
    old = add(
        refused, "The token is used after it expired", "basic", category="value_state", stage="S2"
    )
    early = add(
        refused,
        "The upload starts before the connection is up",
        "basic",
        category="sequence",
        stage="S3",
    )
    server = add(refused, "The photo server is down", "undeveloped", category="external")
    dropped = add(
        top,
        "UploadWorker empties the queue although the upload failed",
        "basic",
        category="error_handling",
        stage="S4",
    )

    def mark(event: str, label: str, source: str, refs: list[str], why: str, **more: Any) -> None:
        ft.set_status(tree, event, label=label, source=source, refs=refs, reasoning=why, **more)

    mark(
        old,
        "hypothesis",
        "ticket",
        [*_refs(7), *([CACHED] if graph else [])],
        "Only a long sleep loses photos, and a token gets old in that time.",
        would_decide="`use cached token` and its age in the log of the wake-up.",
    )
    mark(
        early,
        "hypothesis",
        "ticket",
        _refs(7),
        "After a sleep the connection comes up at the same time as the upload.",
        would_decide="The time of `state CONNECTED` against the start of the batch.",
    )
    mark(
        server,
        "ruled_out",
        "ticket",
        _refs(7),
        "The photos are uploaded when the app is opened right after landing.",
    )
    mark(
        dropped,
        "confirmed",
        "ticket",
        _refs(14),
        "The photos are gone from the queue, and the app shows no error.",
    )
    mark(refused, "hypothesis", "derived", [], "Two of its causes are open.")
    mark(top, "confirmed", "ticket", _refs(5), "This is the reported failure.")
    tree.events[early].review_prompt = "Does the worker wait for the network after a wake-up?"
    return tree, old
