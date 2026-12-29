"""A made-up investigation, to preview a report template and to check one before it is saved.

Nothing here comes from a real bug. ``report(agent)`` fills every section; ``report(agent,
small=True)`` only what a report must have, so that a template is also tried on a report
without a code graph, alternatives or gaps. ``rca_fta`` is a report of the one flow with a log of
the failure, ``fta`` (``sample_fta.py``) one without logs, and ``rca`` one of the older agent RCA.
"""

from datetime import UTC, datetime
from typing import Any

from lumina import __version__
from lumina.fta import tree as ft
from lumina.reports import render, sample_fta, source, template
from lumina.reports.checks import CODE_PATH, Checked
from lumina.services import flow

LOG = "/inputs/device.log"
SERVER = "/inputs/server.log"
GOOD = "/inputs/device_good.log"  # a run that worked
LINES: dict[str, dict[int, str]] = {
    LOG: {
        412: "09:14:02.118 I SyncScheduler: wake-up, 3 photos waiting",
        415: "09:14:02.121 I NetMonitor: state CONNECTED (wifi)",
        418: "09:14:02.140 I UploadWorker: start batch id=71 size=3",
        420: "09:14:02.155 D TokenStore: read token, age=3911 s",
        421: "09:14:02.156 D TokenStore: use cached token",
        424: "09:14:02.560 E UploadWorker: HTTP 401 for id=71 <expired_token>",
        425: "09:14:02.561 W UploadWorker: retry 1 of 3 in 500 ms",
        431: "09:14:04.102 E UploadWorker: HTTP 401 for id=71 <expired_token>",
        432: "09:14:04.103 E UploadWorker: batch id=71 dropped after 3 tries",
        436: "09:14:04.110 I SyncScheduler: queue empty, sleep",
    },
    SERVER: {
        88: "09:14:02.402 auth: token rejected, expired 311 s ago",
        91: "09:14:03.950 auth: token rejected, expired 313 s ago",
        97: "09:14:09.000 health: ok",
    },
    GOOD: {
        206: "17:32:40.300 I SyncScheduler: wake-up, 2 photos waiting",
        214: "17:32:40.338 D TokenStore: read token, age=1204 s",
        215: "17:32:40.339 D TokenStore: use cached token",
        219: "17:32:40.771 I UploadWorker: HTTP 201 for id=64",
        223: "17:32:40.780 I SyncScheduler: queue empty, sleep",
    },
}
TOKEN_STORE = "code:sync/TokenStore.kt"
# What LUMINA says about the source code that the agent could read.
SOURCE = {
    "graph": 3,
    "commit": "5e0c1d7" + "0" * 33,
    "software": "4.2",
    "fits": True,
    "statements": 12,
    "on_line": 12,
    "what": "statements",
    "lines": 48_200,
    "digest": "0" * 16,
}
WHEN = datetime(2026, 1, 15, 9, 30, tzinfo=UTC)


def _refs(*numbers: int, path: str = LOG) -> list[str]:
    return [f"{path}:{n}" for n in numbers]


