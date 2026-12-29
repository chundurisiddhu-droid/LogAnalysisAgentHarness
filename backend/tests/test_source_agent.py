"""The agent and the source code (docs/21): the two tools, what counts as evidence, the
implementation gap in the report, and what happens when a LUMINA Admin turns it off meanwhile."""

import json
import re
from pathlib import Path

import pytest
from agent_helpers import call, events, last_tool_message, run_turns, start, upload_graph
from conftest import USER
from langchain_core.messages import AIMessage
from source_helpers import JAVA, SAMPLE, SCHEDULER, TOKENS
from test_graph_agent import GLOG, REFRESH, RX
from test_graphs import build as build_graph
from test_reports import sections

from lumina.graphs.query import GraphIndex
from lumina.harness import code_tools, prompt
from lumina.harness.output import compose
from lumina.reports import checks, source
from lumina.source import build
from lumina.source.reading import NoPlace, SourceCode
from lumina.source.store import SourceStore

LOG = "/inputs/uploads/tcu.log"


def use(tool, **args) -> str:  # noqa: ANN001, ANN003
    return tool.invoke({"name": tool.name, "args": args, "id": "x", "type": "tool_call"}).content


class Reading:
    """The two tools on the sample code, without an investigation."""

    def __init__(self, tmp_path: Path, code: Path = SAMPLE, fits: bool = True) -> None:
        build_graph(tmp_path)
        copy = tmp_path / "copy.sqlite"
        build.make(code, tmp_path / "graph.sqlite", copy)
        self.out: frozenset[str] | None = frozenset()
        self.told: list[dict] = []
        self.graph = GraphIndex(tmp_path / "graph.sqlite")
        self.code = SourceCode(SourceStore(copy), self.graph, "v1", fits, lambda: self.out)
        self.tokens = 5_000
        self.tools()

    def tools(self) -> None:
        def fit(_id: str, body, title: str = "", **_) -> str:  # noqa: ANN001, ANN003
            return f"{title}\n{compose(body)}"

        made = code_tools.make_code_tools(
            self.code, fit, self.tokens, lambda _id, data: self.told.append(data)
        )
        self.by_name = {t.name: t for t in made}

    def read(self, where: str) -> str:
        return use(self.by_name["code_read"], where=where)

    def search(self, pattern: str, **more) -> str:  # noqa: ANN003
        return use(self.by_name["code_search"], pattern=pattern, **more)


@pytest.fixture
def reading(tmp_path) -> Reading:
    r = Reading(tmp_path)
    yield r
    r.code.close()
    r.graph.close()


# -- code_read -------------------------------------------------------------------------------
def test_it_reads_one_function(reading) -> None:
    text = reading.read(REFRESH)
    assert text.startswith("Source code of graph v1\n") and "NOT THE GRAPH" not in text
    assert "function TokenManager.refresh() · lines 9-" in text
    assert f"code:{TOKENS}:\n  9: " in text and "token refresh failed" in text
    first, last = map(int, re.search(r"lines (\d+)-(\d+) of", text).groups())
    # A line inside it leads to the same function, also from a log statement of the graph.
    assert reading.read(f"{TOKENS}:{last}").split("\n", 2)[2] == text.split("\n", 2)[2]
    assert reading.read(f"{REFRESH}:L13") == text
    assert reading.told[0] == {
        "what": "read",
        "path": TOKENS,
        "first": first,
        "last": last,
        "name": "TokenManager.refresh()",
        "node": REFRESH.removeprefix("graph:"),
    }
    assert reading.read(RX).count("code:native/can/can_gateway.c:") == 1


def test_it_reads_lines_and_whole_files(reading) -> None:
    text = reading.read(f"code:{TOKENS}:1-3")
    assert re.findall(r"^  (\d+): ", text, re.M) == ["1", "2", "3"] and "lines 1-3 of" in text
    assert "  1: package com.example.tcu.uplink;" in reading.read(TOKENS)
    assert reading.read("TokenManager.java:1-2").count("\n  ") == 2  # only one has that name
    assert "lines 1-" in reading.read(f"{TOKENS}:2")  # no function there: the lines around it
    reading.tokens = 330  # about 120 characters of code
    reading.tools()
    text = reading.read(TOKENS)
    shown = re.findall(r"^  (\d+): ", text, re.M)
    follow = re.search(r'lines (\d+)-(\d+) follow\. Read on with code_read\("(.*)"\)', text)
    assert int(follow[1]) == int(shown[-1]) + 1
    again = reading.read(follow[3])
    assert re.search(r"^  (\d+): ", again, re.M)[1] == follow[1]


