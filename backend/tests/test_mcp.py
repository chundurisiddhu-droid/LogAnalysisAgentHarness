"""Phase 8: the MCP server at /mcp (docs/11). MCP keys made by the LUMINA Admin, the key
check, the tools, and the whole flow from an MCP client with the demo tracker and model."""

from typing import Any

import pytest
from agent_helpers import run_turns
from conftest import USER

from lumina.models import AuditEvent, Investigation, McpKey

PROTOCOL = "2025-11-25"
TOOLS = {
    "list_projects",
    "fetch_ticket",
    "list_files",
    "upload_text",
    "create_upload",
    "start_investigation",
    "get_status",
    "get_report",
    "send_message",
    "review_report",
    "cancel_investigation",
    "add_fta",
    "search_investigations",
}


def headers(key: str | None) -> dict[str, str]:
    out = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "MCP-Protocol-Version": PROTOCOL,
    }
    if key:
        out["Authorization"] = f"Bearer {key}"
    return out


def rpc(client, key: str | None, method: str, params: dict[str, Any] | None = None, **h):
    return client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        headers={**headers(key), **h},
    )


def call(client, key: str, tool: str, **args: Any) -> dict[str, Any]:
    r = rpc(client, key, "tools/call", {"name": tool, "arguments": args})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert not result["isError"], result["content"][0]["text"]
    return result["structuredContent"]


def call_error(client, key: str, tool: str, **args: Any) -> str:
    r = rpc(client, key, "tools/call", {"name": tool, "arguments": args})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["isError"], result
    return result["content"][0]["text"]


def make_key(client, admin_headers, name: str = "Asha Rao") -> dict[str, Any]:
    r = client.post(
        "/api/v1/admin/mcp-keys", json={"user_name": name, "note": "laptop"}, headers=admin_headers
    )
    assert r.status_code == 201, r.text
    return r.json()


# -- keys ------------------------------------------------------------------------------------


def test_admin_makes_lists_and_revokes_keys(client, admin_headers, db):
    assert client.get("/api/v1/admin/mcp-keys").status_code == 401
    made = make_key(client, admin_headers)
    assert made["key"].startswith("lmn_") and len(made["key"]) > 40
    assert made["prefix"] == made["key"][:12] and made["user_name"] == "Asha Rao"
    listed = client.get("/api/v1/admin/mcp-keys", headers=admin_headers).json()
    assert [k["id"] for k in listed] == [made["id"]]
    assert "key" not in listed[0] and "token_hash" not in listed[0]
    stored = db.query(McpKey).one()
    assert made["key"] not in (stored.token_hash, stored.prefix)  # only the hash is kept

    bad = client.post("/api/v1/admin/mcp-keys", json={"user_name": "  "}, headers=admin_headers)
    assert bad.status_code in (400, 422)

    r = client.post(f"/api/v1/admin/mcp-keys/{made['id']}/revoke", headers=admin_headers)
    assert r.status_code == 200 and r.json()["revoked_at"] and r.json()["revoked_by"]
    again = client.post(f"/api/v1/admin/mcp-keys/{made['id']}/revoke", headers=admin_headers)
    assert again.status_code == 409
    actions = [e.action for e in db.query(AuditEvent).order_by(AuditEvent.id)]
    assert actions[-2:] == ["mcp_key.create", "mcp_key.revoke"]
    assert made["key"] not in str([(e.before, e.after, e.summary) for e in db.query(AuditEvent)])


def test_mcp_needs_a_valid_key(client, admin_headers):
    made = make_key(client, admin_headers)
    init = {
        "protocolVersion": PROTOCOL,
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "1"},
    }
    r = rpc(client, None, "initialize", init)
    assert r.status_code == 401 and "Bearer" in r.headers["www-authenticate"]
    assert rpc(client, "lmn_wrong", "initialize", init).status_code == 401
    assert rpc(client, "not-a-key", "initialize", init).status_code == 401
    ok = rpc(client, made["key"], "initialize", init)
    assert ok.status_code == 200, ok.text
    assert ok.json()["result"]["serverInfo"]["name"] == "LUMINA"
    assert "Confirmed, Hypothesis or Ruled out" in ok.json()["result"]["instructions"]
    # Another site's page can't use it (DNS rebinding), even with a key.
    foreign = rpc(client, made["key"], "initialize", init, Origin="https://evil.example")
    assert foreign.status_code == 403
    client.post(f"/api/v1/admin/mcp-keys/{made['id']}/revoke", headers=admin_headers)
    assert rpc(client, made["key"], "initialize", init).status_code == 401