def _excerpts(graph: bool) -> dict[str, Any]:
    out: dict[str, Any] = {
        f"{path}:{n}": {
            "kind": "lines",
            "path": path,
            "first": n,
            "last": n,
            "lines": [line],
            "cut": False,
        }
        for path, lines in LINES.items()
        for n, line in lines.items()
    }
    out[f"{LOG}:420-425"] = {
        "kind": "lines",
        "path": LOG,
        "first": 420,
        "last": 425,
        "lines": [
            LINES[LOG][420],
            LINES[LOG][421],
            "09:14:02.158 D UploadWorker: POST /photos id=71",
            "09:14:02.310 D UploadWorker: sent 4.1 MB",
            LINES[LOG][424],
            LINES[LOG][425],
        ],
        "cut": False,
    }
    if graph:
        store = {
            "id": "token_store_get",
            "kind": "method",
            "name": "TokenStore.get",
            "file": "sync/TokenStore.kt",
            "line": 40,
        }
        worker = {
            "id": "upload_worker_run",
            "kind": "method",
            "name": "UploadWorker.run",
            "file": "sync/UploadWorker.kt",
            "line": 71,
        }
        out["graph:token_store_get:L46"] = {
            "kind": "code",
            "graph": "v3 · release 4.2",
            "node": store,
            "statement": {
                "file": "sync/TokenStore.kt",
                "line": 46,
                "text": 'log.d("use cached token")',
            },
        }
        out["graph:token_store_get"] = {
            "kind": "code",
            "graph": "v3 · release 4.2",
            "node": store,
            "statement": None,
        }
        out["graph:upload_worker_run"] = {
            "kind": "code",
            "graph": "v3 · release 4.2",
            "node": worker,
            "statement": None,
        }
        out[f"{TOKEN_STORE}:47-48"] = {
            "kind": "source",
            "path": "sync/TokenStore.kt",
            "first": 47,
            "last": 48,
            "start": 40,
            "lines": [
                "    /** A token that is valid now. Renews one that is too old. */",
                "    fun get(): Token {",
                "        val token = cache.read()",
                "        val age = clock.now() - token.created",
                '        log.d("read token, age=${age.seconds} s")',
                "        if (token.value.isNotEmpty()) {",
                '            log.d("use cached token")',
                "            // TODO look at the age",
                "            return token",
                "        }",
                "        return renew()",
                "    }",
            ],
            "cut": False,
            "function": "TokenStore.get()",
        }
        out[CODE_PATH] = {
            "kind": "path",
            "steps": [
                {
                    "from": worker,
                    "to": store,
                    "relation": "calls",
                    "confidence": "EXTRACTED",
                    "reversed": False,
                }
            ],
        }
        out["engineer: Sam, seen on the bench"] = {
            "kind": "engineer",
            "text": "Sam, seen on the bench",
        }
    return out


def _line(text: str, level: str, found: int, when: str, good: int, node: str = "") -> Any:
    return ft.ExpectedLine(
        text=text, statement=node, level=level, found=found, when=when, good=good
    )


def _stages(graph: bool) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    stages = [
        {
            "id": "S1",
            "component": "SyncScheduler",
            "function": "onWakeUp",
            "status": "healthy",
            "refs": _refs(412),
            "note": "The wake-up finds the waiting photos.",
            "lines": [_line("wake-up, %d photos waiting", "I", 1, "09:14:02.118", 1)],
            "good_refs": _refs(206, path=GOOD),
        },
        {
            "id": "S2",
            "component": "NetMonitor",
            "function": "state",
            "status": "healthy",
            "refs": _refs(415),
            "lines": [_line("state CONNECTED (%s)", "I", 1, "09:14:02.121", 0)],
        },
        {
            "id": "S3",
            "component": "TokenStore",
            "function": "get",
            "graph_ref": "graph:token_store_get" if graph else "",
            "status": "diverged",
            "refs": _refs(420, 421),
            "note": "Returns the cached token although it is older than an hour.",
            "lines": [
                _line("read token, age=%d s", "D", 1, "09:14:02.155", 1),
                _line("use cached token", "D", 1, "09:14:02.156", 1),
            ],
            "good_refs": _refs(214, 215, path=GOOD),
        },
        {
            "id": "S4",
            "component": "UploadWorker",
            "function": "send",
            "ipc": "HTTPS to the photo server",
            "status": "diverged",
            "refs": _refs(424),
            "lines": [_line("HTTP 201 for id=%d", "I", 0, "", 1)],
            "good_refs": _refs(219, path=GOOD),
        },
        {
            "id": "S5",
            "component": "UploadWorker",
            "function": "markUploaded",
            "status": "no_data",
        },
    ]
    fence = {
        "last_healthy": "S2",
        "first_divergent": "S3",
        "window_start": "09:14:02.121",
        "window_end": "09:14:02.156",
        "summary": "The network is up and the batch starts. The first step that goes wrong is "
        "reading the token; whether a renewal was tried isn't logged.",
    }
    return stages, fence