@pytest.mark.parametrize(
    ("where", "says"),
    [
        ("graph:nope", "no node"),
        ("uplink/Nope.java:3", "There is no file"),
        (f"wrong/{TOKENS}", f"Files with that name: {TOKENS}"),
        (JAVA + "uplink", "is a folder"),
        (f"{TOKENS}:999", "so there is no line 999"),
        (f"{TOKENS}:9-3", "the first line comes first"),
        ("../../etc/passwd", "There is no file"),
        ("/etc/passwd", "There is no file"),
    ],
)
def test_places_that_are_not_there(reading, where: str, says: str) -> None:
    text = reading.read(where)
    assert text.startswith("Error: ") and says in text and not reading.told


def test_folders_that_stay_out_and_the_switch(reading) -> None:
    reading.out = frozenset({"native/"})
    assert "keeps the folder" in reading.read("native/can/can_gateway.c")
    assert "keeps the folder" in reading.read(RX)
    assert "in 0 files, 3 files searched" in reading.search("rx id")
    assert "no folder or file" in reading.search("x", folder="native/")
    reading.out = None
    for text in (reading.read(TOKENS), reading.search("token")):
        assert text.startswith("Error: a LUMINA Admin has turned the source code off")


# -- code_search -----------------------------------------------------------------------------
def test_search(reading) -> None:
    text = reading.search(r"Log\.[ew]\(", folder=JAVA)
    assert f"in {JAVA}: " in text and "3 files searched" in text
    assert f"code:{TOKENS}:\n  " in text and "In these functions:" in text
    assert f"  {REFRESH} · function TokenManager.refresh() · line 13" in text
    assert reading.told[-1]["what"] == "searched" and reading.told[-1]["inside"] == JAVA
    text = reading.search("refresh(")
    assert "Searched as plain text, not as a regular expression" in text
    text = reading.search("Log", limit=2)
    assert "NOT ALL HITS: the first 2 are listed" in text and "Lines in: app/ " in text
    text = reading.search("nothing has this")
    assert "0 lines in 0 files" in text and "That proves nothing" in text
    assert reading.search("rx", folder="native/can/log.h").count("1 file searched") == 1
    assert reading.search(" ") == "Error: give a pattern."


def test_a_pattern_that_never_ends(tmp_path) -> None:
    code = tmp_path / "code"
    code.mkdir()
    (code / "long.c").write_text("x" * 4000 + "!\n" + "int " * 4000 + "\n")
    r = Reading(tmp_path, code, fits=False)
    text = r.search(r"(\w+\s*)*\($|(x+x+)+y")
    assert text.startswith("Error: this pattern tries far too many ways") or "0 lines" in text


# -- source code that is not the graph's -------------------------------------------------------
def test_code_of_another_commit(tmp_path) -> None:
    import shutil

    code = tmp_path / "code"
    shutil.copytree(SAMPLE, code)
    file = code / TOKENS
    file.write_text("//\n" * 5 + file.read_text())
    r = Reading(tmp_path, code, fits=False)
    text = r.read(REFRESH)
    assert "NOT THE GRAPH'S CODE" in text and "nothing is ruled out with it" in text
    assert "The graph has it at line 9; here it is at line 14." in text
    assert "token refresh failed" in text
    file.write_text("class TokenManager {}\n")
    r = Reading(tmp_path, code, fits=False)
    assert "nor near it" in r.read(REFRESH)
    # A cause isn't ruled out by it, and a log line still can.
    reader = checks.EvidenceReader(tmp_path, r.graph, "v1", code=r.code)
    other = {
        "id": "A1",
        "hypothesis": "The number is wrong.",
        "label": "ruled_out",
        "evidence_against": [{"text": "The code checks it.", "refs": [f"code:{SCHEDULER}:3"]}],
    }
    _, problems = checks.check_section("alternatives", [other], reader)
    assert len(problems) == 1 and "of another commit than the graph" in problems[0]
    r.code.fits = True
    assert checks.check_section("alternatives", [other], reader)[1] == []


