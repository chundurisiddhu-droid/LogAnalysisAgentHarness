"""Telling the agent something while it works: a message, or "stop and write the report"
(docs/09 "Redirecting the agent")."""

import json

import pytest
from agent_helpers import call, events, run_turns, start
from conftest import USER
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import func, select, update
from test_reports import fill_and_submit, sections

from lumina.db import get_sessionmaker
from lumina.harness import runner, turns
from lumina.harness.demo_model import DemoModel
from lumina.models import LlmModel, Project, Redirect, Turn

BEN = {"X-Lumina-User": "Ben"}


def url(inv: dict, path: str = "") -> str:
    return f"/api/v1/investigations/{inv['id']}{path}"


def tell(client, inv: dict, text: str, headers=USER) -> dict:
    r = client.post(url(inv, "/redirects"), json={"text": text}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def stop(client, inv: dict, headers=USER) -> dict:
    r = client.post(url(inv, "/stop"), headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def after(action, *calls: dict, text: str = ""):
    """A model call during which somebody does something."""

    def step(messages) -> AIMessage:
        action()
        return AIMessage(content=text, tool_calls=list(calls))

    return step


def get(client, inv: dict) -> dict:
    return client.get(url(inv)).json()


def told(messages) -> list[str]:
    """What people wrote while the agent worked, as it has it."""
    return [str(m.content) for m in messages if isinstance(m, HumanMessage) and "-r-" in m.id]


def states(client, inv: dict) -> list[str]:
    return [e["data"]["state"] for e in events(client, inv["id"]) if e["kind"] == "redirect_state"]


# -- a message -----------------------------------------------------------------------------------


def test_the_agent_reads_a_message_between_two_steps_and_goes_on(
    client, project, run_jobs, settings, model
):
    inv = start(client, run_jobs)
    sent = {}

    def ana_writes() -> None:
        sent.update(tell(client, inv, "Look at the audio service, not the uplink."))
        # The page shows it at once, with what LUMINA does right now.
        last = events(client, inv["id"])[-1]
        assert last["kind"] == "redirect" and last["data"]["author"] == "Test User"

    model.script = [
        after(ana_writes, call("log_inventory")),
        AIMessage(
            content="I look at audio now.", tool_calls=[call("log_search", {"pattern": "x"})]
        ),
        AIMessage(content="Done."),
    ]
    run_turns(settings)
    assert sent["turn"] is None and sent["redirect"]["state"] == "waiting"
    assert told(model.seen[0]) == []
    first, last = told(model.seen[1]), told(model.seen[2])
    assert len(first) == 1 and first == last
    assert first[0].startswith("Test User wrote:\n\nLook at the audio service, not the uplink.")
    assert "Keep what you have found" in first[0]
    # It came after the result of the step, and the turn went on: there is only this one.
    assert model.seen[1][-1].id.endswith(sent["redirect"]["id"])
    got = get(client, inv)
    assert [t["status"] for t in got["turns"]] == ["done"] and got["status"] == "completed"
    kinds = [e["kind"] for e in events(client, inv["id"])]
    assert kinds.index("redirect") < kinds.index("tool_call") < kinds.index("redirect_state")
    read = next(e["data"] for e in events(client, inv["id"]) if e["kind"] == "redirect_state")
    assert read["state"] == "read" and read["after"] == 1


def test_only_who_started_it_and_admins(client, admin_headers, project, run_jobs, settings, model):
    inv = start(client, run_jobs)

    def ben_tries() -> None:
        for r in (
            client.post(url(inv, "/redirects"), json={"text": "No."}, headers=BEN),
            client.post(url(inv, "/stop"), headers=BEN),
        ):
            assert r.status_code == 409
            assert r.json()["detail"].startswith("Only Test User, who started this investigation")
        # He can write as before: the agent reads it after the turn.
        r = client.post(url(inv, "/messages"), json={"text": "Hello."}, headers=BEN)
        assert r.status_code == 201 and r.json()["status"] == "queued"
        rid = tell(client, inv, "From the admin.", {**admin_headers, **BEN})["redirect"]["id"]
        for what in ("take-back", "dont-wait"):
            r = client.post(url(inv, f"/redirects/{rid}/{what}"), headers=BEN)
            assert r.status_code == 409

    model.script = [
        after(ben_tries, call("log_inventory")),
        AIMessage(content="Turn 1."),
        AIMessage(content="Turn 2."),
    ]
    run_turns(settings)
    assert "From the admin." in told(model.seen[1])[0]
    assert [t["requested_by"] for t in get(client, inv)["turns"]] == ["Test User", "Ben"]


def test_a_message_can_be_taken_back_until_it_is_read(client, project, run_jobs, settings, model):
    inv = start(client, run_jobs)
    ids = []

    def and_back() -> None:
        ids.append(tell(client, inv, "Not this.")["redirect"]["id"])
        r = client.post(url(inv, f"/redirects/{ids[0]}/take-back"), headers=USER)
        assert r.status_code == 200 and r.json()["text"] == "Not this."
        again = client.post(url(inv, f"/redirects/{ids[0]}/take-back"), headers=USER)
        assert again.status_code == 409 and "taken back already" in again.json()["detail"]
        ids.append(tell(client, inv, "But this.")["redirect"]["id"])

    def too_late() -> None:
        r = client.post(url(inv, f"/redirects/{ids[1]}/take-back"), headers=USER)
        assert r.status_code == 409 and "has read this already" in r.json()["detail"]

    model.script = [
        after(and_back, call("log_inventory")),
        after(too_late, text="Done."),
    ]
    run_turns(settings)
    assert len(told(model.seen[1])) == 1 and "But this." in told(model.seen[1])[0]
    assert states(client, inv) == ["taken_back", "read"]
    assert get(client, inv)["status"] == "completed"


def test_a_message_that_comes_too_late_starts_the_next_turn(
    client, project, run_jobs, settings, model
):
    inv = start(client, run_jobs)
    model.script = [
        after(lambda: tell(client, inv, "And the crash?"), text="Done."),
        AIMessage(content="The crash comes from the token."),
    ]
    run_turns(settings)
    got = get(client, inv)
    assert [(t["kind"], t["message"], t["status"]) for t in got["turns"]] == [
        ("start", "", "done"),
        ("message", "And the crash?", "done"),
    ]
    assert states(client, inv) == ["next_turn"]
    # When it is done, there is nobody to redirect: a message is a message.
    sent = tell(client, inv, "Thanks.")
    assert sent["redirect"] is None and sent["turn"]["number"] == 3
    r = client.post(url(inv, "/stop"), headers=USER)
    assert r.status_code == 409 and "isn't working" in r.json()["detail"]


@pytest.mark.parametrize("how", ["retry", "message"])
def test_a_cancelled_turn_leaves_the_message_for_the_next(
    client, project, run_jobs, settings, model, how
):
    inv = start(client, run_jobs)

    def write_then_cancel() -> None:
        tell(client, inv, "Look at audio.")
        assert client.post(url(inv, "/cancel"), headers=USER).status_code == 200
        # Someone who writes now wants the next turn, not this one.
        r = client.post(url(inv, "/stop"), headers=USER)
        assert r.status_code == 409 and "has cancelled" in r.json()["detail"]

    model.script = [after(write_then_cancel, call("log_inventory"))]
    run_turns(settings)
    assert get(client, inv)["status"] == "cancelled" and states(client, inv) == []
    model.script = [
        AIMessage(content="", tool_calls=[call("log_inventory", i=1)]),
        AIMessage(content="Done."),
    ]
    if how == "retry":
        assert client.post(url(inv, "/retry"), json={}, headers=USER).status_code == 201
    else:
        r = client.post(url(inv, "/messages"), json={"text": "Go on."}, headers=USER)
        assert r.status_code == 201
    model.seen.clear()
    run_turns(settings)
    assert [len(told(seen)) for seen in model.seen] == [1, 1]
    assert "Look at audio." in told(model.seen[0])[0]
    assert get(client, inv)["status"] == "completed" and states(client, inv) == ["read"]


def test_a_restart_loses_no_message_and_repeats_none(
    client, project, run_jobs, settings, model, db
):
    inv = start(client, run_jobs)

    def read_but_not_kept() -> None:
        """LUMINA stopped after it wrote down that the agent read it, and before the agent did."""
        tell(client, inv, "Look at audio.")
        with get_sessionmaker()() as s:
            s.execute(update(Redirect).values(state="read"))
            s.commit()

    model.script = [
        after(read_but_not_kept, call("log_inventory")),
        AIMessage(content="", tool_calls=[call("log_inventory", i=1)]),
        RuntimeError("cut off"),
    ]
    run_turns(settings)
    assert [len(told(seen)) for seen in model.seen] == [0, 1, 1]
    db.execute(update(Turn).values(status="running", worker="old-host:1"))
    db.commit()
    assert turns.recover(db, live_workers={"new-host:2"}) == 1
    model.script = [AIMessage(content="Done.")]
    run_turns(settings)
    assert len(told(model.seen[-1])) == 1 and get(client, inv)["status"] == "completed"


def test_a_locked_project_takes_no_message_but_can_be_stopped(
    client, project, run_jobs, settings, model, db
):
    inv = start(client, run_jobs)

    def locked() -> None:
        db.execute(update(Project).values(status="locked"))
        db.commit()
        r = client.post(url(inv, "/redirects"), json={"text": "x"}, headers=USER)
        assert r.status_code == 409 and "is locked" in r.json()["detail"]
        stop(client, inv)

    model.script = [after(locked, call("log_inventory")), AIMessage(content="Stopped.")]
    run_turns(settings)
    assert states(client, inv) == ["read"]


def test_a_message_survives_a_compaction_word_for_word(
    client, project, run_jobs, settings, model, db
):
    db.execute(update(LlmModel).values(soft_limit_tokens=900, hard_limit_tokens=950))
    db.commit()
    inv = start(client, run_jobs)
    model.script = [
        after(lambda: tell(client, inv, "Look at audio."), call("log_inventory")),
        AIMessage(content="NOTHING MISSING"),  # the notes, before the compaction
        AIMessage(content="Done."),
    ]
    run_turns(settings)
    assert "compaction" in [e["kind"] for e in events(client, inv["id"])]
    # It isn't buried among the older messages: it is the last thing the agent reads.
    assert "Look at audio." not in str(model.seen[-1][1].content)
    assert "Look at audio." in str(model.seen[-1][-1].content)


# -- stop and write the report -------------------------------------------------------------------


def test_stop_writes_the_report_with_what_is_there(client, project, run_jobs, settings, model):
    inv = start(client, run_jobs)
    content = sections()
    content.pop("gaps", None)
    content["findings"][0]["refs"] = [content["findings"][0]["refs"][0]]
    _searches, fill, submit, _reply = fill_and_submit(content)
    gap = {"missing": "The audio service.", "would_decide": "Who muted it.", "not_checked": True}
    gaps = call("report_fill_section", {"section": "gaps", "content": [gap]}, 91)

    def twice() -> None:
        stop(client, inv)
        r = client.post(url(inv, "/stop"), headers=USER)
        assert r.status_code == 409 and "pressed Stop already" in r.json()["detail"]

    model.script = [
        AIMessage(content="", tool_calls=[call("log_inventory")]),
        after(twice, call("log_search", {"pattern": "401"})),
        AIMessage(content="", tool_calls=[call("error_groups", {}, 1), call("ask_user", {}, 2)]),
        fill,
        submit,  # refused once: the report doesn't say what was left out
        AIMessage(content="", tool_calls=[gaps]),
        AIMessage(content="", tool_calls=[call("submit_report", {}, 92)]),
        AIMessage(content="Report v1 is there."),
    ]
    run_turns(settings)
    note = told(model.seen[2])[0]
    assert note.startswith("[LUMINA] Test User stopped the search") and "not_checked" in note
    done = [e["data"] for e in events(client, inv["id"]) if e["kind"] == "tool_result"]
    results = {d["name"]: d for d in done}
    for name in ("error_groups", "ask_user"):
        assert results[name]["error"] and "stopped the search" in results[name]["preview"]
    submits = [d["preview"] for d in done if d["name"] == "submit_report"]
    assert "doesn't say what was not checked" in submits[0] and submits[1].startswith("Report v1")
    got = get(client, inv)
    assert got["status"] == "completed" and got["report_version"] == 1
    # The report says who stopped it, in LUMINA's layout, in the page and in the conversation.
    content = client.get(url(inv, "/reports/1")).json()["content"]
    by = {"missing": gap["missing"], "would_decide": gap["would_decide"], "stopped_by": "Test User"}
    assert content["gaps"] == [by]
    html = client.get(url(inv, "/reports/1/html"), headers=USER).text
    assert "Not checked, because Test User stopped the search." in html
    card = next(e["data"] for e in events(client, inv["id"]) if e["kind"] == "report")
    assert card["not_checked"] == ["The audio service."] and card["stopped_by"] == "Test User"
    assert got["missing"] == []  # nobody can add a file for it


def test_stop_can_be_taken_back(client, project, run_jobs, settings, model):
    inv = start(client, run_jobs)

    def and_back() -> None:
        rid = stop(client, inv)["id"]
        r = client.post(url(inv, f"/redirects/{rid}/take-back"), headers=USER)
        assert r.status_code == 200

    model.script = [
        after(and_back, call("log_inventory")),
        AIMessage(content="", tool_calls=[call("log_search", {"pattern": "401"})]),
        AIMessage(content="Done."),
    ]
    run_turns(settings)
    assert all(told(seen) == [] for seen in model.seen)
    assert not any(
        e["data"].get("error") for e in events(client, inv["id"]) if e["kind"] == "tool_result"
    )


def test_a_stop_that_comes_too_late_changes_nothing(client, project, run_jobs, settings, model):
    inv = start(client, run_jobs)
    model.script = [after(lambda: stop(client, inv), text="Done."), AIMessage(content="Turn 2.")]
    run_turns(settings)
    assert states(client, inv) == ["not_needed"] and len(get(client, inv)["turns"]) == 1
    tell(client, inv, "Go on.")
    run_turns(settings)
    assert all(told(seen) == [] for seen in model.seen)


def test_nobody_is_asked_after_stop(client, project, run_jobs, settings, model):
    """The question would hold up the report until someone answers."""
    inv = start(client, run_jobs)
    q = {"questions": [{"text": "Which?", "why": "w", "assumption": "a"}]}
    model.script = [
        after(lambda: stop(client, inv), call("ask_user", q)),
        AIMessage(content="Done."),
    ]
    run_turns(settings)
    assert get(client, inv)["status"] == "completed"


def test_the_agent_is_reminded_of_the_report(
    client, project, run_jobs, settings, model, monkeypatch
):
    """Also in a later turn, when there is none yet: that is what Stop is for."""
    inv = start(client, run_jobs)
    model.script = [AIMessage(content="No report.")]
    run_turns(settings)
    monkeypatch.setattr(runner, "remind_report", True)
    client.post(url(inv, "/messages"), json={"text": "Go on."}, headers=USER)
    model.script = [
        after(lambda: stop(client, inv), call("log_inventory")),
        AIMessage(content="Stopped."),
        AIMessage(content="Still none."),
    ]
    run_turns(settings)
    assert "haven't submitted a report" in str(model.seen[-1][-1].content)


# -- sub-agents ----------------------------------------------------------------------------------


def _with_sub_agent(client, inv, model, wait: bool, *own):
    """The agent hands a job to a sub-agent, and while that works, someone writes."""
    task = {"description": "Check E1.", "subagent_type": "branch-checker"}

    def write() -> None:
        rid = tell(client, inv, "Look at audio.")["redirect"]["id"]
        if not wait:
            r = client.post(url(inv, f"/redirects/{rid}/dont-wait"), headers=USER)
            assert r.status_code == 200 and r.json()["dont_wait"]

    model.script = [
        AIMessage(content="", tool_calls=[call("task", task)]),
        after(write, call("log_inventory")),
        *own,
        AIMessage(content="Done."),
    ]


def test_the_message_waits_for_a_sub_agent(client, project, run_jobs, settings, model):
    inv = start(client, run_jobs, agent="rca_fta")
    _with_sub_agent(client, inv, model, True, AIMessage(content="The branch is fine."))
    run_turns(settings)
    assert not any("Nobody waits" in str(m.content) for m in model.seen[2])
    assert told(model.seen[2]) == []  # the sub-agent goes on with its job
    assert "Look at audio." in told(model.seen[3])[0]
    assert "The branch is fine." in str(model.seen[3][-2].content)


def test_dont_wait_stops_the_sub_agent_and_keeps_what_it_has(
    client, project, run_jobs, settings, model
):
    inv = start(client, run_jobs, agent="rca_fta")
    search = AIMessage(content="", tool_calls=[call("log_search", {"pattern": "401"}, 7)])
    _with_sub_agent(client, inv, model, False, search, search, search)
    run_turns(settings)
    sub = model.seen[2]
    assert "Nobody waits for this job" in str(sub[-1].content)
    refused = [
        e["data"]
        for e in events(client, inv["id"])
        if e["kind"] == "tool_result" and e["data"]["error"]
    ]
    assert len(refused) == 2 and all("you were stopped" in r["preview"] for r in refused)
    # It wanted to go on a third time: LUMINA ends it, and the agent hears what it had looked at.
    main = model.seen[5]
    result = str(main[-2].content)
    assert "stopped before it wrote a result" in result and "Its tool calls: #2" in result
    assert "Look at audio." in told(main)[0]
    assert states(client, inv) == ["dont_wait", "read"]


# -- the demo model ------------------------------------------------------------------------------


@pytest.fixture
def demo(client, admin_headers, monkeypatch):
    """A project with the demo model. ``at`` says what happens during which of its calls."""
    m = client.post(
        "/api/v1/admin/models",
        json={"name": "Demo", "deployment": "demo", "context_window": 200_000, "provider": "demo"},
        headers=admin_headers,
    ).json()
    client.post(
        "/api/v1/admin/projects",
        json={
            "key": "SUZ",
            "name": "S",
            "tracker_type": "jira",
            "default_model_id": m["id"],
            "agent_choice": True,
        },
        headers=admin_headers,
    )
    at: dict = {}
    count = {"n": 0}
    generate = DemoModel._generate

    def counted(self, messages, *args, **kwargs):
        count["n"] += 1
        if action := at.get(count["n"]):
            action()
        return generate(self, messages, *args, **kwargs)

    monkeypatch.setattr(DemoModel, "_generate", counted)
    return at


@pytest.mark.parametrize(("agent", "when"), [("rca", 1), ("rca", 3), ("rca_fta", 3)])
def test_the_demo_model_stops_with_a_report(client, run_jobs, settings, demo, db, agent, when):
    inv = start(client, run_jobs, agent=agent)
    demo[when] = lambda: stop(client, inv)
    run_turns(settings)
    got = get(client, inv)
    assert got["status"] == "completed", got["status_detail"]
    assert got["report_version"] == 1 and got["root_cause_label"] == "hypothesis"
    card = next(e["data"] for e in events(client, inv["id"]) if e["kind"] == "report")
    assert card["stopped_by"] == "Test User"
    assert "Look for other traces of it in the same file." in card["not_checked"]
    # The mark for the agent stays in its draft: a later report still says why.
    root = settings.data_dir / "investigations" / inv["id"]
    draft = json.loads((root / "notes/report-draft.json").read_text())
    assert any(g["not_checked"] for g in draft["gaps"])


def test_the_demo_model_changes_direction(client, run_jobs, settings, demo):
    inv = start(client, run_jobs)
    demo[3] = lambda: tell(client, inv, "Look at the heartbeat before the crash.")
    run_turns(settings)
    evts = events(client, inv["id"])
    read = next(i for i, e in enumerate(evts) if e["kind"] == "redirect_state")
    plan = next(e["data"]["todos"] for e in evts[read:] if e["kind"] == "plan")
    assert "Look for: Look at the heartbeat before the crash." in [t["content"] for t in plan]
    assert "Look for other traces of it in the same file" not in [t["content"] for t in plan]
    assert plan[0] == {"content": "List the inputs and their time ranges", "status": "completed"}
    assert get(client, inv)["status"] == "waiting"  # it asks its question, as always


def test_deleting_the_investigation_takes_them_along(
    client, admin_headers, project, run_jobs, settings, model, db
):
    inv = start(client, run_jobs)
    model.script = [
        after(lambda: tell(client, inv, "x"), call("log_inventory")),
        AIMessage(content="Done."),
    ]
    run_turns(settings)
    assert db.scalar(select(func.count()).select_from(Redirect)) == 1
    r = client.request("DELETE", url(inv), params={"mode": "all"}, headers=USER)
    assert r.status_code in (200, 204), r.text
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Redirect)) == 0
