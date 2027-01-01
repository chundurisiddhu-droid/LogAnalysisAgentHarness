"""The decision model: a small model reads big tool results before the agent does
(docs/09 "Decision model"). Watching must change nothing for the agent; hiding must never
cost it a crash, a cited line or a way back to the full result."""

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
from agent_helpers import LOG, call, events, last_tool_message, run_turns, start
from conftest import USER
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from sqlalchemy import select, update
from test_agent_setup import SUB, publish, put
from test_reports import F, sections

from lumina.harness import config as hconfig
from lumina.harness import decision, llm, runner
from lumina.models import AuditEvent, LlmModel, OutputCheck, Turn
from lumina.reports import checks
from lumina.services import decisions

# 300 lines, about 7,000 tokens: the agent gets a preview, the model reads all of it.
HEARTBEATS = {"pattern": "heartbeat", "looking_for": "Whether the token was refreshed at 09:10."}


class Judge(BaseChatModel):
    """A decision model that answers from a script; it records what it was asked."""

    answers: ClassVar[list[Any]] = []
    asked: ClassVar[list[str]] = []
    made: ClassVar[list[tuple[str, int]]] = []

    @property
    def _llm_type(self) -> str:
        return "judge"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # noqa: ANN001, ANN003, ANN202
        Judge.asked.append(str(messages[-1].content))
        step = Judge.answers.pop(0) if Judge.answers else nothing()
        if isinstance(step, Exception):
            raise step
        message = AIMessage(
            content=step,
            usage_metadata={"input_tokens": 7000, "output_tokens": 40, "total_tokens": 7040},
            response_metadata={"lumina_cost": "0.002"},
        )
        return ChatResult(generations=[ChatGeneration(message=message)])


def nothing(reason: str = "Only routine heartbeats.", noticed: str = "") -> str:
    return json.dumps({"answer": "nothing", "reason": reason, "noticed": noticed})


@pytest.fixture
def judge(monkeypatch) -> type[Judge]:
    Judge.answers, Judge.asked, Judge.made = [], [], []

    def factory(model, proxy, key, timeout):  # noqa: ANN001, ANN202
        Judge.made.append((model.name, timeout))
        return Judge()

    monkeypatch.setattr(runner, "decision_factory", factory)
    monkeypatch.setattr(runner, "remind_report", False)
    return Judge


@pytest.fixture
def small(client, admin_headers, project) -> dict:
    """A small model for the checks, not enabled for investigations; watching by default."""
    m = client.post(
        "/api/v1/admin/models",
        json={
            "name": "Small",
            "deployment": "gpt-small",
            "context_window": 200_000,
            "enabled": False,
        },
        headers=admin_headers,
    ).json()
    save(client, admin_headers, model_id=m["id"])
    return m


def save(client, headers, status: int = 200, **values) -> dict:
    now = client.get("/api/v1/admin/decision-model", headers=headers).json()
    body = {
        k: now[k]
        for k in (
            "model_id",
            "default_mode",
            "min_tokens",
            "max_tokens",
            "timeout_seconds",
            "tools",
        )
    }
    r = client.put("/api/v1/admin/decision-model", json={**body, **values}, headers=headers)
    assert r.status_code == status, r.text
    return r.json()


def turn_on(client, headers, project, reason: str = "Trying it out", status: int = 200) -> dict:
    r = client.put(
        f"/api/v1/admin/decision-model/projects/{project['id']}",
        json={"mode": "on", "reason": reason},
        headers=headers,
    )
    assert r.status_code == status, r.text
    return r.json()


def results(client, inv: dict) -> list[dict]:
    return [e["data"] for e in events(client, inv["id"]) if e["kind"] == "tool_result"]


def search(i: int = 1, **args) -> AIMessage:
    return AIMessage(content="", tool_calls=[call("log_search", {**HEARTBEATS, **args}, i)])


# --- the agent's side -------------------------------------------------------------------------


