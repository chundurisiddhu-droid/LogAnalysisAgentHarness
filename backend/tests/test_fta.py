"""Phase 7: RCA + FTA. The fault tree and its fixed work, the tools, merging sub-agent
results, the combined report, the team-format download, the review of events, Add FTA,
and the demo model running RCA + FTA end to end."""

import json
from pathlib import Path

import pytest
from agent_helpers import events, run_turns, start
from conftest import USER
from langchain_core.messages import AIMessage

from lumina.fta import export
from lumina.fta import results as fr
from lumina.fta import tree as ft
from lumina.fta.report import attach_fault_tree
from lumina.fta.service import ADD_FTA_MESSAGE
from lumina.harness import fta_tools
from lumina.reports import template
from lumina.reports.checks import Checked, EvidenceReader


def _tree() -> ft.Tree:
    """Top E1 (OR) <- E2 basic, E3 (AND) <- E4, E5 ; E6 undeveloped."""
    t = ft.Tree()
    ft.add_event(t, parent=None, title="Uplink stays down", kind="top")
    ft.add_event(t, parent="E1", title="Token not refreshed", kind="basic")
    ft.add_event(t, parent="E1", title="Both links fail", kind="intermediate", gate="and")
    ft.add_event(t, parent="E3", title="Wi-Fi down", kind="basic")
    ft.add_event(t, parent="E3", title="LTE down", kind="basic")
    ft.add_event(t, parent="E1", title="Hardware", kind="undeveloped", category="external")
    return t


