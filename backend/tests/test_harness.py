"""Phase 3: agent turns with a scripted model, the trace, questions, cancel, recovery, cost."""

import json
import uuid
from decimal import Decimal

import httpx
import pytest
from agent_helpers import (
    call,
    events,
    kinds,
    last_tool_message,
    run_turns,
    start,
)
from conftest import USER
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage
from sqlalchemy import select, update

from lumina.db import get_sessionmaker
from lumina.harness import llm, runner, turns
from lumina.models import AuditEvent, Investigation, Turn
from lumina.services.people import Caller


def test_a_turn_uses_tools_keeps_notes_and_records_the_trace(
    client, project, run_jobs, settings, model
):
    inv = start(client, run_jobs)
    model.script = [
        AIMessage(
            content="Plan first.",
            tool_calls=[
                call(
                    "write_todos",
                    {"todos": [{"content": "Find the window", "status": "in_progress"}]},
                ),
                call("log_inventory"),
            ],
        ),
        AIMessage(
            content="",
            tool_calls=[call("log_search", {"pattern": "token expired", "start": "10:00"})],
        ),
        AIMessage(
            content="",
            tool_calls=[
                call(
                    "write_file",
                    {"file_path": "/notes/findings.md", "content": "# Findings\n401 at L303"},
                ),
                call("write_file", {"file_path": "/inputs/sneaky.md", "content": "no"}, 1),
            ],
        ),
        AIMessage(content="Root cause (Hypothesis): the token expires before the upload."),
    ]
    assert run_turns(settings) == 1

    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "completed", got["status_detail"]
    assert got["turns"][0]["status"] == "done"
    assert got["cost"] == pytest.approx(0.04) and got["input_tokens"] == 4000
    assert got["output_tokens"] == 200 and got["cost_missing"] is False

    # The model got LUMINA's prompt, the ticket and the tools, but no shell and no sub-agent.
    first = model.seen[0]
    assert isinstance(first[0], SystemMessage) and "Evidence rules" in first[0].text
    assert "Upload stops after the token expires." in first[1].content
    assert "/inputs/uploads/tcu_main.log" in first[1].content
    assert {"log_search", "log_slice", "error_groups", "ask_user", "write_todos"} <= set(
        model.tool_names
    )
    assert "execute" not in model.tool_names and "task" not in model.tool_names

    inventory = last_tool_message(model.seen[1])
    assert "/inputs/uploads/tcu_main.log · 307 lines · logcat" in inventory
    found = last_tool_message(model.seen[2])
    assert found.startswith(
        "[tool result #3]\n2 matching lines\n/inputs/uploads/tcu_main.log:\n  303: 12-10 10:14"
    )
    assert "delete" not in model.tool_names

    evts = events(client, inv["id"])
    ks = kinds(evts)
    assert ks[0] == "turn_queued" and ks[1] == "turn_started"
    assert ks.count("model_call") == 4 and ks[-1] == "turn_finished"
    assert "plan" in ks and "notes" in ks
    calls = [e["data"] for e in evts if e["kind"] == "tool_call"]
    # Calls of one step run in parallel, so their events can come in either order.
    assert sorted(c["n"] for c in calls) == [1, 2, 3, 4, 5]
    results = {e["data"]["n"]: e["data"] for e in evts if e["kind"] == "tool_result"}
    # The two writes run in parallel, so either may be #4.
    sneaky = next(c["n"] for c in calls if "sneaky" in str(c["args"]))
    assert results[sneaky]["error"] is True and "permission denied" in results[sneaky]["preview"]
    reply = [e["data"] for e in evts if e["kind"] == "message"]
    assert reply == [
        {
            "role": "agent",
            "author": "LUMINA",
            "text": "Root cause (Hypothesis): the token expires before the upload.",
            "turn": 1,
        }
    ]
    last_call = [e["data"] for e in evts if e["kind"] == "model_call"][-1]
    assert last_call["totals"]["cost"] == pytest.approx(0.04)

    root = settings.data_dir / "investigations" / inv["id"]
    assert (root / "notes/findings.md").read_text().startswith("# Findings")
    assert not (root / "inputs/sneaky.md").exists()
    saved = (root / "history/tool-results/3.txt").read_text()  # each line stands on its own
    assert saved.startswith("2 matching lines\n/inputs/uploads/tcu_main.log:303 │ 12-10 10:14")

    notes = client.get(f"/api/v1/investigations/{inv['id']}/notes").json()
    assert [n["path"] for n in notes] == ["/notes/findings.md"]
    listing = client.get(f"/api/v1/investigations/{inv['id']}/workspace").json()
    assert {e["name"] for e in listing} == {"inputs", "notes", "history"}
    hidden = client.get(f"/api/v1/investigations/{inv['id']}/workspace?path=/.lumina")
    assert hidden.status_code == 404
    escape = client.get(f"/api/v1/investigations/{inv['id']}/workspace/file?path=/../../x")
    assert escape.status_code == 404
    usage = client.get(f"/api/v1/investigations/{inv['id']}/usage").json()
    assert usage["total"]["calls"] == 4 and usage["turns"][0]["key"] == "Turn 1"

    # A chat message starts the next turn, which sees the earlier conversation.
    r = client.post(
        f"/api/v1/investigations/{inv['id']}/messages",
        json={"text": "Check 10:15 too."},
        headers=USER,
    )
    assert r.status_code == 201 and r.json()["number"] == 2
    model.script = [AIMessage(content="10:15 shows the same 401.")]
    run_turns(settings)
    seen = model.seen[-1]
    assert any("Root cause (Hypothesis)" in str(m.content) for m in seen)
    assert "Test User wrote:\n\nCheck 10:15 too." in str(seen[-1].content)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "completed" and len(got["turns"]) == 2


