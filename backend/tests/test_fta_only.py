"""FTA on its own: the only agent that can start without log files. What it is told and given
without logs, what it takes to confirm a cause then, its report, and the demo model running it
from the web app's API and from MCP."""

import pytest
from agent_helpers import events, run_turns, start, upload_graph
from conftest import USER
from langchain_core.messages import AIMessage
from test_fta import _demo_project, _finish_first_turn, _tools, _tree, _workspace, run

from lumina import builtin
from lumina.fta import export
from lumina.fta import results as fr
from lumina.fta import tree as ft
from lumina.fta.report import attach_fault_tree
from lumina.harness import fta_tools, prompt
from lumina.reports import sample, template
from lumina.reports.checks import Checked, EvidenceReader

LOG_TOOLS = {"log_inventory", "log_search", "log_slice", "error_groups", "stacktraces", "log_lines"}
TICKET = "/inputs/ticket.md"


def start_without_logs(client, run_jobs, **extra) -> dict:
    r = client.post(
        "/api/v1/investigations",
        json={
            "project_key": "SUZ",
            "description": "The uplink scheduler stays idle after wake up.",
            "agent": "fta",
            "files": [],
            **extra,
        },
        headers=USER,
    )
    assert r.status_code == 201, r.text
    run_jobs()
    inv = client.get(f"/api/v1/investigations/{r.json()['id']}").json()
    assert inv["status"] == "queued", inv["status_detail"]
    return inv


def _text(message) -> str:
    content = message.content
    return content if isinstance(content, str) else "".join(b.get("text", "") for b in content)


# -- starting --------------------------------------------------------------------------------
@pytest.mark.parametrize("agent", ["rca", "rca_fta"])
def test_only_fta_starts_without_files(client, project, agent):
    r = client.post(
        "/api/v1/investigations",
        json={"project_key": "SUZ", "description": "x", "agent": agent, "files": []},
        headers=USER,
    )
    assert r.status_code == 422
    assert "at least one log file" in r.json()["detail"]


def test_the_agent_gets_no_log_tools_and_is_told_so(client, project, model, run_jobs, settings):
    inv = start_without_logs(client, run_jobs)
    assert inv["files"] == [] and inv["input_bytes"] == 0
    model.script = [AIMessage(content="Nothing yet.")]
    run_turns(settings)
    names = set(model.tool_names)
    assert not names & LOG_TOOLS
    assert {"fault_tree_add_event", "report_fill_section", "ask_user", "task"} <= names
    system, first = (_text(m) for m in model.seen[0][:2])
    assert "# Agent: FTA\n" in system and "# There are no logs" in system
    assert "Template lumina-fta v2" in system and "fta-from-code" in system
    assert "log-reading" not in system and "log_inventory" not in system
    assert "this investigation has no log files" in first
    # Nothing is indexed, and nothing says so.
    said = [e["data"].get("text", "") for e in events(client, inv["id"]) if e["kind"] == "status"]
    assert not any("ndex" in s for s in said)


def test_with_logs_it_has_the_log_tools(client, project, model, run_jobs, settings):
    start(client, run_jobs, agent="fta")
    model.script = [AIMessage(content="Nothing yet.")]
    run_turns(settings)
    assert set(model.tool_names) >= LOG_TOOLS
    system = _text(model.seen[0][0])
    assert "# Agent: FTA\n" in system and "# There are no logs" not in system
    assert "log-reading" in system and "log_inventory" in system


def test_the_other_agents_keep_their_prompt():
    for agent in ("rca", "rca_fta"):
        text = prompt.system_prompt(agent, True, "v1")
        assert text.startswith("You are LUMINA, a software bug investigator.")
        assert "# Method\n1. Restate the problem" in text and "log_inventory" in text
        assert "Agent: FTA\n" not in text and "There are no logs" not in text
        assert "{" + "inputs}" not in text and "{log_tools}" not in text
    assert "# Agent: RCA + FTA" in prompt.system_prompt("rca_fta", True)


def test_the_built_in_setup_of_each_agent():
    own = builtin.for_agent("fta")
    assert not own.problems
    assert set(own.skills) == {"fta-from-code", "log-reading"}
    assert set(own.subagents) == {"branch-checker", "reviewer"}
    assert set(builtin.for_agent("fta", logs=False).skills) == {"fta-from-code"}
    both = builtin.for_agent("rca_fta")
    assert set(both.skills) == {"fta-method", "log-reading"}
    assert set(both.subagents) == {"branch-checker", "reviewer", "scope"}
    assert not builtin.for_agent("rca").files


