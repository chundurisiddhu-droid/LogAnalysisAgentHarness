"""LLM endpoints: what a LUMINA Admin does with them, and that every model is called at its own."""

import json

import httpx
import httpx2
import pytest
from agent_helpers import events, run_turns, start
from alembic import command
from claude_api import MessagesApi
from conftest import USER
from openai_api import OpenAi
from sqlalchemy import func, select, text
from test_agent_setup import publish, put

from lumina import migrate, secret_box
from lumina.db import get_engine, get_sessionmaker
from lumina.harness import llm, runner
from lumina.models import (
    AppSetting,
    AuditEvent,
    LlmEndpoint,
    LlmModel,
    ModelCall,
    Project,
    StepTime,
)

API = "/api/v1/admin/llm-endpoints"
MODELS = "/api/v1/admin/models"
CLAUDE = {
    "name": "Claude gateway",
    "api_style": "anthropic",
    "base_url": "https://claude.example/anthropic",
    "key": "cl4ude-key",
}


@pytest.fixture
def ask(client, admin_headers):
    def send(method: str, url: str, body: dict | None = None, status: int = 200):
        r = client.request(method, url, json=body, headers=admin_headers)
        assert r.status_code == status, r.text
        return r.json() if r.content else None

    return send


@pytest.fixture
def gpt(monkeypatch) -> OpenAi:
    api = OpenAi()
    monkeypatch.setattr(llm, "transport", httpx.MockTransport(api))
    monkeypatch.setattr(llm, "_over_responses", set())
    monkeypatch.setattr(llm, "_want_signatures", set())
    monkeypatch.setattr(runner, "remind_report", False)
    return api


@pytest.fixture
def claude(monkeypatch) -> MessagesApi:
    api = MessagesApi()
    monkeypatch.setattr(llm, "anthropic_transport", httpx2.MockTransport(api))
    monkeypatch.setattr(runner, "remind_report", False)
    return api


def add_model(ask, name: str, deployment: str, **values) -> str:
    body = {"name": name, "deployment": deployment, "context_window": 400_000, **values}
    return ask("POST", MODELS, body, 201)["id"]


def state(ask, endpoint_id: str) -> dict | None:
    return next(e for e in ask("GET", API) if e["id"] == endpoint_id)["state"]


def turns(client, inv: dict) -> list[tuple[str, str]]:
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()["turns"]
    return [(t["status"], t["error"]) for t in got]


def say(client, settings, inv: dict, words: str, **extra) -> None:
    url = f"/api/v1/investigations/{inv['id']}/messages"
    assert client.post(url, json={"text": words, **extra}, headers=USER).status_code == 201
    run_turns(settings)


# -- what an admin does ------------------------------------------------------------------------


def test_add_change_and_delete(client, ask, db, settings):
    assert client.get(API, headers=USER).status_code == 401
    made = ask("POST", API, {**CLAUDE, "base_url": "https://claude.example/anthropic/v1/"}, 201)
    assert made["has_key"] and "key" not in made and made["models"] == []
    assert made["base_url"] == CLAUDE["base_url"] and made["state"] is None
    row = db.get(LlmEndpoint, made["id"])
    assert secret_box.decrypt(settings.home, row.key_encrypted) == "cl4ude-key"
    ask("POST", API, {**CLAUDE, "name": "claude GATEWAY"}, 409)

    url = f"{API}/{made['id']}"
    assert ask("PATCH", url, {"timeout_seconds": 600})["timeout_seconds"] == 600
    changed = ask("PATCH", url, {"key": "n3w-key", "api_style": "openai"})
    assert changed["has_key"] and changed["api_style"] == "openai"
    assert not ask("PATCH", url, {"clear_key": True})["has_key"]
    for bad in (
        {"base_url": "claude.example"},
        {"base_url": " "},
        {"timeout_seconds": 1},
        {"api_style": "bedrock"},
        {"base_url": "https://claude.example/{model}"},
        {"name": ""},
    ):
        ask("PATCH", url, bad, 422)

    ask("DELETE", url, status=204)
    ask("DELETE", url, status=404)
    assert ask("GET", API) == []
    told = db.scalars(select(AuditEvent).where(AuditEvent.entity == "llm_endpoint")).all()
    done = [e.action.removeprefix("llm_endpoint.") for e in told]
    assert done == ["create", "update", "update", "update", "delete"]
    everything = json.dumps([[e.summary, e.before, e.after] for e in told])
    assert "-key" not in everything and "encrypted" not in everything
    assert told[2].after["key_changed"] and not told[3].after["has_key"]