def content(agent: str, small: bool = False) -> dict[str, Any]:
    """The sections, as the agent would fill them."""
    if agent == "fta":
        return sample_fta.content(small)
    graph = not small
    stages, fence = _stages(graph)
    out: dict[str, Any] = {
        "summary": "Photos taken offline are never uploaded after the phone wakes up. The app "
        "sends a **login token that expired** five minutes earlier; the server refuses it and "
        "the app drops the batch after three tries. Root cause: Confirmed.",
        "use_case": {
            "problem": "Photos taken without a connection don't appear in the album, also not "
            "after the phone is online again.",
            "result": "3 waiting photos are dropped instead of uploaded",
            "scope": "`device.log` and `server.log`, one wake-up at 09:14, 40 minutes in all.",
            "missing": "" if small else "A log of a run in which the upload works.",
            "steps": []
            if small
            else [
                "Take three photos in flight mode.",
                "Leave the phone alone for an hour.",
                "Turn flight mode off and unlock the phone.",
            ],
        },
        "expected_actual": {
            "expected": "The three photos are uploaded within a minute of the wake-up.",
            "actual": "The server answers 401 and the app drops the batch.",
            "refs": _refs(424, 432),
        },
        "failure_point": {
            "component": "TokenStore",
            "time": "09:14:02.156",
            "description": "The cached token is used although it is 3,911 seconds old and valid "
            "for 3,600.",
            "refs": _refs(420, 421),
            "failure_class": "value_state",
        },
        "root_cause": {
            "statement": "`TokenStore.get` returns the cached token without looking at its age, "
            "so every upload after an hour of sleep is refused.",
            "label": "confirmed",
            "evidence_for": [
                {
                    "text": "The token is 3,911 s old when it is read, and is used anyway.",
                    "refs": _refs(420, 421),
                },
                {
                    "text": "The server says that it expired 311 s ago.",
                    "refs": _refs(88, path=SERVER),
                },
            ],
            "evidence_against": []
            if small
            else [
                {
                    "text": "The log doesn't show whether a renewal was tried in the background.",
                    "refs": _refs(421),
                }
            ],
            "how_to_confirm": "Set the validity to 60 s on the bench and wake the phone after two "
            "minutes.",
        },
        "findings": [
            {
                "id": "F1",
                "title": "The token is too old when it is used",
                "detail": "Its age is 3,911 s; the server accepts 3,600 s.",
                "label": "confirmed",
                "refs": [*_refs(420), *_refs(88, path=SERVER)],
            },
            {
                "id": "F2",
                "title": "The worker retries with the same token",
                "detail": "All tries get the same answer, so waiting can't help.",
                "label": "hypothesis",
                "refs": _refs(425, 431),
            },
        ],
        "timeline": [
            {
                "time": "09:14:02.118",
                "component": "SyncScheduler",
                "event": "Wake-up, 3 photos are waiting",
                "refs": _refs(412),
                "kind": "expected",
            },
            {
                "time": "09:14:02.156",
                "component": "TokenStore",
                "event": "The old token is used from the cache",
                "refs": _refs(420, 421),
                "kind": "deviation",
            },
            {
                "time": "09:14:02.560",
                "component": "UploadWorker",
                "event": "The server refuses the upload with 401",
                "refs": _refs(424),
                "kind": "failure",
            },
            {
                "time": "09:14:04.103",
                "component": "UploadWorker",
                "event": "The batch is dropped",
                "refs": _refs(432),
                "kind": "failure",
            },
        ],
        "sequences": [
            {
                "title": "Upload after a wake-up",
                "participants": ["SyncScheduler", "UploadWorker", "TokenStore", "Photo server"],
                "steps": [
                    {
                        "from": "SyncScheduler",
                        "to": "UploadWorker",
                        "text": "start batch 71",
                        "refs": _refs(418),
                    },
                    {"from": "UploadWorker", "to": "TokenStore", "text": "get()"},
                ],
                "expected": [
                    {"from": "TokenStore", "to": "Photo server", "text": "renew the token"},
                    {"from": "UploadWorker", "to": "Photo server", "text": "POST /photos"},
                    {"from": "Photo server", "to": "UploadWorker", "text": "201 created"},
                ],
                "observed": [
                    {
                        "from": "TokenStore",
                        "to": "UploadWorker",
                        "text": "cached token, 3,911 s old",
                        "refs": _refs(420, 421),
                        "failed": True,
                    },
                    {
                        "from": "Photo server",
                        "to": "UploadWorker",
                        "text": "401 expired_token, three times",
                        "refs": _refs(424, 431),
                        "failed": True,
                    },
                    {
                        "from": "UploadWorker",
                        "to": "UploadWorker",
                        "text": "drop the batch",
                        "refs": _refs(432),
                    },
                ],
            }
        ],
        "component_map": [
            {
                "name": "SyncScheduler",
                "role": "Starts the upload when the phone wakes up.",
                "methods": ["onWakeUp"],
                "source": "",
                "refs": _refs(412),
            },
            {
                "name": "TokenStore",
                "role": "Keeps the login token. It hands out the old one.",
                "methods": ["get", "renew"],
                "source": "" if graph else "sync/TokenStore.kt",
                "refs": ["graph:token_store_get", *_refs(420)] if graph else _refs(420),
            },
            {
                "name": "UploadWorker",
                "role": "Sends the photos, and drops them after three tries.",
                "methods": ["run", "send"],
                "source": "",
                "refs": ["graph:upload_worker_run", *_refs(418)] if graph else _refs(418),
            },
        ],
        "log_evidence": [
            {"ref": f"{LOG}:420-425", "why": "The old token is read, used and refused."}
        ],
        "next_steps": [
            {
                "action": "Check the age in `TokenStore.get` and renew the token in time.",
                "owner": "TokenStore",
                "priority": "P1",
                "validation": "Wake up after two hours: the first upload gets 201.",
            },
            {
                "action": "Keep a batch that was refused with 401 instead of dropping it.",
                "owner": "UploadWorker",
                "priority": "P2",
                "validation": "" if small else "A refused batch is sent again after the renewal.",
            },
        ],
        "verification": {
            "steps": [
                {
                    "step": "Set the validity to 60 s and wake the phone after two minutes.",
                    "expected": "Without the fix the upload is refused with 401.",
                },
                {"step": "Do the same with the fix.", "expected": "All photos get 201."},
            ],
            "notes": "" if small else "Only one wake-up is in the logs.",
        },
    }
    if agent == "rca_fta":
        out["root_cause"]["event"] = "E3"
        out["fault_tree"] = _fault_tree(stages, fence, small)
    else:
        out["expected_path"] = {"stages": stages, "fence": fence}
    if not small:
        out["alternatives"] = [
            {
                "id": "A1",
                "hypothesis": "The phone has no connection after the wake-up.",
                "label": "ruled_out",
                "evidence_for": [
                    {"text": "The photos were taken in flight mode.", "refs": _refs(412)}
                ],
                "evidence_against": [
                    {"text": "The Wi-Fi is connected before the upload starts.", "refs": _refs(415)}
                ],
                "would_decide": "",
            },
            {
                "id": "A2",
                "hypothesis": "The phone's clock is wrong, so the age is computed wrongly.",
                "label": "hypothesis",
                "evidence_for": [
                    {
                        "text": "Both logs were written by different clocks.",
                        "refs": [*_refs(420), *_refs(88, path=SERVER)],
                    }
                ],
                "evidence_against": [],
                "would_decide": "The clock offset, logged at each sync.",
            },
        ]
        out["code_involved"] = {
            "items": [
                {
                    "ref": "graph:token_store_get:L46",
                    "role": "prints the line",
                    "why": "It runs before anything looks at the age.",
                },
                {
                    "ref": f"{TOKEN_STORE}:47-48",
                    "role": "returns the old token",
                    "why": "The age is only printed.",
                },
            ],
            "path": ["graph:upload_worker_run", "graph:token_store_get"],
            "path_note": "The worker asks for the token once per batch.",
        }
        out[source.GAP] = [gap(happened=True)]
        out["gaps"] = [
            {
                "missing": "Log lines of the token renewal.",
                "would_decide": "Whether a renewal in the background failed first.",
            }
        ]
        out["assumptions"] = ["Both logs use the same time zone."]
        out["good_run"] = _good_run()
    # In the form a checked draft has, with the optional fields filled in.
    for section in template.for_agent(agent).sections:
        if section.id in out:
            out[section.id], problems = section.validate(out[section.id])
            assert not problems, problems
    return out


