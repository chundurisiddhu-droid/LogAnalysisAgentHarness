"""What people ask with the start of an investigation (docs/09 "What people ask"): the agent gets it
as an instruction, not as a part of the ticket, and "no report" ends in a reply. The report can
follow later."""

import json

import pytest
from agent_helpers import call, events, last_tool_message, run_turns, start
from conftest import USER
from langchain_core.messages import AIMessage, HumanMessage
from test_added_files import say
from test_fta import _demo_project
from test_fta_only import start_without_logs
from test_mcp import call as mcp
from test_mcp import make_key
from test_reports import fill_and_submit, sections

from lumina.db import get_sessionmaker
from lumina.harness import compaction, runner
from lumina.harness.demo_model import DemoModel
from lumina.models import Turn
from lumina.services import no_report

API = "/api/v1/investigations"
NO_REPORT = "Dont use the code graph.\nDont give the report, just analyse it."


@pytest.fixture(autouse=True)
def _reminds(model, monkeypatch):
    """As on a server: an agent that forgets its report is asked for it."""
    monkeypatch.setattr(runner, "remind_report", True)


def people_say(messages) -> list[str]:
    return [str(m.content) for m in messages if isinstance(m, HumanMessage)]


def skip(words: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[call("skip_report", {"words": words})])


def get(client, inv: dict) -> dict:
    return client.get(f"{API}/{inv['id']}").json()


def of_kind(client, inv: dict, kind: str) -> list[dict]:
    return [e["data"] for e in events(client, inv["id"]) if e["kind"] == kind]


# -- the request reaches the agent as an instruction ----------------------------------------------


def test_the_request_is_a_message_of_its_own(client, project, run_jobs, settings, model):
    inv = start(
        client, run_jobs, additional_request="Look at the token store first.\r\nThen audio."
    )
    model.script = [
        AIMessage(content="I start with the token store.", tool_calls=[call("log_inventory")]),
        *fill_and_submit(sections()),
    ]
    run_turns(settings)
    ticket, request = people_say(model.seen[0])
    assert ticket.startswith("Start the investigation.") and "Upload stops after" in ticket
    assert "token store first" not in ticket and "Additional request" not in ticket
    assert request.startswith("Test User asks, with the start of this investigation:\n\nLook at")
    assert "This is an instruction to you, not a part of the ticket." in request
    # The page shows the agent's next words as its answer.
    kinds = [e["kind"] for e in events(client, inv["id"])]
    assert kinds.index("request") < kinds.index("model_call")
    # The ticket's file keeps a copy, so that a report can cite it. It stays data.
    text = (
        settings.home / "data" / "investigations" / inv["id"] / "inputs" / "ticket.md"
    ).read_text()
    assert "## Additional request\n\nLook at the token store first.\nThen audio.\n" in text
    system = str(model.seen[0][0].text)
    assert "# What the engineers ask" in system and "is not one." in system
    # After a compaction it is still there, word for word.
    said, _ = compaction._engineer_messages(model.seen[-1])
    assert said[0].endswith("(The ticket is under Inputs.)") and "Then audio." in said[1]


def test_without_a_request_nothing_is_said_about_one(client, project, run_jobs, settings, model):
    inv = start(client, run_jobs)
    model.script = fill_and_submit(sections())
    run_turns(settings)
    assert len(people_say(model.seen[0])) == 1 and not of_kind(client, inv, "request")


def test_a_message_that_starts_the_agent_comes_after_the_request(
    client, project, run_jobs, settings, model
):
    """The first turn was cancelled before the agent began."""
    inv = start(client, run_jobs, additional_request="Look at audio.")
    assert client.post(f"{API}/{inv['id']}/cancel", headers=USER).status_code == 200
    assert say(client, inv, "And at the uplink.").status_code == 201
    model.script = fill_and_submit(sections())
    run_turns(settings)
    ticket, request, message = people_say(model.seen[0])
    assert "Look at audio." in request and message.endswith("And at the uplink.")
    ids = [m.id for m in model.seen[0] if isinstance(m, HumanMessage)]
    assert len(set(ids)) == 3 and all(i.startswith("turn-") for i in ids)


def test_a_run_again_gets_it_too(client, project, run_jobs, settings, model):
    inv = start(client, run_jobs, additional_request="Look at audio.")
    model.script = fill_and_submit(sections())
    run_turns(settings)
    assert client.post(f"{API}/{inv['id']}/runs", json={}, headers=USER).status_code == 201
    run_jobs()
    model.script, model.seen = fill_and_submit(sections()), []
    run_turns(settings)
    ticket, request = people_say(model.seen[0])
    assert "Look at audio." in request and "Look at audio." not in ticket


# -- no report ----------------------------------------------------------------------------------