def test_each_model_belongs_to_one(ask, db):
    gpt = {"name": "GPT", "deployment": "gpt-a", "context_window": 400_000}
    assert "Add an endpoint first" in ask("POST", MODELS, gpt, 422)["detail"]
    first = ask("POST", API, {**CLAUDE, "name": "First", "api_style": "azure"}, 201)["id"]
    model = ask("POST", MODELS, gpt, 201)
    assert model["endpoint_id"] == first  # nobody has to choose while there is only one
    second = ask("POST", API, CLAUDE, 201)["id"]
    assert "Choose the endpoint" in ask("POST", MODELS, {**gpt, "name": "B"}, 422)["detail"]
    url = f"{MODELS}/{model['id']}"
    assert ask("PATCH", url, {"notes": "x"})["endpoint_id"] == first

    said = ask("DELETE", f"{API}/{first}", status=409)["detail"]
    assert said == "First is used by GPT. Choose another endpoint for them first."
    assert ask("PATCH", url, {"endpoint_id": second})["endpoint_id"] == second
    [_, used] = [[m["name"] for m in e["models"]] for e in ask("GET", API)][::-1]
    assert used == ["GPT"]
    ask("DELETE", f"{API}/{first}", status=204)
    ask("PATCH", url, {"endpoint_id": first}, 422)
    told = db.scalars(select(AuditEvent).where(AuditEvent.action == "model.update")).all()[-1]
    assert (told.before["endpoint"], told.after["endpoint"]) == ("First", "Claude gateway")

    # "none" is a level of GPT models. A demo model is called nowhere.
    assert "no effort level" in ask("PATCH", url, {"effort": "none"}, 422)["detail"]
    assert ask("PATCH", url, {"provider": "demo", "effort": ""})["endpoint_id"] is None
    ask("DELETE", f"{API}/{second}", status=204)


def test_people_do_not_see_endpoints(client, project):
    [model] = client.get("/api/v1/models").json()
    assert model["name"] == "Model A" and not any("endpoint" in key for key in model)


def test_another_endpoint_means_measuring_the_decision_model_again(ask, project, db):
    other = ask("POST", API, CLAUDE, 201)["id"]
    url = f"{MODELS}/{project['model']['id']}"
    row = db.scalars(select(Project)).one()
    from lumina.harness import decision

    row.decision_basis = decision.basis(db.get(LlmModel, project["model"]["id"]))
    db.commit()
    ask("PATCH", url, {"notes": "x"})
    db.refresh(row)
    assert row.decision_basis
    ask("PATCH", url, {"endpoint_id": other})
    db.refresh(row)
    assert row.decision_basis is None


# -- does it work --------------------------------------------------------------------------------


def test_the_test_asks_every_model(ask, claude, db):
    made = ask("POST", API, CLAUDE, 201)
    test = f"{API}/{made['id']}/test"
    none = ask("POST", test, {})
    assert not none["ok"] and "No model" in none["message"] and claude.requests == []
    claude.script = ["OK"]
    assert ask("POST", test, {"deployment": "claude-opus-5-6"})["ok"]  # before it has a model
    assert state(ask, made["id"])["ok"]

    add_model(ask, "Opus", "claude-opus-5-6")
    add_model(ask, "Sonnet", "claude-sonnet-5-6")
    add_model(ask, "Off", "claude-haiku-5-5", enabled=False)
    claude.requests.clear()
    claude.script = ["OK", "OK"]
    good = ask("POST", test, {})
    assert good == {"ok": True, "message": "All 2 models answered."}
    assert sorted(b["model"] for b in claude.bodies()) == ["claude-opus-5-6", "claude-sonnet-5-6"]
    since = state(ask, made["id"])["since"]

    # One that doesn't answer has a problem of its own; the endpoint works.
    claude.script = [(404, "no such model"), "OK"]
    some = ask("POST", test, {})
    assert not some["ok"] and "1 of 2 models answered" in some["message"]
    assert "no such model" in some["message"]
    now = state(ask, made["id"])
    assert now["ok"] and now["since"] == since
    claude.script = [(401, "wrong key")] * 2
    assert not ask("POST", test, {})["ok"]
    now = state(ask, made["id"])
    assert not now["ok"] and "wrong key" in now["message"] and now["since"] > since
    # The Health page counts the tests of models that are there, and the audit log has all of them.
    assert db.scalar(select(func.count()).select_from(StepTime)) == 6
    tests = select(func.count()).where(AuditEvent.action == "llm_endpoint.test")
    assert db.scalar(tests) == 4
    # Another key: what the test said is out of date.
    ask("PATCH", f"{API}/{made['id']}", {"key": "n3w-key"})
    assert state(ask, made["id"]) is None


