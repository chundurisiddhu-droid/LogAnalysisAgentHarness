"""The agent's graph_explore: finding and following code, and counting the log lines that the
code can have printed. The model is scripted, the graph and the logs are made up."""

import threading
from pathlib import Path
from typing import Any

import pytest
from agent_helpers import (
    call,
    run_turns,
    start,
    upload,
    upload_graph,
)
from langchain_core.messages import AIMessage

from lumina.graphs import explore, index, logcalls
from lumina.graphs.query import GraphIndex
from lumina.harness import codelines, logindex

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
    counted = codelines.count(logs, STATEMENTS)
    assert [c.count for c in counted] == [1, 2, None, 3, 0]
    # A log of a run that worked says nothing about the failure, so its lines count apart.
    apart = codelines.count(logs, STATEMENTS, ["/inputs/a.log"])
    assert [(c.count, c.good) for c in apart] == [(0, 1), (1, 1), (None, 0), (3, 0), (0, 0)]
    assert counted[3].spans == [("12-18 09:00:02.000",) * 2, ("1.500s", "0.500s")]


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


def test_a_turn_can_give_up_waiting_for_an_index_being_built(tmp_path):
    inputs, index_path = tmp_path / "inputs", tmp_path / "logs.sqlite"
    inputs.mkdir()
    (inputs / "a.log").write_bytes(LOG)
    begun, go_on = threading.Event(), threading.Event()

    def slow(_: logindex.Progress) -> None:
        begun.set()
        assert go_on.wait(10)

    def cancelled() -> None:
        raise InterruptedError

    first = threading.Thread(target=logindex.ensure, args=(inputs, index_path, slow))
    first.start()
    assert begun.wait(10)
    with pytest.raises(InterruptedError):
        logindex.ensure(inputs, index_path, waiting=cancelled)
    assert logindex.ensure(inputs, index_path, waiting=go_on.set) is False  # built by the other
    first.join(10)
    assert logindex.is_current(inputs, index_path)


# -- the agent -----------------------------------------------------------------------------------
@pytest.fixture
def ready(client, admin_headers, run_jobs, project):
    upload_graph(client, run_jobs, admin_headers)
    return project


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
