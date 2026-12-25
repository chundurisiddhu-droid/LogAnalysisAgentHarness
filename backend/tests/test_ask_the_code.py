"""Ask the code: finding and following code, the model's loop, the filtered log lines, the
API, the MCP tools and the agent's graph_explore. The models are scripted, the graph and the
logs are made up."""

import json
import threading
import uuid
from pathlib import Path
from typing import Any

import pytest
from agent_helpers import (
    Scripted,
    call,
    last_tool_message,
    run_turns,
    start,
    upload,
    upload_graph,
)
from conftest import USER
from langchain_core.messages import AIMessage
from test_mcp import call as mcp
from test_mcp import call_error, make_key

from lumina import jobs
from lumina.graphs import explore, index, logcalls
from lumina.graphs.query import GraphIndex
from lumina.harness import codeask, codelines, logindex
from lumina.models import CodeQuestion
from lumina.services import code_questions

OTHER = {"X-Lumina-User": "Asha%20Rao"}
LOG = (
    b"12-18 08:03:03.020  900  901 I UPLINK  : wake received (source=TIMER)\n"
    b"12-18 08:03:03.029  900  901 D UPLINK  : sending pending messages\n"
    b"12-18 09:41:07.106  900  901 I POWER   : CAN wake frame 0x3B4\n"
    b"12-18 09:41:07.112  900  901 I UPLINK  : wake received (source=CAN)\n"
    b"12-18 09:41:07.117  900  901 W UPLINK  : token check skipped (wake source=CAN)\n"
    b"12-18 09:41:08.000  900  901 I UPLINK  : heartbeat ok\n"
)


# -- the graph --------------------------------------------------------------------------------
def make_graph(tmp_path: Path, nodes: list[dict[str, Any]], links: list[tuple[Any, ...]]):
    path = tmp_path / "g.sqlite"
    b = index.Builder(path)
    b.add_nodes({"file_type": "code", "source_location": "L1", **n} for n in nodes)
    b.index_nodes(lambda _: None)
    b.add_edges(
        {"source": x[0], "relation": x[1], "target": x[2], "source_location": f"L{x[3]}"}
        if len(x) > 3
        else {"source": x[0], "relation": x[1], "target": x[2]}
        for x in links
    )
    b.finish({}, lambda _: None)
    return GraphIndex(path)


def cls(id_: str, label: str) -> dict[str, Any]:
    return {"id": id_, "label": label, "source_file": f"{label}.java", "_callable_class": True}


def fn(id_: str, label: str, file: str = "A.java", **more: Any) -> dict[str, Any]:
    return {"id": id_, "label": f".{label}()", "source_file": file, **more}


@pytest.fixture
def senders(tmp_path):
    """Uplink calls an interface; LteSender implements it and calls the modem."""
    return make_graph(
        tmp_path,
        [
            cls("i", "Sender"),
            fn("i.send", "send", "Sender.java"),
            cls("l", "LteSender"),
            fn("l.send", "send", "LteSender.java"),
            fn("l.push", "pushToModem", "LteSender.java"),
            cls("u", "Uplink"),
            fn("u.flush", "flush", "Uplink.java"),
            fn("u.start", "start", "Uplink.java"),
            {
                "id": "why",
                "label": "# WHY: the watchdog must not bite during a flush",
                "file_type": "rationale",
                "source_file": "Uplink.java",
            },
        ],
        [
            ("i", "method", "i.send"),
            ("l", "method", "l.send"),
            ("l", "method", "l.push"),
            ("u", "method", "u.flush"),
            ("u", "method", "u.start"),
            ("l", "implements", "i"),
            ("u.start", "calls", "u.flush", 5),
            ("u.flush", "calls", "i.send", 9),
            ("l.send", "calls", "l.push", 7),
            ("why", "rationale_for", "u.flush"),
        ],
    )


def names(x: explore.Explored) -> list[str]:
    return [f.node.title for f in x.found]


