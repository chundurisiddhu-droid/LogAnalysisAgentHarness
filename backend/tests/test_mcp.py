"""Phase 8: the MCP server at /mcp (docs/11). MCP keys made by the LUMINA Admin, the key
check, the tools, and the whole flow from an MCP client with the demo tracker and model."""

import re
import shutil
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from agent_helpers import connect, run_turns
from conftest import USER
from sqlalchemy import func, select, update

from lumina.harness import trace
from lumina.mcp import details
from lumina.models import (
    AuditEvent,
    FeedbackAnswer,
    Investigation,
    McpKey,
    Project,
    Report,
    Turn,
)
from lumina.services import investigations

PROTOCOL = "2025-11-25"
TOOLS = {
    "list_projects",
    "fetch_ticket",
    "list_files",
    "upload_text",
    "create_upload",
    "start_investigation",
    "stop_and_report",
    "get_status",
    "get_report",
    "send_message",
    "review_report",
    "cancel_investigation",
    "rate_root_cause",
    "search_investigations",
    "get_investigation",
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
    # A client that asks before a tool runs shows its title. Only one tool can lose something.
    assert all(t["title"] for t in tools)
    hints = {t["name"]: t["annotations"] for t in tools}
    assert [n for n, h in hints.items() if h.get("destructiveHint", not h["readOnlyHint"])] == [
        "cancel_investigation"
    ]
    start = next(t for t in tools if t["name"] == "start_investigation")
    assert set(start["inputSchema"]["required"]) == {"project"}
    prompts = rpc(client, key, "prompts/list").json()["result"]["prompts"]
    assert [p["name"] for p in prompts] == ["investigate"]


def test_an_assistant_reads_every_word(client, admin_headers):
    """Claude Code cuts the instructions of a server, and each tool's text, after 2 KB."""
    key = make_key(client, admin_headers)["key"]
    init = {
        "protocolVersion": PROTOCOL,
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "1"},
    }
    said = rpc(client, key, "initialize", init).json()["result"]["instructions"]
    assert len(said.encode()) < 2000 and said.endswith("Never answer it yourself.")
    assert "never add confidence scores" in said and "link to the report" in said
    for tool in rpc(client, key, "tools/list").json()["result"]["tools"]:
        assert len(tool["description"].encode()) < 2000, tool["name"]
        assert tool["name"] in said  # what it is for, and when


def test_the_guide_in_the_web_app_names_every_tool():
    """People read about the tools at /guide/mcp: a new one must be explained there too."""
    guide = Path(__file__).parents[2] / "frontend" / "src" / "mcpTools.ts"
    names = re.findall(r'\bname: "(\w+)"', guide.read_text(encoding="utf-8"))
    assert len(names) == len(set(names)) and set(names) == TOOLS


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
            "agent_choice": True,
        },
        headers=admin_headers,
    ).json()
    connect(client, admin_headers, project)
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
    assert started["started_by"] == "Asha Rao" and started["agent"] == "flow"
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

    latest = call(client, key, "get_report", investigation_id=inv_id)
    assert latest["template"].startswith("lumina-flow") and latest["fault_tree"]["events"]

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
    url = f"/api/v1/uploads/{big['upload_id']}"
    send, done = big["commands"]
    assert send.startswith('curl -sf -T "<path to trace.log>" "http') and f"{url}?offset=0" in send
    # Windows has no single quotes, and its PowerShell takes "curl" for something else.
    assert big["on_windows"] == [c.replace("curl ", "curl.exe ", 1) for c in (send, done)]
    assert "'" not in send + done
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
    )
    assert started["outcome"] == "started" and started["agent"] == "flow"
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


# -- past investigations -----------------------------------------------------------------------


def investigate(client, key: str, run_jobs, settings, **args: Any) -> str:
    """Investigate SUZ-4821 with the demo model to its end; the investigation's id."""
    call(client, key, "fetch_ticket", project="SUZ", ticket="SUZ-4821")
    ask = {"project": "SUZ", "ticket": "SUZ-4821", "mode": "new", "wait_seconds": 0, **args}
    started = call(client, key, "start_investigation", **ask)
    if started["outcome"] == "files_not_ready":
        run_jobs()
        started = call(client, key, "start_investigation", **ask)
    assert started["outcome"] == "started", started
    run_jobs()
    run_turns(settings)
    return started["id"]


