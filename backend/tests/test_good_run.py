"""The good run: marking a log of a run that worked, what the agent hears and does with it, the
report, and both logs side by side for the web app."""

import json
from datetime import UTC, datetime

import pytest
from agent_helpers import call, events, last_tool_message, run_turns, upload
from conftest import USER
from langchain_core.messages import AIMessage
from sqlalchemy import select, update
from test_added_files import get, heard, pick, retry, root, say
from test_compare import STEPS, text
from test_mcp import call as mcp
from test_mcp import call_error as mcp_error
from test_mcp import make_key
from test_redirects import stop
from test_reports import sections

from lumina.harness import good_run
from lumina.models import (
    Investigation,
    InvestigationFile,
    Project,
    ProjectStatus,
    Report,
    Turn,
    TurnStatus,
)
from lumina.reports import good_run as in_report

API = "/api/v1/investigations"
GOOD, BAD = "/inputs/uploads/good.log", "/inputs/uploads/bad.log"
DAY1, DAY2 = datetime(2026, 5, 4, 9, 0), datetime(2026, 5, 6, 17, 30)
GOOD_LOG = text(STEPS, DAY1).encode()
BAD_LOG = text(
    [
        *(s for s in STEPS if "unmute" not in s[1] and "active" not in s[1]),
        (0.15, "I AudioService: unmute MEDIA"),
        (0.2, "W AudioRoute: still busy, 1 waiting"),
        (31.0, "W AudioService: MEDIA muted for 30 s while playing"),
        (12.0, "I WifiScanner: roam to ap 4"),
    ],
    DAY2,
).encode()
TOOLS = {"compare_runs", "compare_findings", "skip_good_run"}


def line(log: bytes, what: str) -> int:
    return next(n for n, ln in enumerate(log.decode().splitlines(), 1) if what in ln)


ZERO = (line(GOOD_LOG, "call 17 ended"), line(BAD_LOG, "call 17 ended"))
UNMUTE = (line(GOOD_LOG, "unmute MEDIA"), line(BAD_LOG, "unmute MEDIA"))


def begin(client, run_jobs, *files: tuple[str, bytes, bool], **extra) -> dict:
    picks = [
        {"source": "upload", "id": upload(client, name, data)["id"], "good_run": good}
        for name, data, good in files
    ]
    run_jobs()
    r = client.post(
        API,
        json={
            "project_key": "SUZ",
            "description": "No sound after a call.",
            "agent": "rca",
            "files": picks,
            **extra,
        },
        headers=USER,
    )
    if r.status_code == 201:
        run_jobs()
    return {**r.json(), "code": r.status_code}


@pytest.fixture
def inv(client, project, run_jobs) -> dict:
    return begin(client, run_jobs, ("bad.log", BAD_LOG, False), ("good.log", GOOD_LOG, True))


def mark(client, inv, good: bool, *paths: str):
    return client.put(
        f"{API}/{inv['id']}/good-run", json={"paths": list(paths), "good_run": good}, headers=USER
    )


COMPARE = AIMessage(
    content="",
    tool_calls=[
        call("compare_runs", {"good": f"{GOOD}:{ZERO[0]}", "problem": f"{BAD}:{ZERO[1]}"}),
    ],
)


def findings(n: int = 1, **changes) -> AIMessage:
    args = {
        "comparison": n,
        "lined_up_at": "the call ends",
        "summary": "The music gets its sound back before the switch is done.",
        "steps": [
            {"step": "The call ends", "good": ZERO[0], "problem": ZERO[1]},
            {
                "step": "The music gets its sound back",
                "good": UNMUTE[0],
                "problem": UNMUTE[1],
                "good_note": "after the switch",
            },
            {
                "step": "Sound comes out of the speakers",
                "good": line(GOOD_LOG, "output stream active"),
                "problem": None,
            },
        ],
        "first": {
            "differences": ["D1"],
            "title": "The music gets its sound back too early.",
            "why": "In the good run it comes after the switch.",
        },
        "follows": [
            {"differences": ["D3", "D5"], "title": "No sound.", "why": "Nothing unmutes it again."}
        ],
        "set_aside": [{"differences": ["D4"], "title": "Wi-Fi roams.", "why": "Not on the path."}],
        **changes,
    }
    return AIMessage(content="", tool_calls=[call("compare_findings", args)])