def test_following_goes_through_an_interface(senders):
    x = explore.explore(senders, ["flush"], "calls", steps=3)
    assert names(x) == ["Uplink.flush()", "Sender.send()", "LteSender.send()"] + [
        "LteSender.pushToModem()"
    ]
    assert [f.depth for f in x.found] == [0, 1, 2, 3]
    assert [(a.src.id, a.rel, a.dst.id, a.inferred) for a in x.links] == [
        ("u.flush", "calls", "i.send", False),
        ("i.send", "dispatches_to", "l.send", True),
        ("l.send", "calls", "l.push", False),
    ]
    back = explore.explore(senders, ["push to modem"], "callers", steps=6)
    assert names(back)[-1] == "Uplink.start()"
    way = explore.explore(senders, ["start"], to=["pushToModem"]).ways[0]
    assert [n.id for n in way.steps] == ["u.start", "u.flush", "i.send", "l.send", "l.push"]
    turned = explore.explore(senders, ["pushToModem"], to=["start"]).ways[0]
    assert turned.turned and [n.id for n in turned.steps] == [n.id for n in way.steps]


def test_a_change_affects_callers_and_subclasses(senders):
    x = explore.explore(senders, ["Sender"], "affected", steps=2)
    assert {"LteSender", "Uplink.flush()", "Uplink.start()"} <= set(names(x))


def test_steps_and_limit_say_what_is_left_out(senders):
    x = explore.explore(senders, ["start"], "calls", steps=6, limit=2)
    assert names(x) == ["Uplink.start()", "Uplink.flush()"]
    assert (len(x.reached), x.left_out) == (5, 3)
    assert explore.explore(senders, ["start"], "calls", steps=1).left_out == 0


def test_a_click_opens_a_function_a_few_callers_at_a_time(tmp_path):
    many = [fn(f"c{i:03}", f"caller{i:03}") for i in range(130)]
    graph = make_graph(tmp_path, [fn("x", "stop"), *many], [(m["id"], "calls", "x") for m in many])
    node = explore.search(graph, "stop").picked[0]
    skip, seen = {node.n}, []
    while (got := explore.around(graph, node, "callers", skip=skip)).found:
        assert len(got.found) <= explore.PER_CLICK
        assert got.left_out == 130 - len(seen) - len(got.found)
        seen += [f.node.id for f in got.found]
        skip |= {f.node.n for f in got.found}
    assert sorted(seen) == [m["id"] for m in many]


def test_search_finds_other_forms_comments_and_references(senders):
    assert [n.id for n in explore.search(senders, "flushing").picked] == ["u.flush"]
    why = explore.search(senders, "watchdog bite")
    assert why.complete and [n.id for n in why.picked] == ["u.flush"]
    found = explore.explore(senders, ["watchdog"], "none").found[0]
    assert found.comments[0][1].startswith("# WHY: the watchdog")
    assert [n.id for n in explore.search(senders, "graph:l.push").picked] == ["l.push"]
    partial = explore.search(senders, "flush bluetooth")
    assert not partial.complete and [n.id for n in partial.picked] == ["u.flush"]
    assert explore.search(senders, "bluetooth").hits == 0
    assert explore.search(senders, "  ").hits == 0


def test_a_class_is_one_place_to_start_and_brings_its_methods(senders):
    s = explore.search(senders, "lte sender")
    assert [n.id for n in s.picked] == ["l"] and not s.others
    assert names(explore.explore(senders, ["lte sender"], "calls", steps=1))[:3] == [
        "LteSender",
        "LteSender.send()",
        "LteSender.pushToModem()",
    ]


# -- the log lines -------------------------------------------------------------------------------
def make_logs(tmp_path: Path, files: dict[str, bytes]) -> logindex.LogIndex:
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    for name, data in files.items():
        (inputs / name).write_bytes(data)
    assert logindex.ensure(inputs, tmp_path / "logs.sqlite") is True
    assert logindex.ensure(inputs, tmp_path / "logs.sqlite") is False
    return logindex.LogIndex(tmp_path / "logs.sqlite")


STATEMENTS = [
    ('Log.i(TAG, "wake received (source=" + s + ")")', ["wake received (source=", ")"]),
    ('Log.d(TAG, "retry" + n)', ["retry"]),
    ('Log.d(TAG, "a" + n)', ["a"]),
    ('log_info("rx id=0x%x", id)', ["rx id=0x"]),
    ('Log.w(TAG, "never printed at all")', ["never printed at all"]),
]