# -- what it takes to confirm something without logs ---------------------------------------------
def test_code_alone_never_confirms_without_logs(tmp_path):
    root = _workspace(tmp_path)
    (root / "inputs" / "ticket.md").write_text("# Uplink stays down\n\nAna: it never woke up.\n")
    main, sub = fta_tools.make_fta_tools(root, EvidenceReader(root), turn_number=1, logs=False)
    t = {x.name: x for x in [*main, *sub]}
    run(t["fault_tree_add_event"], {"title": "Uplink stays down"})
    run(t["fault_tree_add_event"], {"title": "Never woken", "parent": "E1"})

    def label(**args):
        base = {"event": "E2", "label": "confirmed", "reasoning": "It can happen."}
        return run(t["fault_tree_set_status"], {**base, **args})

    said = label(source="code", refs=["#3"])
    assert said.startswith("Error") and "not what happened" in said
    assert "E2 is Hypothesis" in label(source="code", refs=["#3"], label="hypothesis")
    assert "E2 is Confirmed" in label(source="ticket", refs=[f"{TICKET}:3"])
    assert "E2 is Confirmed" in label(source="engineer", refs=["engineer: Ana, saw it"])
    assert "E1 is Confirmed" in label(event="E1", source="derived", refs=[])
    # The same rule for what a sub-agent hands in.
    result = {
        "event": "E2",
        "status": "complete",
        "summary": "Checked.",
        "labels": [
            {
                "event": "E2",
                "label": "confirmed",
                "source": "code",
                "refs": ["#3"],
                "reasoning": "x",
            }
        ],
    }
    assert "not what happened" in run(t["branch_result"], result)
    result["labels"][0].update(source="ticket", refs=[f"{TICKET}:3"])
    assert run(t["branch_result"], result).startswith("Saved")

    # With logs, a tool result can still confirm: nothing changes for the other agents.
    with_logs = _tools(root)
    assert "E2 is Confirmed" in run(
        with_logs["fault_tree_set_status"],
        {"event": "E2", "label": "confirmed", "source": "code", "refs": ["#3"], "reasoning": "x"},
    )


def test_what_a_log_shows_beats_what_the_ticket_says(tmp_path):
    root = _workspace(tmp_path)
    t = _tree()
    for source, label in (("ticket", "ruled_out"), ("log", "confirmed")):
        proof = fr.LabelProposal(
            event="E2", label=label, source=source, refs=["/inputs/a.log:2"], reasoning=source
        )
        fr.save_branch(root, fr.BranchResult(event="E2", status="complete", labels=[proof]))
    fr.merge(root, t)
    assert t.events["E2"].label == "confirmed" and t.events["E2"].source == "log"
    assert len(t.conflicts) == 1


# -- the report --------------------------------------------------------------------------------
def test_its_report_needs_nothing_from_a_log():
    tpl = template.for_agent("fta")
    assert (tpl.id, tpl.version) == ("lumina-fta", "2")
    required = {s.id for s in tpl.sections if s.required}
    assert not required & {"timeline", "log_evidence", "sequences", "failure_point", "findings"}
    assert tpl.by_id["root_cause"].title == "Leading cause"
    assert "/inputs/a.log" not in str(tpl.by_id["expected_actual"].example)
    # The other templates are as they were.
    assert template.for_agent("rca_fta").by_id["root_cause"].title == "Root cause"
    assert template.for_agent("rca").by_id["timeline"].required


def test_open_causes_need_something_to_collect(tmp_path):
    root = _workspace(tmp_path)
    tree = ft.Tree()
    ft.add_event(tree, parent=None, title="Uplink stays down", kind="top")
    ft.add_event(tree, parent="E1", title="Never woken", kind="basic")
    for event in ("E1", "E2"):
        ft.set_status(
            tree, event, label="hypothesis", source="ticket", refs=["#3"], reasoning="fits"
        )
    ft.save(root, tree)
    rc = {
        "statement": "s",
        "label": "hypothesis",
        "event": "E2",
        "evidence_for": [{"text": "t", "refs": ["#3"]}],
    }

    def problems(needs_gaps: bool, **content) -> list[str]:
        attach = attach_fault_tree(
            root,
            EvidenceReader(root),
            turn=1,
            review_required=False,
            needs_gaps=lambda label: needs_gaps,
        )
        return attach(Checked(content={"root_cause": rc, **content}, problems=[]))

    assert problems(True) == ["gaps: say what to collect to decide the open causes (E2)"]
    assert problems(True, gaps=[{"missing": "a log", "would_decide": "E2"}]) == []
    assert problems(False) == []  # RCA + FTA