def fill() -> AIMessage:
    content = json.loads(
        json.dumps(sections())
        .replace("/inputs/uploads/tcu_main.log:303-306", f"{BAD}:{UNMUTE[1]}")
        .replace("/inputs/uploads/tcu_main.log:303", f"{BAD}:{UNMUTE[1]}")
        .replace("/inputs/uploads/tcu_main.log", BAD)
        .replace(', "#2"', "")
    )
    return AIMessage(
        content="",
        tool_calls=[
            call("report_fill_section", {"section": k, "content": v}, i)
            for i, (k, v) in enumerate(content.items())
        ],
    )


SUBMIT = AIMessage(content="", tool_calls=[call("submit_report", {}, 99)])


def say_last(messages) -> AIMessage:
    return AIMessage(content=last_tool_message(messages))


def reply(client, inv) -> str:
    return [e["data"]["text"] for e in events(client, inv["id"]) if e["kind"] == "message"][-1]


def of_kind(client, inv, kind: str) -> list[dict]:
    return [e["data"] for e in events(client, inv["id"]) if e["kind"] == kind]


# -- marking --------------------------------------------------------------------------------
def test_marked_at_the_start(client, inv, model, settings):
    assert {f["input_path"]: f["good_run"] for f in inv_files(client, inv)} == {
        "uploads/bad.log": False,
        "uploads/good.log": True,
    }
    model.script = [
        AIMessage(content="", tool_calls=[call("log_inventory"), call("log_search", SEARCH, 1)]),
        AIMessage(content="", tool_calls=[call("log_search", {**SEARCH, "files": ["good.log"]})]),
        say_last,
    ]
    run_turns(settings)
    system, first = (str(m.content) for m in model.seen[0][:2])
    assert "# The good run" in system and "compare_runs its line in each" in system
    assert set(model.tool_names) >= TOOLS
    assert "good.log (" in first and "from good.log, a good run: it worked there)" in first
    # The inventory and the first search run side by side, so either can be done first.
    results = of_kind(client, inv, "tool_result")
    (listed,) = [e["preview"] for e in results if e["name"] == "log_inventory"]
    left_out, named = [e["preview"] for e in results if e["name"] == "log_search"]
    assert "good run: it worked there" in listed
    # A search leaves the good run out and says so, unless it is named.
    assert "bad.log" in left_out and f"Without the good run ({GOOD})" in left_out
    assert f"{GOOD}\n" not in left_out
    assert GOOD in named and "Without the good run" not in named
    manifest = json.loads((root(settings, inv) / "inputs" / "manifest.json").read_text())
    assert [m.get("good_run", False) for m in manifest] == [False, True]


SEARCH = {"pattern": "unmute MEDIA"}


def inv_files(client, inv) -> list[dict]:
    return get(client, inv)["files"]


def test_without_a_good_run_nothing_changes(client, project, run_jobs, model, settings):
    inv = begin(client, run_jobs, ("bad.log", BAD_LOG, False))
    model.script = [AIMessage(content="", tool_calls=[call("log_search", SEARCH)]), say_last]
    run_turns(settings)
    assert not TOOLS & set(model.tool_names)
    assert "good run" not in str(model.seen[0][0].content).split("# The report")[0]
    assert "good run" not in str(model.seen[0][1].content) + reply(client, inv)


def test_a_good_run_alone_is_not_enough(client, project, run_jobs, model, settings):
    r = begin(client, run_jobs, ("good.log", GOOD_LOG, True))
    assert r["code"] == 422 and "Every file is marked as a good run" in r["detail"]

    inv = begin(client, run_jobs, ("bad.log", BAD_LOG, False))
    r = mark(client, inv, True, BAD)
    assert r.status_code == 422 and "Every file" in r.json()["detail"]
    assert not inv_files(client, inv)[0]["good_run"]
    assert mark(client, inv, True, "/inputs/uploads/x.log").status_code == 404
    assert mark(client, inv, False, BAD).status_code == 204  # nothing to change
    assert of_kind(client, inv, "good_run_marked") == []