def gap(happened: bool) -> dict[str, Any]:
    """The gap in the code that the source code shows."""
    return {
        "id": "G1",
        "statement": "`TokenStore.get` never compares the age of the token with its validity.",
        "should": {
            "text": "Return a token that is valid now, and renew one that is too old. Its own "
            "comment says so.",
            "refs": [f"{TOKEN_STORE}:47-48"],
        },
        "does": {
            "text": "It returns every token that isn't empty. The age is only printed.",
            "refs": [f"{TOKEN_STORE}:47-48", "graph:token_store_get:L46"],
        },
        "happened": {
            "answer": "yes",
            "text": "The token was 3,911 s old and was used.",
            "refs": _refs(420, 421),
        }
        if happened
        else {
            "answer": "not_known",
            "text": "No log shows how old the token was.",
            "refs": [],
        },
    }


def _good_run() -> dict[str, Any]:
    def at(path: str, line: int, seconds: float, note: str = "") -> dict[str, Any]:
        out = {"line": line, "at": seconds, "ref": f"{path}:{line}"}
        return {**out, "note": note} if note else out

    def step(what: str, good: Any, problem: Any, first: bool = False) -> dict[str, Any]:
        return {"step": what, "good": good, "problem": problem, "first": first}

    def item(
        title: str, why: str, kind: str, good: list[Any], problem: list[Any]
    ) -> dict[str, Any]:
        return {"title": title, "why": why, "kind": kind, "good": good, "problem": problem}

    return {
        "comparisons": [
            {
                "comparison": 7,
                "turn": 2,
                "good": {"path": GOOD, "line": 206},
                "problem": {"path": LOG, "line": 412},
                "before": 1.0,
                "after": 60.0,
                "only": "",
                "until": 60.0,
                "lined_up_at": "the phone wakes up with photos waiting",
                "summary": "Both runs use the cached token. In the good run it is 20 minutes old "
                "and the server takes the photos. With the problem it is 65 minutes old and the "
                "server refuses them.",
                "steps": [
                    step("The phone wakes up", at(GOOD, 206, 0.0), at(LOG, 412, 0.0)),
                    step(
                        "The token is read",
                        at(GOOD, 214, 0.038, "1,204 s old"),
                        at(LOG, 420, 0.037, "3,911 s old"),
                    ),
                    step("The cached token is used", at(GOOD, 215, 0.039), at(LOG, 421, 0.038)),
                    step(
                        "The server answers",
                        at(GOOD, 219, 0.471, "201"),
                        at(LOG, 424, 0.442, "401, the token is expired"),
                        first=True,
                    ),
                    step("The upload is tried again", None, at(LOG, 425, 0.443)),
                    step("The batch is dropped", None, at(LOG, 432, 1.985)),
                ],
                "first": item(
                    "The server refuses the first upload.",
                    "The good run has the answer 201 at this place.",
                    "problem",
                    [at(GOOD, 219, 0.471)],
                    [at(LOG, 424, 0.442)],
                ),
                "follows": [
                    item(
                        "The upload is tried again with the same token.",
                        "The good run has nothing to try again.",
                        "problem",
                        [],
                        [at(LOG, 425, 0.443), at(LOG, 431, 1.984)],
                    )
                ],
                "set_aside": [
                    item(
                        "The Wi-Fi reports its state.",
                        "Only this phone was in flight mode before.",
                        "problem",
                        [],
                        [at(LOG, 415, 0.003)],
                    )
                ],
                "not_looked": 1,
                "not_looked_at": [],
            }
        ]
    }