# -- what counts as evidence -------------------------------------------------------------------
@pytest.fixture
def reader(reading, tmp_path) -> checks.EvidenceReader:
    (tmp_path / "inputs").mkdir()
    (tmp_path / "inputs" / "a.log").write_text("one\ntwo\n")
    return checks.EvidenceReader(tmp_path, reading.graph, "v1", code=reading.code)


def test_cited_code(reader, reading) -> None:
    problem, shown = reader.check(f"code:{TOKENS}:13")
    assert problem is None and shown["kind"] == "source" and shown["function"].endswith("refresh()")
    assert (shown["start"], shown["first"], shown["last"]) == (10, 13, 13)
    assert len(shown["lines"]) == 7 and "token refresh failed" in shown["lines"][3]
    for ref, says in (
        (f"code:{TOKENS}:999", "has only"),
        (f"code:{TOKENS}:9-3", "range is wrong"),
        (f"code:{TOKENS}", "cite code as"),
        ("code:nope.c:1", "no such file"),
        ("code:TokenManager.java:1", "no such file"),
    ):
        problem, shown = reader.check(ref)
        assert shown is None and says in problem, ref
    reading.out = None
    assert "turned the source code off" in reader.check(f"code:{TOKENS}:13")[0]
    none = checks.EvidenceReader(reader.root, reading.graph, no_code="nobody gave it")
    assert none.check(f"code:{TOKENS}:13")[0].endswith("nobody gave it")
    with pytest.raises(NoPlace):
        reading.code.cited("nope.c", 1, 2, 1)


def root_cause(label: str, *refs: str) -> dict:
    return {
        "statement": "The token is never renewed.",
        "label": label,
        "evidence_for": [{"text": "See there.", "refs": list(refs)}],
        "how_to_confirm": "Look for the line in a log.",
    }


def test_code_alone_confirms_no_cause(reader) -> None:
    code, line = f"code:{TOKENS}:13", "/inputs/a.log:1"
    for refs in ([code], [code, REFRESH], [f"{REFRESH}:L13"]):
        _, problems = checks.check_section("root_cause", root_cause("confirmed", *refs), reader)
        assert len(problems) == 1 and "not what happened" in problems[0], refs
        assert checks.check_section("root_cause", root_cause("hypothesis", *refs), reader)[1] == []
    for more in (line, "engineer: Kim saw it on the bench"):
        cause = root_cause("confirmed", code, more)
        assert checks.check_section("root_cause", cause, reader)[1] == []


def gap(**changes) -> dict:  # noqa: ANN003
    return {
        "id": "G1",
        "statement": "A failed renewal is only printed.",
        "should": {"text": "Try again, or tell the caller."},
        "does": {"text": "It prints the number and goes on.", "refs": [f"code:{TOKENS}:13"]},
        "happened": {"answer": "yes", "refs": [f"{LOG}:42"]},
        **changes,
    }


def test_the_rules_of_a_gap(reader) -> None:
    def problems(**changes) -> list[str]:  # noqa: ANN003
        return checks.check_section("implementation_gap", [gap(**changes)], reader)[1]

    line = "/inputs/a.log:1"
    assert problems(happened={"answer": "yes", "refs": [line]}) == []
    assert problems(happened={"answer": "not_known", "text": "No log covers it."}) == []
    assert "yes needs a line of a log" in problems(happened={"answer": "yes"})[0]
    only_code = {"answer": "yes", "refs": [f"code:{TOKENS}:13"]}
    assert "yes needs a line of a log" in problems(happened=only_code)[0]
    unknown = {"answer": "not_known"}
    does = {"text": "It goes on.", "refs": [REFRESH]}
    assert "cite the lines of the source code" in problems(does=does, happened=unknown)[0]
    assert "unknown field" in problems(label="confirmed", happened=unknown)[0]
    twice = [gap(happened=unknown), gap(happened=unknown)]
    assert "the ids repeat" in checks.check_section("implementation_gap", twice, reader)[1][0]