def test_no_report_ends_in_a_reply(client, project, run_jobs, settings, model):
    inv = start(client, run_jobs, additional_request=NO_REPORT)
    model.script = [
        AIMessage(content="I leave the graph alone.", tool_calls=[call("log_inventory")]),
        skip("dont give the report,  just analyse it"),
        AIMessage(content="The whole analysis."),
    ]
    run_turns(settings)
    assert "Your reply is the result now" in last_tool_message(model.seen[2])
    got = get(client, inv)
    assert got["status"] == "completed" and got["report_version"] is None
    assert len(model.seen) == 3  # nobody asked for a report
    assert of_kind(client, inv, "no_report") == [
        {"by": "Test User", "words": "dont give the report,  just analyse it"}
    ]


@pytest.mark.parametrize(
    ("request_text", "words"),
    [
        (NO_REPORT, "The evidence is too thin"),  # its own words
        (NO_REPORT, "no"),
        ("", "Upload stops after the token expires"),  # words of the ticket
    ],
)
def test_the_agent_cannot_decide_that_nobody_wants_one(
    client, project, run_jobs, settings, model, request_text, words
):
    inv = start(client, run_jobs, additional_request=request_text)
    model.script = [skip(words), AIMessage(content="Bye."), *fill_and_submit(sections())]
    run_turns(settings)
    assert "no engineer wrote these words" in last_tool_message(model.seen[1])
    assert "haven't submitted a report" in people_say(model.seen[2])[-1]
    assert get(client, inv)["report_version"] == 1 and not of_kind(client, inv, "no_report")


def test_the_reminder_says_what_to_do_when_nobody_wants_one(
    client, project, run_jobs, settings, model
):
    inv = start(client, run_jobs, additional_request=NO_REPORT)
    model.script = [
        AIMessage(content="The analysis."),  # it forgot to say so
        skip("Dont give the report"),
        AIMessage(content="The whole analysis."),
    ]
    run_turns(settings)
    assert "call skip_report with their words instead" in people_say(model.seen[1])[-1]
    got = get(client, inv)
    assert got["report_version"] is None and got["status"] == "completed"


def test_it_holds_after_a_question(client, project, run_jobs, settings, model):
    """The turn goes on in another process then: what it said is in the trace."""
    inv = start(client, run_jobs, additional_request=NO_REPORT)
    ask = call(
        "ask_user", {"questions": [{"text": "Which build?", "why": "x", "assumption": "11"}]}
    )
    model.script = [skip("just analyse it"), AIMessage(content="", tool_calls=[ask])]
    run_turns(settings)
    q = get(client, inv)["question"]
    r = client.post(
        f"{API}/{inv['id']}/questions/{q['id']}/answer",
        json={"answers": [{"choices": [], "text": "12"}], "skipped": False},
        headers=USER,
    )
    assert r.status_code == 200, r.text
    model.script, model.seen = [AIMessage(content="The analysis.")], []
    run_turns(settings)
    assert len(model.seen) == 1 and get(client, inv)["report_version"] is None


def test_stop_and_write_report_counts_more(client, project, run_jobs, settings, model):
    inv = start(client, run_jobs, additional_request=NO_REPORT)

    def stopped(messages) -> AIMessage:
        assert client.post(f"{API}/{inv['id']}/stop", headers=USER).status_code == 201
        return AIMessage(content="", tool_calls=[call("log_inventory")])

    model.script = [
        skip("just analyse it"),
        stopped,
        AIMessage(content="", tool_calls=[call("skip_report", {"words": "just analyse it"}, 1)]),
        AIMessage(content="Done."),
        *fill_and_submit({**sections(), "gaps": [GAP | {"not_checked": True}]}),
    ]
    run_turns(settings)
    assert "stopped the search, so skip_report doesn't work" in last_tool_message(model.seen[3])
    assert get(client, inv)["report_version"] == 1


GAP = {"missing": "The code graph.", "would_decide": "Who calls the token store."}


# -- the report later ---------------------------------------------------------------------------


def test_the_report_can_follow(client, project, run_jobs, settings, model):
    inv = start(client, run_jobs, additional_request=NO_REPORT)
    url = f"{API}/{inv['id']}/write-report"
    assert client.post(url, json={}, headers=USER).status_code == 409  # it hasn't begun yet
    model.script = [skip("just analyse it"), AIMessage(content="The analysis.")]
    run_turns(settings)

    # A question doesn't make one.
    assert say(client, inv, "Why the token?").status_code == 201
    model.script, model.seen = [AIMessage(content="Because.")], []
    run_turns(settings)
    assert len(model.seen) == 1 and get(client, inv)["report_version"] is None

    assert client.post(url, json={}, headers=USER).status_code == 201
    # It forgets the report, and is asked for it.
    model.script = [AIMessage(content="Here it is."), *fill_and_submit(sections())]
    model.seen = []
    run_turns(settings)
    asked = people_say(model.seen[0])[-1]
    assert asked.startswith("Test User wrote:\n\nWrite the report now.")
    assert "Write it from what you have" in asked
    got = get(client, inv)
    assert got["report_version"] == 1 and got["turns"][-1]["kind"] == "message"
    again = client.post(url, json={}, headers=USER)
    assert again.status_code == 409 and "a report already: v1" in again.json()["detail"]


