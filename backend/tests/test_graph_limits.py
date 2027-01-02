"""The graph tools when they don't show, or didn't look at, everything: they say so, because the
agent must not take a missing edge or path for a proof. The graph is made up."""

from typing import Any

import pytest
from test_graph_explore import fn, make_graph

from lumina.graphs import explore, query
from lumina.graphs.query import neighbours_bfs
from lumina.harness.graph_tools import make_graph_tools
from lumina.harness.output import compose


def ask(graph: query.GraphIndex, tool: str, **args: Any) -> str:
    """What the agent gets from one call."""

    def whole(_call_id: str, body: Any, title: str = "", **_: Any) -> str:
        return "\n".join(x for x in (title, body if isinstance(body, str) else compose(body)) if x)

    tools = {t.name: t for t in make_graph_tools(graph, whole, "v1")}
    call = {"name": tool, "args": args, "id": "c1", "type": "tool_call"}
    return str(tools[tool].invoke(call).content)


@pytest.fixture
def hub(tmp_path):
    """log() calls 300 functions, and 3 call it; one() calls the first of the 300."""
    callees = [f"callee{i}" for i in range(300)]
    callers = [f"caller{i}" for i in range(3)]
    return make_graph(
        tmp_path,
        [fn(x, x) for x in ["log", "one", *callees, *callers]],
        [("log", "calls", x) for x in callees]
        + [(x, "calls", "log") for x in callers]
        + [("one", "calls", "callee0")],
    )


# -- graph_neighbors ---------------------------------------------------------------------------
def test_many_callees_leave_room_for_the_callers(hub):
    text = ask(hub, "graph_neighbors", ref="log")
    assert "NOT ALL EDGES: 47 of 300 outgoing and 3 of 3 incoming edges are listed." in text
    assert "a higher limit (at most 200), one direction or fewer relations" in text
    assert "A node that isn't listed can still be connected." in text
    assert all(f" caller{i}() · " in text for i in range(3))
    assert text.count("─calls→") == 47 and text.count("←calls─") == 3


def test_what_can_still_be_done_when_the_list_was_cut(hub):
    text = ask(hub, "graph_neighbors", ref="log", direction="out", limit=5000)
    assert "NOT ALL EDGES: 200 of 300 outgoing edges are listed." in text
    assert "To see others: one direction or fewer relations." in text


def test_nothing_is_said_when_all_edges_are_there(hub):
    for args in (
        {"direction": "in"},
        {"direction": "in", "limit": 3},
        {"direction": "in", "depth": 2},
    ):
        text = ask(hub, "graph_neighbors", ref="log", **args)
        assert "NOT ALL" not in text and "not complete" not in text, args
        assert text.count("←calls─") == 3


def test_the_second_step_says_that_it_is_not_complete(hub):
    text = ask(hub, "graph_neighbors", ref="callee0", depth=2)
    assert "NOT ALL EDGES" not in text and "Step 2 is not complete." in text
    assert text.count("←calls─") == 2  # both callers of callee0 itself


@pytest.mark.parametrize(
    ("out", "into", "limit", "shares"),
    [
        (10, 10, 50, (10, 10)),
        (300, 3, 50, (47, 3)),
        (3, 300, 50, (3, 47)),
        (300, 300, 50, (25, 25)),
        (300, 300, 51, (26, 25)),
        (5, 5, 1, (1, 0)),
        (0, 5, 1, (0, 1)),
        (5, 5, 0, (0, 0)),
    ],
)
def test_both_directions_share_the_limit(out, into, limit, shares):
    assert query._shares(out, into, limit) == shares


def test_counts_follow_direction_and_relations(hub):
    log = hub.node("log")
    assert hub.count_edges(log) == (300, 3)
    assert hub.count_edges(log, "in") == (0, 3)
    assert hub.count_edges(log, "both", ["imports"]) == (0, 0)
    found = neighbours_bfs(hub, log, "in", ["calls"], 1, 2)
    assert (found.out, found.into, found.cut) == ((0, 0), (2, 3), True)


# -- graph_path --------------------------------------------------------------------------------
@pytest.fixture
def wide(tmp_path):
    """a() leads to 30 functions, and 30 lead to b(). The way is a → x0 → link → y0 → b."""
    xs, ys = [f"x{i}" for i in range(30)], [f"y{i}" for i in range(30)]
    return make_graph(
        tmp_path,
        [fn(x, x) for x in ["a", "b", "link", "alone", "small", "a0", *xs, *ys]],
        [("a", "calls", x) for x in xs]
        + [(y, "calls", "b") for y in ys]
        + [("x0", "calls", "link"), ("link", "calls", "y0")]
        + [("y0", "calls", "small"), ("a0", "calls", "a")],
    )