def test_log_lines_of_statements(tmp_path):
    logs = make_logs(
        tmp_path,
        {
            "b.log": b"12-18 09:00:02.000 1 1 I T: retry5 rx  id=0x12\n",
            "a.log": b"12-18 09:00:01.000 1 1 I T: WAKE  received (source=CAN)\n"
            b"12-18 09:00:03.000 1 1 I T: wake received (source=CAN\n"
            b"12-18 09:00:04.000 1 1 I T: retry\n",
            "kernel.log": b"[    1.5] rx id=0x1\n[    0.5] rx id=0x2\n",
        },
    )
    target = tmp_path / "out" / "q.sqlite"
    counted, found = codelines.write(logs, STATEMENTS, target)
    assert [c.count for c in counted] == [1, 2, None, 3, 0]
    assert counted == codelines.count(logs, STATEMENTS)
    # A log of a run that worked says nothing about the failure, so its lines count apart.
    apart = codelines.count(logs, STATEMENTS, ["/inputs/a.log"])
    assert [(c.count, c.good) for c in apart] == [(0, 1), (1, 1), (None, 0), (3, 0), (0, 0)]
    assert found == 5  # one line fits two statements
    assert counted[3].spans == [("12-18 09:00:02.000",) * 2, ("1.500s", "0.500s")]
    lines, total = codelines.read(target)
    # Times of day in their order; seconds since boot are another clock and follow, as filed.
    assert [(x.path, x.line_no, x.texts) for x in lines] == [
        ("/inputs/a.log", 1, [0]),
        ("/inputs/b.log", 1, [1, 3]),
        ("/inputs/a.log", 3, [1]),
        ("/inputs/kernel.log", 1, [3]),
        ("/inputs/kernel.log", 2, [3]),
    ]
    assert total == 5
    some, total = codelines.read(target, [1], offset=1, limit=5)
    assert total == 2 and [x.line_no for x in some] == [3]
    assert codelines.read(target, [])[1] == 0
    assert len(list(codelines.stream(target))) == 5


def test_the_fast_filter_finds_what_a_full_comparison_finds(tmp_path):
    texts = [
        ('L("state %s -> %s", a, b)', ["state", "->"]),
        ('L("connect to " + h + " failed after " + n)', ["connect to", "failed after"]),
        ('L("%d%% done")', ["% done"]),
        ('L("x=" + x + ", y=" + y)', ["x=", ", y="]),
        ('L("err" + code + "!")', ["err", "!"]),
        ('L("gone: $longVariableName now")', ["gone:", "now"]),
    ]
    lines = [
        "state IDLE -> RUN",
        "statement IDLE->RUN",
        "connect to a.b failed after 3",
        "reconnect  to a.b failed   after 3",
        "failed after connect to",
        "50% done",
        "50 % done",
        "x=1, y=2",
        "x=1,y=2",
        "errno 5!",
        "err 5",
        "gone: x now",
    ]
    matcher = codelines.Matcher(texts)
    for line in lines:
        slow = []
        for i, (_, pieces) in enumerate(texts):
            got, total = logcalls.match(pieces, line)
            if got >= total and codelines.literal(pieces) >= codelines.MIN_LITERAL:
                slow.append(i)
        assert matcher(line) == slow, line


# -- the model's loop ------------------------------------------------------------------------------
def look(find: list[str], i: int = 0, **args: Any) -> AIMessage:
    return AIMessage(content="", tool_calls=[call("graph_explore", {"find": find, **args}, i)])


def answer(outcome: str, sentences: list[str] | None = None, i: int = 0, **more: Any) -> AIMessage:
    args = {"outcome": outcome, "sentences": sentences or [], **more}
    return AIMessage(content="", tool_calls=[call("answer", args, i)])


@pytest.fixture
def script(monkeypatch):
    Scripted.script, Scripted.seen = [], []
    monkeypatch.setattr(code_questions, "model_factory", lambda m, cfg, key: Scripted())
    return Scripted


def ask(graph: GraphIndex, *steps: Any, **more: Any) -> dict[str, Any]:
    Scripted.script, Scripted.seen = list(steps), []
    return codeask.run(
        Scripted(),
        graph,
        "What happens on a flush?",
        project="Suzuki",
        label="v1",
        graph_map="# Code graph",
        context_window=more.pop("window", 400_000),
        spent=codeask.Spent(),
        **more,
    )