def test_there_is_a_report_already(client, project, run_jobs, settings, model):
    inv = start(client, run_jobs)
    model.script = fill_and_submit(sections())
    run_turns(settings)
    assert say(client, inv, "No new report, just tell me why.").status_code == 201
    model.script = [skip("No new report"), AIMessage(content="Because.")]
    run_turns(settings)
    assert "There is a report already" in last_tool_message(model.seen[-1])
    assert not of_kind(client, inv, "no_report")


def test_a_later_message_opens_the_question_again(client, project, run_jobs, settings, model):
    inv = start(client, run_jobs, additional_request=NO_REPORT)
    model.script = [skip("just analyse it"), AIMessage(content="The analysis.")]
    run_turns(settings)
    sessions = get_sessionmaker()
    with sessions() as db:
        first = db.query(Turn).one().id
    assert no_report.asked_for(sessions, first)
    sent = say(client, inv, "Write the report after all, please.")
    assert no_report.asked_for(sessions, first)  # that turn still ended as it should
    assert not no_report.asked_for(sessions, sent.json()["id"])


# -- what was left alone, in the report -----------------------------------------------------------


def test_the_report_says_what_was_left_out_on_request(client, project, run_jobs, settings, model):
    inv = start(client, run_jobs, additional_request="Dont use the code graph.")
    model.script = fill_and_submit({**sections(), "gaps": [GAP | {"left_out": True}]})
    run_turns(settings)
    (made,) = of_kind(client, inv, "report")
    assert made["left_out"] == ["The code graph."] and "not_checked" not in made
    page = client.get(f"{API}/{inv['id']}/reports/1/html", headers=USER).text
    assert "Not checked: left out on request." in page
    assert get(client, inv)["missing"] == []  # there is nothing to add


# -- MCP and the demo model -----------------------------------------------------------------------


def test_mcp_says_that_the_reply_is_the_result(
    client, admin_headers, project, run_jobs, settings, model
):
    inv = start(client, run_jobs, additional_request=NO_REPORT)
    long = "The analysis. " * 600
    model.script = [skip("just analyse it"), AIMessage(content=long)]
    run_turns(settings)
    got = mcp(
        client, make_key(client, admin_headers)["key"], "get_status", investigation_id=inv["id"]
    )
    assert got["last_reply"] == long.strip() or got["last_reply"] == long
    assert "last_reply is the result" in got["next"] and no_report.WRITE_NOW in got["next"]
    event = next(e for e in got["events"] if e["kind"] == "no_report")
    assert event["by"] == "Test User" and event["words"] == "just analyse it"


@pytest.mark.parametrize("logs", [True, False])
def test_the_demo_model_gives_no_report_and_then_one(
    client, admin_headers, run_jobs, settings, monkeypatch, logs
):
    monkeypatch.setattr(runner, "model_factory", lambda m, cfg, key: DemoModel())
    _demo_project(client, admin_headers)
    extra = {"agent": None, "additional_request": NO_REPORT}
    inv = (
        start(client, run_jobs, **extra) if logs else start_without_logs(client, run_jobs, **extra)
    )
    run_turns(settings)
    _skip_question(client, inv, settings)
    got = get(client, inv)
    assert got["status"] == "completed" and got["report_version"] is None, json.dumps(got)[:2000]
    assert of_kind(client, inv, "no_report")[0]["words"] == "Dont give the report"
    first = next(e for e in of_kind(client, inv, "model_call") if e["agent"] == "main")
    assert "You ask: “Dont use the code graph." in first["text"]
    r = client.post(f"{API}/{inv['id']}/write-report", json={}, headers=USER)
    assert r.status_code == 201
    run_turns(settings)
    got = get(client, inv)
    assert got["report_version"] == 1, of_kind(client, inv, "tool_result")[-3:]


def _skip_question(client, inv: dict, settings) -> None:
    q = get(client, inv)["question"]
    assert q is not None
    r = client.post(
        f"{API}/{inv['id']}/questions/{q['id']}/answer",
        json={"answers": [], "skipped": True},
        headers=USER,
    )
    assert r.status_code == 200, r.text
    run_turns(settings)