def test_marks_need_a_project_that_goes_on(client, inv, db, settings):
    db.execute(update(Project).values(status=ProjectStatus.locked))
    db.commit()
    assert mark(client, inv, False, GOOD).status_code == 409


def test_marked_later_and_not_any_more(client, project, run_jobs, model, settings):
    inv = begin(client, run_jobs, ("bad.log", BAD_LOG, False), ("good.log", GOOD_LOG, False))
    model.script = [AIMessage(content="First reply.")]
    run_turns(settings)
    assert not TOOLS & set(model.tool_names)

    assert mark(client, inv, True, GOOD).status_code == 204
    noted = of_kind(client, inv, "good_run_marked")
    assert noted == [{"by": "Test User", "good_run": True, "files": [GOOD], "count": 1}]
    assert not of_kind(client, inv, "good_run")
    model.script = [AIMessage(content="Second reply.")]
    say(client, inv, "Compare them.")
    run_turns(settings)
    assert set(model.tool_names) >= TOOLS
    assert heard(model).startswith("Bench tester wrote:\n\nCompare them.")
    assert f"[LUMINA] Marked as a good run: {GOOD}. It is a log of the same steps" in heard(model)
    manifest = json.loads((root(settings, inv) / "inputs" / "manifest.json").read_text())
    assert manifest[1]["good_run"] is True

    # The agent hears of it once.
    model.script = [AIMessage(content="Third reply.")]
    say(client, inv, "And now?")
    run_turns(settings)
    assert "[LUMINA]" not in heard(model)

    mark(client, inv, False, GOOD)
    model.script = [AIMessage(content="Fourth reply.")]
    say(client, inv, "It was the wrong one.")
    run_turns(settings)
    assert f"[LUMINA] Not a good run any more: {GOOD}." in heard(model)
    model.script = [AIMessage(content="Fifth reply.")]
    say(client, inv, "Go on.")
    run_turns(settings)
    assert not TOOLS & set(model.tool_names)


def test_a_good_run_that_is_added_later(client, project, run_jobs, model, settings):
    inv = begin(client, run_jobs, ("bad.log", BAD_LOG, False))
    model.script = [AIMessage(content="First reply.")]
    run_turns(settings)
    new = pick(client, run_jobs, "good.log", GOOD_LOG, good_run=True)
    assert say(client, inv, "This one worked.", [new]).status_code == 201
    said = of_kind(client, inv, "message")[-1]
    assert said["files"] == [{"path": GOOD, "size": len(GOOD_LOG), "good_run": True}]
    model.script = [COMPARE, say_last]
    run_turns(settings)
    text_ = heard(model)
    assert f"- {GOOD} · " in text_ and "good run: it worked there" in text_
    assert "Marked as a good run" not in text_  # said once, with the file
    assert "differences between the good run" in reply(client, inv)


def test_a_turn_that_goes_on_keeps_its_marks(client, inv, model, settings, db):
    """LUMINA stopped in the middle of a turn, and someone took the mark away since."""
    model.script = [COMPARE, RuntimeError("gone")]
    run_turns(settings)
    mark(client, inv, False, GOOD)
    turn = db.scalar(select(Turn))
    turn.status, turn.finished_at, turn.error = TurnStatus.queued, None, ""
    db.commit()
    model.script = [COMPARE, say_last]
    run_turns(settings)
    assert "differences between the good run" in reply(client, inv)
    # The next one has it, and says so.
    model.script = [AIMessage(content="Next.")]
    say(client, inv, "Go on.")
    run_turns(settings)
    assert "Not a good run any more" in heard(model)


def test_try_again_hears_of_a_new_mark(client, project, run_jobs, model, settings):
    inv = begin(client, run_jobs, ("bad.log", BAD_LOG, False), ("good.log", GOOD_LOG, False))
    model.script = [AIMessage(content="", tool_calls=[call("log_inventory")]), RuntimeError("no")]
    run_turns(settings)
    mark(client, inv, True, GOOD)
    retry(client, inv)
    model.script = [AIMessage(content="Now with the good run.")]
    run_turns(settings)
    assert "Marked as a good run" in heard(model) and set(model.tool_names) >= TOOLS