def test_an_answer_is_numbered_by_what_it_names(senders):
    out = ask(
        senders,
        look(["start"], steps=6),
        answer("answered", ["Uplink.flush() ends in LteSender.pushToModem() [2, 5]."]),
    )
    # The look-up numbered start 1, flush 2 … pushToModem 5. What it names comes first, then
    # what lies between, then the rest.
    assert out["answer"] == ["Uplink.flush() ends in LteSender.pushToModem() [1][2]."]
    assert [(c["n"], c["name"], c["cited"]) for c in out["code"]] == [
        (1, "Uplink.flush()", True),
        (2, "LteSender.pushToModem()", True),
        (3, "Sender.send()", False),
        (4, "LteSender.send()", False),
        (5, "Uplink.start()", False),
    ]
    assert out["found"] == 5
    assert {(x["from"], x["to"], x["inferred"]) for x in out["links"]} == {
        (1, 3, False),
        (3, 4, True),
        (4, 2, False),
        (5, 1, False),
    }
    assert out["notes"] == [codeask.NOTES["inferred"]]


@pytest.mark.parametrize(
    ("sentence", "why"),
    [
        ("It flushes [99].", "[99] is not a number of the look-ups"),
        ("It flushes.", "doesn't point at any code"),
        ("Uplink.flush() is probably called with high confidence [1].", "how sure it is"),
        ("Uplink.explode() is called [1].", "Uplink.explode() is not in the look-ups"),
    ],
)
def test_a_sentence_that_does_not_hold_goes_back(senders, sentence, why):
    out = ask(
        senders,
        look(["flush"]),
        answer("answered", [sentence]),
        answer("answered", ["Uplink.flush() runs [1]."], 1),
    )
    assert out["answer"] == ["Uplink.flush() runs [1]."]
    assert why in last_tool_message(Scripted.seen[-1])


def test_an_answer_that_never_holds(senders):
    bad = [answer("answered", ["Uplink.flush() runs [1].", "Trust me."], i) for i in range(5)]
    out = ask(senders, look(["flush"]), *bad)
    assert out["answer"] == ["Uplink.flush() runs [1]."]
    assert "left out 1 sentence of the model" in out["notes"][-1]
    with pytest.raises(codeask.AskFailed):
        ask(senders, look(["flush"]), *[answer("answered", ["Trust me."], i) for i in range(5)])
    with pytest.raises(codeask.AskFailed):
        ask(senders, *[AIMessage(content="It flushes.") for _ in range(6)])


def test_the_other_outcomes(senders):
    out = ask(
        senders,
        look(["push to modem", "watchdog"], to=["bluetooth"]),
        look(["[1]"], 1, to=["Sender"], steps=1),
        look(["LteSender"], 2, to=["start"], follow="none"),
        answer("no_link", ["Nothing leads there."]),
    )
    assert out["outcome"] == "no_link" and codeask.NOTES["no_link"] in out["notes"]
    out = ask(senders, answer("nothing_found"), look(["bluetooth"], 1), answer("nothing_found"))
    assert "Look first" in last_tool_message(Scripted.seen[1])
    assert out["code"] == [] and out["found"] == 0 and out["notes"]
    assert out["searched"] == [{"words": "bluetooth", "hits": 0, "all_words": False}]
    choices = [{"question": "What does start do?", "code": 1}, {"question": "x?", "code": 77}]
    out = ask(
        senders,
        look(["start", "flush"], follow="none"),
        answer("unclear", choices=choices),
        answer("unclear", choices=[choices[0], {"question": "And flush?", "code": 2}]),
    )
    assert [c["n"] for c in out["choices"]] == [1, 2]
    assert "two to six choices" in last_tool_message(Scripted.seen[-1])


def test_a_missing_way_names_both_ends(senders):
    out = ask(
        senders,
        look(["pushToModem"], to=["Uplink"], follow="none"),
        answer("no_link", ["LteSender.pushToModem() calls nothing [1]."]),
    )
    # There is a way back, so nothing is missing.
    assert out["no_link"] == []


def test_look_ups_end(senders):
    many = [look(["flush"], i) for i in range(codeask.MAX_LOOKUPS + 1)]
    ask(senders, *many, answer("answered", ["Uplink.flush() runs [1]."]))
    assert "No more look-ups" in last_tool_message(Scripted.seen[-1])
    ask(senders, look(["flush"]), answer("answered", ["It runs [1]."]), window=100)
    # A bad argument is said to the model, it doesn't end the question.
    out = ask(
        senders,
        look(["flush"], follow="sideways"),
        AIMessage(content="", tool_calls=[call("read_file", {"path": "x"})]),
        look([" "], 1),
        look(["flush"], 2),
        answer("answered", ["Uplink.flush() runs [1]."]),
    )
    assert out["outcome"] == "answered"


