"""Claude's own thinking, which it gets back with every call: the API refuses it when something
before it has changed (harness/thinking.py). ``claude_api`` checks it as the real API does."""

import pytest
from agent_helpers import events, run_turns, start
from claude_api import THINKING, Claude
from conftest import USER
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import update

from lumina.harness import runner
from lumina.harness.thinking import LuminaThinking, without_thinking
from lumina.models import LlmModel

API = "/api/v1/investigations"
REFUSED = "bound to a different conversation"


@pytest.fixture
def claude(project, monkeypatch) -> type[Claude]:
    Claude.script, Claude.requests, Claude.refused = [], [], []
    Claude.tied.clear()
    monkeypatch.setattr(
        runner, "model_factory", lambda m, cfg, key: Claude(model=m.deployment, api_key="none")
    )
    monkeypatch.setattr(runner, "remind_report", False)
    return Claude


@pytest.fixture
def other_model(client, admin_headers) -> str:
    r = client.post(
        "/api/v1/admin/models",
        json={"name": "Model B", "deployment": "claude-opus-5-6", "context_window": 400_000},
        headers=admin_headers,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def use(name: str, args: dict, n: int) -> dict:
    return {"type": "tool_use", "id": f"toolu_{n}", "name": name, "input": args}


def say(client, inv: dict, text: str, **extra) -> None:
    r = client.post(f"{API}/{inv['id']}/messages", json={"text": text, **extra}, headers=USER)
    assert r.status_code == 201, r.text


def turns(client, inv: dict) -> list[tuple[str, str]]:
    got = client.get(f"{API}/{inv['id']}").json()["turns"]
    return [(t["status"], t["error"]) for t in got]


def thinking(request: dict) -> list[str]:
    """The thinking that a call sent back."""
    return [
        b["signature"]
        for m in request["messages"]
        if isinstance(m["content"], list)
        for b in m["content"]
        if b["type"] in THINKING
    ]


def notes(client, inv: dict) -> list[str]:
    """What the page says about thinking that was left out."""
    found = [e["data"]["text"] for e in events(client, inv["id"]) if e["kind"] == "status"]
    return [text for text in found if "earlier thinking" in text]


def python_on(client, admin_headers, monkeypatch) -> None:
    """The agent has one tool more from now on, and its prompt says so."""
    monkeypatch.setenv("LUMINA_SANDBOX_ALLOW_PROCESS", "true")
    now = client.get("/api/v1/admin/sandbox", headers=admin_headers).json()
    r = client.put(
        "/api/v1/admin/sandbox", json={**now, "engine": "process"}, headers=admin_headers
    )
    assert r.status_code == 200, r.text


def first_turn(client, run_jobs, settings, claude) -> dict:
    inv = start(client, run_jobs)
    claude.script = [[use("log_inventory", {}, 1)], "The token expired."]
    run_turns(settings)
    assert turns(client, inv) == [("done", "")]
    return inv


def test_nothing_is_left_out_when_only_the_model_changes(
    client, run_jobs, settings, claude, other_model
):
    inv = first_turn(client, run_jobs, settings, claude)
    claude.script = [[use("log_search", {"pattern": "401"}, 2)], "Still the token."]
    say(client, inv, "Are you sure?", model_id=other_model)
    run_turns(settings)
    assert turns(client, inv) == [("done", ""), ("done", "")]
    assert claude.refused == [] and notes(client, inv) == []
    assert [r["model"] for r in claude.requests] == ["gpt-a"] * 2 + ["claude-opus-5-6"] * 2
    assert len(thinking(claude.requests[-1])) == 3


def test_a_turn_goes_on_when_prompt_and_tools_have_changed(
    client, run_jobs, admin_headers, settings, claude, other_model, monkeypatch
):
    inv = first_turn(client, run_jobs, settings, claude)
    python_on(client, admin_headers, monkeypatch)
    claude.script = [[use("log_search", {"pattern": "401"}, 2)], "Still the token."]
    say(client, inv, "Are you sure?", model_id=other_model)
    run_turns(settings)
    assert turns(client, inv) == [("done", ""), ("done", "")]
    # Refused once, then sent again without the thinking of the first turn. All the rest is there.
    assert len(claude.refused) == 1 and claude.refused[0].startswith("messages.1.content.0")
    assert "Changed: system, tools." in claude.refused[0]
    assert len(notes(client, inv)) == 1
    again = claude.requests[2]
    assert thinking(again) == [] and "The token expired." in str(again["messages"])
    assert "toolu_1" in str(again["messages"]) and "tcu_main.log" in str(again["messages"])
    # The new thinking goes along from then on; the old stays out, also in the next turn.
    new = thinking(claude.requests[3])
    assert len(new) == 1
    claude.script = ["Yes."]
    say(client, inv, "And now?", model_id=other_model)
    run_turns(settings)
    assert len(claude.refused) == 1 and turns(client, inv)[-1] == ("done", "")
    assert thinking(claude.requests[-1])[0] == new[0] and len(thinking(claude.requests[-1])) == 2


def test_an_investigation_that_failed_before_the_fix_goes_on(
    client, run_jobs, admin_headers, settings, claude, monkeypatch
):
    inv = first_turn(client, run_jobs, settings, claude)
    python_on(client, admin_headers, monkeypatch)
    with monkeypatch.context() as before_the_fix:
        before_the_fix.setattr(LuminaThinking, "wrap_model_call", lambda _, r, handler: handler(r))
        say(client, inv, "Are you sure?")
        run_turns(settings)
    status, error = turns(client, inv)[-1]
    assert status == "failed" and error.startswith("AnthropicInvalidRequestError: messages.1.")

    r = client.post(f"{API}/{inv['id']}/retry", json={}, headers=USER)
    assert r.status_code == 201, r.text
    claude.script = ["Still the token."]
    run_turns(settings)
    assert turns(client, inv)[-1] == ("done", "")
    assert "Are you sure?" in str(claude.requests[-1]["messages"][-1])


def test_the_notices_before_a_compaction_stay_where_they_were(
    client, run_jobs, settings, claude, db
):
    db.execute(update(LlmModel).values(soft_limit_tokens=1060, hard_limit_tokens=100_000))
    db.commit()
    inv = start(client, run_jobs)
    note = {"file_path": "/notes/findings.md", "content": "- HTTP 401"}
    claude.script = [
        [use("log_inventory", {}, 1)],
        [use("write_file", note, 2)],
        [use("read_file", {"file_path": note["file_path"]}, 3)],
        [use("compact_context", {"handoff": "Look at the token."}, 4)],
        "Done.",
    ]
    run_turns(settings)
    assert turns(client, inv) == [("done", "")]
    assert claude.refused == []
    due = [str(r["messages"]).count("It will be compacted") for r in claude.requests]
    assert due == [0, 1, 2, 3, 0]
    assert [len(thinking(r)) for r in claude.requests] == [0, 1, 2, 3, 0]


def test_a_sub_agent_goes_on_too(client, run_jobs, settings, claude, monkeypatch):
    inv = start(client, run_jobs, agent="rca_fta")
    task = {"description": "Check E1.", "subagent_type": "branch-checker"}

    def forget(request):
        for tied in claude.tied.values():
            tied["system"] = "another one"
        return [use("log_search", {"pattern": "401"}, 3)]

    claude.script = [
        [use("task", task, 1)],
        [use("log_inventory", {}, 2)],
        forget,
        "The branch is fine.",
        "Done.",
    ]
    run_turns(settings)
    assert turns(client, inv) == [("done", "")]
    said = notes(client, inv)
    assert said[0].startswith("The sub-agent branch-checker can't use its earlier thinking")
    assert said[1].startswith("The model can't use") and len(said) == len(claude.refused) == 2


def test_other_errors_stay_errors(client, run_jobs, settings, claude):
    inv = first_turn(client, run_jobs, settings, claude)
    claude.script = [RuntimeError("proxy said 400: max_tokens is too large")]
    say(client, inv, "Are you sure?")
    run_turns(settings)
    status, error = turns(client, inv)[-1]
    assert status == "failed" and "max_tokens is too large" in error
    assert notes(client, inv) == [] and len(claude.requests) == 3


def test_the_same_error_without_any_thinking_is_not_tried_again(client, run_jobs, settings, claude):
    inv = start(client, run_jobs)
    claude.script = [RuntimeError(f"The block is {REFUSED}."), "Never asked."]
    run_turns(settings)
    status, error = turns(client, inv)[-1]
    assert status == "failed" and REFUSED in error and len(claude.requests) == 1


def test_without_thinking():
    old = AIMessage(
        id="a",
        content=[
            {"type": "thinking", "thinking": "", "signature": "s1"},
            {"type": "redacted_thinking", "data": "d"},
            {"type": "text", "text": "I look."},
            {"type": "tool_use", "id": "t1", "name": "ls", "input": {}},
        ],
        tool_calls=[{"name": "ls", "args": {}, "id": "t1"}],
    )
    # LangChain's newer format, and a message with nothing but thinking.
    newer = AIMessage(
        id="b",
        content=[
            {"type": "reasoning", "reasoning": "", "extras": {"signature": "s2"}},
            {"type": "non_standard", "value": {"type": "redacted_thinking", "data": "d"}},
        ],
    )
    later = AIMessage(id="c", content=[{"type": "thinking", "thinking": "", "signature": "s3"}])
    messages = [HumanMessage("Go.", id="h"), old, newer, later]
    out = without_thinking(messages, "b")
    assert [b["type"] for b in out[1].content] == ["text", "tool_use"]
    assert out[1].tool_calls == old.tool_calls and out[2].content == ""
    assert out[0] is messages[0] and out[3] is later
    assert len(old.content) == 4  # the stored message keeps it
    assert without_thinking(messages, None) == messages
    assert without_thinking(messages, "gone with a compaction") == messages
