"""The one flow: which stages LUMINA picks from the inputs, what the agent is told in them, the
expected log lines of a path, the report, and the demo model running it. A project gets an older
agent only when its admin lets people pick one."""

import re
from pathlib import Path

import pytest
from agent_helpers import LOG, events, run_turns, start, upload_graph
from conftest import USER
from langchain_core.messages import AIMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from test_added_files import pick, say
from test_fta import _demo_project, _finish_first_turn, run
from test_fta_only import LOG_TOOLS, start_without_logs
from test_good_run import begin
from test_graphs import ON_WAKE, build
from test_mcp import call as mcp
from test_mcp import make_key

from lumina import builtin, migrate
from lumina.db import get_engine
from lumina.fta import tree as ft
from lumina.harness import fta_tools, good_run, logindex, prompt, runner
from lumina.harness.agent_setup import GRAPH_TOOLS
from lumina.harness.path_lines import PathLines, told
from lumina.harness.tools import NO_GRAPH, NO_LOGS
from lumina.reports import render, sample, template
from lumina.reports.checks import EvidenceReader
from lumina.services import flow

API = "/api/v1/investigations"
ALL = ["path", "good_run", "logs", "divergence", "report"]


@pytest.fixture
def one_flow(client, admin_headers):
    """The project as a new one is: nobody picks an agent."""

    def switch(project: dict, on: bool = False) -> dict:
        r = client.patch(
            f"/api/v1/admin/projects/{project['id']}",
            json={"agent_choice": on},
            headers=admin_headers,
        )
        assert r.status_code == 200, r.text
        return r.json()

    return switch


def runs(inv: dict) -> list[str]:
    return [s["id"] for s in inv["stages"] if s["runs"]]


def system_of(model) -> str:
    content = model.seen[-1][0].content
    return content if isinstance(content, str) else "".join(b.get("text", "") for b in content)


# -- the stages ----------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("has", "ids"),
    [
        (flow.Inputs(), ["path", "report"]),
        (flow.Inputs(graph=True), ["path", "report"]),
        (flow.Inputs(good_run=True), ["path", "good_run", "report"]),
        (flow.Inputs(failure=True), ["path", "logs", "divergence", "report"]),
        (flow.Inputs(graph=True, good_run=True, failure=True), ALL),
    ],
)
def test_the_inputs_decide_the_stages(has, ids):
    listed = flow.stages(has)
    assert [s.id for s in listed] == ALL and [s.number for s in listed] == [1, 2, 3, 4, 5]
    assert [s.id for s in listed if s.runs] == ids
    assert all(s.note for s in listed if not s.runs)  # it always says why
    assert ("no code graph" in listed[0].note) == (not has.graph)


def test_nobody_picks_an_agent(client, project, one_flow, run_jobs):
    assert one_flow(project)["agent_choice"] is False
    # An agent that is named, as older scripts and MCP clients do, has no effect.
    inv = start(client, run_jobs, agent="rca")
    assert inv["agent"] == "flow" and runs(inv) == ["path", "logs", "divergence", "report"]
    assert inv["stages"][1]["note"] == flow.NO_GOOD_RUN
    again = client.post(f"{API}/{inv['id']}/runs", json={"agent": "rca"}, headers=USER)
    assert again.status_code == 201 and again.json()["agent"] == "flow"
    # The admin lets people pick one, to compare. Without a choice it stays the one flow.
    one_flow(project, True)
    older = start(client, run_jobs, agent="rca")
    assert older["agent"] == "rca" and older["stages"] == []
    assert start(client, run_jobs, agent=None)["agent"] == "flow"


def test_it_starts_with_whatever_there_is(client, project, one_flow, run_jobs, model, settings):
    one_flow(project)
    nothing = start_without_logs(client, run_jobs, agent=None)
    assert nothing["agent"] == "flow" and runs(nothing) == ["path", "report"]
    model.script = [AIMessage(content="Nothing yet.")]
    run_turns(settings)
    text = system_of(model)
    assert "3. Check the logs against the path (left out). There is no log of the failure." in text
    assert "# There are no logs" in text and "Template lumina-flow-no-logs v2" in text
    assert "Stage 1, expected path" in text and "Stage 3, check" not in text

    good = begin(client, run_jobs, ("good.log", LOG, True), agent=None)
    assert good["code"] == 201, good
    assert runs(good) == ["path", "good_run", "report"]
    model.script = [AIMessage(content="Nothing yet.")]
    run_turns(settings)
    text = system_of(model)
    assert "# There is no log of the failure" in text and "Stage 2, check the path" in text
    assert "Template lumina-flow-no-logs v2" in text and "Stage 4, find" not in text