def test_watching_records_the_answer_and_changes_nothing(
    client, run_jobs, project, model, judge, small, settings, db
):
    judge.answers = [nothing(noticed="One gap of 2 s at 09:04.")]
    inv = start(client, run_jobs)

    def after(messages):
        text = last_tool_message(messages)
        assert text.startswith("[tool result #1]\n300 matching lines") and "heartbeat ok" in text
        assert "nothing in this result" not in text
        return AIMessage(content="Done.")

    model.script = [search(), after]
    run_turns(settings)

    # The model read the whole result, the ticket and what the agent was looking for.
    assert judge.made == [("Small", 20)] and len(judge.asked) == 1
    asked = judge.asked[0]
    assert asked.count("heartbeat ok") == 300
    assert "Upload stops after the token expires." in asked
    assert "What the agent is looking for: Whether the token was refreshed at 09:10." in asked

    result = results(client, inv)[0]
    assert result["preview"].startswith("300 matching lines")
    assert result["check"]["answer"] == "nothing" and result["check"]["hidden"] is False
    assert result["check"]["mode"] == "watch" and result["check"]["model"] == "Small"
    row = db.scalars(select(OutputCheck)).one()
    assert (row.answer, row.hidden, row.tool) == ("nothing", False, "log_search")
    assert row.reason == "Only routine heartbeats." and row.noticed == "One gap of 2 s at 09:04."
    assert row.saved_tokens > 2000 and row.measured_at is None  # no report yet

    # The agent is asked to say what it looks for, but doesn't hear about hidden results.
    system = str(model.seen[0][0].content)
    assert isinstance(model.seen[0][0], SystemMessage)
    assert "looking_for" in system and "Results that were checked for you" not in system

    # Its cost shows on its own.
    usage = client.get(f"/api/v1/investigations/{inv['id']}/usage").json()
    agents = {a["key"]: a for a in usage["agents"]}
    assert agents["decision model"]["calls"] == 1
    assert agents["decision model"]["cost"] == pytest.approx(0.002)
    assert {m["key"] for m in usage["models"]} == {"Small", project["model"]["name"]}


def test_a_hidden_result_becomes_a_note_and_can_be_opened(
    client, run_jobs, admin_headers, project, model, judge, small, settings, db
):
    turn_on(client, admin_headers, project)
    judge.answers = [nothing(noticed="One gap of 2 s at 09:04.")]
    inv = start(client, run_jobs)
    draft = {"summary": "x", "findings": sections()["findings"]}
    draft["findings"][0]["refs"] = [f"{F}:303", "#1"]
    fill = AIMessage(
        content="",
        tool_calls=[
            call("report_fill_section", {"section": "findings", "content": draft["findings"]}, 5)
        ],
    )

    def noted(messages):
        text = last_tool_message(messages)
        assert text.startswith(
            "[tool result #1]\nlog_search: nothing in this result helps with “Whether the token "
        )
        assert "What it was: 300 lines from 1 file, 12-10 09:00:00.000 to 12-10 09:04:59" in text
        assert "levels I:300, no crash." in text
        assert "Also noticed: One gap of 2 s at 09:04." in text
        assert "doesn't prove that something didn't happen" in text
        assert 'read_file("/history/tool-results/1.txt")' in text
        assert "heartbeat ok" not in text and len(text) < 1200
        return fill

    def refused(messages):
        text = last_tool_message(messages)
        assert "#1: you got only a note for this result" in text
        return AIMessage(
            content="",
            tool_calls=[call("read_file", {"file_path": "/history/tool-results/1.txt"}, 6)],
        )

    def opened(messages):
        assert "heartbeat ok" in last_tool_message(messages)
        return fill.model_copy(
            update={"tool_calls": [{**fill.tool_calls[0], "id": "call-report_fill_section-7"}]}
        )

    def accepted(messages):
        assert "you got only a note" not in last_tool_message(messages)
        return AIMessage(content="Done.")

    model.script = [search(), noted, refused, opened, accepted]
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "completed", got["status_detail"]
    system = str(model.seen[0][0].content)
    assert "Results that were checked for you" in system

    result = results(client, inv)[0]
    assert result["check"]["hidden"] is True
    assert result["preview"].startswith("300 matching lines")  # the trace shows the result itself
    row = db.scalars(select(OutputCheck)).one()
    assert row.hidden and row.opened_at is not None
    assert len(judge.asked) == 1  # reading a hidden result isn't checked again