def test_try_before_saving(ask, claude, gpt, db):
    typed = {**CLAUDE, "deployment": "claude-opus-5-6"}
    claude.script = ["OK"]
    good = ask("POST", f"{API}/test", typed)
    assert good["ok"] and good["message"].startswith("claude-opus-5-6 answered: 'OK'.")
    assert claude.requests[0].headers["x-api-key"] == "cl4ude-key"
    assert ask("POST", f"{API}/test", {**typed, "key": ""}) == {
        "ok": False,
        "message": "Enter the key first.",
    }
    ask("POST", f"{API}/test", {**typed, "base_url": "x"}, 422)
    assert ask("GET", API) == []
    # While one is changed, its stored key is used.
    made = ask("POST", API, CLAUDE, 201)
    claude.script = ["OK"]
    assert ask("POST", f"{API}/test", {**typed, "key": None, "id": made["id"]})["ok"]
    assert claude.requests[-1].headers["x-api-key"] == "cl4ude-key"

    other = ask("POST", API, {**CLAUDE, "name": "GPT", "api_style": "openai"}, 201)
    gpt.script = ["OK"]
    tried = {"deployment": "gpt-a", "endpoint_id": other["id"], "effort": "low"}
    good = ask("POST", f"{MODELS}/test", tried)
    assert good["ok"] and len(gpt.requests) == 1 and state(ask, other["id"])["ok"]
    told = db.scalars(select(AuditEvent.summary).where(AuditEvent.action == "model.test")).all()
    assert told == ["Tested gpt-a on GPT with low effort: ok"]


def test_the_state_follows_real_work(client, ask, project, endpoint, run_jobs, settings, gpt):
    ask("PATCH", f"{API}/{endpoint['id']}", {"api_style": "openai"})
    assert state(ask, endpoint["id"]) is None
    gpt.script = ["The token expired."]
    inv = start(client, run_jobs)
    run_turns(settings)
    assert state(ask, endpoint["id"])["ok"]
    with get_sessionmaker()() as db:
        db.add(StepTime(kind="model", name="Model A", ms=5, problem="401"))
        db.commit()
    broken = state(ask, endpoint["id"])
    assert (broken["ok"], broken["model"], broken["problem"]) == (False, "Model A", "401")
    gpt.script = ["Yes."]
    say(client, settings, inv, "Sure?")
    assert state(ask, endpoint["id"])["ok"]


def test_what_needs_someone(ask, project, endpoint, db):
    def needs() -> list[tuple]:
        home = ask("GET", "/api/v1/admin/home")
        found = [(n["kind"], n["name"], n["count"]) for n in home["needs"]]
        return [n for n in found if n[0].startswith("no_endpoint")]

    assert needs() == []
    add_model(ask, "Model B", "gpt-b")
    ask("PATCH", f"{API}/{endpoint['id']}", {"clear_key": True})
    assert needs() == [("no_endpoint_key", "Company LLM", 2)]
    db.execute(text("UPDATE llm_models SET endpoint_id = NULL WHERE name = 'Model B'"))
    db.commit()
    assert needs() == [("no_endpoint_key", "Company LLM", 1), ("no_endpoint", "Model B", 0)]


# -- every model is called at its own endpoint ------------------------------------------------


@pytest.fixture
def two(ask, endpoint, project, gpt, claude) -> str:
    """Model A is a GPT model at one endpoint; the model that this returns is Claude at another."""
    ask("PATCH", f"{API}/{endpoint['id']}", {"api_style": "openai"})
    other = ask("POST", API, {**CLAUDE, "cost_header": "X-Request-Cost"}, 201)["id"]
    return add_model(ask, "Opus", "claude-opus-5-6", endpoint_id=other, effort="high")


