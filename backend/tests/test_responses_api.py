"""Models that take tools only over OpenAI's Responses API (harness/llm.py), also when people
change to them, or away from them, in the middle of an investigation. ``openai_api`` refuses what
the real API refuses."""

import httpx
import pytest
from agent_helpers import events, run_turns, start
from claude_api import Claude
from conftest import USER
from openai_api import OpenAi
from sqlalchemy import select

from lumina.harness import llm, runner
from lumina.models import AuditEvent

API = "/api/v1/investigations"
CHAT, RESPONSES = "/v1/chat/completions", "/v1/responses"
SOL = "gpt-6.1-sol"


@pytest.fixture
def openai_api(project, client, admin_headers, endpoint, monkeypatch) -> OpenAi:
    """The project's first model is ``gpt-a``, which takes tools over Chat Completions."""
    api = OpenAi()
    monkeypatch.setattr(llm, "transport", httpx.MockTransport(api))
    monkeypatch.setattr(llm, "_over_responses", set())
    monkeypatch.setattr(runner, "remind_report", False)
    reach(client, admin_headers, endpoint, api_style="openai", base_url="https://llm.example/v1")
    return api


def reach(client, admin_headers, endpoint: dict, **values) -> None:
    r = client.patch(
        f"/api/v1/admin/llm-endpoints/{endpoint['id']}", json=values, headers=admin_headers
    )
    assert r.status_code == 200, r.text