@pytest.mark.parametrize(
    ("answer", "recorded"),
    [
        ('{"answer": "relevant", "reason": "Shows when it ran."}', "relevant"),
        ('Sure!\n```json\n{"answer": "unsure", "reason": "Can\'t tell."}\n```', "unsure"),
        ("Nothing here helps.", "failed"),
        ('{"answer": "maybe"}', "failed"),
        ('{"answer": ["nothing"]}', "failed"),
        (TimeoutError("20 s"), "failed"),
    ],
)
def test_in_doubt_the_agent_gets_the_result(
    client, run_jobs, admin_headers, project, model, judge, small, settings, db, answer, recorded
):
    turn_on(client, admin_headers, project)
    judge.answers = [answer]
    start(client, run_jobs)

    def after(messages):
        assert last_tool_message(messages).startswith("[tool result #1]\n300 matching lines")
        return AIMessage(content="Done.")

    model.script = [search(), after]
    run_turns(settings)
    row = db.scalars(select(OutputCheck)).one()
    assert (row.answer, row.hidden, row.saved_tokens) == (recorded, False, 0)


def test_what_is_never_checked(
    client, run_jobs, admin_headers, project, model, judge, small, settings
):
    turn_on(client, admin_headers, project)
    save(client, admin_headers, min_tokens=100)
    inv = start(client, run_jobs)
    note = {"file_path": "/notes/findings.md", "content": f"- Alive at {F}:12 (heartbeat).\n"}
    model.script = [
        AIMessage(
            content="",
            tool_calls=[
                call("log_search", {"pattern": "HTTP"}, 1),  # small
                call("log_search", {"pattern": "no such text"}, 2),  # no match
                call("log_search", {"pattern": "("}, 3),  # an error
                call("log_search", {"pattern": "UPLINK|AndroidRuntime"}, 4),  # has the crash
                call("stacktraces", {}, 5),  # not a tool that is checked
                call("log_lines", {"file": F, "first_line": 1, "last_line": 200}, 6),
            ],
        ),
        AIMessage(content="", tool_calls=[call("write_file", note, 7)]),
        search(8),  # the notes cite one of its lines
        AIMessage(
            content="",
            tool_calls=[
                call(
                    "grep",
                    {
                        "pattern": "heartbeat",
                        "path": "/history/tool-results/8.txt",
                        "output_mode": "content",
                    },
                    9,
                )
            ],
        ),
        AIMessage(content="Done."),
    ]
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "completed", got["status_detail"]
    assert judge.asked == []
    assert not any(r.get("check") for r in results(client, inv))


def test_grep_in_the_inputs_is_checked(client, run_jobs, project, model, judge, small, settings):
    start(client, run_jobs)
    args = {"pattern": "heartbeat", "path": "/inputs", "output_mode": "content"}
    model.script = [
        AIMessage(content="Checking the uplink.", tool_calls=[call("grep", args)]),
        AIMessage(content="Done."),
    ]
    run_turns(settings)
    assert len(judge.asked) == 1 and "(it did not say)" in judge.asked[0]
    assert "# What it said before this call\nChecking the uplink." in judge.asked[0]


def test_a_sub_agents_results_are_checked_against_its_own_job(
    client, run_jobs, admin_headers, project, model, judge, small, settings, db
):
    turn_on(client, admin_headers, project)
    sub = SUB.replace("skills: [uplink-sessions]\n", "")
    put(client, admin_headers, "SUZ", "subagents/log-deep-dive.md", sub)
    publish(client, admin_headers, "SUZ")
    inv = start(client, run_jobs)
    job = "Read the heartbeats between 09:00 and 09:05."

    def noted(messages):
        assert "nothing in this result helps" in last_tool_message(messages)
        return AIMessage(content="Partial: nothing of interest between 09:00 and 09:05.")

    model.script = [
        AIMessage(
            content="",
            tool_calls=[call("task", {"description": job, "subagent_type": "log-deep-dive"}, 1)],
        ),
        search(2),
        noted,
        AIMessage(content="Done."),
    ]
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "completed", got["status_detail"]
    assert len(judge.asked) == 1  # the sub-agent's own result isn't checked
    assert f"# The agent's job now\n{job}" in judge.asked[0]
    assert "Results that were checked for you" in str(model.seen[1][0].content)
    row = db.scalars(select(OutputCheck)).one()
    assert (row.agent_name, row.hidden) == ("log-deep-dive", True)