def test_an_investigation_goes_from_one_endpoint_to_another(
    client, run_jobs, settings, gpt, claude, two, project, db
):
    inv = start(client, run_jobs)
    gpt.script = [[("log_inventory", {})], "The token expired."]
    run_turns(settings)
    claude.script = [[("log_search", {"pattern": "401"})], "Still the token."]
    say(client, settings, inv, "Are you sure?", model_id=two)
    gpt.script = ["Yes."]
    say(client, settings, inv, "Really?", model_id=project["model"]["id"])
    assert turns(client, inv) == [("done", "")] * 3
    assert gpt.refused == [] and claude.refused == []
    assert {str(r.url) for r in gpt.requests} == {"https://llm.example/chat/completions"}
    assert {r.headers["authorization"] for r in gpt.requests} == {"Bearer s3cret-key"}
    assert {str(r.url) for r in claude.requests} == {"https://claude.example/anthropic/v1/messages"}
    assert {r.headers["x-api-key"] for r in claude.requests} == {"cl4ude-key"}
    assert not any("authorization" in r.headers for r in claude.requests)

    first, second = claude.bodies()
    assert first["max_tokens"] == llm.MAX_ANSWER and first["output_config"] == {"effort": "high"}
    assert first["thinking"]["type"] == "adaptive"
    # What the next call repeats is kept in the cache: marked inside the messages.
    assert "cache_control" in json.dumps(second["messages"][-1])
    assert "cache_control" in json.dumps(second["system"])
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["cost"] == pytest.approx(0.5)  # from the header, twice
    assert db.scalar(select(func.sum(ModelCall.cached_tokens))) == 1800


def test_claude_with_a_name_that_nobody_knows(ask, endpoint):
    """A company's gateway may have its own names for the models."""
    from lumina.harness.config import EndpointConfig

    cfg = EndpointConfig(api_style="anthropic", base_url="https://claude.example")
    model = LlmModel(name="X", deployment="team-a", provider="proxy", effort="none")
    model.context_window = 300_000
    chat = llm.make_model(model, cfg, "key")
    assert chat.max_tokens == llm.UNKNOWN_MAX_ANSWER and chat.reasoning_effort is None
    assert chat.profile["max_input_tokens"] == 300_000


def test_claude_says_no(client, run_jobs, settings, claude, two):
    inv = start(client, run_jobs, model_id=two)
    claude.stop_reason = "refusal"
    claude.script = [""]
    run_turns(settings)
    [(status, error)] = turns(client, inv)
    assert status == "failed" and "The model refused to answer this" in error
    claude.stop_reason, claude.script = "", [(401, "wrong key")]
    say(client, settings, inv, "Again")
    assert "wrong key" in turns(client, inv)[-1][1]


SUB = """---
name: log-deep-dive
description: Reads one log closely.
tools: [log_search]
model: Opus
---
Read the log."""


def test_a_sub_agent_at_another_endpoint(
    client, ask, admin_headers, run_jobs, settings, gpt, claude, two
):
    put(client, admin_headers, "SUZ", "subagents/log-deep-dive.md", SUB)
    publish(client, admin_headers, "SUZ")
    task = [("task", {"description": "Look", "subagent_type": "log-deep-dive"})]
    gpt.script = [task, "The token expired."]
    claude.script = ["A 401."]
    inv = start(client, run_jobs)
    run_turns(settings)
    assert turns(client, inv) == [("done", "")]
    assert len(claude.requests) == 1 and len(gpt.requests) == 2

    # Without a key only the sub-agent's own model is missing: it runs with the agent's.
    other = next(e["id"] for e in ask("GET", API) if e["name"] == "Claude gateway")
    ask("PATCH", f"{API}/{other}", {"clear_key": True})
    gpt.script = [task, "A 401.", "Yes."]
    say(client, settings, inv, "Again")
    assert turns(client, inv)[-1] == ("done", "")
    assert len(claude.requests) == 1 and len(gpt.requests) == 5
    notes = [e["data"]["text"] for e in events(client, inv["id"]) if e["kind"] == "status"]
    assert any("The model Opus of a sub-agent isn't available" in n for n in notes)


# -- from the one proxy of earlier releases --------------------------------------------------