def _missing(text: str) -> list[str]:
    return re.findall(r"Not available in this run: (.+?)\.", text)


@pytest.mark.parametrize("graph", [False, True])
def test_it_has_the_same_tools_every_time(
    client, admin_headers, project, one_flow, run_jobs, model, settings, monkeypatch, graph
):
    """Whatever the files are, the agent has the same tools, skills and sub-agents, word for word.
    A tool that has nothing to read says why."""
    built: list[dict] = []
    make = runner.create_deep_agent
    monkeypatch.setattr(runner, "create_deep_agent", lambda **k: built.append(k) or make(**k))
    one_flow(project)
    if graph:
        upload_graph(client, run_jobs, admin_headers)
    bad, good = ("bad.log", LOG, False), ("good.log", LOG, True)
    for files in ([], [good], [bad], [bad, good]):
        if files:
            assert begin(client, run_jobs, *files, agent=None)["code"] == 201
        else:
            start_without_logs(client, run_jobs, agent=None)
        model.script = [AIMessage(content="Nothing yet.")]
        run_turns(settings)
    assert len(built) == 4

    def given(k: dict) -> dict:
        return {
            "main": [convert_to_openai_tool(t) for t in k["tools"]],
            "skills": [ln for ln in k["system_prompt"].splitlines() if "/SKILL.md" in ln],
            **{
                s["name"]: (s["description"], [convert_to_openai_tool(t) for t in s["tools"]])
                for s in k["subagents"]
            },
        }

    nothing, only_good, only_bad, both = built
    everything = given(both)
    assert given(nothing) == given(only_good) == given(only_bad) == everything
    names = {t.name for t in both["tools"]}
    assert names >= {*LOG_TOOLS, *GRAPH_TOOLS, "compare_runs", "compare_findings", "skip_good_run"}
    assert set(everything) == {"main", "skills", "scope", "branch-checker", "reviewer"}
    # Only an admin's switch takes one away: Python is off here.
    missing = {m for k in built for s in k["subagents"] for m in _missing(s["system_prompt"])}
    assert missing == {"run_python"}

    def says(k: dict, name: str, **args) -> str:
        return run(next(t for t in k["tools"] if t.name == name), args)

    # A sub-agent is told which of its tools have nothing to read.
    def checker(k: dict) -> str:
        text = next(s for s in k["subagents"] if s["name"] == "branch-checker")["system_prompt"]
        return text.partition("# Your tools\n")[2].partition("\n\n")[0]

    assert "so compare_runs has nothing" not in checker(both)
    assert "There is no good run, so compare_runs has nothing" in checker(only_bad)
    assert "There is no log of the failure, so compare_runs has nothing" in checker(only_good)
    assert "no log files, so the log tools" in checker(nothing)
    assert "There is no good run, so compare_runs has nothing" in checker(nothing)

    two = {"good": "/inputs/good.log:1", "problem": "/inputs/bad.log:1"}
    assert says(nothing, "log_search", pattern="401") == f"Error: {NO_LOGS}"
    assert says(nothing, "compare_runs", **two) == f"Error: {good_run.NO_GOOD_RUN}"
    assert says(only_bad, "compare_runs", **two) == f"Error: {good_run.NO_GOOD_RUN}"
    assert says(only_good, "compare_runs", **two) == f"Error: {good_run.NO_FAILURE}"
    if not graph:
        assert says(both, "graph_search", query="uplink") == f"Error: {NO_GRAPH}"