def test_big_results_go_to_a_file_with_a_preview(client, project, run_jobs, settings, model):
    noisy = b"".join(
        b"12-10 10:%02d:%02d.000  1234  1250 E UPLINK  : HTTP 401 token expired request=%d\n"
        % (i // 60 % 60, i % 60, i)
        for i in range(3000)
    )
    inv = start(client, run_jobs, noisy)
    model.script = [
        AIMessage(content="", tool_calls=[call("log_search", {"pattern": "401"})]),
        AIMessage(content="", tool_calls=[call("read_file", {"file_path": "/notes/none.md"})]),
        AIMessage(content="Done."),
    ]
    run_turns(settings)
    preview = last_tool_message(model.seen[1])
    assert preview.startswith("[tool result #1]\nResult too large (3,001 lines")
    assert "Saved to /history/tool-results/1.txt" in preview
    assert "matches per file: /inputs/uploads/tcu_main.log 3,000" in preview
    # 3,000 lines that say the same are shown three times and counted.
    assert preview.count("token expired") == 3 and len(preview) < 2000
    assert "  ⋮ 2,997 more like the lines above, to line 3000" in preview
    full = (
        settings.data_dir / "investigations" / inv["id"] / "history/tool-results/1.txt"
    ).read_text()
    assert full.count("\n") == 3000


def test_a_question_pauses_the_turn_and_the_answer_resumes_it(
    client, project, run_jobs, settings, model
):
    inv = start(client, run_jobs)
    other = start(client, run_jobs, name="other.log")
    question = {
        "text": "Does it happen every time?",
        "why": "Every time points to a fixed condition.",
        "options": ["Every time", "Sometimes"],
        "assumption": "Sometimes",
    }
    model.script = [
        AIMessage(content="", tool_calls=[call("ask_user", {"questions": [question]})]),
        AIMessage(content="Other investigation done."),
        lambda messages: AIMessage(content="Thanks: " + last_tool_message(messages)),
    ]
    # The first turn pauses; its worker is free, so the other investigation runs.
    assert run_turns(settings) == 2
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "waiting"
    assert got["question"]["questions"][0]["text"] == "Does it happen every time?"
    assert client.get(f"/api/v1/investigations/{other['id']}").json()["status"] == "completed"

    blocked = client.post(
        f"/api/v1/investigations/{inv['id']}/messages", json={"text": "hello"}, headers=USER
    )
    assert blocked.status_code == 409 and "answer" in blocked.json()["detail"]
    empty = client.post(
        f"/api/v1/investigations/{inv['id']}/questions/{got['question']['id']}/answer",
        json={"answers": [{"choices": ["Not an option"]}]},
        headers=USER,
    )
    assert empty.status_code == 422
    r = client.post(
        f"/api/v1/investigations/{inv['id']}/questions/{got['question']['id']}/answer",
        json={"answers": [{"choices": ["Every time"], "text": "after 45 min sleep"}]},
        headers={"X-Lumina-User": "Bench tester"},
    )
    assert r.status_code == 200, r.text
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["status"] == "queued"
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "completed" and got["question"] is None
    reply = [e["data"]["text"] for e in events(client, inv["id"]) if e["kind"] == "message"][-1]
    assert "Bench tester answered" in reply
    assert "Every time — after 45 min sleep" in reply
    ks = kinds(events(client, inv["id"]))
    assert ks.count("tool_call") == 1 and "question" in ks and "answer" in ks
    again = client.post(
        f"/api/v1/investigations/{inv['id']}/questions/{uuid.uuid4()}/answer",
        json={"skipped": True},
        headers=USER,
    )
    assert again.status_code == 404


def test_mcp_turns_never_offer_ask_user(client, project, run_jobs, settings, model, db):
    inv = start(client, run_jobs)
    model.script = [AIMessage(content="First reply.")]
    run_turns(settings)
    row = db.get(Investigation, inv["id"])
    turns.post_message(db, row, Caller("Claude via MCP"), "Any news?", channel="mcp")
    model.script = [AIMessage(content="Assumed the most likely reading.")]
    run_turns(settings)
    assert "ask_user" not in model.tool_names
    assert "Nobody can answer during this turn" in model.seen[-1][0].text


def test_cancel_stops_a_running_turn_and_the_next_message_continues(
    client, project, run_jobs, settings, model, db
):
    inv = start(client, run_jobs)
    refused = client.post(
        f"/api/v1/investigations/{inv['id']}/cancel", headers={"X-Lumina-User": "Someone else"}
    )
    assert refused.status_code == 409 and "Test User" in refused.json()["detail"]

    def cancel_now(messages: list[BaseMessage]) -> AIMessage:
        # The starter presses Cancel while the model works.
        with get_sessionmaker()() as s:
            s.execute(update(Turn).values(cancel_requested_by="Test User"))
            s.commit()
        return AIMessage(content="", tool_calls=[call("log_inventory")])

    model.script = [cancel_now]
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "cancelled" and got["turns"][0]["error"] == "Cancelled by Test User."

    r = client.post(
        f"/api/v1/investigations/{inv['id']}/messages", json={"text": "Go on."}, headers=USER
    )
    assert r.status_code == 201
    model.script = [AIMessage(content="Continuing.")]
    run_turns(settings)
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["status"] == "completed"

    # Queued turns are dropped at once.
    client.post(f"/api/v1/investigations/{inv['id']}/messages", json={"text": "x"}, headers=USER)
    r = client.post(f"/api/v1/investigations/{inv['id']}/cancel", headers=USER)
    assert r.status_code == 200 and r.json() == {"turns": 1}
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["status"] == "cancelled"
    nothing = client.post(f"/api/v1/investigations/{inv['id']}/cancel", headers=USER)
    assert nothing.status_code == 409


def test_a_failed_turn_can_be_tried_again(client, project, run_jobs, settings, model):
    inv = start(client, run_jobs)
    model.script = [RuntimeError("proxy said 503")]
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "failed" and "proxy said 503" in got["status_detail"]
    r = client.post(f"/api/v1/investigations/{inv['id']}/retry", json={}, headers=USER)
    assert r.status_code == 201 and r.json()["kind"] == "retry"
    model.script = [AIMessage(content="Second try worked.")]
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "completed"
    # The retry continued the same conversation: the ticket message is still the first.
    assert "Upload stops after the token expires." in str(model.seen[-1][1].content)


def test_turns_cut_off_by_a_restart_continue(client, project, run_jobs, settings, model, db):
    inv = start(client, run_jobs)
    with get_sessionmaker()() as s:
        turn_id = turns.claim(s, "old-host:1")
    assert turn_id is not None
    assert turns.recover(db, live_workers={"new-host:2"}) == 1
    turn = db.get(Turn, turn_id)
    assert turn.status == "queued"
    model.script = [AIMessage(content="Done after restart.")]
    run_turns(settings)
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["status"] == "completed"


def test_one_turn_at_a_time_per_investigation(client, project, run_jobs, settings, model, db):
    inv = start(client, run_jobs)
    row = db.get(Investigation, inv["id"])
    turns.post_message(db, row, Caller("Test User"), "second")
    with get_sessionmaker()() as s:
        first = turns.claim(s, "w1")
    with get_sessionmaker()() as s:
        assert turns.claim(s, "w2") is None  # the second waits for the first
    numbers = dict(db.execute(select(Turn.id, Turn.number)).all())
    assert numbers[first] == 1


def test_the_demo_model_runs_a_whole_investigation(client, admin_headers, run_jobs, settings):
    demo = client.post(
        "/api/v1/admin/models",
        json={"name": "Demo", "deployment": "demo", "context_window": 200_000, "provider": "demo"},
        headers=admin_headers,
    ).json()
    assert demo["provider"] == "demo"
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
    inv = start(client, run_jobs)
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "waiting", got["status_detail"]
    client.post(
        f"/api/v1/investigations/{inv['id']}/questions/{got['question']['id']}/answer",
        json={"skipped": True},
        headers=USER,
    )
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "completed" and got["cost"] > 0
    reply = [e["data"]["text"] for e in events(client, inv["id"]) if e["kind"] == "message"][-1]
    assert "Demo model" in reply and "/inputs/uploads/tcu_main.log:" in reply
    notes = client.get(f"/api/v1/investigations/{inv['id']}/notes").json()
    assert "Most frequent errors" in notes[0]["content"]
    assert "skipped the questions" in notes[0]["content"]


def test_proxy_settings_and_a_real_turn_through_a_fake_proxy(
    client, admin_headers, project, run_jobs, settings, monkeypatch, db
):
    monkeypatch.setattr(runner, "remind_report", False)
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        body = {
            "id": "x",
            "object": "chat.completion",
            "created": 0,
            "model": "gpt-a",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "OK from the proxy."},
                }
            ],
            "usage": {
                "prompt_tokens": 1200,
                "completion_tokens": 30,
                "total_tokens": 1230,
                "cost": 0.0123,
            },
        }
        return httpx.Response(200, json=body, headers={"x-request-cost": "0.5"})

    monkeypatch.setattr(llm, "transport", httpx.MockTransport(handler))
    r = client.put(
        "/api/v1/admin/llm-proxy",
        json={"base_url": "https://llm.example.internal/", "key": "s3cret-key"},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["has_key"] is True and "key" not in r.json()
    assert r.json()["base_url"] == "https://llm.example.internal"
    audit = db.scalars(select(AuditEvent).where(AuditEvent.action == "llm_proxy.update")).one()
    assert "s3cret-key" not in json.dumps(audit.after) and audit.after["key_changed"] is True

    test = client.post(
        "/api/v1/admin/llm-proxy/test",
        json={"model_id": project["model"]["id"]},
        headers=admin_headers,
    ).json()
    assert test["ok"] is True and "Cost reported: 0.0123" in test["message"]
    assert calls[0].url.path == "/openai/deployments/gpt-a/chat/completions"
    assert calls[0].headers["api-key"] == "s3cret-key"

    inv = start(client, run_jobs)
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "completed", got["status_detail"]
    assert got["input_tokens"] == 1200 and got["cost"] == pytest.approx(0.0123)

    # The cost can come from a header instead.
    client.put(
        "/api/v1/admin/llm-proxy",
        json={"base_url": "https://llm.example.internal", "cost_header": "X-Request-Cost"},
        headers=admin_headers,
    )
    client.post(f"/api/v1/investigations/{inv['id']}/messages", json={"text": "more"}, headers=USER)
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["cost"] == pytest.approx(0.5123)


def test_a_turn_fails_clearly_without_a_proxy(client, project, run_jobs, settings):
    inv = start(client, run_jobs)
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "failed" and "LLM proxy is not set up" in got["status_detail"]


def test_harness_size_settings(client, admin_headers):
    assert client.get("/api/v1/admin/harness", headers=admin_headers).json() == {
        "large_output_tokens": 5000,
        "preview_tokens": 3000,
        "grace_calls": 5,
    }
    bad = client.put(
        "/api/v1/admin/harness",
        json={"large_output_tokens": 4000, "preview_tokens": 4000},
        headers=admin_headers,
    )
    assert bad.status_code == 422
    ok = client.put(
        "/api/v1/admin/harness",
        json={"large_output_tokens": 6000, "preview_tokens": 4000},
        headers=admin_headers,
    )
    assert ok.status_code == 200 and ok.json()["preview_tokens"] == 4000
    assert ok.json()["grace_calls"] == 5
    grace = client.put(
        "/api/v1/admin/harness",
        json={"large_output_tokens": 6000, "preview_tokens": 4000, "grace_calls": 25},
        headers=admin_headers,
    )
    assert grace.status_code == 422


def test_cost_lookup():
    from lumina.harness.config import ProxyConfig

    cfg = ProxyConfig(cost_field="billing.total")
    assert llm.find_cost({"billing": {"total": 1.5}}, {}, cfg) == Decimal("1.5")
    assert llm.find_cost({"usage": {"billing": {"total": "2"}}}, {}, cfg) == Decimal("2")
    assert llm.find_cost({}, {"X-Cost": "3"}, ProxyConfig(cost_header="x-cost")) == Decimal("3")
    assert llm.find_cost({"usage": {}}, {}, ProxyConfig()) is None