def test_details_of_a_past_investigation(client, admin_headers, run_jobs, settings, db, demo):
    key = demo
    inv_id = investigate(client, key, run_jobs, settings, request="Look at USB.")
    turns = db.scalar(select(func.count()).select_from(Turn))

    # By ticket: the report with the lines it cites, the fault tree and the input files.
    got = call(client, key, "get_investigation", investigation="suz-4821")
    assert got["id"] == inv_id and got["status"] == "completed" and got["ticket"] == "SUZ-4821"
    assert got["request"] == "Look at USB." and "USB stick" in got["description"]
    assert got["report_link"].endswith(f"/investigations/{inv_id}/report/1")
    assert [v["version"] for v in got["report_versions"]] == [1]
    sections = got["report"]["sections"]
    order = list(sections)
    assert order.index("summary") < order.index("root_cause") < order.index("findings")
    assert "fault_tree" not in sections  # it is a part of its own
    cited = sections["root_cause"]["evidence_for"][0]["refs"][0]
    first = got["evidence"]["items"][0]
    assert first["ref"] == cited and "root_cause" in first["cited_by"]
    line = cited.rsplit(":", 1)[1]
    assert first["text"].startswith(f"{line} │ 12-10 ")
    tree = got["fault_tree"]
    assert tree["root_cause_event"] == sections["root_cause"]["event"]
    assert {e["id"] for e in tree["items"]} >= {tree["top"], tree["root_cause_event"]}
    assert all(f["path"].startswith("/inputs/ticket/") for f in got["files"]["items"])
    assert got["available"]["files"] == got["files"]["total"]
    assert not {"steps", "notes", "conversation"} & got.keys()  # only counted
    assert "confidence" not in str(got).lower()

    # The same one by id and by its links; the other parts on request.
    more = call(
        client,
        key,
        "get_investigation",
        investigation=inv_id,
        include=["steps", "notes", "conversation"],
    )
    assert got["available"]["steps"] == more["steps"]["total"]
    assert [s["n"] for s in more["steps"]["items"][:2]] == [1, 2]
    assert any(s["tool"] == "log_inventory" for s in more["steps"]["items"])
    assert any(s.get("sub_agent") == "branch-checker" for s in more["steps"]["items"])
    paths = [n["path"] for n in more["notes"]["items"]]
    assert "/notes/findings.md" in paths and "/notes/report-draft.json" not in paths
    chat = more["conversation"]["items"]
    assert [c["kind"] for c in chat] == ["report", "message"] and chat[1]["from"] == "LUMINA"
    assert got["available"]["conversation"] == 2 and "report" not in more
    by_link = call(client, key, "get_investigation", investigation=got["report_link"])
    assert by_link["id"] == inv_id and by_link["report_version"] == 1

    # Reading it starts nothing; reading its report is recorded like any other view.
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Turn)) == turns
    views = client.get(f"/api/v1/investigations/{inv_id}/reports/1/views").json()
    assert [(v["viewer"], v["kind"]) for v in views] == [("Asha Rao", "mcp")] * 2

    # The files of the investigation were cleaned up: only the notes are gone.
    shutil.rmtree(investigations.workspace(settings, uuid.UUID(inv_id)))
    after = call(client, key, "get_investigation", investigation="SUZ-4821")
    assert after["evidence"] == got["evidence"] and after["report"] == got["report"]
    assert after["available"]["notes"] == 0
    gone = call(
        client, key, "get_investigation", investigation="SUZ-4821", include=["notes", "steps"]
    )
    assert "no longer on the server" in gone["notes"]["note"]
    assert gone["steps"] == more["steps"]