# -- comparing ------------------------------------------------------------------------------
def test_compared_and_in_the_report(client, inv, model, settings, db):
    model.script = [COMPARE, findings(), fill(), SUBMIT, AIMessage(content="Done.")]
    run_turns(settings)
    results = {e["name"]: e["preview"] for e in of_kind(client, inv, "tool_result")}
    compared = results["compare_runs"]
    assert "5 differences between the good run" in compared, compared
    assert f"D1 · Other order\n  good run +0.410 s {GOOD}:{UNMUTE[0]} AudioService" in compared
    assert "compare_findings takes this result as comparison 1." in compared
    assert "Not looked at: 1 (D2)" in results["compare_findings"]

    [found] = of_kind(client, inv, "good_run")
    assert found["first"]["kind"] == "order" and found["not_looked"] == 1
    assert found["first"]["good"] == [{"line": UNMUTE[0], "at": 0.41, "ref": f"{GOOD}:{UNMUTE[0]}"}]
    assert [s["first"] for s in found["steps"]] == [False, True, False]
    assert found["steps"][1]["good"]["note"] == "after the switch"
    assert found["steps"][2]["problem"] is None
    assert found["not_looked_at"][0]["title"] == "AudioRoute: still busy, 1 waiting"
    assert client.get(f"{API}/{inv['id']}/good-run").json()["comparisons"] == [found]

    report = db.scalar(select(Report))
    assert report.content["good_run"]["comparisons"] == [found]
    assert f"{GOOD}:{UNMUTE[0]}" in report.excerpts
    html = client.get(f"{API}/{inv['id']}/reports/1/html", headers=USER).text
    part = html.split('id="s-good_run"')[1].split("</section>")[0]
    assert "Compared with the good run" in part and "First difference</span>" in part
    assert "0.410 s, after the switch" in part and "No such line in these 60 s" in part
    assert "<b>Set aside:</b> Wi-Fi roams. Not on the path." in part
    assert f'data-good="{GOOD}:{ZERO[0]}" data-problem="{BAD}:{ZERO[1]}"' in part
    assert "good.log (good run)" in html


def test_a_report_needs_the_comparison(client, inv, model, settings):
    model.script = [fill(), SUBMIT, say_last]
    run_turns(settings)
    assert f"good run: {GOOD} is a log of a run that worked" in reply(client, inv)
    assert "skip_good_run" in reply(client, inv)


def test_a_good_run_that_does_not_fit(client, inv, model, settings, db):
    skip = call("skip_good_run", {"file": GOOD, "reason": "The call never ends in it."})
    gap = {"missing": "A good run of the call.", "would_decide": "The order.", "good_run": True}
    model.script = [
        AIMessage(content="", tool_calls=[skip]),
        fill(),
        SUBMIT,
        lambda messages: AIMessage(
            content=last_tool_message(messages),
            tool_calls=[call("report_fill_section", {"section": "gaps", "content": [gap]}, 50)],
        ),
        SUBMIT,
        AIMessage(content="Done."),
    ]
    run_turns(settings)
    first = [e["preview"] for e in of_kind(client, inv, "tool_result") if e["name"].startswith("s")]
    assert "gaps: the good run could not be compared" in first[1]
    [found] = of_kind(client, inv, "good_run")
    assert found == {"skipped": {"path": GOOD, "reason": "The call never ends in it.", "turn": 1}}
    assert "good_run" not in db.scalar(select(Report)).content
    [missing] = get(client, inv)["missing"]
    assert missing["missing"] == gap["missing"] and missing["good_run"] is True


def test_the_mark_goes_and_the_comparison_leaves_the_report(client, inv, model, settings, db):
    model.script = [COMPARE, findings(), fill(), SUBMIT, AIMessage(content="Done.")]
    run_turns(settings)
    mark(client, inv, False, GOOD)
    model.script = [SUBMIT, AIMessage(content="Without it.")]
    say(client, inv, "It is from another device.")
    run_turns(settings)
    assert "submit the next version" in heard(model)
    old, new = db.scalars(select(Report).order_by(Report.version))
    assert "good_run" in old.content and "good_run" not in new.content