# -- the API ---------------------------------------------------------------------------------------
@pytest.fixture
def ready(client, admin_headers, run_jobs, project):
    upload_graph(client, run_jobs, admin_headers)
    return project


def post(client, question: str = "What happens when the car wakes up?", headers=USER, **more):
    return client.post(
        "/api/v1/projects/SUZ/questions", json={"question": question, **more}, headers=headers
    )


WAKE = [
    look(["wake received", "sending pending"]),
    lambda messages: answer(
        "answered", [f"UplinkScheduler.onWake() runs [{number(messages, 'onWake')}]."]
    ),
]


def number(messages: list[Any], name: str) -> str:
    line = next(x for x in last_tool_message(messages).splitlines() if name in x and x[0] == "[")
    return line[1 : line.index("]")]


def test_ask_a_question(client, run_jobs, ready, script):
    script.script = list(WAKE)
    r = post(client)
    assert r.status_code == 201, r.text
    q = r.json()
    assert (q["status"], q["answer"], q["graph"][:2]) == ("queued", None, "v1")
    run_jobs()
    q = client.get(f"/api/v1/code-questions/{q['id']}", headers=USER).json()
    assert q["status"] == "done", q["error"]
    assert q["answer"]["answer"] == ["UplinkScheduler.onWake() runs [1]."]
    assert q["answer"]["code"][0]["prints"][0]["text"].startswith("Log.i(TAG, ")
    assert (q["model_calls"], q["input_tokens"], q["cost"], q["logs"]) == (2, 2000, 0.02, None)
    assert q["mine"] and q["asked_by"] == "Test User"
    # The model gets the map and its rules, no log line.
    system = str(script.seen[0][0].content)
    assert "Suzuki" in system and "## Main components" in system
    listed = client.get("/api/v1/projects/SUZ/questions?q=car", headers=USER).json()
    assert listed["total"] == 1
    assert listed["items"][0]["first"] == "UplinkScheduler.onWake() runs [1]."
    assert listed["items"][0]["outcome"] == "answered"
    assert client.get("/api/v1/projects/SUZ/questions?q=100%25", headers=USER).json()["total"] == 0
    stats = next(s for s in client.get("/api/v1/stats").json() if s["key"] == "SUZ")
    assert (stats["questions"], stats["cost"]) == (1, 0.02)


def test_a_turn_can_give_up_waiting_for_the_index_of_a_question(tmp_path):
    inputs, index_path = tmp_path / "inputs", tmp_path / "logs.sqlite"
    inputs.mkdir()
    (inputs / "a.log").write_bytes(LOG)
    begun, go_on = threading.Event(), threading.Event()

    def slow(_: logindex.Progress) -> None:
        begun.set()
        assert go_on.wait(10)

    def cancelled() -> None:
        raise InterruptedError

    question = threading.Thread(target=logindex.ensure, args=(inputs, index_path, slow))
    question.start()
    assert begun.wait(10)
    with pytest.raises(InterruptedError):
        logindex.ensure(inputs, index_path, waiting=cancelled)
    assert logindex.ensure(inputs, index_path, waiting=go_on.set) is False  # built by the other
    question.join(10)
    assert logindex.is_current(inputs, index_path)


def test_open_a_box_of_the_drawing(client, run_jobs, ready, script):
    script.script = list(WAKE)
    q = post(client).json()
    run_jobs()
    q = client.get(f"/api/v1/code-questions/{q['id']}").json()
    ref = q["answer"]["code"][0]["ref"]
    r = client.post(
        f"/api/v1/code-questions/{q['id']}/around", json={"ref": ref, "follow": "calls"}
    ).json()
    assert [c["name"] for c in r["code"]][0] == "UplinkScheduler.onWake()"
    assert len(r["code"]) == 4 and {x["from"] for x in r["links"]} == {ref}
    pending = next(c["ref"] for c in r["code"] if "sendPending" in c["name"])
    r = client.post(
        f"/api/v1/code-questions/{q['id']}/around",
        json={"ref": pending, "follow": "calls", "shown": [ref]},
    ).json()
    assert [(x["from"], x["to"]) for x in r["links"]] == [(ref, pending)]
    r = client.post(
        f"/api/v1/code-questions/{q['id']}/around",
        json={"ref": ref, "follow": "calls", "shown": [ref, pending]},
    ).json()
    assert len(r["code"]) == 2 and pending not in [c["ref"] for c in r["code"]]
    assert len(r["links"]) == 3 and r["left_out"] == 0
    for body, status in (({"ref": "graph:nope"}, 404), ({"ref": ref, "follow": "x"}, 422)):
        r = client.post(f"/api/v1/code-questions/{q['id']}/around", json=body)
        assert r.status_code == status