def test_the_team_format_says_that_there_was_no_log():
    content, excerpts, meta = sample.report("fta")
    out = export.to_team_format(
        content["fault_tree"],
        excerpts,
        analysis_id="X-1",
        generated_at=meta.created_at,
        problem="p",
        logs=False,
    )
    assert out["metadata"]["logContext"]["hasFailureLog"] is False
    nodes = {n["id"]: n for n in out["nodes"]}
    top = nodes[out["rootNodeId"]]
    assert top["luminaSource"] == "ticket" and top["verdictSource"] == "NO_LOG_COVERAGE"
    assert all(n["evidence"]["failLogHits"] == [] for n in nodes.values())  # the ticket is no log


# -- end to end with the demo model ----------------------------------------------------------------
@pytest.mark.parametrize("graph", [False, True])
def test_demo_model_runs_fta_without_logs(client, admin_headers, run_jobs, settings, graph):
    _demo_project(client, admin_headers)
    if graph:
        upload_graph(client, run_jobs, admin_headers)
    inv = start_without_logs(client, run_jobs)
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert "Which class, function or component" in got["question"]["questions"][0]["text"]
    got = _finish_first_turn(client, settings, inv)
    assert got["status"] == "completed", got["status_detail"]
    failed = [e["data"] for e in events(client, inv["id"]) if e["data"].get("failed")]
    assert not failed
    tree = client.get(f"/api/v1/investigations/{inv['id']}/fault-tree").json()
    assert tree["agent"] == "fta" and not tree["analysis"]["errors"]
    evts = tree["tree"]["events"]
    assert evts["E1"]["label"] == "confirmed" and evts["E1"]["source"] == "ticket"
    assert all(e["label"] in ("hypothesis", "no_data") for i, e in evts.items() if i != "E1")

    report = client.get(f"/api/v1/investigations/{inv['id']}/reports/0").json()
    assert report["template_id"] == "lumina-fta" and report["agent"] == "fta"
    leading = report["content"]["root_cause"]
    event = leading["event"]
    assert leading["label"] == "hypothesis" and evts[event]["kind"] == "basic"
    assert tree["analysis"]["suspect_path"] == ["E1", event]  # the page and the report agree
    assert ("code_involved" in report["content"]) == graph
    assert report["items"][0]["title"] == "Leading cause"
    page = client.get(f"/api/v1/investigations/{inv['id']}/reports/1/html", headers=USER).text
    assert "Leading cause" in page and "Logs and data to collect" in page
    assert "Root cause" not in page and '<svg class="ft-svg"' in page
    assert "No log files were given" in page and "No ticket · " in page
    assert "root cause" not in page and " · leading cause" in page  # also not in the picture
    team = client.get(f"/api/v1/investigations/{inv['id']}/reports/1/fault-tree.json", headers=USER)
    assert team.json()["metadata"]["logContext"]["hasFailureLog"] is False

    # There is a tree already: Add FTA has nothing to add.
    r = client.post(f"/api/v1/investigations/{inv['id']}/add-fta", json={}, headers=USER)
    assert r.status_code == 409 and "has a fault tree already" in r.json()["detail"]

    # An engineer confirms the leading cause: that is evidence, also without a log.
    r = client.post(
        f"/api/v1/investigations/{inv['id']}/reports/1/review",
        json={"changes": [{"item": "root_cause", "label": "confirmed", "why": "seen it"}]},
        headers=USER,
    )
    assert r.status_code == 201, r.text
    run_turns(settings)
    report = client.get(f"/api/v1/investigations/{inv['id']}/reports/0").json()
    assert report["version"] == 2 and report["content"]["root_cause"]["label"] == "confirmed"
    assert report["content"]["fault_tree"]["tree"]["events"][event]["source"] == "engineer"


def test_demo_model_runs_fta_with_logs(client, admin_headers, run_jobs, settings):
    _demo_project(client, admin_headers)
    inv = start(client, run_jobs, agent="fta")
    got = _finish_first_turn(client, settings, inv)
    assert got["status"] == "completed", got["status_detail"]
    report = client.get(f"/api/v1/investigations/{inv['id']}/reports/0").json()
    assert report["template_id"] == "lumina-fta"
    assert report["content"]["timeline"] and "findings" not in report["content"]
    page = client.get(f"/api/v1/investigations/{inv['id']}/reports/1/html", headers=USER).text
    assert "tcu_main.log" in page and "No log files were given" not in page