def test_the_one_proxy_becomes_the_first_endpoint(client, ask, db, settings):
    old = {
        "api_style": "openai",
        "base_url": "https://llm.example/v1",
        "key_encrypted": secret_box.encrypt(settings.home, "0ld-key"),
        "cost_field": "",
        "timeout_seconds": 900,
    }
    db.add(AppSetting(key="llm_proxy", value=old))
    db.commit()
    db.close()
    script = migrate.alembic_config(get_engine().url.render_as_string(hide_password=False))
    command.downgrade(script, "0035")
    with get_engine().begin() as conn:
        for name, provider in (("GPT", "proxy"), ("Demo", "demo")):
            conn.execute(
                text(
                    "INSERT INTO llm_models (id, name, deployment, provider, context_window, "
                    "soft_limit_tokens, hard_limit_tokens, enabled, notes) VALUES "
                    "(gen_random_uuid(), :name, 'd', :provider, 200000, 1, 2, true, '')"
                ),
                {"name": name, "provider": provider},
            )
    command.upgrade(script, "head")
    [made] = ask("GET", API)
    assert made["name"] == "Company LLM proxy" and made["has_key"]
    assert [m["name"] for m in made["models"]] == ["GPT"]
    for key in ("api_style", "base_url", "cost_field", "timeout_seconds"):
        assert made[key] == old[key]
    assert made["api_version"] == "2024-10-21" and made["verify_tls"]

    # The setting stays for a way back, until its key is changed.
    url = f"{API}/{made['id']}"
    ask("PATCH", url, {"timeout_seconds": 600})
    kept = select(AppSetting.value).where(AppSetting.key == "llm_proxy")
    assert db.scalar(kept) == old
    ask("PATCH", url, {"key": "n3w-key"})
    db.rollback()
    assert db.scalar(kept) == {**old, "key_encrypted": None}


def test_without_a_proxy_there_is_no_endpoint(ask, db):
    db.add(AppSetting(key="llm_proxy", value={"timeout_seconds": 600}))
    db.commit()
    db.close()
    script = migrate.alembic_config(get_engine().url.render_as_string(hide_password=False))
    command.downgrade(script, "0035")
    command.upgrade(script, "head")
    assert ask("GET", API) == []


# -- other addresses ---------------------------------------------------------------------------


def called(gpt, ask, **endpoint) -> tuple[str, httpx.Headers]:
    """Where a model is called at such an endpoint."""
    gpt.script, before = ["OK"], len(gpt.requests)
    body = {"name": "X", "key": "k", "deployment": "gemini-4-argon", **endpoint}
    said = ask("POST", f"{API}/test", body)
    assert said["ok"] and len(gpt.requests) == before + 1, said
    return str(gpt.requests[-1].url), gpt.requests[-1].headers


def test_azure_without_an_api_version(ask, gpt, endpoint):
    azure = {"api_style": "azure", "base_url": "https://llm.example/azure"}
    url, _ = called(gpt, ask, **azure)
    at = "https://llm.example/azure/openai/deployments/gemini-4-argon/chat/completions"
    assert url == f"{at}?api-version=2024-10-21"
    url, headers = called(gpt, ask, **azure, api_version="")
    assert url == at and headers["api-key"] == "k" and "authorization" not in headers
    # The whole address that somebody copied from a description.
    url, _ = called(gpt, ask, api_style="azure", base_url=f"{at}?api-version=2025-01-01")
    assert url == f"{at}?api-version=2024-10-21"
    changed = ask("PATCH", f"{API}/{endpoint['id']}", {"api_version": ""})
    assert changed["api_version"] == ""


def test_an_address_with_the_model_in_it(ask, gpt, endpoint, db):
    google = "https://llm.example/google/v1/endpoints/{deployment}/openapi"
    at = google.replace("{deployment}", "gemini-4-argon") + "/chat/completions"
    for typed in (google, f"{google}/chat/completions", at):
        url, headers = called(gpt, ask, api_style="openai", base_url=typed)
        assert url == at and headers["authorization"] == "Bearer k"
    made = ask("POST", API, {**CLAUDE, "api_style": "openai", "base_url": google}, 201)
    assert made["base_url"] == google
    for bad in ("https://llm.example/{model}/openapi", "https://llm.example/v1?x=1"):
        said = ask("PATCH", f"{API}/{made['id']}", {"base_url": bad}, 422)["detail"]
        assert "address" in said
    # One endpoint, several models, each at its own address.
    for name in ("gemini-4-argon", "gemini-4-neon"):
        add_model(ask, name, name, endpoint_id=made["id"])
    gpt.requests.clear()
    gpt.script = ["OK", "OK"]
    assert ask("POST", f"{API}/{made['id']}/test", {})["ok"]
    assert sorted(r.url.path.split("/")[4] for r in gpt.requests) == [
        "gemini-4-argon",
        "gemini-4-neon",
    ]