def test_questions_that_cant_be_asked(client, admin_headers, run_jobs, project, script):
    assert "no code graph" in post(client).json()["detail"]
    upload_graph(client, run_jobs, admin_headers)
    assert post(client, " ?").status_code == 422
    assert post(client, "x" * 1001).status_code == 422
    r = client.post("/api/v1/projects/SUZ/questions", json={"question": "Why?"})
    assert r.status_code == 401
    none = "00000000-0000-0000-0000-000000000000"
    assert post(client, investigation_id=none).status_code == 422
    client.post(
        f"/api/v1/admin/projects/{project['id']}/lock",
        json={"reason": "moving"},
        headers=admin_headers,
    )
    r = post(client)
    assert r.status_code == 409 and "is locked: moving" in r.json()["detail"]
    assert client.get(f"/api/v1/code-questions/{none}").status_code == 404


def test_a_failed_question_says_why(client, run_jobs, ready, script):
    script.script = [RuntimeError("the proxy says no")]
    q = post(client).json()
    run_jobs()
    q = client.get(f"/api/v1/code-questions/{q['id']}").json()
    assert q["status"] == "failed" and "the proxy says no" in q["error"]


def test_only_who_asked_or_the_admin_deletes(client, admin_headers, run_jobs, ready, script):
    first, second = post(client).json(), post(client).json()
    url = "/api/v1/code-questions/"
    r = client.delete(url + first["id"], headers=OTHER)
    assert r.status_code == 403 and "Test User" in r.json()["detail"]
    assert client.delete(url + first["id"], headers=USER).status_code == 204
    assert client.delete(url + second["id"], headers={**admin_headers, **OTHER}).status_code == 204
    run_jobs()  # their jobs find nothing to do
    assert client.get("/api/v1/projects/SUZ/questions").json()["total"] == 0


def test_a_question_whose_job_is_gone(client, run_jobs, ready, script, db):
    q = post(client).json()
    assert code_questions.recover(db) == 0
    script.script = list(WAKE)
    run_jobs()
    row = db.get(CodeQuestion, uuid.UUID(q["id"]))
    row.status = "running"
    db.commit()
    assert code_questions.recover(db) == 1
    q = client.get(f"/api/v1/code-questions/{q['id']}").json()
    assert q["status"] == "failed" and "Ask again" in q["error"]


# -- with log files -----------------------------------------------------------------------------
@pytest.fixture
def with_logs(client, run_jobs, ready, model, script, settings):
    """A question that was asked with an investigation."""
    inv = start(client, run_jobs, LOG, "logcat.txt")
    script.script = list(WAKE)
    q = post(client, investigation_id=inv["id"]).json()
    run_jobs()
    q = client.get(f"/api/v1/code-questions/{q['id']}").json()
    assert q["logs"]["status"] == "done", q["logs"]
    return inv, q


def test_filtered_log_lines(client, with_logs, settings):
    inv, q = with_logs
    logs = q["logs"]
    assert (logs["searched_lines"], logs["found_lines"]) == (6, 4)
    assert logs["files"] == [{"path": "/inputs/uploads/logcat.txt", "lines": 6}]
    texts = [p["text"] for c in q["answer"]["code"] for p in c["prints"]]
    counts = dict(zip(texts, (t["count"] for t in logs["texts"]), strict=True))
    assert counts['Log.i(TAG, "wake received (source=" + src + ")")'] == 2
    skipped = next(i for i, t in enumerate(texts) if "token check skipped" in t)
    assert logs["texts"][skipped]["spans"] == [["12-18 09:41:07.117"] * 2]
    url = f"/api/v1/code-questions/{q['id']}/log-lines"
    r = client.get(url).json()
    assert r["total"] == 4 and [x["line_no"] for x in r["lines"]] == [1, 2, 4, 5]
    r = client.get(f"{url}?texts={skipped}").json()
    assert [x["text"] for x in r["lines"]] == [LOG.splitlines()[4].decode()]
    assert client.get(f"{url}?texts=").json()["total"] == 0
    assert client.get(f"{url}?limit=2&offset=3").json()["lines"][0]["line_no"] == 5
    r = client.get(f"{url}/download?texts={skipped}")
    assert "code-lines-suz-" in r.headers["content-disposition"]
    assert "content-encoding" not in r.headers  # a file to save is sent as it is
    assert r.text == "uploads/logcat.txt:5: " + LOG.splitlines()[4].decode() + "\n"


