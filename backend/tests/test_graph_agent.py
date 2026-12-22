"""Phase 5: the agent and the code graph: graph tools, /graph/graph.md, "Code involved" in
the report with copied nodes, a graph that is deleted while an investigation runs."""

from agent_helpers import call, events, last_tool_message, run_turns, start, upload_graph
from conftest import USER
from langchain_core.messages import AIMessage
from test_reports import sections

from lumina.harness import prompt

J = "app_src_main_java_com_example_tcu_"
ON_WAKE = f"graph:{J}uplink_uplinkscheduler_uplinkscheduler_onwake"
REFRESH = f"graph:{J}uplink_tokenmanager_tokenmanager_refresh"
RX = "graph:native_can_can_gateway_can_gateway_rx"

GLOG = (
    b"12-18 10:00:00.100  1234  1250 I UPLINK  : wake received (source=CAN)\n"
    b"12-18 10:00:00.200  1234  1250 W UPLINK  : token check skipped (wake source=CAN)\n"
    + b"".join(
        b"12-18 10:00:%02d.000  1234  1250 I UPLINK  : heartbeat ok\n" % i for i in range(1, 40)
    )
    + b"12-18 10:00:41.000  1234  1251 E TOKEN   : token refresh failed: http 401\n"
    b"12-18 10:00:42.000  1234  1251 E TOKEN   : token refresh failed: http 401\n"
)


def code_section(path: list[str] | None = None) -> dict:
    return {
        "items": [
            {"ref": f"{REFRESH}:L13", "role": "prints the failing line", "why": "The 401."},
            {"ref": ON_WAKE, "role": "caller", "why": "Calls refresh after a wake."},
        ],
        "path": path if path is not None else [ON_WAKE, REFRESH],
        "path_note": "Graphify inferred this call.",
    }


def test_graph_tools_and_code_involved(client, run_jobs, admin_headers, project, model, settings):
    upload_graph(client, run_jobs, admin_headers)
    inv = start(client, run_jobs, data=GLOG, name="tcu.log")
    content = {**sections(), "code_involved": code_section([REFRESH, RX])}
    for s in ("expected_actual", "failure_point"):
        content[s]["refs"] = ["/inputs/uploads/tcu.log:2"]
    content["root_cause"]["evidence_for"][0]["refs"] = ["/inputs/uploads/tcu.log:41-42"]
    content["findings"][0]["refs"] = ["/inputs/uploads/tcu.log:41", f"{REFRESH}:L13"]
    content["findings"][1]["refs"] = ["/inputs/uploads/tcu.log:2"]
    for t in content["timeline"]:
        t["refs"] = ["/inputs/uploads/tcu.log:1"]
    content["log_evidence"] = [{"ref": "/inputs/uploads/tcu.log:41-42", "why": "The 401s."}]
    model.script = [
        AIMessage(
            content="",
            tool_calls=[
                call("graph_locate", {"text": "E TOKEN   : token refresh failed: http 401"}),
                call("read_file", {"file_path": "/graph/graph.md"}, 1),
            ],
        ),
        AIMessage(
            content="",
            tool_calls=[
                call(
                    "report_fill_section",
                    {"section": "code_involved", "content": content["code_involved"]},
                    2,
                )
            ],
        ),  # fmt: skip
        AIMessage(
            content="",
            tool_calls=[
                call("graph_path", {"from_ref": ON_WAKE, "to_ref": REFRESH}, 3),
                call("graph_neighbors", {"ref": REFRESH, "direction": "in"}, 4),
            ],
        ),
        AIMessage(
            content="",
            tool_calls=[
                call("report_fill_section", {"section": k, "content": v}, 10 + i)
                for i, (k, v) in enumerate({**content, "code_involved": code_section()}.items())
            ],
        ),
        AIMessage(content="", tool_calls=[call("submit_report", {}, 99)]),
        AIMessage(content="Report v1 made."),
    ]
    run_turns(settings)
    assert "graph_locate" in model.tool_names and "graph_community" in model.tool_names
    seen = model.seen
    system = str(seen[0][0].content)
    assert "# The code graph" in system and "v1 · code date 2026-12-12" in system
    located = str(seen[1][-2].content)
    assert f"1. {REFRESH}:L13 · E Log.e in com.example.tcu.uplink.TokenManager.refresh()" in located
    assert "all text pieces match in order" in located
    assert str(seen[1][-1].content).startswith("     1\t# Code graph: Suzuki, v1") or (
        "# Code graph: Suzuki, v1" in str(seen[1][-1].content)
    )
    bad = last_tool_message(seen[2])
    assert "no edge joins com.example.tcu.uplink.TokenManager.refresh() and can_gateway_rx()" in bad
    path = str(seen[3][-2].content)
    assert "─calls→" in path and "[INFERRED]" in path and "inferred by Graphify" in path
    # Lists show the node's id, its short name and its file's name; the saved copy has it all.
    callers = str(seen[3][-1].content)
    assert f"←calls─ {ON_WAKE} · function UplinkScheduler.onWake() · UplinkScheduler.java:16" in (
        callers
    )
    assert "class TokenManager · TokenManager.java:5" in callers
    assert "com.example" not in callers and "src/main" not in callers

    report = client.get(f"/api/v1/investigations/{inv['id']}/reports/0").json()
    assert report["template_version"] == "2"
    assert report["graph_label"].startswith("v1 · code date 2026-12-12")
    page = client.get(f"/api/v1/investigations/{inv['id']}/reports/1/html", headers=USER).text
    assert (
        "Code involved" in page and "log statement in com.example.tcu.uplink.TokenManager" in page
    )
    assert "Log.e(TAG, String.format(&quot;token refresh failed: http %d&quot;, 401))" in page
    assert "calls (inferred) →" in page and "v1 · code date 2026-12-12" in page
    workspace = settings.data_dir / "investigations" / inv["id"]
    saved = [f.read_text() for f in sorted((workspace / "history" / "tool-results").glob("*.txt"))]
    full = next(t for t in saved if t.startswith("From ") and "←calls─" in t)
    assert (
        "function com.example.tcu.uplink.UplinkScheduler.onWake() · "
        "app/src/main/java/com/example/tcu/uplink/UplinkScheduler.java:16" in full
    )
    assert (workspace / "graph" / "graph.md").read_text().startswith("# Code graph: Suzuki, v1")