def _fault_tree(stages: list[dict[str, Any]], fence: dict[str, Any], small: bool) -> dict[str, Any]:
    tree = ft.Tree()
    ft.set_path(tree, [] if small else stages, None if small else fence, None if small else "linux")

    def add(parent: str | None, title: str, kind: str, **more: Any) -> str:
        return ft.add_event(tree, parent=parent, title=title, kind=kind, **more)[0]

    top = add(None, "Waiting photos aren't uploaded after a wake-up", "top", gate="or")
    refused = add(top, "The server refuses the upload", "intermediate", gate="or")
    old = add(
        refused, "The token is used after it expired", "basic", category="value_state", stage="S3"
    )
    never = add(top, "The upload never starts", "intermediate", gate="or")
    offline = add(never, "No connection after the wake-up", "basic", stage="S2")
    both = add(top, "The server loses the photos", "intermediate", gate="and")
    disk = add(both, "The server's disk is full", "undeveloped", category="external")
    silent = add(both, "The server reports success anyway", "basic", category="error_handling")

    def mark(event: str, label: str, source: str, refs: list[str], why: str, **more: Any) -> None:
        ft.set_status(tree, event, label=label, source=source, refs=refs, reasoning=why, **more)

    mark(
        old,
        "confirmed",
        "log",
        [*_refs(420, 421), *_refs(88, path=SERVER)],
        "It is 3,911 s old and valid for 3,600 s; the server says so too.",
    )
    mark(refused, "confirmed", "derived", _refs(424), "The server answers 401 three times.")
    mark(offline, "ruled_out", "log", _refs(415), "The Wi-Fi is connected before the upload.")
    mark(never, "ruled_out", "derived", _refs(418), "The batch starts at 09:14:02.140.")
    mark(
        disk,
        "no_data",
        "log",
        [],
        "The server's log doesn't mention its disk.",
        would_decide="The disk usage of the photo server at 09:14.",
    )
    mark(
        silent,
        "hypothesis",
        "log",
        _refs(97, path=SERVER),
        "The health check says ok although nothing was stored.",
        would_decide="The server's log of stored photos.",
    )
    mark(both, "hypothesis", "derived", _refs(97, path=SERVER), "Neither cause is settled.")
    mark(top, "confirmed", "log", _refs(432), "The batch is dropped.")
    tree.events[silent].review_prompt = "Is a stored photo logged on the server at all?"
    analysis = ft.analyse(tree, old)
    return {
        "tree": tree.dump(),
        "analysis": analysis.dump(),
        "review": None
        if small
        else {
            "approved": False,
            "summary": "The tree holds. One point is open.",
            "issues": [
                {
                    "about": silent,
                    "problem": "The health check alone doesn't show that photos are lost.",
                    "owner": "Photo server",
                }
            ],
        },
    }