def test_a_new_good_run_has_to_be_compared_too(client, inv, model, settings, run_jobs):
    model.script = [COMPARE, findings(), fill(), SUBMIT, AIMessage(content="Done.")]
    run_turns(settings)
    new = pick(client, run_jobs, "other.log", GOOD_LOG + b"\n", good_run=True)
    r = say(client, inv, "One more.", [new])
    assert r.status_code == 201, r.text
    model.script = [SUBMIT, say_last]
    run_turns(settings)
    assert "good run: /inputs/uploads/other.log is a log of a run that worked" in reply(client, inv)


def test_stopped_before_it_was_compared(client, inv, model, settings, db):
    def then_stop(messages):
        stop(client, inv)
        return AIMessage(content="", tool_calls=[call("log_inventory")])

    gap = {"missing": "The good run.", "would_decide": "The order.", "not_checked": True}
    gaps = call("report_fill_section", {"section": "gaps", "content": [gap]}, 50)
    model.script = [
        then_stop,
        fill(),
        AIMessage(content="", tool_calls=[gaps]),
        SUBMIT,
        AIMessage(content="Done."),
    ]
    run_turns(settings)
    assert db.scalar(select(Report)) is not None


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"comparison": 7}, "#7 is not a compare_runs result"),
        ({"first": {"differences": ["D9"], "title": "x", "why": "y"}}, "there is no difference D9"),
        ({"first": {"differences": ["D3"], "title": "x", "why": "y"}}, "D3 is already in first"),
        ({"steps": [{"step": "x", "good": 999_999}]}, "has no line 999999"),
        ({"steps": [{"step": "x"}]}, "give the line number in at least one"),
        ({"summary": "We are 90% sure."}, "confidence"),
    ],
)
def test_findings_that_are_refused(client, inv, model, settings, changes, why):
    model.script = [COMPARE, findings(**changes), say_last]
    run_turns(settings)
    assert why in reply(client, inv)
    assert of_kind(client, inv, "good_run") == []


@pytest.mark.parametrize(
    ("args", "why"),
    [
        ({"good": f"{BAD}:1", "problem": f"{BAD}:2"}, "bad.log is not marked as a good run"),
        ({"good": f"{GOOD}:1", "problem": f"{GOOD}:2"}, "good.log is a good run too"),
        ({"good": "good.log", "problem": f"{BAD}:2"}, "is not a line of a log"),
    ],
)
def test_comparisons_that_are_refused(client, inv, model, settings, args, why):
    model.script = [AIMessage(content="", tool_calls=[call("compare_runs", args)]), say_last]
    run_turns(settings)
    assert why in reply(client, inv)


def test_the_step_of_the_first_difference():
    def at(good, problem):
        return {"good": good and {"line": good}, "problem": problem and {"line": problem}}

    first = {"good": [{"line": 7}], "problem": [{"line": 90}, {"line": 40}]}
    # Not the first line of the difference, but the one that comes first in the log.
    assert good_run._first_step([at(5, 30), at(9, 90), at(7, 40)], first) == 2
    assert good_run._first_step([at(5, 30), at(7, None)], first) == 1  # only in the good run
    assert good_run._first_step([at(5, 30)], first) is None


def test_the_agent_cannot_write_the_file_itself(client, inv, model, settings):
    write = call("write_file", {"file_path": "/notes/good-run.json", "content": "{}"})
    model.script = [AIMessage(content="", tool_calls=[write]), say_last]
    run_turns(settings)
    assert "denied" in reply(client, inv).lower()