def test_details_pick_the_right_investigation(
    client, admin_headers, run_jobs, settings, db, demo, monkeypatch
):
    key = demo
    done = investigate(client, key, run_jobs, settings)
    call(client, key, "review_report", investigation_id=done, version=1, comment="Check CAN too.")
    run_turns(settings)
    # A newer one without a report: cancelled before the agent started.
    ask = {"project": "SUZ", "ticket": "SUZ-4821", "mode": "new", "wait_seconds": 0}
    newer = call(client, key, "start_investigation", **ask)["id"]
    run_jobs()
    call(client, key, "cancel_investigation", investigation_id=newer)

    got = call(client, key, "get_investigation", investigation="SUZ-4821", project="SUZ")
    assert got["id"] == done and [o["id"] for o in got["other_investigations"]] == [newer]
    assert "fault_tree" in got
    empty = call(client, key, "get_investigation", investigation=newer)
    assert empty["status"] == "cancelled" and "report" not in empty
    assert empty["files"]["total"] > 0
    assert "Cancelled by Asha Rao" in empty["conversation"]["items"][-1]["text"]
    asked = call(client, key, "get_investigation", investigation=newer, include=["report"])
    assert asked["report"]["note"] == "This investigation has no report."

    latest = got["latest_version"]
    assert latest == 2
    old = call(client, key, "get_investigation", investigation="SUZ-4821", version=1)
    assert old["report_version"] == 1 and old["latest_version"] == 2
    assert old["report_link"].endswith("/report/1")
    assert "v9 doesn't exist" in call_error(
        client, key, "get_investigation", investigation="SUZ-4821", version=9
    )

    # Questions of a web app turn, with their answers.
    questions = [{"text": "Which build?", "options": ["A", "B"], "assumption": "A"}]
    inv = db.get(Investigation, uuid.UUID(done))
    trace.add(db, inv.id, None, "question", {"id": "q1", "questions": questions})
    answer = {"id": "q1", "by": "Ravi K", "skipped": False, "answers": [{"choices": ["B"]}]}
    trace.add(db, inv.id, None, "answer", answer)
    db.commit()
    chat = call(client, key, "get_investigation", investigation=done, include=["conversation"])
    question, answered = chat["conversation"]["items"][-2:]
    assert question["text"] == "- Which build? (A / B)"
    assert answered["from"] == "Ravi K" and answered["text"].endswith("- Which build? → B")

    # Long parts come in pages that together have everything once.
    monkeypatch.setattr(details, "PAGE", 2_000)
    seen, page = [], 1
    while True:
        part = call(
            client, key, "get_investigation", investigation=done, include=["steps"], page=page
        )
        assert ("description" in part) == (page == 1)
        seen += [s["n"] for s in part["steps"]["items"]]
        if page == part["steps"]["pages"]:
            break
        assert f"page={page + 1}" in part["next"]
        page += 1
    assert page > 1 and seen == list(range(1, part["steps"]["total"] + 1))
    assert f"the last one is {page}" in call_error(
        client, key, "get_investigation", investigation=done, include=["steps"], page=page + 1
    )
    monkeypatch.setattr(details, "TOTAL", 100)
    full = call(
        client, key, "get_investigation", investigation=done, include=["report", "steps", "notes"]
    )
    assert full["not_shown"] == ["steps", "notes"] and "steps" not in full
    assert "include=['steps', 'notes']" in full["next"]


def test_details_across_projects(client, admin_headers, run_jobs, settings, db, demo):
    key = demo
    error = call_error(client, key, "get_investigation", investigation="SUZ-4821")
    assert "no investigation of 'SUZ-4821'" in error
    assert "not found" in call_error(
        client, key, "get_investigation", investigation=str(uuid.uuid4())
    )
    inv_id = investigate(client, key, run_jobs, settings)
    suz = db.scalar(select(Project).where(Project.key == "SUZ"))
    other = Project(key="TOY", name="Toyota", tracker_type="jira", created_by="t")
    db.add(other)
    db.flush()
    db.add(
        Investigation(
            project_id=other.id,
            ticket_key="SUZ-4821",
            title="Same key",
            description="Same key, other tracker",
            agent="rca",
            model_name="Demo",
            status="failed",
            started_by="Ravi K",
        )
    )
    db.commit()
    link = "https://jira.example.com/browse/SUZ-4821"
    error = call_error(client, key, "get_investigation", investigation=link)
    assert "several projects (SUZ, TOY)" in error
    got = call(client, key, "get_investigation", investigation=link, project="toy")
    assert got["title"] == "Same key" and got["available"]["steps"] == 0
    suz.status = "locked"  # stops new work, not reading
    db.commit()
    assert call(client, key, "get_investigation", investigation=link, project="SUZ")["id"] == inv_id

    # A deleted project: its reports stay readable only if the admin kept them (P-4).
    client.delete(
        f"/api/v1/admin/projects/{suz.id}", params={"keep_reports": True}, headers=admin_headers
    )
    kept = call(client, key, "get_investigation", investigation=inv_id)
    assert kept["report"]["sections"]["summary"]
    db.expire_all()
    db.get(Project, suz.id).keep_reports = False
    db.commit()
    assert "not found" in call_error(client, key, "get_investigation", investigation=inv_id)
    only = call(client, key, "get_investigation", investigation="SUZ-4821")
    assert only["project"] == "TOY"


