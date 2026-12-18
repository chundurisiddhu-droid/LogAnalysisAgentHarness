"""Phase 3: agent turns with a scripted model, the trace, questions, cancel, recovery, cost."""

import json
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any, ClassVar

import httpx
import pytest
from conftest import USER
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from sqlalchemy import select, update

from lumina.db import get_sessionmaker
from lumina.harness import llm, runner, turns
from lumina.models import AuditEvent, Investigation, Turn

LOG = (
    b"12-10 08:02:11.402  1234  1250 I UPLINK  : session start id=42\n"
    b"12-10 08:02:12.000  1234  1250 W UPLINK  : retry 1 after 500 ms\n"
    + b"".join(
        b"12-10 09:%02d:%02d.000  1234  1250 I UPLINK  : heartbeat ok\n" % (i // 60, i % 60)
        for i in range(300)
    )
    + b"12-10 10:14:02.100  1234  1251 E UPLINK  : HTTP 401 token expired 0xdeadbeef\n"
    b"12-10 10:14:03.100  1234  1251 E AndroidRuntime: FATAL EXCEPTION: main\n"
    b"12-10 10:14:03.101  1234  1251 E AndroidRuntime: java.lang.IllegalStateException: no token\n"
    b"12-10 10:14:03.102  1234  1251 E AndroidRuntime: \tat com.demo.Token.check(Token.java:212)\n"
    b"12-10 10:15:02.100  1234  1251 E UPLINK  : HTTP 401 token expired 0xfeedbeef\n"
)

Step = AIMessage | Callable[[list[BaseMessage]], AIMessage] | Exception


def call(name: str, args: dict[str, Any] | None = None, i: int = 0) -> dict[str, Any]:
    return {"name": name, "args": args or {}, "id": f"call-{name}-{i}", "type": "tool_call"}


class Scripted(BaseChatModel):
    """A model that answers from a script; it records what it was given."""

    script: ClassVar[list[Any]] = []
    seen: ClassVar[list[list[BaseMessage]]] = []
    tool_names: ClassVar[list[str]] = []
    cost: ClassVar[str | None] = "0.01"

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _get_ls_params(self, stop=None, **kwargs):  # noqa: ANN001, ANN003, ANN202
        params = super()._get_ls_params(stop=stop, **kwargs)
        params["ls_provider"] = llm.PROVIDER
        return params

    def bind_tools(self, tools, **kwargs):  # noqa: ANN001, ANN003, ANN201
        Scripted.tool_names[:] = [getattr(t, "name", None) or t.get("name") for t in tools]
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # noqa: ANN001, ANN003, ANN202
        Scripted.seen.append(list(messages))
        if not Scripted.script:
            step: Step = AIMessage(content="Nothing left in the script.")
        else:
            step = Scripted.script.pop(0)
        if isinstance(step, Exception):
            raise step
        message = step(messages) if callable(step) else step.model_copy()
        message.usage_metadata = {"input_tokens": 1000, "output_tokens": 50, "total_tokens": 1050}
        if self.cost is not None:
            message.response_metadata = {"lumina_cost": self.cost}
        return ChatResult(generations=[ChatGeneration(message=message)])


@pytest.fixture
def model(monkeypatch) -> type[Scripted]:
    Scripted.script = []
    Scripted.seen = []
    Scripted.tool_names = []
    monkeypatch.setattr(runner, "model_factory", lambda m, cfg, key: Scripted())
    return Scripted


@pytest.fixture
def project(client, admin_headers):
    m = client.post(
        "/api/v1/admin/models",
        json={"name": "Model A", "deployment": "gpt-a", "context_window": 400_000},
        headers=admin_headers,
    ).json()
    r = client.post(
        "/api/v1/admin/projects",
        json={"key": "SUZ", "name": "Suzuki", "tracker_type": "jira", "default_model_id": m["id"]},
        headers=admin_headers,
    )
    assert r.status_code == 201, r.text
    return {**r.json(), "model": m}


def upload(client, name: str, data: bytes) -> dict:
    r = client.post(
        "/api/v1/uploads",
        json={"project_key": "SUZ", "filename": name, "size": len(data)},
        headers=USER,
    ).json()
    client.put(f"/api/v1/uploads/{r['id']}?offset=0", content=data, headers=USER)
    return client.post(f"/api/v1/uploads/{r['id']}/complete", headers=USER).json()


def start(client, run_jobs, data: bytes = LOG, name: str = "tcu_main.log", **extra) -> dict:
    up = upload(client, name, data)
    run_jobs()
    r = client.post(
        "/api/v1/investigations",
        json={
            "project_key": "SUZ",
            "description": "Upload stops after the token expires.",
            "agent": "rca",
            "files": [{"source": "upload", "id": up["id"]}],
            **extra,
        },
        headers=USER,
    )
    assert r.status_code == 201, r.text
    run_jobs()  # prepares the inputs and queues the first turn
    inv = client.get(f"/api/v1/investigations/{r.json()['id']}").json()
    assert inv["status"] == "queued", inv["status_detail"]
    assert [t["kind"] for t in inv["turns"]] == ["start"]
    return inv


def run_turns(settings) -> int:
    return turns.run_all(get_sessionmaker(), settings)


def events(client, inv_id: str) -> list[dict]:
    return client.get(f"/api/v1/investigations/{inv_id}/events").json()["events"]


def kinds(evts: list[dict]) -> list[str]:
    return [e["kind"] for e in evts]


def last_tool_message(messages: list[BaseMessage]) -> str:
    return next(str(m.content) for m in reversed(messages) if isinstance(m, ToolMessage))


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
    assert found.startswith("2 matching lines")
    assert "/inputs/uploads/tcu_main.log:303 │" in found

    evts = events(client, inv["id"])
    ks = kinds(evts)
    assert ks[0] == "turn_queued" and ks[1] == "turn_started"
    assert ks.count("model_call") == 4 and ks[-1] == "turn_finished"
    assert "plan" in ks and "notes" in ks
    calls = [e["data"] for e in evts if e["kind"] == "tool_call"]
    assert [c["n"] for c in calls] == [1, 2, 3, 4, 5]
    results = {e["data"]["n"]: e["data"] for e in evts if e["kind"] == "tool_result"}
    assert results[5]["error"] is True and "permission denied" in results[5]["preview"]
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
    assert "token expired" in (root / "history/tool-results/3.txt").read_text()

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
    assert preview.startswith("Result too large (3,001 lines")
    assert "Saved to /history/tool-results/1.txt" in preview
    assert "matches per file: /inputs/uploads/tcu_main.log 3,000" in preview
    assert "… lines" in preview and len(preview) < 5000 * 4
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
    turns.post_message(db, row, "Claude via MCP", "Any news?", channel="mcp")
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
    turns.post_message(db, row, "Test User", "second")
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


def test_cost_lookup():
    from lumina.harness.config import ProxyConfig

    cfg = ProxyConfig(cost_field="billing.total")
    assert llm.find_cost({"billing": {"total": 1.5}}, {}, cfg) == Decimal("1.5")
    assert llm.find_cost({"usage": {"billing": {"total": "2"}}}, {}, cfg) == Decimal("2")
    assert llm.find_cost({}, {"X-Cost": "3"}, ProxyConfig(cost_header="x-cost")) == Decimal("3")
    assert llm.find_cost({"usage": {}}, {}, ProxyConfig()) is None