def test_it_stops_checking_after_three_failures(
    client, run_jobs, project, model, judge, small, settings, db
):
    judge.answers = [RuntimeError("proxy down")] * 5
    inv = start(client, run_jobs)
    model.script = [search(i) for i in range(1, 6)] + [AIMessage(content="Done.")]
    run_turns(settings)
    assert len(judge.asked) == 3
    assert [r.answer for r in db.scalars(select(OutputCheck))] == ["failed"] * 3
    status = [e["data"]["text"] for e in events(client, inv["id"]) if e["kind"] == "status"]
    assert any("failed 3 times in a row" in s for s in status)
    # The next turn tries again.
    client.post(f"/api/v1/investigations/{inv['id']}/messages", json={"text": "more"}, headers=USER)
    model.script = [search(6), AIMessage(content="Done.")]
    run_turns(settings)
    assert len(judge.asked) == 4


def test_compaction_says_what_was_never_read(
    client, run_jobs, admin_headers, project, model, judge, small, settings, db
):
    turn_on(client, admin_headers, project)
    start(client, run_jobs)
    db.execute(update(LlmModel).values(soft_limit_tokens=1060, hard_limit_tokens=100_000))
    db.commit()

    def after(messages):
        context = str(messages[1].content)
        assert "→ hidden, not read: Only routine heartbeats." in context
        assert "searched 'heartbeat'" not in context  # it doesn't count as covered
        return AIMessage(content="Done.")

    model.script = [
        search(),
        AIMessage(content="", tool_calls=[call("compact_context", {"handoff": "Go on."}, 2)]),
        after,
    ]
    run_turns(settings)
    assert model.script == []


# --- was it right? ----------------------------------------------------------------------------


def report_turn(content: dict) -> list[AIMessage]:
    return [
        AIMessage(
            content="",
            tool_calls=[
                call("report_fill_section", {"section": k, "content": v}, i + 20)
                for i, (k, v) in enumerate(content.items())
            ],
        ),
        AIMessage(content="", tool_calls=[call("submit_report", {}, 99)]),
        AIMessage(content="Done, see the report."),
    ]


def cited(ref: str) -> dict:
    content = sections()
    content["findings"][0]["refs"] = [f"{F}:303"]
    content["findings"][1]["refs"] = [ref]
    return content


@pytest.mark.parametrize(
    ("before", "ref", "wrong"),
    [
        ([], f"{F}:50", [f"{F}:50"]),  # it called the evidence irrelevant
        ([], "#1", ["#1"]),
        ([], f"{F}:2", []),  # nothing from this result was used
        # The agent had seen the line before, in a small result.
        ([call("log_lines", {"file": F, "first_line": 48, "last_line": 52}, 1)], f"{F}:50", []),
    ],
)
def test_a_wrong_answer_shows_when_the_agent_cites_the_result(
    client, run_jobs, admin_headers, project, model, judge, small, settings, db, before, ref, wrong
):
    inv = start(client, run_jobs)
    first = [AIMessage(content="", tool_calls=before)] if before else []
    model.script = [*first, search(2), *report_turn(cited(ref))]
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["report_version"] == 1, got["status_detail"]
    row = db.scalars(select(OutputCheck)).one()
    assert row.measured_at is not None
    assert (row.wrong, row.wrong_refs) == (bool(wrong), wrong)

    state = client.get("/api/v1/admin/decision-model", headers=admin_headers).json()
    p = state["projects"][0]
    assert (p["checked"], p["nothing"], p["measured"]) == (1, 1, 1)
    assert p["wrong"] == len(wrong) and p["cost"] == pytest.approx(0.002)
    assert ("turned out to be evidence" in p["blocker"]) is bool(wrong)
    page = client.get(
        "/api/v1/admin/decision-model/checks?show=wrong", headers=admin_headers
    ).json()
    assert [c["wrong_refs"] for c in page["checks"]] == ([wrong] if wrong else [])


# --- the settings -----------------------------------------------------------------------------