def test_pages_keep_items_whole():
    items = [{"text": "x" * n} for n in (10, 500, 10, 3_000, 10)]
    pages = details.pages_of(items, 600)
    assert [i for p in pages for i in p] == items
    assert [len(p) for p in pages] == [3, 1, 1]
    assert details.pages_of([], 600) == [[]]


def test_it_starts_without_files(client, run_jobs, demo):
    key = demo
    args = {"project": "SUZ", "wait_seconds": 0}
    made = call(client, key, "start_investigation", description="The uplink is down.", **args)
    assert made["outcome"] == "started" and made["files"] == []

    # With a ticket: its suggested files by default, none with an empty list.
    call(client, key, "fetch_ticket", project="SUZ", ticket="SUZ-4821")
    args["ticket"] = "SUZ-4821"
    first = call(client, key, "start_investigation", **args)
    assert first["outcome"] == "files_not_ready"
    made = call(client, key, "start_investigation", attachments=[], **args)
    assert made["outcome"] == "started" and made["files"] == []


def test_reports_of_the_older_agents_are_read(client, run_jobs, settings, demo):
    """They are only started in the web app now, where an admin lets people compare them."""
    r = client.post(
        "/api/v1/investigations",
        json={"project_key": "SUZ", "description": "The uplink stays down.", "agent": "fta"},
        headers=USER,
    )
    assert r.status_code == 201 and r.json()["agent"] == "fta", r.text
    run_jobs()
    run_turns(settings)
    asks = client.get(f"/api/v1/investigations/{r.json()['id']}").json()["question"]
    if asks:
        address = f"/api/v1/investigations/{r.json()['id']}/questions/{asks['id']}/answer"
        client.post(address, json={"answers": [], "skipped": True}, headers=USER)
        run_turns(settings)
    status = call(client, demo, "get_status", investigation_id=r.json()["id"])
    assert (status["status"], status["agent"]) == ("completed", "fta"), status
    report = call(client, demo, "get_report", investigation_id=r.json()["id"])
    assert report["template"] == "lumina-fta v3" and report["items"][0]["title"] == "Leading cause"


# -- was the root cause right? -------------------------------------------------------------------


def test_the_assistant_passes_on_if_the_cause_was_right(
    client, admin_headers, run_jobs, settings, db, demo
):
    key = demo
    first = investigate(client, key, run_jobs, settings)

    def start() -> dict[str, Any]:
        more = {"project": "SUZ", "description": "Another bug.", "wait_seconds": 0}
        return call(client, key, "start_investigation", **more)

    assert "ask_the_person" not in start()  # nobody knows it so soon
    long_ago = datetime.now(UTC) - timedelta(days=4)
    db.execute(update(Report).values(created_at=long_ago))
    db.commit()
    asked = start()["ask_the_person"]
    assert asked["investigation_id"] == first and "SUZ-4821 right" in asked["question"]
    assert asked["root_cause"] and asked["report_link"].endswith(f"/{first}/report/1")
    assert "ask_the_person" not in start()  # once a day, as in the web app

    rate = {"investigation_id": first}
    later = call(client, key, "rate_root_cause", verdict="not_known_yet", **rate)
    assert later["saved"] == "not_known_yet"
    words = "The supply came too late."
    said = call(client, key, "rate_root_cause", verdict="partly", comment=words, **rate)
    assert said == {"saved": "partly", "version": 1}
    row = db.scalars(select(FeedbackAnswer)).one()
    assert (row.answered_by, row.verdict, row.comment, row.place) == (
        "Asha Rao",
        "partly",
        words,
        "mcp",
    )
    call(client, key, "rate_root_cause", verdict="right", **rate)  # they know more now
    db.expire_all()
    assert db.scalars(select(FeedbackAnswer.verdict)).all() == ["right"]
    # Anyone may say it, but LUMINA waits only for the answer of whoever started it.
    other = make_key(client, admin_headers, "Ravi K")["key"]
    assert "asks only Asha Rao" in call_error(
        client, other, "rate_root_cause", verdict="not_known_yet", **rate
    )
    call(client, other, "rate_root_cause", verdict="wrong", **rate)