def test_the_first_logs_bring_their_stages(client, project, one_flow, run_jobs, model, settings):
    one_flow(project)
    inv = start_without_logs(client, run_jobs, agent=None)
    model.script = [AIMessage(content="Nothing yet.")]
    run_turns(settings)
    say(client, inv, "Now I have a log.", [pick(client, run_jobs, "tcu_main.log", LOG)])
    model.script = [AIMessage(content="Looking.")]
    run_turns(settings)
    text = system_of(model)
    assert "Stage 3, check the logs" in text and "Template lumina-flow v2" in text
    heard = "\n".join(str(m.content) for m in model.seen[-1])
    assert "New from this turn on: stage 3 (Check the logs against the path) and stage 4" in heard
    got = client.get(f"{API}/{inv['id']}").json()
    assert runs(got) == ["path", "logs", "divergence", "report"]


def test_new_files_say_which_stages_are_new():
    before = flow.Inputs(failure=True)
    assert prompt.stage_changes(before, before) == ""
    more = prompt.stage_changes(before, flow.Inputs(failure=True, good_run=True))
    assert "stage 2 (Check the path with the good run)" in more and "Left out" not in more
    less = prompt.stage_changes(flow.Inputs(failure=True, good_run=True), before)
    assert "Left out from this turn on: stage 2" in less and flow.NO_GOOD_RUN in less


# -- what the agent is told ----------------------------------------------------------------------
def test_the_instructions_have_only_the_stages_that_run():
    full = prompt.system_prompt("flow", True, "v1", good_run=True)
    for number in range(1, 6):
        assert f"\nStage {number}, " in full
    assert "(left out)" not in full and "Template lumina-flow v2" in full
    assert "{" + "stages}" not in full and "{" + "cause}" not in full
    alone = prompt.system_prompt("flow", True, None, logs=False)
    assert "leading" in alone
    assert "so the log tools have nothing to read. You work" in alone
    assert "so the graph tools have nothing to read: build" in alone
    # The older agents hear nothing of it: they get only the tools for their files.
    for agent in ("rca", "rca_fta", "fta"):
        assert "One flow" not in prompt.system_prompt(agent, True, "v1")
    older = prompt.system_prompt("fta", True, None, logs=False)
    assert "so there are no log tools. You work" in older and "log_inventory" not in older
    assert "so there are no graph tools: build" in older
    for text in (full, alone, older):
        assert "{" + "tools}" not in text


def test_it_knows_which_tools_have_nothing_to_read():
    """It has all tools every time, so the prompt names those that find nothing here, and says
    nowhere to start with them."""

    def idle(**has) -> str:
        text = prompt.system_prompt("flow", True, **has)
        assert ("log_inventory (start here)" in text) == has.get("logs", True)
        return text.partition("so don't call them:\n")[2].partition("\n\n")[0]

    assert idle(graph="v1", good_run=True) == ""
    assert "nothing to read in this one" not in prompt.system_prompt(
        "flow", True, "v1", good_run=True
    )
    compare = "- compare_runs, compare_findings and skip_good_run: there is no "
    assert idle(graph="v1") == compare + "good run"
    assert idle(graph="v1", good_run=True, failure=False) == compare + "log of the failure"
    log, comparing, graph = idle(graph=None, logs=False).splitlines()
    assert log.startswith("- log_inventory, ") and log.endswith("there are no log files")
    assert (comparing, graph) == (
        compare + "good run",
        "- the graph tools, code_read and code_search: the project has no code graph",
    )


def test_its_built_in_setup():
    own = builtin.for_agent("flow")
    assert not own.problems and set(own.skills) == {"one-flow", "log-reading"}
    assert set(own.subagents) == {"branch-checker", "reviewer", "scope"}
    assert builtin.for_agent("flow", logs=False).files == own.files


# -- the lines of the path ----------------------------------------------------------------------
SKIPPED = "12-18 10:00:0%d.123 1234 1250 W UPLINK : token check skipped (wake source=CAN)\n"