def test_tools_and_prompt(client, admin_headers):
    key = make_key(client, admin_headers)["key"]
    tools = rpc(client, key, "tools/list").json()["result"]["tools"]
    assert {t["name"] for t in tools} == TOOLS
    assert not any("admin" in t["name"] or "ask" in t["name"] for t in tools)  # M-2
    start = next(t for t in tools if t["name"] == "start_investigation")
    assert set(start["inputSchema"]["required"]) == {"project"}
    prompts = rpc(client, key, "prompts/list").json()["result"]["prompts"]
    assert [p["name"] for p in prompts] == ["investigate"]


# -- the whole flow ----------------------------------------------------------------------------


@pytest.fixture
def demo(client, admin_headers):
    model = client.post(
        "/api/v1/admin/models",
        json={"name": "Demo", "deployment": "demo", "context_window": 200_000, "provider": "demo"},
        headers=admin_headers,
    ).json()
    project = client.post(
        "/api/v1/admin/projects",
        json={
            "key": "SUZ",
            "name": "Suzuki",
            "tracker_type": "jira",
            "default_model_id": model["id"],
        },
        headers=admin_headers,
    ).json()
    r = client.put(
        f"/api/v1/admin/projects/{project['id']}/tracker",
        json={"mode": "demo"},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    return make_key(client, admin_headers)["key"]


def test_whole_flow_from_an_mcp_client(client, admin_headers, run_jobs, settings, db, demo):
    key = demo
    projects = call(client, key, "list_projects")
    assert projects["you"] == "Asha Rao"
    assert projects["projects"][0]["key"] == "SUZ" and projects["models"] == ["Demo"]

    ticket = call(client, key, "fetch_ticket", project="suz", ticket="SUZ-4821")
    assert ticket["key"] == "SUZ-4821" and ticket["earlier_investigations"] == []
    suggested = [a["filename"] for a in ticket["attachments"] if a["suggested"]]
    assert suggested and all(a["id"] for a in ticket["attachments"])

    # The first try queues the downloads; LUMINA's jobs fetch and open them.
    first = call(
        client, key, "start_investigation", project="SUZ", ticket="SUZ-4821", wait_seconds=0
    )
    assert first["outcome"] == "files_not_ready" and first["waiting_for"]
    run_jobs()
    files = call(client, key, "list_files", project="SUZ", ticket="SUZ-4821", wait_seconds=0)
    assert files["ready"], files
    picks = [f["pick"] for s in files["sources"] for f in s["files"] if f["suggested"]]
    assert picks and all(p.startswith("ticket/") for p in picks)
    narrowed = call(
        client, key, "list_files", project="SUZ", ticket="SUZ-4821", filter="http", wait_seconds=0
    )
    assert all("http" in f["pick"] for s in narrowed["sources"] for f in s["files"])
    assert "not a file" in call_error(
        client, key, "start_investigation", project="SUZ", ticket="SUZ-4821", files=["nope.log"]
    )

    started = call(
        client,
        key,
        "start_investigation",
        project="SUZ",
        ticket="SUZ-4821",
        files=picks[:2],
        request="Look at the token refresh.",
        wait_seconds=0,
    )
    assert started["outcome"] == "started", started
    assert started["started_by"] == "Asha Rao" and started["agent"] == "rca"
    assert started["link"].endswith(f"/investigations/{started['id']}")
    assert len(started["files"]) == 2
    inv_id = started["id"]
    assert db.get(Investigation, inv_id).started_via == "mcp"

    run_jobs()  # copies the inputs and queues the first turn (an MCP turn)
    running = call(client, key, "get_status", investigation_id=inv_id)
    assert running["status"] == "queued" and not running["done"]
    assert running["turns"][0]["via"] == "mcp"
    run_turns(settings)

    done = call(client, key, "get_status", investigation_id=inv_id, wait_seconds=5)
    assert done["done"] and done["status"] == "completed", done
    assert "question" not in done  # no questions on MCP turns
    assert done["last_reply"] and done["report_version"] == 1
    assert any(e["kind"] == "report" and e["version"] == 1 for e in done["events"])
    assert "report_link" in done
    nothing_new = call(client, key, "get_status", investigation_id=inv_id, after=done["after"])
    assert nothing_new["events"] == []

    report = call(client, key, "get_report", investigation_id=inv_id)
    assert report["version"] == 1 and report["root_cause_label"] in ("confirmed", "hypothesis")
    assert report["link"].endswith(f"/investigations/{inv_id}/report/1")
    assert report["items"][0]["item"] == "root_cause"
    full = call(client, key, "get_report", investigation_id=inv_id, full=True)
    assert full["content"]["root_cause"]
    views = client.get(f"/api/v1/investigations/{inv_id}/reports/1/views").json()
    assert views[0]["viewer"] == "Asha Rao" and views[0]["kind"] == "mcp"

    # A review relabels the root cause and makes v2.
    reviewed = call(
        client,
        key,
        "review_report",
        investigation_id=inv_id,
        version=1,
        changes=[{"item": "root_cause", "label": "hypothesis", "why": "not reproduced"}],
        comment="Check the radio log too.",
    )
    assert reviewed["turn"] == 2
    run_turns(settings)
    after = call(client, key, "get_status", investigation_id=inv_id, after=reviewed["after"])
    assert after["report_version"] == 2 and after["turns"][-1]["via"] == "mcp"
    assert any(e["kind"] == "message" and e["from"] == "Asha Rao" for e in after["events"])

    msg = call(client, key, "send_message", investigation_id=inv_id, text="Anything on CAN?")
    assert msg["turn"] == 3
    run_turns(settings)
    replied = call(client, key, "get_status", investigation_id=inv_id, after=msg["after"])
    assert replied["done"] and replied["last_reply"]

    # Add FTA over MCP: the next report is RCA + FTA.
    fta = call(client, key, "add_fta", investigation_id=inv_id)
    run_turns(settings)
    upgraded = call(client, key, "get_status", investigation_id=inv_id, after=fta["after"])
    assert upgraded["agent"] == "rca_fta"
    latest = call(client, key, "get_report", investigation_id=inv_id)
    assert latest["template"].startswith("lumina-rca-fta") and latest["fault_tree"]["events"]

    # The ticket now has an earlier investigation: "ask" returns it instead of starting.
    again = call(client, key, "start_investigation", project="SUZ", ticket="SUZ-4821")
    assert again["outcome"] == "already_investigated"
    assert again["earlier_investigations"][0]["id"] == inv_id
    seen = call(client, key, "fetch_ticket", project="SUZ", ticket="SUZ-4821")
    assert seen["earlier_investigations"][0]["id"] == inv_id

    found = call(client, key, "search_investigations", project="SUZ")
    assert found["total"] == 1 and found["investigations"][0]["id"] == inv_id
    assert "Nothing is running" in call_error(
        client, key, "cancel_investigation", investigation_id=inv_id
    )


def test_uploads_and_cancel_rules(client, admin_headers, run_jobs, settings, demo):
    key = demo
    up = call(
        client,
        key,
        "upload_text",
        project="SUZ",
        filename="device.log",
        text="12-10 10:14:03.100  1234  1250 E Http: token refresh failed: http 401\n",
    )
    run_jobs()
    listed = call(client, key, "list_files", project="SUZ", uploads=[up["upload_id"]])
    assert listed["ready"] and listed["sources"][0]["files"][0]["pick"] == "uploads/device.log"

    big = call(client, key, "create_upload", project="SUZ", filename="trace.log", size=5)
    assert big["commands"][0].startswith("curl -sf -X PUT --data-binary @")
    url = f"/api/v1/uploads/{big['upload_id']}"
    assert url + "?offset=0" in big["commands"][0]
    client.put(f"{url}?offset=0", content=b"hello")
    client.post(f"{url}/complete")
    run_jobs()

    started = call(
        client,
        key,
        "start_investigation",
        project="SUZ",
        description="Upload stops after the token expires.",
        uploads=[up["upload_id"], big["upload_id"]],
        files=["uploads/device.log"],
        agent="rca_fta",
    )
    assert started["outcome"] == "started" and started["agent"] == "rca_fta"
    assert started["files"] == ["uploads/device.log"]
    run_jobs()

    # Only the person who started it can cancel it.
    other = make_key(client, admin_headers, "Ravi K")["key"]
    assert "Only Asha Rao" in call_error(
        client, other, "cancel_investigation", investigation_id=started["id"]
    )
    assert call(client, key, "cancel_investigation", investigation_id=started["id"]) == {
        "cancelled_turns": 1
    }
    assert "not an investigation id" in call_error(
        client, key, "get_status", investigation_id="SUZ-1"
    )
    # A web app user sees who started it and that it came over MCP.
    inv = client.get(f"/api/v1/investigations/{started['id']}", headers=USER).json()
    assert inv["started_by"] == "Asha Rao" and inv["started_via"] == "mcp"