def test_settings_are_checked_and_audited(client, admin_headers, project, db):
    assert client.get("/api/v1/admin/decision-model", headers=USER).status_code == 401
    state = client.get("/api/v1/admin/decision-model", headers=admin_headers).json()
    assert state["model_id"] is None and state["default_mode"] == "watch"
    assert state["min_tokens"] == 1000 and state["tools"] == list(hconfig.CHECKABLE_TOOLS)
    assert [p["mode"] for p in state["projects"]] == ["off"]  # no model yet
    save(client, admin_headers, 422, default_mode="on")
    save(client, admin_headers, 422, min_tokens=50)
    save(client, admin_headers, 422, max_tokens=900)
    save(client, admin_headers, 422, timeout_seconds=1)
    save(client, admin_headers, 422, tools=["log_search", "stacktraces"])
    save(client, admin_headers, 404, model_id=str(uuid.uuid4()))
    turn_on(client, admin_headers, project, status=409)  # no model

    state = save(client, admin_headers, model_id=project["model"]["id"], tools=["grep"])
    assert state["model_name"] == project["model"]["name"] and state["tools"] == ["grep"]
    assert [p["mode"] for p in state["projects"]] == ["watch"]
    assert db.scalars(select(AuditEvent).where(AuditEvent.action == "decision_model.update")).one()


def test_hiding_needs_proof_or_a_reason(
    client, admin_headers, project, small, run_jobs, db, monkeypatch
):
    r = client.put(
        f"/api/v1/admin/decision-model/projects/{project['id']}",
        json={"mode": "on"},
        headers=admin_headers,
    )
    assert r.status_code == 409 and "0 of 300" in r.json()["detail"]
    row = turn_on(client, admin_headers, project, reason="Bench project, low risk")
    assert row["mode"] == row["setting"] == "on" and not row["paused"]
    note = db.scalars(select(AuditEvent).where(AuditEvent.action == "decision_model.project")).one()
    assert "Reason: Bench project, low risk" in note.summary
    assert note.after["open_points"].startswith("0 of 300")

    # Another deployment behind the same name was never measured: back to watching.
    client.patch(
        f"/api/v1/admin/models/{small['id']}", json={"deployment": "gpt-x"}, headers=admin_headers
    )
    row = client.get("/api/v1/admin/decision-model", headers=admin_headers).json()["projects"][0]
    assert row["mode"] == "watch" and row["setting"] == "on" and row["paused"]

    # With enough right answers no reason is needed.
    inv = start(client, run_jobs)
    model = db.get(LlmModel, uuid.UUID(small["id"]))
    db.refresh(model)
    turn_id = db.scalars(select(Turn.id)).one()
    monkeypatch.setattr(decisions, "NEEDED", 2)
    for n in (1, 2):
        db.add(
            OutputCheck(
                investigation_id=uuid.UUID(inv["id"]),
                turn_id=turn_id,
                call_number=n,
                tool="log_search",
                args={},
                model_name="Small",
                basis=decision.basis(model),
                mode="watch",
                answer="nothing",
                measured_at=datetime.now(UTC),
                wrong_refs=[],
            )
        )
    db.commit()
    assert turn_on(client, admin_headers, project, reason="")["blocker"] == ""

    # Back to the default, and off.
    for mode, now in ((None, "watch"), ("off", "off")):
        r = client.put(
            f"/api/v1/admin/decision-model/projects/{project['id']}",
            json={"mode": mode},
            headers=admin_headers,
        )
        assert r.json()["mode"] == now


def test_off_means_no_model_call(
    client, run_jobs, admin_headers, project, model, judge, small, settings
):
    client.put(
        f"/api/v1/admin/decision-model/projects/{project['id']}",
        json={"mode": "off"},
        headers=admin_headers,
    )
    start(client, run_jobs)
    model.script = [search(), AIMessage(content="Done.")]
    run_turns(settings)
    assert judge.made == [] and judge.asked == []
    assert "Say what you are looking for" not in str(model.seen[0][0].content)


# --- through the proxy, and with the demo -----------------------------------------------------


def test_the_endpoint_is_asked_once_with_a_short_time_limit(monkeypatch):
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(500, json={"error": {"message": "busy"}})

    monkeypatch.setattr(llm, "transport", httpx.MockTransport(handler))
    cfg = hconfig.EndpointConfig(base_url="https://llm.example.internal", timeout_seconds=600)
    model = LlmModel(name="Small", deployment="gpt-small", context_window=100_000, provider="proxy")
    chat = llm.make_decision_model(model, cfg, "key", 20)
    with pytest.raises(Exception, match="busy"):
        chat.invoke("x")
    assert len(calls) == 1  # no second try: the agent is waiting
    assert calls[0].extensions["timeout"]["read"] == 20
    assert cfg.timeout_seconds == 600