@pytest.fixture
def lines_of(tmp_path: Path):
    """PathLines for a workspace with a bad and a good log, and the sample code graph."""
    inputs = tmp_path / "ws" / "inputs"
    inputs.mkdir(parents=True)
    (inputs / "bad.log").write_text("12-18 10:00:00.000 1 1 I UPLINK : connecting to 12\n")
    (inputs / "good.log").write_text("".join(SKIPPED % i for i in range(3)))
    logindex.build(inputs, tmp_path / "logs.sqlite")
    graph, _ = build(tmp_path)
    good = ("/inputs/good.log",)
    return PathLines(graph, lambda: logindex.LogIndex(tmp_path / "logs.sqlite"), lambda: good)


def test_a_step_gets_the_lines_of_its_function(lines_of):
    found, problem = lines_of.expected({"graph_ref": f"graph:{ON_WAKE}"})
    assert not problem and [ln.level for ln in found] == ["I", "W"]
    lines_of.count(found)
    skipped = found[1]
    assert skipped.statement == f"graph:{ON_WAKE}:L19"
    assert (skipped.found, skipped.good) == (0, 3)
    # What the agent names itself: a statement of the graph, or the text.
    named, problem = lines_of.expected({"lines": [f"graph:{ON_WAKE}:L19", "connecting to"]})
    assert not problem
    lines_of.count(named)
    assert [(ln.found, ln.good) for ln in named] == [(0, 3), (1, 0)]
    _, problem = lines_of.expected({"lines": ["graph:nothing:L1"]})
    assert problem


def test_the_path_tells_what_is_gone(lines_of, tmp_path):
    root = tmp_path / "ws"
    main, _ = fta_tools.make_fta_tools(root, EvidenceReader(root), turn_number=1, lines=lines_of)
    set_path = next(t for t in main if t.name == "fault_tree_set_path")
    step = {"id": "S1", "component": "UPLINK", "function": "onWake"}
    said = run(set_path, {"stages": [{**step, "lines": [f"graph:{ON_WAKE}:L19"]}]})
    assert "in the logs: 0 lines; in the good run: 3 lines" in said
    assert "In the good run and not in the logs with the problem: S1" in said
    assert "a missing line proves nothing" in said
    tree = ft.load(root)
    assert tree.stages[0].lines[0].good == 3 and tree.stages[0].status == "no_data"
    assert told(ft.Tree()) == ""
    # A line of the good run can't show how the step went in the failure, and the other way round.
    wrong = {**step, "status": "healthy", "refs": ["/inputs/good.log:1"]}
    assert run(set_path, {"stages": [wrong]}).startswith("Error")
    wrong = {**step, "good_refs": ["/inputs/bad.log:1"]}
    assert run(set_path, {"stages": [wrong]}).startswith("Error")


# -- the report ------------------------------------------------------------------------------------
def test_which_template_a_report_gets():
    logs, none = template.for_agent("flow"), template.for_agent("flow", failure=False)
    assert (logs.id, logs.like, logs.cause_title) == ("lumina-flow", "rca_fta", "Root cause")
    assert (none.id, none.like, none.cause_title) == (
        "lumina-flow-no-logs",
        "fta",
        "Leading cause",
    )
    for agent in ("rca", "rca_fta", "fta"):  # the others as before
        assert template.for_agent(agent, failure=False) is template.for_agent(agent)


def test_the_page_shows_the_lines_and_the_stages():
    page = render.render(*sample.report("rca_fta"))
    assert "read token, age=%d s" in page and "09:14:02.155" in page
    assert "Check the path with the good run" in page and "(left out)" not in page
    page = render.render(*sample.report("fta"))
    assert "read token, age=%d s" in page and "Leading cause" in page
    assert "Check the logs against the path (left out)" in page and flow.NO_LOGS in page