def test_no_graph_no_graph_tools(client, run_jobs, project, model, settings):
    start(client, run_jobs, data=GLOG, name="tcu.log")
    model.script = [AIMessage(content="ok")]
    run_turns(settings)
    assert "graph_locate" not in model.tool_names
    assert "# No code graph" in str(model.seen[0][0].content)


def test_code_refs_need_a_graph(client, run_jobs, project, model, settings):
    start(client, run_jobs, data=GLOG, name="tcu.log")
    model.script = [
        AIMessage(
            content="",
            tool_calls=[
                call(
                    "report_fill_section", {"section": "code_involved", "content": code_section([])}
                )
            ],
        ),  # fmt: skip
        AIMessage(content="ok"),
    ]
    run_turns(settings)
    assert "this investigation has no code graph" in last_tool_message(model.seen[1])


def test_deleted_graph_moves_to_live_and_tells_the_agent(
    client, run_jobs, admin_headers, project, model, settings
):
    v1 = upload_graph(client, run_jobs, admin_headers)
    inv = start(client, run_jobs, data=GLOG, name="tcu.log")
    model.script = [AIMessage(content="First reply.")]
    run_turns(settings)
    upload_graph(client, run_jobs, admin_headers, software="24.12.2")
    client.delete(f"/api/v1/projects/SUZ/graphs/{v1['id']}", headers=admin_headers)
    client.post(
        f"/api/v1/investigations/{inv['id']}/messages", json={"text": "And now?"}, headers=USER
    )
    model.script = [AIMessage(content="Second reply.")]
    run_turns(settings)
    last = str(model.seen[-1][-1].content)
    assert last.startswith("[LUMINA] Graph v1 was deleted on ") and "software 24.12.2" in last
    texts = [e["data"].get("text", "") for e in events(client, inv["id"]) if e["kind"] == "status"]
    assert any(t.startswith("Graph v1 was deleted on ") for t in texts)
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["graph"]["number"] == 2


def test_report_page_says_when_its_graph_was_deleted(
    client, run_jobs, admin_headers, project, monkeypatch, settings
):
    from lumina.harness import demo_model, runner

    monkeypatch.setattr(runner, "model_factory", lambda m, cfg, key: demo_model.DemoModel())
    v1 = upload_graph(client, run_jobs, admin_headers)
    inv = start(client, run_jobs, data=GLOG, name="tcu.log")
    run_turns(settings)
    q = client.get(f"/api/v1/investigations/{inv['id']}").json()["question"]
    client.post(
        f"/api/v1/investigations/{inv['id']}/questions/{q['id']}/answer",
        json={"answers": [{"choices": ["Every time"]}]},
        headers=USER,
    )
    run_turns(settings)
    report = client.get(f"/api/v1/investigations/{inv['id']}/reports/0").json()
    code = report["content"]["code_involved"]["items"][0]
    assert code["ref"] == f"{REFRESH}:L13" and code["role"] == "can print the first error line"
    assert report["graph_replaced"] == ""
    v2 = upload_graph(client, run_jobs, admin_headers, make_live=False)
    client.post(f"/api/v1/projects/SUZ/graphs/{v2['id']}/live", json={}, headers=admin_headers)
    client.delete(f"/api/v1/projects/SUZ/graphs/{v1['id']}", headers=admin_headers)
    report = client.get(f"/api/v1/investigations/{inv['id']}/reports/0").json()
    assert report["graph_replaced"].startswith("Graph v1, which this report cites, was deleted")
    assert "The project now uses v2" in report["graph_replaced"]
    # The report itself keeps the copied node.
    page = client.get(f"/api/v1/investigations/{inv['id']}/reports/1/html", headers=USER).text
    assert "TokenManager.refresh" in page


def test_prompt_with_and_without_graph():
    assert "graph_locate" in prompt.system_prompt("rca", True, "v3 · code date 2026-12-01")
    assert "# No code graph" in prompt.system_prompt("rca", True)
    assert prompt.with_note("hi", "") == "hi"