def add_model(client, admin_headers, deployment: str, name: str = "", **values) -> str:
    r = client.post(
        "/api/v1/admin/models",
        json={
            "name": name or deployment,
            "deployment": deployment,
            "context_window": 400_000,
            **values,
        },
        headers=admin_headers,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.fixture
def sol(client, admin_headers) -> str:
    return add_model(client, admin_headers, SOL)


def say(client, settings, inv: dict, text: str, **extra) -> tuple[str, str]:
    """The next turn: how it ended."""
    r = client.post(f"{API}/{inv['id']}/messages", json={"text": text, **extra}, headers=USER)
    assert r.status_code == 201, r.text
    run_turns(settings)
    turn = client.get(f"{API}/{inv['id']}").json()["turns"][-1]
    return turn["status"], turn["error"]


def test_changing_to_a_model_that_needs_the_responses_api(
    client, project, run_jobs, settings, openai_api, sol
):
    inv = start(client, run_jobs)
    openai_api.script = [[("log_inventory", {})], "The token expired."]
    run_turns(settings)
    assert openai_api.paths() == [CHAT, CHAT]

    openai_api.script = [[("log_search", {"pattern": "401"})], "Still the token."]
    assert say(client, settings, inv, "Are you sure?", model_id=sol) == ("done", "")
    # Asked once where the tools go, then right away. The first turn went along.
    assert openai_api.paths()[2:] == [CHAT, RESPONSES, RESPONSES]
    assert len(openai_api.refused) == 1 and "/v1/responses" in openai_api.refused[0]
    first, second = openai_api.bodies()[-2:]
    assert "The token expired." in str(first["input"]) and "tcu_main.log" in str(first["input"])
    # Nothing stays with the provider, so the reasoning comes along and goes back.
    assert first["store"] is second["store"] is False
    kinds = [i["type"] for i in second["input"]][-4:]
    assert kinds == ["reasoning", "message", "function_call", "function_call_output"]

    got = client.get(f"{API}/{inv['id']}").json()
    assert got["cost"] == pytest.approx(0.04)
    said = [e["data"].get("text") for e in events(client, inv["id"]) if e["kind"] == "model_call"]
    assert said[-2:] == ["I look.", "Still the token."]

    # And back: the other model gets the text and the tool calls, not the reasoning.
    openai_api.script = [[("log_search", {"pattern": "retry"})], "Yes."]
    first_model = project["model"]["id"]
    assert say(client, settings, inv, "And now?", model_id=first_model) == ("done", "")
    assert openai_api.paths()[5:] == [CHAT, CHAT] and len(openai_api.refused) == 1
    assert "Still the token." in str(openai_api.bodies()[-1]["messages"])


def test_from_claude_to_such_a_model_and_back(
    client, run_jobs, settings, openai_api, sol, monkeypatch, admin_headers
):
    Claude.script, Claude.requests, Claude.refused = [], [], []
    Claude.tied.clear()
    make = llm.make_model
    monkeypatch.setattr(
        runner,
        "model_factory",
        lambda m, cfg, key: (
            Claude(model=m.deployment, api_key="none")
            if m.deployment.startswith("claude")
            else make(m, cfg, key)
        ),
    )
    claude = add_model(client, admin_headers, "claude-opus-5-6")

    def look(n: int) -> list[dict]:
        return [{"type": "tool_use", "id": f"toolu_{n}", "name": "log_inventory", "input": {}}]

    inv = start(client, run_jobs, model_id=claude)
    Claude.script = [look(1), "The token expired."]
    run_turns(settings)
    openai_api.script = [[("log_search", {"pattern": "401"})], "Still the token."]
    assert say(client, settings, inv, "Are you sure?", model_id=sol) == ("done", "")
    assert "The token expired." in str(openai_api.bodies()[-1]["input"])
    assert "signature" not in str(openai_api.bodies()[-1]["input"])
    Claude.script = [look(2), "Yes."]
    assert say(client, settings, inv, "And now?", model_id=claude) == ("done", "")
    assert Claude.refused == [] and "Still the token." in str(Claude.requests[-1]["messages"])
    assert "encrypted_content" not in str(Claude.requests[-1]["messages"])


def test_sub_agents_work_too(client, run_jobs, settings, openai_api, sol):
    inv = start(client, run_jobs, agent="rca_fta", model_id=sol)
    task = {"description": "Check E1.", "subagent_type": "branch-checker"}
    openai_api.script = [
        [("task", task)],
        [("log_search", {"pattern": "401"})],
        "The branch is fine.",
        "Done.",
    ]
    run_turns(settings)
    assert client.get(f"{API}/{inv['id']}").json()["turns"][0]["status"] == "done"
    assert openai_api.paths() == [CHAT] + [RESPONSES] * 4
    assert "The branch is fine." in str(openai_api.bodies()[-1]["input"])


def test_reasoning_that_another_account_encrypted_is_left_out(
    client, run_jobs, settings, openai_api, sol
):
    inv = start(client, run_jobs, model_id=sol)
    openai_api.script = [[("log_inventory", {})], "The token expired."]
    run_turns(settings)
    openai_api.key = 2
    openai_api.refused.clear()
    openai_api.script = [[("log_search", {"pattern": "401"})], "Still the token."]
    assert say(client, settings, inv, "Are you sure?") == ("done", "")
    assert len(openai_api.refused) == 1 and "encrypted content" in openai_api.refused[0]
    last = [i for i in openai_api.bodies()[-1]["input"] if i["type"] == "reasoning"]
    assert [i["encrypted_content"][:6] for i in last] == ["key-2:"]
    status = [e["data"]["text"] for e in events(client, inv["id"]) if e["kind"] == "status"]
    assert sum("another account or region" in text for text in status) == 1


def test_a_proxy_without_the_responses_api_is_said_clearly(
    client, run_jobs, settings, openai_api, sol
):
    openai_api.serves_responses = False
    inv = start(client, run_jobs, model_id=sol)
    run_turns(settings)
    turn = client.get(f"{API}/{inv['id']}").json()["turns"][0]
    assert turn["status"] == "failed"
    assert "gpt-6.1-sol can use tools only over OpenAI's Responses API" in turn["error"]
    assert "https://llm.example/v1/responses" in turn["error"]
    # Once the address is open, it works without a restart.
    openai_api.serves_responses = True
    openai_api.script = ["The token expired."]
    assert say(client, settings, inv, "Again, please.") == ("done", "")


def test_the_azure_style(client, admin_headers, endpoint, run_jobs, settings, openai_api, sol):
    reach(client, admin_headers, endpoint, api_style="azure", base_url="https://llm.example")
    inv = start(client, run_jobs, model_id=sol)
    openai_api.script = [[("log_inventory", {})], "The token expired."]
    run_turns(settings)
    assert client.get(f"{API}/{inv['id']}").json()["turns"][0]["status"] == "done"
    chat = f"/openai/deployments/{SOL}/chat/completions"
    assert openai_api.paths() == [chat] + ["/openai/v1/responses"] * 2
    last = openai_api.requests[-1]
    assert last.headers["api-key"] == "s3cret-key" and "authorization" not in last.headers
    assert not last.url.params and openai_api.bodies()[-1]["model"] == SOL


def test_the_admins_test_sends_a_tool(client, admin_headers, openai_api, sol, project):
    def test(model_id: str) -> dict:
        r = client.post(f"/api/v1/admin/models/{model_id}/test", headers=admin_headers)
        return r.json()

    openai_api.script = ["OK", "OK"]
    old, new = test(project["model"]["id"]), test(sol)
    assert old["ok"] and "Responses API" not in old["message"]
    assert new["ok"] and "answered: 'OK'" in new["message"]
    assert "called over the Responses API" in new["message"]
    openai_api.serves_responses = False
    llm._over_responses.clear()
    failed = test(sol)
    assert not failed["ok"] and "/v1/responses" in failed["message"]


# -- the effort level of a model (LUMINA Admin, Models) -------------------------------------


def efforts(api: OpenAi) -> list[str | None]:
    """The level that each call asked for, wherever its API puts it."""
    return [
        b.get("reasoning_effort") or (b.get("reasoning") or {}).get("effort") for b in api.bodies()
    ]


def change(client, admin_headers, model_id: str, **values) -> None:
    r = client.patch(f"/api/v1/admin/models/{model_id}", json=values, headers=admin_headers)
    assert r.status_code == 200, r.text


def test_the_effort_level_goes_with_every_call(
    client, project, admin_headers, run_jobs, settings, openai_api
):
    first_model = project["model"]["id"]
    inv = start(client, run_jobs)
    openai_api.script = ["The token expired."]
    run_turns(settings)
    assert efforts(openai_api) == [None]  # no level set: nothing is sent

    change(client, admin_headers, first_model, effort="high")
    openai_api.requests.clear()
    openai_api.script = [[("log_inventory", {})], "Still the token."]
    assert say(client, settings, inv, "Are you sure?") == ("done", "")
    assert efforts(openai_api) == ["high", "high"] and openai_api.paths() == [CHAT, CHAT]

    change(client, admin_headers, first_model, effort="")  # back to the model's own
    openai_api.requests.clear()
    openai_api.script = ["Yes."]
    assert say(client, settings, inv, "And now?") == ("done", "")
    assert efforts(openai_api) == [None]


def test_the_effort_level_over_the_responses_api(
    client, admin_headers, run_jobs, settings, openai_api
):
    thorough = add_model(client, admin_headers, SOL, "Sol, thorough", effort="xhigh")
    inv = start(client, run_jobs, model_id=thorough)
    openai_api.script = [[("log_inventory", {})], "The token expired."]
    run_turns(settings)
    assert client.get(f"{API}/{inv['id']}").json()["turns"][0]["status"] == "done"
    assert openai_api.paths() == [CHAT, RESPONSES, RESPONSES]
    assert efforts(openai_api) == ["xhigh"] * 3


def test_a_level_can_move_a_model_to_the_responses_api(
    client, admin_headers, run_jobs, settings, openai_api
):
    """GPT-5.6 takes tools over Chat Completions, until an effort level is set."""
    plain = add_model(client, admin_headers, "gpt-5.6-sol", "Plain")
    high = add_model(client, admin_headers, "gpt-5.6-sol", "High", effort="high")
    inv = start(client, run_jobs, model_id=high)
    openai_api.script = ["The token expired."]
    run_turns(settings)
    assert openai_api.paths() == [CHAT, RESPONSES]
    openai_api.requests.clear()
    openai_api.script = ["Yes."]
    assert say(client, settings, inv, "And now?", model_id=plain) == ("done", "")
    assert openai_api.paths() == [CHAT]  # the same deployment without a level stays


def test_a_level_can_be_tried_before_it_is_saved(client, admin_headers, openai_api, project, db):
    def try_(deployment: str, effort: str) -> dict:
        r = client.post(
            "/api/v1/admin/models/test",
            json={"deployment": deployment, "effort": effort},
            headers=admin_headers,
        )
        assert r.status_code == 200, r.text
        return r.json()

    openai_api.script = ["OK"]
    good = try_(SOL, "high")
    assert good["ok"] and "answered with high effort: 'OK'" in good["message"]
    assert "called over the Responses API" in good["message"]
    bad = try_(SOL, "none")
    assert not bad["ok"] and "does not support 'none'" in bad["message"]
    # Nothing was saved, and both tries are in the audit log.
    assert [m["name"] for m in client.get("/api/v1/models").json()] == ["Model A"]
    tried = db.scalars(select(AuditEvent).where(AuditEvent.action == "model.test")).all()
    assert [e.summary for e in tried] == [
        "Tested gpt-6.1-sol on Company LLM with high effort: ok",
        "Tested gpt-6.1-sol on Company LLM with none effort: failed",
    ]


def test_only_the_admin_sees_the_effort_level(client, admin_headers, project):
    model = add_model(client, admin_headers, "gpt-x", effort="low")
    admin = client.get("/api/v1/admin/models", headers=admin_headers).json()
    assert {m["id"]: m["effort"] for m in admin}[model] == "low"
    assert all("effort" not in m for m in client.get("/api/v1/models").json())
    r = client.patch(
        f"/api/v1/admin/models/{model}", json={"effort": "extreme"}, headers=admin_headers
    )
    assert r.status_code == 422