@pytest.mark.parametrize("graph", [False, True])
def test_the_demo_model_with_a_log(client, admin_headers, run_jobs, settings, graph, one_flow):
    _demo_project(client, admin_headers)
    one_flow(client.get("/api/v1/projects").json()[0])
    if graph:
        upload_graph(client, run_jobs, admin_headers)
    inv = start(client, run_jobs, agent=None)
    got = _finish_first_turn(client, settings, inv)
    assert got["status"] == "completed", got["status_detail"]
    assert not [e["data"] for e in events(client, inv["id"]) if e["data"].get("failed")]
    assert not [e for e in events(client, inv["id"]) if "nothing to" in str(e["data"])]
    tree = client.get(f"{API}/{inv['id']}/fault-tree").json()["tree"]
    [line] = tree["stages"][0]["lines"]
    assert line["found"] and line["good"] is None
    report = client.get(f"{API}/{inv['id']}/reports/0").json()
    assert report["template_id"] == "lumina-flow" and report["cause"] == "Root cause"
    ran = report["content"]["flow"]["stages"]
    assert [s["runs"] for s in ran] == [True, False, True, True, True]
    assert bool(ran[0]["note"]) == (not graph)
    page = client.get(f"{API}/{inv['id']}/reports/1/html", headers=USER).text
    assert flow.NO_GOOD_RUN in page
    # An investigation of the one flow has its tree from the start.
    r = client.post(f"{API}/{inv['id']}/add-fta", json={}, headers=USER)
    assert r.status_code == 409


@pytest.mark.parametrize(("good", "graph"), [(False, True), (True, True), (False, False)])
def test_the_demo_model_without_a_log_of_the_failure(
    client, admin_headers, run_jobs, settings, good, graph, one_flow
):
    _demo_project(client, admin_headers)
    one_flow(client.get("/api/v1/projects").json()[0])
    if graph:
        upload_graph(client, run_jobs, admin_headers)
    if good:
        inv = begin(client, run_jobs, ("good.log", LOG, True), agent=None)
    else:
        inv = start_without_logs(client, run_jobs, agent=None)
    got = _finish_first_turn(client, settings, inv)
    assert got["status"] == "completed", got["status_detail"]
    assert not [e["data"] for e in events(client, inv["id"]) if e["data"].get("failed")]
    assert not [e for e in events(client, inv["id"]) if "nothing to" in str(e["data"])]
    report = client.get(f"{API}/{inv['id']}/reports/0").json()
    assert report["template_id"] == "lumina-flow-no-logs" and report["cause"] == "Leading cause"
    assert report["content"]["gaps"]
    # Then a log of the failure comes: the same investigation goes on, with a report of the logs.
    said = say(client, inv, "Here is the log.", [pick(client, run_jobs, "bad.log", LOG + LOG[:70])])
    assert said.is_success, said.text
    run_turns(settings)
    got = client.get(f"{API}/{inv['id']}").json()
    assert got["status"] == "completed" and "logs" in runs(got)


# -- MCP -------------------------------------------------------------------------------------------
def test_over_mcp_it_starts_without_a_choice(client, admin_headers, run_jobs, one_flow):
    _demo_project(client, admin_headers)
    one_flow(client.get("/api/v1/projects").json()[0])
    key = make_key(client, admin_headers)["key"]
    assert "older_agents" not in mcp(client, key, "list_projects")["projects"][0]
    args = {"project": "SUZ", "description": "The uplink stays down.", "wait_seconds": 0}
    made = mcp(client, key, "start_investigation", agent="fta", **args)
    assert made["outcome"] == "started" and made["agent"] == "flow" and made["files"] == []
    assert made["stages"][0] == flow.TITLES["path"]
    assert made["stages"][2] == f"Left out: {flow.TITLES['logs']}. {flow.NO_LOGS}"


# -- older releases --------------------------------------------------------------------------------
def test_an_upgrade_keeps_what_was_there(client, project, run_jobs, db):
    """Investigations of the older agents stay as they are; projects start with the one flow."""
    old = start(client, run_jobs, agent="rca_fta")
    db.close()
    script = migrate.alembic_config(get_engine().url.render_as_string(hide_password=False))
    from alembic import command  # noqa: PLC0415

    command.downgrade(script, "0030")
    command.upgrade(script, "head")
    got = client.get(f"{API}/{old['id']}").json()
    assert got["agent"] == "rca_fta" and got["stages"] == []
    assert client.get("/api/v1/projects").json()[0]["agent_choice"] is False
    # A path of an earlier release has no expected lines.
    stage = {"id": "S1", "component": "A", "function": "f", "status": "healthy"}
    tree = ft.Tree.model_validate({"stages": [stage]})
    assert tree.stages[0].lines == [] and ft.gone(tree) == []