def test_the_persons_own_investigations(client, admin_headers, demo):
    other = make_key(client, admin_headers, "Asha R")["key"]  # a name that is nearly the same
    made = {}
    for key in (demo, other):
        args = {"project": "SUZ", "description": "It hangs.", "wait_seconds": 0}
        made[key] = call(client, key, "start_investigation", **args)["id"]
    for key in (demo, other):
        found = call(client, key, "search_investigations", mine=True, text="hangs")
        assert [i["id"] for i in found["investigations"]] == [made[key]]
    assert call(client, demo, "search_investigations", text="hangs")["total"] == 2


def test_send_message_adds_files(client, admin_headers, run_jobs, settings, demo):
    """What the report misses is uploaded and goes into the same investigation."""
    key = demo
    log = "12-10 10:14:02.100  1234  1251 E UPLINK  : HTTP 401 token expired\n" * 3
    up = call(client, key, "upload_text", project="SUZ", filename="tcu.log", text=log)
    assert "send_message" in up["next"]
    run_jobs()
    inv_id = call(
        client,
        key,
        "start_investigation",
        project="SUZ",
        description="Uploads stop.",
        uploads=[up["upload_id"]],
    )["id"]
    run_jobs()
    run_turns(settings)
    gaps = call(client, key, "get_report", investigation_id=inv_id)["gaps"]
    assert gaps[0]["missing"] == "A good-run log of the same scenario."

    more = call(client, key, "upload_text", project="SUZ", filename="good.log", text=log[:70])
    args = {"investigation_id": inv_id, "uploads": [more["upload_id"]], "gap": gaps[0]["missing"]}
    waiting = call(client, key, "send_message", **args, wait_seconds=0)
    assert waiting["outcome"] == "files_not_ready" and "good.log" in waiting["waiting_for"][0]
    assert "send_message again" in waiting["next"]
    run_jobs()
    sent = call(client, key, "send_message", **args, text="Here is a good run.")
    assert sent["outcome"] == "sent" and sent["files"] == ["/inputs/uploads/good.log"]
    run_turns(settings)
    after = call(client, key, "get_status", investigation_id=inv_id, after=sent["after"])
    mine = next(e for e in after["events"] if e["kind"] == "message")
    assert mine["files"] == ["/inputs/uploads/good.log"]
    assert any(e["kind"] == "files_added" and "1 new file" in e["text"] for e in after["events"])
    # The demo agent took it out of the list and made the next version.
    assert after["report_version"] == 2 and "I listed the new files (1)" in after["last_reply"]
    left = call(client, key, "get_report", investigation_id=inv_id)["gaps"]
    assert left and gaps[0]["missing"] not in [g["missing"] for g in left]
    shown = call(
        client, key, "get_investigation", investigation=inv_id, include=["files", "conversation"]
    )
    added = shown["files"]["items"][1] if isinstance(shown["files"], dict) else shown["files"][1]
    assert (added["added_by"], added["added_in_turn"]) == ("Asha Rao", 2)
    assert added["for_gap"] == gaps[0]["missing"]

    assert "already" in call_error(client, key, "send_message", **args)
    assert "Write a message" in call_error(client, key, "send_message", investigation_id=inv_id)
    lost = {"investigation_id": inv_id, "files": ["uploads/good.log"], "text": "x"}
    assert "Name the uploads" in call_error(client, key, "send_message", **lost)
    att = {"investigation_id": inv_id, "attachments": ["x.log"], "text": "x"}
    assert "need a ticket" in call_error(client, key, "send_message", **att)
