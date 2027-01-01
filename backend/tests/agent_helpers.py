"""Shared helpers for tests that run the agent: a scripted model, fixtures, a test log.

``conftest.py`` makes the fixtures (``model``, ``project``) available to every test.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, ClassVar

import pytest
from conftest import USER
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from lumina.db import get_sessionmaker
from lumina.harness import llm, runner, turns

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
    monkeypatch.setattr(runner, "remind_report", False)
    return Scripted


@pytest.fixture
def project(client, admin_headers, endpoint):
    m = client.post(
        "/api/v1/admin/models",
        json={"name": "Model A", "deployment": "gpt-a", "context_window": 400_000},
        headers=admin_headers,
    ).json()
    r = client.post(
        "/api/v1/admin/projects",
        json={
            "key": "SUZ",
            "name": "Suzuki",
            "tracker_type": "jira",
            "default_model_id": m["id"],
            # Most tests are about one of the older agents; test_flow.py is about the one flow.
            "agent_choice": True,
        },
        headers=admin_headers,
    )
    assert r.status_code == 201, r.text
    return {**r.json(), "model": m}


def connect(client, headers, project: dict, **values) -> dict:
    """Give the project a new Jira or RTC connection (a demo one by default). Returns it."""
    body = {"name": "Tracker", "tracker_type": "jira", **(values or {"mode": "demo"})}
    made = client.post("/api/v1/admin/trackers", json=body, headers=headers)
    assert made.status_code == 201, made.text
    r = client.patch(
        f"/api/v1/admin/projects/{project['id']}",
        json={"tracker_id": made.json()["id"]},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return made.json()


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


# -- code graphs (phase 5) -------------------------------------------------------------------

GRAPH_SAMPLE = Path(__file__).parent / "data" / "graph-sample.json"


def graph_data(**changes: Any) -> dict[str, Any]:
    """The sample graph (Graphify 0.9.111 output for tests/data/graph-sample-src plus
    PR #1875-style log nodes) as a dict, to change before uploading."""
    data = json.loads(GRAPH_SAMPLE.read_text(encoding="utf-8"))
    data.update(changes)
    return data


def graph_bytes(data: dict[str, Any] | None = None) -> bytes:
    if data is None:
        return GRAPH_SAMPLE.read_bytes()
    return json.dumps(data, separators=(",", ":")).encode()


def upload_graph(
    client,
    run_jobs,
    headers: dict[str, str],
    data: bytes | None = None,
    name: str = "graph.json",
    key: str = "SUZ",
    make_live: bool = True,
    code_date: str = "2026-12-12",
    software: str = "24.12.1",
    chunk: int = 0,
) -> dict:
    body = data if data is not None else graph_bytes()
    r = client.post(
        f"/api/v1/projects/{key}/graphs",
        json={
            "filename": name,
            "size": len(body),
            "code_date": code_date,
            "software_version": software,
            "make_live_if_pass": make_live,
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    vid = r.json()["id"]
    step = chunk or len(body)
    for offset in range(0, len(body), step):
        r = client.put(
            f"/api/v1/projects/{key}/graphs/{vid}/content?offset={offset}",
            content=body[offset : offset + step],
            headers=headers,
        )
        assert r.status_code == 200, r.text
    r = client.post(f"/api/v1/projects/{key}/graphs/{vid}/complete", headers=headers)
    assert r.status_code == 200, r.text
    run_jobs()
    return client.get(f"/api/v1/projects/{key}/graphs/{vid}", headers=headers).json()