# -- the page with both logs side by side ------------------------------------------------------
def test_side_by_side(client, inv, model, settings):
    params = {"good": f"{GOOD}:{ZERO[0]}", "problem": f"{BAD}:{ZERO[1]}"}
    url = f"{API}/{inv['id']}/good-run/compare"
    r = client.get(url, params=params)
    assert r.status_code == 422 and "Try again when the agent has started" in r.json()["detail"]
    model.script = [AIMessage(content="Done.")]
    run_turns(settings)

    got = client.get(url, params=params).json()
    assert [d["id"] for d in got["differences"]] == ["D1", "D2", "D3", "D4", "D5"]
    assert got["differences"][0]["good"] == [UNMUTE[0]]
    assert (got["good"]["line"], got["problem"]["line"]) == ZERO
    row = next(r for r in got["rows"] if r["what"] == "problem" and r["difference"] == "D1")
    assert row["other"]["line"] == UNMUTE[0] and row["problem"]["at"] == 0.15
    fewer = client.get(url, params={**params, "after": 5, "only": "Audio"}).json()
    assert [d["kind"] for d in fewer["differences"]] == ["order", "problem", "good"]
    assert client.get(url, params={**params, "good": "x:1:2"}).status_code == 422
    assert client.get(url, params={**params, "after": 9999}).status_code == 422

    lines = client.get(
        f"{API}/{inv['id']}/good-run/lines",
        params={"zero": params["good"], "first": ZERO[0], "count": 3},
    ).json()
    assert [ln["line"] for ln in lines] == [ZERO[0], ZERO[0] + 1, ZERO[0] + 2]
    assert lines[0]["at"] == 0.0 and lines[0]["text"] == "Telephony: call 17 ended"


def test_side_by_side_without_a_mark_and_without_logs(client, inv, model, settings, db):
    model.script = [AIMessage(content="Done.")]
    run_turns(settings)
    # Without the mark the page still works: people may look at any two logs.
    db.execute(update(InvestigationFile).values(good_run=False))
    db.commit()
    params = {"good": f"{GOOD}:{ZERO[0]}", "problem": f"{BAD}:{ZERO[1]}"}
    url = f"{API}/{inv['id']}/good-run/compare"
    assert client.get(url, params=params).status_code == 200
    # When the log files were deleted, it says so.
    db.execute(update(Investigation).values(files_deleted_at=datetime.now(UTC)))
    db.commit()
    assert client.get(url, params=params).status_code == 404


def test_compaction_keeps_what_was_found(client, inv, model, settings):
    from lumina.harness import compaction, good_run  # noqa: PLC0415

    model.script = [COMPARE, findings(), AIMessage(content="Done.")]
    run_turns(settings)
    notes = compaction._read_notes(root(settings, inv))
    assert "/notes/good-run.json (in short)" in notes and '"comparisons"' not in notes
    assert f"#1 compared {GOOD}:{ZERO[0]} (good run) with {BAD}:{ZERO[1]}" in notes
    assert "Set aside: Wi-Fi roams." in notes and "Not looked at: 1" in notes
    assert good_run.for_report(root(settings, inv), []) is None


def test_old_reports_have_no_comparison():
    assert in_report.view(None) is None and in_report.view({"comparisons": []}) is None