def test_places_that_touch_are_one_block(reader) -> None:
    refs = [f"code:{TOKENS}:{n}" for n in ("11", "13-14", "5")]
    excerpts = {r: reader.check(r)[1] for r in refs}
    (block,) = source.blocks(refs, excerpts)
    assert [ln["no"] for ln in block["lines"] if ln["cited"]] == [5, 11, 13, 14]
    assert [ln["no"] for ln in block["lines"]] == list(range(2, 17))
    assert len(source.blocks([*refs, f"code:{SCHEDULER}:3"], excerpts)) == 1


def test_the_agent_is_told_how(reading) -> None:
    record = {"commit": "7c1e0d2" + "0" * 33, "software": "24.50.1", "fits": True, "lines": 3_200}
    text = prompt.system_prompt("flow", True, "v12", source=record, no_source="")
    assert "# The source code" in text and "- implementation_gap (optional)" in text
    assert "(commit 7c1e0d200000, software 24.50.1), 3,200 lines" in text
    assert "the one of this code (24.50.1)" in text and "- code_read and code_search:" not in text
    other = prompt.system_prompt("flow", True, "v12", source={**record, "fits": False})
    assert "rule nothing out with it" in other and "the one of this code" not in other
    none = prompt.system_prompt("flow", True, "v12", no_source="A LUMINA Admin decided that")
    assert "- code_read and code_search: a LUMINA Admin decided that" in none
    assert "implementation_gap" not in none and "# The source code" not in none


# -- a whole turn ------------------------------------------------------------------------------
def report(**more) -> dict:  # noqa: ANN003
    text = json.dumps(sections()).replace("tcu_main.log:303-306", "tcu.log:42-43")
    text = text.replace("tcu_main.log:303", "tcu.log:42").replace("tcu_main.log", "tcu.log")
    return {**json.loads(text), **more}


def filled(content: dict) -> list[AIMessage]:
    calls = [
        call("report_fill_section", {"section": k, "content": v}, 100 + i)
        for i, (k, v) in enumerate(content.items())
    ]
    return [
        AIMessage(content="", tool_calls=calls),
        AIMessage(content="", tool_calls=[call("submit_report", {}, 200)]),
        AIMessage(content="Report made."),
    ]


def test_an_investigation_with_source_code(
    client, admin_headers, project, run_jobs, code, model, settings
) -> None:
    upload_graph(client, run_jobs, admin_headers)
    code.on()
    inv = start(client, run_jobs, data=GLOG, name="tcu.log")
    involved = {"items": [{"ref": f"code:{TOKENS}:13", "role": "prints it", "why": "The 401."}]}
    line = "E TOKEN   : token refresh failed: http 401"
    model.script = [
        AIMessage(content="", tool_calls=[call("graph_locate", {"text": line})]),
        AIMessage(
            content="",
            tool_calls=[
                call("graph_neighbors", {"ref": REFRESH, "direction": "in"}, 1),
                call("code_read", {"where": REFRESH}, 2),
            ],
        ),
        AIMessage(
            content="",
            tool_calls=[call("code_search", {"pattern": "refresh\\(", "folder": JAVA}, 3)],
        ),
        *filled(report(implementation_gap=[gap()], code_involved=involved)),
    ]
    run_turns(settings)
    system = str(model.seen[0][0].content)
    assert "# The source code" in system and "code_read" in model.tool_names
    evts = events(client, inv["id"])
    told = [e["data"] for e in evts if e["kind"] == "code"]
    told[1:3] = sorted(told[1:3], key=lambda t: t["what"])  # two calls at once: either ends first
    assert [t["what"] for t in told] == ["located", "followed", "read", "searched"]
    assert told[0]["text"] == line and told[0]["places"][0]["name"] == "TokenManager.refresh()"
    assert told[2]["n"] and told[2]["node"] in told[0]["ids"]
    (given,) = [e["data"] for e in evts if e["kind"] == "source"]
    assert given["fits"] and given["lines"] == 83 and given["graph"] == 1

    page = f"/api/v1/investigations/{inv['id']}/reports/1/html"
    r = client.get(page, headers=USER)
    assert r.status_code == 200, last_tool_message(model.seen[-1])
    html = r.text
    assert "Implementation gap</h2>" in html and "The code shows it." in html
    assert "<b>Did it happen here?</b> Yes." in html and "Code graph v1 with source code" in html
    assert '<div class="src-l on"><i>13</i>' in html and "The report keeps the cited lines" in html
    assert html.index("Root cause</h2>") < html.index("Implementation gap</h2>")
    assert html.index("Implementation gap</h2>") < html.index("Findings</h2>")

    # Turned off: the next turn has nothing to read, and a new version can't cite the code.
    code.post("off", {"delete_copies": True})
    said = {"text": "And now?"}
    r = client.post(f"/api/v1/investigations/{inv['id']}/messages", json=said, headers=USER)
    assert r.status_code < 300, r.text
    model.seen.clear()
    model.script = [
        AIMessage(content="", tool_calls=[call("submit_report", {}, 1)]),
        AIMessage(content="I can't read it any more."),
    ]
    run_turns(settings)
    human = str(model.seen[0][-1].content)
    assert "code_read and code_search have nothing to read any more" in human
    assert "decided that the agent gets only the code graph" in last_tool_message(model.seen[1])
    assert "code_read" not in model.tool_names  # an older agent has only what it can use
    assert client.get(page, headers=USER).text == html