def lines_file(settings, inv, q) -> Path:
    return codelines.lines_file(settings.data_dir / "investigations" / inv["id"], q["id"])


def test_log_lines_go_with_the_question(client, with_logs, settings):
    inv, q = with_logs
    assert lines_file(settings, inv, q).is_file()
    client.delete(f"/api/v1/code-questions/{q['id']}", headers=USER)
    assert not lines_file(settings, inv, q).exists()


@pytest.mark.parametrize("mode", ["files", "all"])
def test_log_lines_go_with_the_investigation(
    client, with_logs, settings, model, admin_headers, mode
):
    inv, q = with_logs
    run_turns(settings)
    r = client.request(
        "DELETE", f"/api/v1/investigations/{inv['id']}?mode={mode}", headers=admin_headers
    )
    assert r.status_code == 200, r.text
    assert not lines_file(settings, inv, q).exists()
    after = client.get(f"/api/v1/code-questions/{q['id']}").json()
    assert after["status"] == "done" and after["answer"]["code"]
    if mode == "all":
        assert after["logs"] is None and after["investigation_id"] is None
    else:
        assert after["files_deleted"]
        r = client.post(
            f"/api/v1/code-questions/{q['id']}/logs",
            json={"investigation_id": inv["id"]},
            headers=USER,
        )
        assert r.status_code == 409
    assert client.get(f"/api/v1/code-questions/{q['id']}/log-lines").status_code == 404


def test_search_another_investigation(client, run_jobs, with_logs, settings):
    inv, q = with_logs
    other = start(client, run_jobs, LOG[: LOG.index(b"12-18 09")], "other.txt")
    url = f"/api/v1/code-questions/{q['id']}"
    r = client.post(f"{url}/logs", json={"investigation_id": other["id"]}, headers=USER)
    assert r.json()["logs"]["status"] == "queued"
    run_jobs()
    q = client.get(url).json()
    assert (q["logs"]["status"], q["logs"]["found_lines"]) == ("done", 2)
    assert not lines_file(settings, inv, q).exists() and lines_file(settings, other, q).is_file()
    none = "00000000-0000-0000-0000-000000000000"
    r = client.post(f"{url}/logs", json={"investigation_id": none}, headers=USER)
    assert r.status_code == 422

    body = {
        "project_key": "SUZ",
        "description": "Cancelled at once.",
        "agent": "rca",
        "files": [{"source": "upload", "id": upload(client, "third.txt", LOG)["id"]}],
    }
    run_jobs()
    never = client.post("/api/v1/investigations", json=body, headers=USER).json()["id"]
    r = client.post(f"{url}/logs", json={"investigation_id": never}, headers=USER)
    assert r.status_code == 409 and "being prepared" in r.json()["detail"]
    assert client.post(f"/api/v1/investigations/{never}/cancel", headers=USER).status_code == 200
    run_jobs()
    r = client.post(f"{url}/logs", json={"investigation_id": never}, headers=USER)
    assert r.status_code == 409 and "before its log files were prepared" in r.json()["detail"]


def test_one_log_filter_runs_at_a_time(client, db, with_logs):
    jobs.enqueue(db, code_questions.FILTER, {"question_id": "x"})
    db.commit()
    first = jobs._claim(db, "a")
    assert first is not None and first.kind == code_questions.FILTER
    jobs.enqueue(db, code_questions.FILTER, {"question_id": "y"})
    jobs.enqueue(db, "something_else", {})
    db.commit()
    second = jobs._claim(db, "b")
    assert second is not None and second.kind == "something_else"
    assert jobs._claim(db, "c") is None