def _workspace(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    (root / "inputs").mkdir(parents=True)
    (root / "inputs" / "a.log").write_text("\n".join(f"line {i}" for i in range(1, 51)) + "\n")
    (root / "history" / "tool-results").mkdir(parents=True)
    (root / "history" / "tool-results" / "3.txt").write_text("result three\n")
    return root


# -- the tree and its fixed work --------------------------------------------------------------
def test_add_events_ids_gates_and_refusals():
    t = _tree()
    assert t.top == "E1" and list(t.events) == ["E1", "E2", "E3", "E4", "E5", "E6"]
    assert t.events["E1"].gate == "or" and t.events["E3"].children == ["E4", "E5"]
    with pytest.raises(ft.TreeError, match="already has its top event"):
        ft.add_event(t, parent=None, title="x", kind="top")
    with pytest.raises(ft.TreeError, match="basic event"):
        ft.add_event(t, parent="E2", title="x", kind="basic")
    with pytest.raises(ft.TreeError, match="loop"):
        ft.update_event(t, "E3", parent="E4")
    ft.update_event(t, "E2", kind="intermediate")
    _, note = ft.add_event(t, parent="E2", title="Clock skew", kind="basic")
    assert "no gate; it is OR now" in note
    assert ft.remove_event(t, "E2") == ["E2", "E7"]
    assert "E7" not in t.events and "E2" not in t.events["E1"].children


def test_labels_need_evidence_and_no_data_needs_what_would_decide():
    t = _tree()
    with pytest.raises(ft.TreeError, match="needs cited proof"):
        ft.set_status(t, "E2", label="confirmed", source="log", refs=[], reasoning="seen")
    with pytest.raises(ft.TreeError, match="would_decide"):
        ft.set_status(t, "E6", label="no_data", source="log", refs=[], reasoning="no logs")
    with pytest.raises(ft.TreeError, match="Say why"):
        ft.set_status(t, "E2", label="hypothesis", source="log", refs=[], reasoning=" ")
    e = ft.set_status(t, "E2", label="hypothesis", source="log", refs=[], reasoning="fits")
    assert e.label == "hypothesis" and e.source == "log"
    # derived must match the gate
    ft.set_status(t, "E4", label="ruled_out", source="log", refs=["#3"], reasoning="worked")
    with pytest.raises(ft.TreeError, match="Its causes say"):
        ft.set_status(t, "E3", label="confirmed", source="derived", refs=[], reasoning="x")
    ft.set_status(t, "E3", label="ruled_out", source="derived", refs=[], reasoning="AND, E4 out")


def test_derive_cut_sets_and_their_status():
    t = _tree()
    sets, truncated = ft.cut_sets(t)
    assert not truncated
    assert sorted(cs.events for cs in sets) == [["E2"], ["E4", "E5"], ["E6"]]
    for eid, label, refs in (
        ("E2", "confirmed", ["#3"]),
        ("E4", "ruled_out", ["#3"]),
        ("E5", "confirmed", ["#3"]),
    ):
        ft.set_status(t, eid, label=label, source="log", refs=refs, reasoning="seen")
    ft.set_status(t, "E6", label="no_data", source="log", refs=[], reasoning="-", would_decide="HW")
    assert ft.derive(t, "E3") == "ruled_out"  # AND with one cause ruled out
    assert ft.derive(t, "E1") == "confirmed"  # OR with one cause confirmed
    status = {tuple(cs.events): cs.status for cs in ft.cut_sets(t)[0]}
    assert status == {("E2",): "confirmed", ("E4", "E5"): "eliminated", ("E6",): "suspect"}
    first = ft.cut_sets(t)[0][0]
    assert first.events == ["E2"]  # confirmed first
    assert ft.suspect_path(t, ft.cut_sets(t)[0]) == ["E1", "E2"]


def test_priority_and_and_minimal_sets():
    t = ft.Tree()
    ft.add_event(t, parent=None, title="Crash", kind="top", gate="or")
    ft.add_event(t, parent="E1", title="Race", kind="intermediate", gate="pand")
    ft.add_event(t, parent="E2", title="Close", kind="basic")
    ft.add_event(t, parent="E2", title="Write", kind="basic")
    ft.add_event(t, parent="E1", title="Close alone", kind="intermediate", gate="or")
    t.events["E5"].children.append("E3")  # E3 shared under two parents: {E3} is minimal
    sets = ft.cut_sets(t)[0]
    assert [cs.events for cs in sets] == [["E3"]]  # {E3, E4} holds {E3}: not minimal


def test_structure_checks_block_a_report():
    t = _tree()
    a = ft.analyse(t)
    assert any("E2 (Token not refreshed) is not checked yet" in e for e in a.errors)
    t.events["E3"].children = []
    errors, _ = ft.structure_problems(t, {})
    assert any("is intermediate but has no causes" in e for e in errors)
    assert any("E4 (Wi-Fi down) is not under the top event" in e for e in errors)


def test_view_and_path(tmp_path):
    t = _tree()
    with pytest.raises(ft.TreeError, match="cite the line"):
        ft.set_path(t, [{"component": "ConnMgr", "function": "up", "status": "healthy"}], None)
    ft.set_path(
        t,
        [
            {"component": "Ignition", "function": "on", "status": "healthy", "refs": ["#3"]},
            {"component": "ConnMgr", "function": "up", "status": "diverged", "refs": ["#3"]},
        ],
        {"last_healthy": "s1", "first_divergent": "S2", "summary": "between"},
        platform="android",
    )
    assert [s.id for s in t.stages] == ["S1", "S2"] and t.fence.last_healthy == "S1"
    text = ft.view(t)
    assert "E3 [intermediate, AND] Both links fail" in text
    assert "Expected path: S1 Ignition.on (healthy) → S2 ConnMgr.up (diverged)" in text
    assert "Minimal cut sets: {E2} suspect" in text and "Before a report:" in text


def test_the_view_shows_why_and_what_would_decide(tmp_path):
    t = _tree()
    long = "The gateway forwarded the frame, " + "and then nothing more was sent, " * 12 + "end."
    refs = [f"/inputs/a.log:{i}" for i in range(1, 6)]
    ft.set_status(
        t,
        "E2",
        label="hypothesis",
        source="log",
        refs=refs,
        reasoning=long,
        would_decide="A CAN trace of the same minute.",
        review_prompt="Was the gateway updated?",
    )
    t.conflicts.append(
        ft.Conflict(event="E2", kept="Hypothesis (log line)", other="also said: Ruled out (code)")
    )
    whole = ft.view(t)
    assert "     why: The gateway forwarded the frame, and then" in whole and "end." not in whole
    assert "     would decide it: A CAN trace of the same minute." in whole
    assert "/inputs/a.log:3 and 2 more)" in whole
    assert 'fault_tree_view(event="E<n>") has them whole' in whole
    assert "Conflict on E2: kept Hypothesis (log line)" in whole
    branch = ft.view(t, "E2")
    assert branch.splitlines()[0].endswith("1 open conflicts.")
    assert "end." in branch and "/inputs/a.log:5)" in branch and "…" not in branch
    assert "for the engineer: Was the gateway updated?" in branch
    assert "open conflict: kept Hypothesis (log line); also said: Ruled out (code)" in branch
    assert "conflict:" not in ft.view(t, "E3")


# -- the tools --------------------------------------------------------------------------------
def run(t, args: dict) -> str:
    return str(t.invoke({"args": args, "name": t.name, "type": "tool_call", "id": "c1"}).content)


def _tools(root: Path, turn: int = 1):
    main, sub = fta_tools.make_fta_tools(root, EvidenceReader(root), turn_number=turn)
    return {t.name: t for t in main + sub}


def test_tools_check_refs_and_wording(tmp_path):
    root = _workspace(tmp_path)
    changes = []
    main, sub = fta_tools.make_fta_tools(
        root, EvidenceReader(root), turn_number=1, on_change=changes.append
    )
    tools = {t.name: t for t in main + sub}
    assert set(fta_tools.MAIN_TOOLS) <= set(tools) and "fault_tree_view" in tools
    assert "empty" in run(tools["fault_tree_view"], {})
    assert "Added E1" in run(tools["fault_tree_add_event"], {"title": "Upload stops"})
    assert "Added E2" in run(
        tools["fault_tree_add_event"], {"title": "Token expired", "parent": "E1"}
    )
    out = run(
        tools["fault_tree_set_status"],
        {
            "event": "E2",
            "label": "confirmed",
            "source": "log",
            "reasoning": "x",
            "refs": ["/inputs/a.log:99"],
        },
    )
    assert "Error" in out and "the file has only 50 lines" in out
    out = run(
        tools["fault_tree_set_status"],
        {
            "event": "E2",
            "label": "ruled_out",
            "source": "log",
            "reasoning": "There is no log line for the refresh.",
            "refs": ["/inputs/a.log:3"],
        },
    )
    assert "ruled out because a log line is missing" in out
    out = run(
        tools["fault_tree_set_status"],
        {
            "event": "E2",
            "label": "confirmed",
            "source": "log",
            "reasoning": "High confidence it expired.",
            "refs": ["/inputs/a.log:3"],
        },
    )
    assert "confidence rating" in out
    out = run(
        tools["fault_tree_set_status"],
        {
            "event": "E2",
            "label": "confirmed",
            "source": "log",
            "reasoning": "The 401 line.",
            "refs": ["/inputs/a.log:3"],
        },
    )
    assert out.startswith("E2 is Confirmed")
    saved = json.loads((root / ft.FILE).read_text())
    assert saved["events"]["E2"]["label"] == "confirmed" and len(changes) == 3
    assert fta_tools.summary(changes[-1])["labels"] == {"open": 1, "confirmed": 1}


def test_branch_results_merge_in_order_of_evidence_and_keep_conflicts(tmp_path):
    root = _workspace(tmp_path)
    tools = _tools(root)
    run(tools["fault_tree_add_event"], {"title": "Upload stops"})
    run(tools["fault_tree_add_event"], {"title": "Token expired", "parent": "E1"})
    bad = run(
        tools["branch_result"],
        {
            "event": "E2",
            "status": "complete",
            "summary": "x",
            "labels": [{"event": "E2", "label": "ruled_out", "source": "log", "reasoning": "x"}],
        },
    )
    assert "needs cited proof" in bad
    ok = run(
        tools["branch_result"],
        {
            "event": "E2",
            "status": "complete",
            "summary": "Checked",
            "new_events": [
                {"ref": "n1", "parent": "E2", "title": "Refresh never scheduled", "kind": "basic"}
            ],
            "labels": [
                {"event": "E2", "label": "hypothesis", "source": "log", "reasoning": "fits"},
                {
                    "event": "n1",
                    "label": "confirmed",
                    "source": "log",
                    "refs": ["/inputs/a.log:4"],
                    "reasoning": "seen",
                },
            ],
            "not_checked": ["the second file"],
        },
    )
    assert "Saved /notes/subagents/branch-E2-001.json" in ok
    run(
        tools["branch_result"],
        {
            "event": "E2",
            "status": "partial",
            "summary": "Code says otherwise",
            "labels": [
                {
                    "event": "E2",
                    "label": "ruled_out",
                    "source": "code",
                    "refs": ["#3"],
                    "reasoning": "The refresh path returns early only on success.",
                }
            ],
        },
    )
    # E2 is intermediate now? No: the new event's parent E2 is basic, so it fails to add.
    out = run(tools["merge_results"], {})
    assert "Merged 2 result(s)" in out
    tree = ft.load(root)
    assert tree.events["E2"].label == "ruled_out" and tree.events["E2"].source == "code"
    assert any(c.event == "E2" and c.open for c in tree.conflicts)
    assert "Not checked: E2: the second file" in out
    assert "Merged" not in run(tools["merge_results"], {})  # nothing new


def test_review_result_is_kept_per_turn(tmp_path):
    root = _workspace(tmp_path)
    tools = _tools(root, turn=4)
    bad = run(
        tools["review_result"],
        {"approved": True, "summary": "ok", "issues": [{"about": "E2", "problem": "x"}]},
    )
    assert "approved means no issues" in bad
    assert "Saved" in run(tools["review_result"], {"approved": False, "summary": "two points"})
    assert [r.summary for r in fr.reviews(root, 4)] == ["two points"] and not fr.reviews(root, 3)


def test_attach_checks_the_root_cause_against_the_tree(tmp_path):
    root = _workspace(tmp_path)
    t = _tree()
    t.events["E2"].children = []
    for eid in ("E2", "E4", "E5"):
        ft.set_status(t, eid, label="hypothesis", source="log", refs=["#3"], reasoning="fits")
    ft.set_status(t, "E6", label="no_data", source="log", refs=[], reasoning="-", would_decide="HW")
    ft.set_status(t, "E3", label="hypothesis", source="derived", refs=[], reasoning="causes")
    ft.set_status(t, "E1", label="hypothesis", source="derived", refs=[], reasoning="causes")
    ft.save(root, t)
    attach = attach_fault_tree(root, EvidenceReader(root), turn=1, review_required=True)
    rc = {
        "statement": "s",
        "label": "confirmed",
        "event": "E3",
        "evidence_for": [{"text": "t", "refs": ["/inputs/a.log:2"]}],
    }
    problems = attach(Checked(content={"root_cause": rc}, problems=[]))
    text = " ".join(problems)
    assert "E3 is intermediate" in text and "make them agree" in text
    assert "run the reviewer" in text
    fr.save_review(root, fr.Review(approved=False, summary="one point", turn=1))
    rc.update(event="E2", label="hypothesis")
    problems = attach(Checked(content={"root_cause": rc}, problems=[]))
    assert problems == [
        "root_cause.evidence_for: cite at least one piece of the evidence of E2 (#3)"
    ]
    rc["evidence_for"][0]["refs"].append("#3")
    checked = Checked(content={"root_cause": rc}, problems=[])
    assert attach(checked) == []
    ftc = checked.content["fault_tree"]
    assert ftc["review"]["summary"] == "one point" and ftc["analysis"]["suspect_path"] == [
        "E1",
        "E2",
    ]
    assert checked.excerpts["#3"]["kind"] == "tool"


def test_rca_fta_template_needs_the_event():
    tpl = template.for_agent("rca_fta")
    assert tpl.id == "lumina-rca-fta" and template.for_agent("rca").id == "lumina-rca"
    _, problems = tpl.by_id["root_cause"].validate(
        {"statement": "s", "label": "hypothesis", "evidence_for": [{"text": "t", "refs": ["#1"]}]}
    )
    assert problems and "root_cause.event" in problems[0]
    assert "The fault tree is not a section you fill" in tpl.guide()


def test_main_agent_only_tools_are_never_for_sub_agents():
    from lumina.agentsetup import bundle as bb

    assert set(fta_tools.MAIN_TOOLS) <= bb.NEVER_FOR_SUBAGENTS
    assert fta_tools.VIEW not in bb.NEVER_FOR_SUBAGENTS


def test_export_to_the_team_format():
    t = _tree()
    ft.set_status(
        t, "E2", label="confirmed", source="log", refs=["/inputs/a.log:2"], reasoning="seen"
    )
    ft.set_status(t, "E6", label="no_data", source="log", refs=[], reasoning="-", would_decide="HW")
    t.reviews["E2"] = ft.EngineerReview(disposition="fix_needed", notes="yes", by="Ana", report=1)
    a = ft.analyse(t)
    from datetime import UTC, datetime

    out = export.to_team_format(
        {"tree": t.dump(), "analysis": a.dump()},
        {
            "/inputs/a.log:2": {
                "kind": "lines",
                "path": "/inputs/uploads/a.log",
                "first": 2,
                "lines": ["line 2"],
            }
        },
        analysis_id="X-1",
        generated_at=datetime(2026, 12, 21, tzinfo=UTC),
        problem="p",
        reviews={k: v.model_dump() for k, v in t.reviews.items()},
    )
    assert out["schemaVersion"] == "1.0.0" and out["rootNodeId"] == "E1"
    nodes = {n["id"]: n for n in out["nodes"]}
    assert (
        nodes["E2"]["verdict"] == "FAIL_CONFIRMED" and nodes["E2"]["verdictSource"] == "LOG_DIRECT"
    )
    assert nodes["E2"]["evidence"]["failLogHits"] == [
        {"lineNo": 2, "text": "line 2", "luminaFile": "uploads/a.log"}
    ]
    assert nodes["E2"]["engineerReview"]["disposition"] == "POTENTIAL_FIX_NEEDED"
    assert nodes["E6"]["nodeType"] == "UNDEVELOPED" and nodes["E6"]["sftaCategory"] is None
    assert (
        nodes["E6"]["verdictSource"] == "NO_LOG_COVERAGE"
        and nodes["E6"]["luminaLabel"] == "no_data"
    )
    assert nodes["E3"]["gateType"] == "AND" and nodes["E1"]["nodeType"] == "TOP_EVENT"
    assert {m["status"] for m in out["minimalCutSets"]} == {"ACTIVE_CONFIRMED", "ACTIVE_SUSPECT"}
    assert out["metadata"]["targetPlatform"] == "hybrid" and out["metadata"]["treeDepth"] == 3


# -- end to end with the demo model -------------------------------------------------------------
def _demo_project(client, admin_headers):
    demo = client.post(
        "/api/v1/admin/models",
        json={"name": "Demo", "deployment": "demo", "context_window": 200_000, "provider": "demo"},
        headers=admin_headers,
    ).json()
    client.post(
        "/api/v1/admin/projects",
        json={
            "key": "SUZ",
            "name": "Suzuki",
            "tracker_type": "jira",
            "default_model_id": demo["id"],
            "agent_choice": True,
        },
        headers=admin_headers,
    )
    return demo


def _finish_first_turn(client, settings, inv):
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "waiting", got["status_detail"]
    client.post(
        f"/api/v1/investigations/{inv['id']}/questions/{got['question']['id']}/answer",
        json={"skipped": True},
        headers=USER,
    )
    run_turns(settings)
    return client.get(f"/api/v1/investigations/{inv['id']}").json()


def test_demo_model_runs_rca_fta_end_to_end(client, admin_headers, run_jobs, settings):
    _demo_project(client, admin_headers)
    inv = start(client, run_jobs, agent="rca_fta")
    got = _finish_first_turn(client, settings, inv)
    assert got["status"] == "completed", got["status_detail"]
    evts = events(client, inv["id"])
    agents = {e["data"].get("agent") for e in evts if e["kind"] == "model_call"}
    assert {"main", "branch-checker", "reviewer"} <= agents
    assert any(e["kind"] == "fault_tree" for e in evts)
    tree = client.get(f"/api/v1/investigations/{inv['id']}/fault-tree").json()
    assert tree["agent"] == "rca_fta" and tree["tree"]["top"] == "E1"
    assert not tree["analysis"]["errors"]
    report = client.get(f"/api/v1/investigations/{inv['id']}/reports/0").json()
    assert report["template_id"] == "lumina-rca-fta"
    content = report["content"]
    rc_event = content["root_cause"]["event"]
    assert content["fault_tree"]["tree"]["events"][rc_event]["kind"] == "basic"
    assert content["fault_tree"]["review"]["approved"] is False
    assert any(i["item"] == f"event:{rc_event}" for i in report["items"])
    html = client.get(f"/api/v1/investigations/{inv['id']}/reports/1/html", headers=USER).text
    assert '<svg class="ft-svg"' in html and f'id="ft-{rc_event}"' in html
    assert "Minimal cut sets" in html
    assert "lumina-rca-fta v3" in html and "<script" not in html
    team = client.get(f"/api/v1/investigations/{inv['id']}/reports/1/fault-tree.json", headers=USER)
    assert team.status_code == 200 and "attachment" in team.headers["content-disposition"]
    assert team.json()["rootNodeId"] == "E1"

    # The engineer relabels the root-cause event and gives a disposition: the next turn.
    r = client.post(
        f"/api/v1/investigations/{inv['id']}/reports/1/review",
        json={
            "changes": [
                {
                    "item": f"event:{rc_event}",
                    "label": "confirmed",
                    "why": "seen it on the bench",
                    "disposition": "fix_needed",
                    "notes": "token refresh",
                }
            ],
            "comment": "",
        },
        headers=USER,
    )
    assert r.status_code == 201, r.text
    run_turns(settings)
    report = client.get(f"/api/v1/investigations/{inv['id']}/reports/0").json()
    assert report["version"] == 2, report
    assert report["content"]["root_cause"]["label"] == "confirmed"
    events_v2 = report["content"]["fault_tree"]["tree"]["events"]
    assert events_v2[rc_event]["label"] == "confirmed"
    assert events_v2[rc_event]["source"] == "engineer"
    reviews = report["content"]["fault_tree"]["tree"]["reviews"]
    assert reviews[rc_event]["disposition"] == "fix_needed"


def test_add_fta_turns_rca_into_rca_fta(client, admin_headers, run_jobs, settings):
    _demo_project(client, admin_headers)
    inv = start(client, run_jobs)
    r = client.post(f"/api/v1/investigations/{inv['id']}/add-fta", json={}, headers=USER)
    assert r.status_code == 409  # the first turn is still queued
    got = _finish_first_turn(client, settings, inv)
    assert got["status"] == "completed" and got["agent"] == "rca"
    assert client.get(f"/api/v1/investigations/{inv['id']}/fault-tree").json()["tree"] is None
    r = client.post(f"/api/v1/investigations/{inv['id']}/add-fta", json={}, headers=USER)
    assert r.status_code == 201, r.text
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["agent"] == "rca_fta"
    r = client.post(f"/api/v1/investigations/{inv['id']}/add-fta", json={}, headers=USER)
    assert r.status_code == 409
    assert any(e["kind"] == "agent_changed" for e in events(client, inv["id"]))
    run_turns(settings)  # the demo model builds the tree and makes the RCA + FTA report
    report = client.get(f"/api/v1/investigations/{inv['id']}/reports/0").json()
    assert report["version"] == 2 and report["template_id"] == "lumina-rca-fta"
    assert report["content"]["fault_tree"]["tree"]["top"] == "E1"


@pytest.mark.parametrize("dropped", [False, True])
def test_add_fta_tells_the_agent_what_to_use(client, project, run_jobs, model, settings, dropped):
    """The chat shows one plain sentence; the agent gets the instruction, also when the turn was
    cancelled in the queue and someone presses Try again."""
    inv = start(client, run_jobs)
    model.script = [AIMessage(content="Done.")]
    run_turns(settings)
    url = f"/api/v1/investigations/{inv['id']}"
    assert client.post(f"{url}/add-fta", json={}, headers=USER).status_code == 201
    if dropped:
        assert client.post(f"{url}/cancel", headers=USER).status_code == 200
        assert client.post(f"{url}/retry", json={}, headers=USER).status_code == 201
    model.script = [AIMessage(content="Done.")]
    run_turns(settings)
    told = str(model.seen[-1][-1].content)
    assert told.startswith("[LUMINA] Test User added a fault tree (FTA) to this investigation")
    assert "fault_tree_set_path" in told and "fault_tree_set_path" in model.tool_names
    assert "wrote:" not in told
    turns = client.get(url).json()["turns"]
    assert turns[1]["message"].startswith("Add a fault tree (FTA) to this investigation.")


def test_the_words_of_add_fta_in_an_rca_stay_a_message(client, project, run_jobs, model, settings):
    inv = start(client, run_jobs)
    model.script = [AIMessage(content="Done."), AIMessage(content="Done.")]
    run_turns(settings)
    text = {"text": ADD_FTA_MESSAGE}
    r = client.post(f"/api/v1/investigations/{inv['id']}/messages", json=text, headers=USER)
    assert r.status_code == 201
    run_turns(settings)
    assert str(model.seen[-1][-1].content) == f"Test User wrote:\n\n{ADD_FTA_MESSAGE}"