# -- over MCP, and with the demo model ----------------------------------------------------------
@pytest.fixture
def demo_model(client, admin_headers, project, monkeypatch):
    r = client.patch(
        f"/api/v1/admin/models/{project['model']['id']}",
        json={"provider": "demo"},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text


BROKEN = BAD_LOG.replace(b"W AudioRoute: still busy", b"E AudioRoute: still busy")


@pytest.mark.parametrize("agent", ["rca", "rca_fta"])
def test_the_demo_model_compares(client, demo_model, run_jobs, settings, agent):
    files = ("bad.log", BROKEN, False), ("good.log", GOOD_LOG, True)
    inv = begin(client, run_jobs, *files, agent=agent)
    run_turns(settings)
    if q := get(client, inv)["question"]:
        url = f"{API}/{inv['id']}/questions/{q['id']}/answer"
        client.post(url, json={"skipped": True}, headers=USER)
        run_turns(settings)
    [found] = of_kind(client, inv, "good_run")
    assert found["problem"]["path"] == BAD and found["first"]["kind"] == "order", found
    assert get(client, inv)["report_version"] == 1, reply(client, inv)
    assert "I compared the logs with the good run" in reply(client, inv)
    html = client.get(f"{API}/{inv['id']}/reports/1/html", headers=USER).text
    assert "Compared with the good run" in html
    assert not [m for m in get(client, inv)["missing"] if m["good_run"]]


@pytest.mark.parametrize("agent", ["rca", "rca_fta"])
def test_the_demo_model_with_a_good_run_added_later(client, demo_model, run_jobs, settings, agent):
    inv = begin(client, run_jobs, ("bad.log", BROKEN, False), agent=agent)
    run_turns(settings)
    if q := get(client, inv)["question"]:
        url = f"{API}/{inv['id']}/questions/{q['id']}/answer"
        client.post(url, json={"skipped": True}, headers=USER)
        run_turns(settings)
    [missing] = get(client, inv)["missing"]
    assert missing["good_run"]
    new = pick(client, run_jobs, "good.log", GOOD_LOG, good_run=True, gap=missing["missing"])
    say(client, inv, "", [new])
    run_turns(settings)
    assert of_kind(client, inv, "good_run")[0]["first"]
    assert get(client, inv)["report_version"] == 2, reply(client, inv)
    assert not [m for m in get(client, inv)["missing"] if m["good_run"]]
    # A log that has nothing to do with it.
    other = b"05-06 17:30:00.000  100   200 I kernel: hello\n" * 5
    new = pick(client, run_jobs, "other.log", other, good_run=True)
    say(client, inv, "", [new])
    mark(client, inv, False, GOOD)
    run_turns(settings)
    skipped = of_kind(client, inv, "good_run")[-1]["skipped"]
    assert skipped["path"].endswith("other.log")
    assert "The good run can't be compared" in reply(client, inv)
    assert get(client, inv)["report_version"] == 3
    assert get(client, inv)["missing"][-1]["good_run"]


def test_over_mcp(client, admin_headers, demo_model, run_jobs, settings):
    key = make_key(client, admin_headers)["key"]
    bad, good = (
        upload(client, n, d)["id"] for n, d in (("bad.log", BROKEN), ("good.log", GOOD_LOG))
    )
    run_jobs()
    args = {"project": "SUZ", "description": "No sound.", "uploads": [bad], "agent": "rca"}
    error = mcp_error(client, key, "start_investigation", **args, good_runs=["x.log"])
    assert "'x.log' is none of the files" in error
    error = mcp_error(client, key, "start_investigation", **args, good_runs=[bad])
    assert "Every file is marked as a good run" in error
    made = mcp(client, key, "start_investigation", **args, good_runs=[good])
    assert made["files"] == ["uploads/bad.log", "uploads/good.log"]
    inv = {"id": made["id"]}
    run_jobs()
    run_turns(settings)
    status = mcp(client, key, "get_status", investigation_id=inv["id"])
    event = next(e for e in status["events"] if e["kind"] == "good_run")
    assert event["good_run"] == GOOD and event["first_difference"]
    report = mcp(client, key, "get_report", investigation_id=inv["id"])
    [compared] = report["good_run"]
    assert compared["steps"][0]["step"] == "Both logs are lined up here"
    parts = mcp(
        client, key, "get_investigation", investigation=inv["id"], parts=["files", "report"]
    )
    assert [f.get("good_run") for f in parts["files"]["items"]] == [None, True]
    assert "good_run" in str(parts["report"])

    # A file that is there already.
    error = mcp_error(client, key, "send_message", investigation_id=inv["id"], good_runs=[GOOD])
    assert "Say in text" in error
    mark(client, inv, False, GOOD)
    mcp(client, key, "send_message", investigation_id=inv["id"], text="Again.", good_runs=[GOOD])
    assert of_kind(client, inv, "good_run_marked")[-1] == {
        "by": "Asha Rao",
        "good_run": True,
        "files": [GOOD],
        "count": 1,
    }
    # A new one, with the message.
    more = upload(client, "more.log", GOOD_LOG + b"\n")["id"]
    run_jobs()
    sent = mcp(client, key, "send_message", investigation_id=inv["id"], good_runs=[more])
    assert sent["files"] == ["/inputs/uploads/more.log"]
    assert inv_files(client, inv)[-1]["good_run"]