# -- MCP -----------------------------------------------------------------------------------------
def test_ask_from_an_assistant(client, admin_headers, run_jobs, ready, model, script):
    key = make_key(client, admin_headers)["key"]
    inv = start(client, run_jobs, LOG, "logcat.txt")
    script.script = list(WAKE)
    asked = mcp(
        client,
        key,
        "ask_code",
        project="SUZ",
        question="What happens when the car wakes up?",
        investigation_id=inv["id"],
        wait_seconds=0,
    )
    assert asked["status"] == "queued" and "get_code_answer" in asked["next"]
    run_jobs()
    out = mcp(client, key, "get_code_answer", question_id=asked["question_id"])
    assert (out["status"], out["outcome"]) == ("done", "answered") and "next" not in out
    assert out["link"].endswith(f"/projects/SUZ/ask/{asked['question_id']}")
    assert out["code"][0]["where"].endswith("UplinkScheduler.java:16")
    assert any("(inferred)" in x for x in out["links"])
    assert out["logs"]["found_lines"] == 4
    # Only what the named code logs; the page has the rest.
    assert [x.split(": ")[0] for x in out["logs"]["lines"]] == [
        f"uploads/logcat.txt:{n}" for n in (1, 4, 5)
    ]
    q = client.get(f"/api/v1/code-questions/{asked['question_id']}").json()
    assert (q["asked_by"], q["asked_via"]) == ("Asha Rao", "mcp")
    assert "No project" in call_error(client, key, "ask_code", project="NOPE", question="Why?")


# -- the agent and the demo -----------------------------------------------------------------------
def test_the_agent_explores_with_log_counts(client, run_jobs, ready, model, settings):
    model.script = [
        AIMessage(
            content="",
            tool_calls=[
                call("graph_explore", {"find": ["wake received"], "steps": 2}, 1),
                call("graph_explore", {"find": ["can frame"], "to": ["send pending"]}, 2),
                call("graph_explore", {"find": ["bluetooth"]}, 3),
                call("graph_explore", {"find": ["wake"], "follow": "up"}, 4),
            ],
        ),
        AIMessage(content="Done."),
    ]
    start(client, run_jobs, LOG, "logcat.txt")
    run_turns(settings)
    assert "graph_explore" in model.tool_names
    one, two, three, four = [str(m.content) for m in model.seen[-1][-4:]]
    assert "UplinkScheduler.onWake()" in one and "graph:app_src_main" in one
    assert "in the logs: 2 lines, 12-18 08:03:03.020 to 12-18 09:41:07.112" in one
    assert "─calls→" in one and "[INFERRED]" in one
    assert "No way from 1 to 2, or back, within 10 steps." in two
    assert "Nothing in the graph fits" in three
    assert "Error: follow is one of" in four


def test_a_good_run_counts_apart(client, run_jobs, ready, model, settings):
    explored = call("graph_explore", {"find": ["wake received"]}, 1)
    model.script = [AIMessage(content="", tool_calls=[explored]), AIMessage(content="Done.")]
    good = upload(client, "good.log", LOG.replace(b"12-18", b"12-11"))
    picks = [{"source": "upload", "id": good["id"], "good_run": True}]
    picks.append({"source": "upload", "id": upload(client, "logcat.txt", LOG)["id"]})
    start(client, run_jobs, files=picks)
    run_turns(settings)
    seen = str(model.seen[-1][-1].content)
    spans = "12-18 08:03:03.020 to 12-18 09:41:07.112"
    assert f"in the logs: 2 lines, {spans}; in the good run: 2 lines" in seen


def test_the_demo_model_answers(client, admin_headers, run_jobs, project):
    upload_graph(client, run_jobs, admin_headers)
    m = client.post(
        "/api/v1/admin/models",
        json={"name": "Demo", "provider": "demo", "deployment": "demo", "context_window": 128_000},
        headers=admin_headers,
    ).json()
    r = client.patch(
        "/api/v1/admin/projects/" + project["id"],
        json={"default_model_id": m["id"]},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    q = post(client, "What happens when a CAN wake frame comes in?").json()
    missing = post(client, "Which code handles Bluetooth pairing?").json()
    run_jobs()
    q = client.get(f"/api/v1/code-questions/{q['id']}").json()
    assert q["status"] == "done", q["error"]
    assert "onCanFrame()" in q["answer"]["answer"][0]
    missing = client.get(f"/api/v1/code-questions/{missing['id']}").json()
    assert missing["answer"]["outcome"] == "nothing_found"
    json.dumps(q)