def test_turned_off_while_the_agent_works(
    client, admin_headers, project, run_jobs, code, model, settings
) -> None:
    upload_graph(client, run_jobs, admin_headers)
    code.on()
    start(client, run_jobs, data=GLOG, name="tcu.log")
    read = [call("code_read", {"where": TOKENS})]

    def off(messages) -> AIMessage:  # noqa: ANN001
        assert "token refresh failed" in last_tool_message(messages)
        assert code.post("off", {"delete_copies": True}).status_code == 200
        return AIMessage(content="", tool_calls=[call("code_read", {"where": TOKENS}, 1)])

    model.script = [AIMessage(content="", tool_calls=read), off, AIMessage(content="Done.")]
    run_turns(settings)
    assert "turned the source code off" in last_tool_message(model.seen[-1])


def test_the_tree_needs_more_than_code(reader) -> None:
    from lumina.harness.fta_tools import make_fta_tools

    main, _ = make_fta_tools(reader.root, reader, turn_number=1, on_change=lambda t: None)
    tools = {t.name: t for t in main}
    use(tools["fault_tree_add_event"], title="The uplink stays down", kind="top")
    added = use(
        tools["fault_tree_add_event"], parent="E1", title="The token is not renewed", kind="basic"
    )
    assert "E2" in added
    label = {"event": "E2", "label": "confirmed", "source": "code", "reasoning": "It says so."}
    text = use(tools["fault_tree_set_status"], **label, refs=[f"code:{TOKENS}:13"])
    assert text.startswith("Error") and "belongs in implementation_gap" in text
    text = use(tools["fault_tree_set_status"], **label, refs=["/inputs/a.log:1"])
    assert text.startswith("E2 is Confirmed")
    out = {**label, "label": "ruled_out", "refs": [f"code:{TOKENS}:13"]}
    assert use(tools["fault_tree_set_status"], **out).startswith("E2 is Ruled out")
    reader.code.fits = False
    assert "of another commit" in use(tools["fault_tree_set_status"], **out)


def test_the_demo_model_reads_code(
    client, admin_headers, project, run_jobs, code, settings
) -> None:
    demo = client.post(
        "/api/v1/admin/models",
        json={"name": "Demo", "deployment": "demo", "context_window": 200_000, "provider": "demo"},
        headers=admin_headers,
    ).json()
    upload_graph(client, run_jobs, admin_headers)
    code.on()
    inv = start(client, run_jobs, data=GLOG, name="tcu.log", agent="flow", model_id=demo["id"])
    run_turns(settings)
    told = [e["data"] for e in events(client, inv["id"]) if e["kind"] == "code"]
    assert {t["what"] for t in told} >= {"located", "followed", "read", "searched"}