def test_the_demo_shows_a_hidden_result(client, admin_headers, run_jobs, settings, db):
    demo = client.post(
        "/api/v1/admin/models",
        json={"name": "Demo", "deployment": "demo", "context_window": 200_000, "provider": "demo"},
        headers=admin_headers,
    ).json()
    p = client.post(
        "/api/v1/admin/projects",
        json={
            "key": "SUZ",
            "name": "Suzuki",
            "tracker_type": "jira",
            "default_model_id": demo["id"],
            "agent_choice": True,
        },
        headers=admin_headers,
    ).json()
    save(client, admin_headers, model_id=demo["id"])
    turn_on(client, admin_headers, p)
    quiet = b"".join(
        b"12-10 09:%02d:%02d.000  1234  1250 I UPLINK  : state 1 -> 2\n" % (i // 60, i % 60)
        for i in range(100)
    )
    inv = start(client, run_jobs, data=quiet + LOG)
    run_turns(settings)
    row = db.scalars(select(OutputCheck)).one()
    assert (row.tool, row.answer, row.hidden) == ("log_search", "nothing", True)
    assert "none of the 101 lines" in row.reason
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "waiting", got["status_detail"]


# --- the parts --------------------------------------------------------------------------------


def test_references_in_results_and_notes(tmp_path: Path):
    shown = decision.refs_in_result(
        "2 matching lines\n"
        "/inputs/up loads/a.log:12 │ 10:00:01 connect to 10.0.0.1:80\n"
        "12-10 10:00:01.000 /inputs/b.log:7 ┆ text\n"
        "         first 10:00 (/inputs/c.log:9) · last 10:01 (/inputs/c.log:11)\n"
        "/inputs/d.log:\n  3: text\n  40: more\n\n"
        "  ─calls→ graph:app_uplink:L12 · function send · Up.java:4\n"
    )
    assert {p: sorted(a for a, _ in v) for p, v in shown.lines.items()} == {
        "/inputs/up loads/a.log": [12],
        "/inputs/b.log": [7],
        "/inputs/c.log": [9, 11],
        "/inputs/d.log": [3, 40],
    }
    assert shown.nodes == {"graph:app_uplink:L12"}
    (tmp_path / "notes" / "subagents").mkdir(parents=True)
    (tmp_path / "notes" / "subagents" / "x.md").write_text(
        "- Seen at `/inputs/d.log:38-41`, not at /inputs/b.log:8. graph:app_uplink:L12.\n"
    )
    notes = decision.refs_in_notes(tmp_path)
    assert notes.hits(shown) == {"/inputs/d.log:38-41", "graph:app_uplink:L12"}


@pytest.mark.parametrize(
    "line",
    [
        "AndroidRuntime: FATAL EXCEPTION: main",
        "/inputs/a.log:4 │ E AndroidRuntime: \tat com.demo.Token.check(Token.java:212)",
        "F libc    : Fatal signal 11 (SIGSEGV), code 1",
        "*** *** *** *** *** *** ***",
        "E ActivityManager: ANR in com.demo",
        "  #00 pc 0001f3a4  /system/lib/libc.so (abort+12)",
        "Traceback (most recent call last):",
        "[  12.000] Kernel panic - not syncing",
        "I ActivityManager: Process com.demo.uplink (pid 1234) has died",
        "[ 80.1] watchdog: BUG: soft lockup, watchdog bite",
        "java.lang.RuntimeException: x Caused by: java.io.IOException",
    ],
)
def test_crashes_are_never_hidden(line):
    assert decision.CRASH.search(f"10 lines\nsome text\n{line}\nmore\n")


def test_routine_lines_are_not_crashes():
    assert not decision.CRASH.search(LOG.decode().split("12-10 10:14:02.100")[0])


def test_the_evidence_reader_without_a_decider(tmp_path):
    (tmp_path / "history" / "tool-results").mkdir(parents=True)
    (tmp_path / "history" / "tool-results" / "1.txt").write_text("x\n")
    assert checks.EvidenceReader(tmp_path).check("#1")[0] is None
    problem, _ = checks.EvidenceReader(tmp_path, unread=lambda n: n == 1).check("#1")
    assert problem and "Read it first" in problem