def report(agent: str, small: bool = False) -> tuple[dict[str, Any], dict[str, Any], render.Meta]:
    """The made-up report: its content, the cited evidence and what LUMINA knows about it."""
    logs = agent != "fta"
    used = "rca" if agent == "rca" else "flow"
    tpl = template.for_agent(used, failure=logs)
    meta = render.Meta(
        project_key="DEMO",
        project_name="Photo backup",
        ticket_key=None if small else "DEMO-482",
        ticket_url=None if small else "https://tracker.example/DEMO-482",
        title="Photos taken offline are never uploaded",
        started_by="Sam",
        started_at=WHEN,
        version=2 if not small else 1,
        created_at=WHEN,
        agent=used,
        model_name="Sample model",
        turn_number=2 if not small else 1,
        requested_by="Sam",
        lumina_version=__version__,
        cost=0.42,
        cost_missing=False,
        input_tokens=182_000,
        output_tokens=9_400,
        inputs=[
            {"path": LOG, "size": 48_200, "from": "device.log", "sha256": "0" * 64},
            {"path": SERVER, "size": 12_900, "from": "server.log", "sha256": "1" * 64},
            {
                "path": GOOD,
                "size": 31_700,
                "from": "device_good.log",
                "sha256": "2" * 64,
                "good_run": True,
            },
        ][: 2 if small else 3]
        if logs
        else [],
        graph_label="" if small else "v3 · release 4.2",
        setup_label="" if small else "global v2, project v5",
        template_id=tpl.id,
        template_version=tpl.version,
        analysis_id="DEMO-482-sample-v2",
    )
    excerpts = _excerpts(graph=not small)
    if not logs:
        excerpts = {
            **{k: v for k, v in excerpts.items() if v["kind"] in ("code", "source", "path")},
            **sample_fta.excerpts(),
        }
    out = content(agent, small)
    if not small:
        if not logs:
            out[source.GAP] = [gap(happened=False)]
        source.attach_source(SOURCE)(Checked(out, []))
    if used == "flow":
        has = flow.Inputs(graph=not small, good_run=logs and not small, failure=logs)
        out[render.STAGES] = {"stages": [s.dump() for s in flow.stages(has)]}
    return out, excerpts, meta