@pytest.fixture
def gemini(ask, endpoint, project, gpt) -> str:
    """Another model at an endpoint of its own. Model A is a GPT model."""
    ask("PATCH", f"{API}/{endpoint['id']}", {"api_style": "openai"})
    google = "https://llm.example/google/v1/endpoints/{deployment}/openapi"
    made = {**CLAUDE, "name": "Google", "api_style": "openai", "base_url": google}
    other = ask("POST", API, made, 201)["id"]
    return add_model(ask, "Gemini", "gemini-4-argon", endpoint_id=other)


def signatures(body: dict) -> list[str | None]:
    """Of each answer with tool calls."""
    calls = [m["tool_calls"][0] for m in body["messages"] if m.get("tool_calls")]
    extras = [c.get("extra_content") or {"google": {}} for c in calls]
    return [e["google"].get("thought_signature") for e in extras]


def test_gemini_gets_its_signatures_back(client, run_jobs, settings, gpt, gemini, project):
    inv = start(client, run_jobs, model_id=gemini)
    look = ("log_search", {"pattern": "401"})
    gpt.script = [[("log_inventory", {}), look], [look], "The token expired."]
    run_turns(settings)
    assert turns(client, inv) == [("done", "")] and gpt.refused == []
    assert signatures(gpt.bodies()[-1]) == ["gemini-4-argon-1:1", "gemini-4-argon-1:2"]
    # Another model doesn't get them: it would refuse what it doesn't know.
    gpt.script = [[look], "Yes."]
    say(client, settings, inv, "Sure?", model_id=project["model"]["id"])
    gpt.script = [[look], "Really."]
    say(client, settings, inv, "Really?", model_id=gemini)
    assert turns(client, inv) == [("done", "")] * 3 and gpt.refused == []
    assert signatures(gpt.bodies()[-1])[2:] == [None, "gemini-4-argon-1:6"]


def test_gemini_goes_on_with_the_tool_calls_of_another(
    client, run_jobs, settings, gpt, gemini, monkeypatch
):
    """The first model stopped in the middle of a turn, and somebody tries again with Gemini."""
    inv = start(client, run_jobs)
    look = ("log_search", {"pattern": "401"})
    real = gpt._chat
    monkeypatch.setattr(
        gpt, "_chat", lambda b: real(b) if len(b["messages"]) < 4 else ("Out of order", {})
    )
    gpt.script = [[look]]
    run_turns(settings)
    assert turns(client, inv)[0][0] == "failed"
    monkeypatch.setattr(gpt, "_chat", real)
    gpt.refused.clear()
    gpt.script = [[look], "The token expired."]
    url = f"/api/v1/investigations/{inv['id']}"
    r = client.post(f"{url}/retry", json={"model_id": gemini}, headers=USER)
    assert r.status_code in (200, 201), r.text
    run_turns(settings)
    assert turns(client, inv)[-1] == ("done", "")
    # Refused once. Then the call of the other model goes along with what Google says to send.
    assert len(gpt.refused) == 1 and "missing a thought_signature" in gpt.refused[0]
    sent = signatures(gpt.bodies()[-1])
    assert sent[0] == "skip_thought_signature_validator" and sent[1].startswith("gemini-4-argon-1:")


def test_signatures_of_another_account(client, run_jobs, settings, gpt, gemini):
    inv = start(client, run_jobs, model_id=gemini)
    look = ("log_search", {"pattern": "401"})
    gpt.script = [[look], "The token expired."]
    run_turns(settings)
    gpt.key = 2
    gpt.script = ["Yes."]
    say(client, settings, inv, "Sure?")
    assert turns(client, inv) == [("done", "")] * 2
    assert gpt.refused == ["Thought signature is not valid."]