def test_a_search_that_stopped_is_not_a_missing_path(wide, monkeypatch):
    assert len(wide.path(wide.node("a"), wide.node("b"))) == 4
    monkeypatch.setattr(query, "MAX_FRONTIER", 20)
    with pytest.raises(query.PathTooWide):
        wide.path(wide.node("a"), wide.node("b"))
    text = ask(wide, "graph_path", from_ref="a", to_ref="b")
    assert text.startswith("NOT KNOWN if there is a path from ")
    assert "doesn't show that they aren't connected" in text and "No path" not in text


def test_one_wide_side_does_not_stop_the_search(wide, monkeypatch):
    """The search goes on from the side with fewer nodes; it used to give up here."""
    monkeypatch.setattr(query, "MAX_FRONTIER", 20)
    path = wide.path(wide.node("a"), wide.node("small"))
    assert [e.dst.id for e in path] == ["x0", "link", "y0", "small"]
    assert wide.path(wide.node("a"), wide.node("alone")) is None  # nothing leads there: known


def test_no_path_names_the_steps_that_were_looked_at(wide):
    text = ask(wide, "graph_path", from_ref="b", to_ref="a", max_steps=50)
    assert text.startswith("No directed path from ") and "within 10 steps" in text


# -- graph_node and graph_explore --------------------------------------------------------------
def test_a_node_with_many_log_statements_says_that_there_are_more(tmp_path):
    def graph(name: str, n: int) -> query.GraphIndex:
        (tmp_path / name).mkdir()
        logs = [
            {"id": f"l{i}", "label": f'Log.i("step {i}")', "file_type": "log"} for i in range(n)
        ]
        return make_graph(
            tmp_path / name,
            [fn("run", "run"), *logs],
            [("run", query.LOG_RELATION, x["id"], i + 1) for i, x in enumerate(logs)],
        )

    assert "Log statements (60; cite one as" in ask(graph("a", 60), "graph_node", ref="run")
    text = ask(graph("b", 61), "graph_node", ref="run")
    assert "Log statements (the first 60, there are more; cite one as" in text
    assert text.count("step ") == 60


def test_explore_does_not_call_a_stopped_search_no_way(wide, monkeypatch):
    assert not explore.explore(wide, ["alone"], to=["small"]).ways[0].stopped
    monkeypatch.setattr(explore, "MAX_REACHED", 2)
    way = explore.explore(wide, ["a0"], to=["small"]).ways[0]
    assert way.stopped and not way.steps
    text = ask(wide, "graph_explore", find=["a0"], to=["small"])
    assert "NOT KNOWN if there is a way from " in text and "No way" not in text


def test_explore_does_not_say_only_when_the_other_direction_was_not_finished(tmp_path, monkeypatch):
    """start() calls 30 functions that go on; target() calls start()."""
    many = [f"many{i}" for i in range(30)]
    graph = make_graph(
        tmp_path,
        [fn(x, x) for x in ["start", "target", *many]],
        [("start", "calls", x) for x in many] + [("target", "calls", "start")],
    )
    text = ask(graph, "graph_explore", find=["start"], to=["target"])
    assert "Way (only this way round): " in text
    monkeypatch.setattr(explore, "MAX_REACHED", 2)
    text = ask(graph, "graph_explore", find=["start"], to=["target"])
    assert "Way (this way round; the search for the other one stopped" in text


# -- graph_search and graph_locate --------------------------------------------------------------
def test_a_search_finds_the_exact_name_and_the_kind_among_thousands(tmp_path):
    many = [fn(f"get{i}", f"get value {i}") for i in range(2500)]
    graph = make_graph(
        tmp_path,
        [*many, fn("exact", "get"), {"id": "V", "label": "ValueStore", "source_file": "v.java"}],
        [],
    )
    assert graph.search("get", limit=1)[0].id == "exact"
    kinds = {n.kind for n in graph.search("value", limit=3000)}
    for kind in kinds:
        assert graph.search("value", kind, 1), kind


def test_a_frame_means_the_file_whose_folders_fit(tmp_path):
    def at(node: str, file: str) -> dict:
        return fn(node, "run") | {"source_file": file, "source_location": "L5"}

    graph = make_graph(
        tmp_path,
        [
            at("a", "audio/src/com/demo/audio/Task.java"),
            at("b", "radio/src/com/demo/radio/Task.java"),
            at("c", "native/radio/task.c"),
        ],
        [],
    )
    (frame,) = graph.locate("\tat com.demo.radio.Task.run(Task.java:9)").frames
    assert (frame[1].id, frame[2]) == ("b", "")
    (frame,) = graph.locate("\tat com.demo.radio.Task$Job.run(Task.java:9)").frames
    assert (frame[1].id, frame[2]) == ("b", "")
    (frame,) = graph.locate("\tat org.other.Task.run(Task.java:9)").frames
    assert frame[1] is not None and frame[2] == "2 files are named Task.java"
    # The folder of the build machine is not in the graph.
    (frame,) = graph.locate("#01 pc 0001 /home/build/ws/native/radio/task.c:9").frames
    assert frame[1].id == "c"
    (frame,) = graph.locate("#01 pc 0001 /home/build/ws/other/task.c:9").frames
    assert frame[1] is None
