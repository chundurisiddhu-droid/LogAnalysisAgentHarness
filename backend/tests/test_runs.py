"""Run again: a second answer to the same problem, which run the lists show, and two reports side
by side (docs/09 "Run again", docs/10 "Comparing two reports")."""

import copy
import uuid

import pytest
from agent_helpers import LOG, call, events, kinds, run_turns, start, upload
from conftest import USER
from langchain_core.messages import AIMessage
from sqlalchemy import select, update
from test_deletion import OTHER, blobs, delete, folder
from test_fta import _demo_project, _finish_first_turn
from test_mcp import call as mcp_call
from test_mcp import make_key
from test_reports import F, fill_and_submit, sections

from lumina.models import Investigation, Project, Turn
from lumina.reports import compare
from lumina.services import runs

API = "/api/v1/investigations"
QUESTION = {
    "text": "Which build?",
    "why": "The token code changed.",
    "options": ["24.1", "24.2"],
    "assumption": "24.2",
}


@pytest.fixture
def model_b(client, admin_headers) -> dict:
    return client.post(
        "/api/v1/admin/models",
        json={"name": "Model B", "deployment": "gpt-b", "context_window": 400_000},
        headers=admin_headers,
    ).json()


@pytest.fixture
def first(client, project, run_jobs, settings, model):
    """An investigation with a report."""

    def make(**extra) -> dict:
        inv = start(client, run_jobs, **extra)
        model.script = fill_and_submit(sections())
        run_turns(settings)
        return get(client, inv["id"])

    return make


@pytest.fixture
def again(client, model_b, run_jobs, settings, model):
    """Runs an investigation again, to the end unless ``content`` is None."""

    def make(inv: dict, content: dict | None = None, headers: dict = USER, **body) -> dict:
        r = client.post(
            f"{API}/{inv['id']}/runs",
            json={"model_id": model_b["id"], "agent": inv["agent"], **body},
            headers=headers,
        )
        assert r.status_code == 201, r.text
        run_jobs()
        if content is not None:
            model.script = fill_and_submit(content)
            run_turns(settings)
        return get(client, r.json()["id"])

    return make


def get(client, inv_id: str) -> dict:
    return client.get(f"{API}/{inv_id}").json()


def rows(client, **filters) -> list[dict]:
    return client.get(f"{API}/search", params=filters).json()["items"]


def second_opinion() -> dict:
    """A report that shares F1 with ``sections()``, and nothing else."""
    out = copy.deepcopy(sections())
    out["root_cause"] |= {
        "statement": "Nobody renews the token: the renewal is started by a timer that never runs.",
        "label": "confirmed",
        "evidence_for": [{"text": "Heartbeats, but no renewal", "refs": [f"{F}:200-210"]}],
    }
    out["findings"] = [
        {
            "id": "F1",
            "title": "No renewal in two hours",
            "detail": "Only heartbeats.",
            "label": "hypothesis",
            "refs": [f"{F}:200"],
        },
        {
            "id": "F2",
            "title": "The server says 401",
            "detail": "The token is too old.",
            "label": "confirmed",
            "refs": [f"{F}:303-304"],
        },
    ]
    out["alternatives"] = []
    return out


# --- Starting ------------------------------------------------------------------------------------


def test_a_second_run_starts_from_zero_with_the_same_inputs(
    client, first, again, settings, model, run_jobs
):
    one = first()
    assert one["run_number"] == 1 and one["run_group"] is None and one["run_from"] is None
    assert [r["stands"] for r in one["runs"]] == [True]
    old = folder(settings, one)
    before = model.seen[0][-1].content

    two = again(one)
    assert two["id"] != one["id"] and two["run_number"] == 2 and two["status"] == "queued"
    assert two["model_name"] == "Model B" and two["agent"] == one["agent"]
    assert two["run_from"] == {"id": one["id"], "number": 1, "said": 0}
    assert two["reports"] == [] and [t["kind"] for t in two["turns"]] == ["start"]
    assert [f["input_path"] for f in two["files"]] == [f["input_path"] for f in one["files"]]
    new = folder(settings, two)
    for name in ("inputs/uploads/tcu_main.log", ".lumina/logs.sqlite"):
        assert (new / name).stat().st_ino == (old / name).stat().st_ino  # a link, not a copy
    ticket = (new / "inputs/ticket.md").read_text()
    earlier = (old / "inputs/ticket.md").read_text()
    # The same text at the same lines; only who started it differs.
    assert ticket.splitlines()[:-1] == earlier.splitlines()[:-1]
    assert ticket.splitlines()[-1] == "Started by Test User with Model B, agent rca."

    model.seen.clear()
    model.script = fill_and_submit(second_opinion())
    run_turns(settings)
    two = get(client, two["id"])
    assert two["status"] == "completed" and two["report_version"] == 1
    # The agent gets what the first one got, and nothing of what that one found.
    after = model.seen[0][-1].content
    assert after.replace("Model B", "Model A") == before
    assert "never renewed" not in str(model.seen[0])

    # Both reports are v1. A download says which run it is from.
    names = [
        client.get(f"{API}/{i}/reports/1/html?download=true", headers=USER).headers
        for i in (one["id"], two["id"])
    ]
    first_name, second_name = (h["content-disposition"] for h in names)
    assert "run" not in first_name
    assert second_name == first_name.replace("-v1.html", "-run2-v1.html")

    # The first run's page says so.
    seen = events(client, one["id"])[-1]
    assert seen["kind"] == "run_started"
    assert seen["data"] == {"id": two["id"], "number": 2, "by": "Test User", "model": "Model B"}
    assert [(r["number"], r["model_name"]) for r in get(client, one["id"])["runs"]] == [
        (1, "Model A"),
        (2, "Model B"),
    ]


def test_a_good_run_stays_one(client, project, run_jobs, again, settings, model, db):
    good = upload(client, "good.log", LOG.replace(b"2026-12-10", b"2026-12-03"))
    picks = [{"source": "upload", "id": good["id"], "good_run": True}]
    picks.append({"source": "upload", "id": upload(client, "bad.log", LOG)["id"]})
    one = start(client, run_jobs, files=picks)
    model.script = [AIMessage(content="Done.")]
    run_turns(settings)
    two = again(one)
    assert [f["good_run"] for f in two["files"]] == [True, False]
    model.script = [AIMessage(content="Done.")]
    run_turns(settings)
    assert "compare_runs" in model.tool_names


def test_what_people_wrote_goes_along(client, first, again, settings, model, run_jobs, db):
    one = first()
    client.post(f"{API}/{one['id']}/messages", json={"text": "Also after a call."}, headers=OTHER)
    model.script = [
        AIMessage(
            content="",
            tool_calls=[
                call(
                    "ask_user",
                    {"questions": [QUESTION]},
                )
            ],
        ),
        AIMessage(content="Thank you."),
    ]
    run_turns(settings)
    q = get(client, one["id"])["question"]
    r = client.post(
        f"{API}/{one['id']}/questions/{q['id']}/answer",
        json={"answers": [{"choices": ["24.2"], "text": "since May"}]},
        headers=USER,
    )
    assert r.status_code == 200, r.text
    run_turns(settings)
    review = {"changes": [], "comment": "Look at the first retry."}
    client.post(f"{API}/{one['id']}/reports/1/review", json=review, headers=USER)
    model.script = [AIMessage(content="Done.")]
    run_turns(settings)

    # The review speaks of the report of run 1, so it stays there.
    plan = client.get(f"{API}/{one['id']}/runs/plan").json()
    assert plan["number"] == 2
    assert [(s["run"], s["author"], s["text"], s["question"]) for s in plan["said"]] == [
        (1, "Someone Else", "Also after a call.", ""),
        (1, "Test User", "24.2, since May", "Which build?"),
    ]
    two = again(one)
    assert two["run_from"]["said"] == 2
    ticket = (folder(settings, two) / "inputs/ticket.md").read_text()
    assert "## What people wrote earlier" in ticket and "### Someone Else, " in ticket
    assert "Answer to the question: Which build?\n\n24.2, since May" in ticket
    assert "first retry" not in ticket

    # A third run gets both: what the second one got, and what people wrote there.
    model.script = [AIMessage(content="Nothing found.")]
    run_turns(settings)
    client.post(f"{API}/{two['id']}/messages", json={"text": "Only on one car."}, headers=USER)
    model.script = [AIMessage(content="All right.")]
    run_turns(settings)
    three = again(two, headers=OTHER)
    assert three["run_number"] == 3 and three["started_by"] == "Someone Else"
    text = (folder(settings, three) / "inputs/ticket.md").read_text()
    assert text.count("## What people wrote earlier") == 1
    assert text.index("Also after a call.") < text.index("24.2") < text.index("Only on one car.")

    without = again(one, with_chat=False)
    assert without["run_from"]["said"] == 0 and without["run_number"] == 4
    text = (folder(settings, without) / "inputs/ticket.md").read_text()
    assert "What people wrote" not in text


def test_when_it_cannot_run_again(client, first, again, run_jobs, db):
    def refused(inv: dict, **body) -> str:
        r = client.post(f"{API}/{inv['id']}/runs", json=body, headers=USER)
        assert r.status_code in (409, 422), r.text
        return r.json()["detail"]

    one = first()
    assert client.post(f"{API}/{uuid.uuid4()}/runs", json={}, headers=USER).status_code == 404
    up = upload(client, "new.log", LOG + b"# x\n")
    run_jobs()
    created = client.post(
        API,
        json={
            "project_key": "SUZ",
            "description": "Another one.",
            "agent": "rca",
            "files": [{"source": "upload", "id": up["id"]}],
        },
        headers=USER,
    ).json()
    refused(created)  # its files are still being prepared
    run_jobs()
    # While the first run still works, a second one may start.
    assert again(get(client, created["id"]))["status"] == "queued"
    for inv in db.scalars(select(Investigation).where(Investigation.id != uuid.UUID(one["id"]))):
        client.post(f"{API}/{inv.id}/cancel", headers=USER)

    db.execute(update(Project).values(status="locked"))
    db.commit()
    assert "locked" in refused(one)
    db.execute(update(Project).values(status="active"))
    db.commit()
    assert delete(client, one, "files").status_code == 200
    assert "deleted" in refused(one)
    assert [r["number"] for r in get(client, one["id"])["runs"]] == [1]


def test_the_files_come_from_the_store_when_the_first_run_is_gone(
    client, first, again, settings, run_jobs, model_b
):
    """The jobs run one after the other, so someone can delete run 1 before run 2 has its files."""
    one = first()
    r = client.post(f"{API}/{one['id']}/runs", json={"model_id": model_b["id"]}, headers=USER)
    assert client.delete(f"{API}/{one['id']}?mode=all&only_run=true", headers=USER).is_success
    run_jobs()
    two = get(client, r.json()["id"])
    assert two["status"] == "queued", two["status_detail"]
    assert (folder(settings, two) / "inputs/uploads/tcu_main.log").read_bytes() == LOG
    assert two["runs"][0]["stands"] and two["run_group"] is None


# --- Lists ---------------------------------------------------------------------------------------


def test_the_lists_show_one_row_and_the_run_that_someone_chose(
    client, first, again, model, settings, admin_headers, db
):
    other = first(description="Something else.")
    one = first()
    two = again(one)
    row, last = rows(client)
    assert (row["id"], last["id"]) == (one["id"], other["id"])
    assert last["run_group"] is None
    assert row["run_group"]["count"] == 2 and row["run_group"]["ids"] == [one["id"], two["id"]]
    assert row["run_group"]["active_id"] == two["id"]
    assert row["run_group"]["active_status"] == "queued"
    # It is found by the state of the run at work, and by whoever started one of them.
    assert [r["id"] for r in rows(client, status="active")] == [one["id"]]
    assert [r["id"] for r in rows(client, status="completed")] == [other["id"]]
    stats = client.get("/api/v1/stats").json()[0]
    assert stats["total"] == 2 and stats["active"] == 1
    home = client.get("/api/v1/admin/home", headers=admin_headers).json()
    assert (home["projects"][0]["investigations"], home["this_week"], home["running"]) == (2, 2, 1)

    no_report = client.post(f"{API}/{two['id']}/runs/use", headers=USER)
    assert no_report.status_code == 409 and "no report yet" in no_report.json()["detail"]
    model.script = fill_and_submit(second_opinion())
    run_turns(settings)
    row = rows(client, status="completed")[0]
    assert row["id"] == one["id"] and row["run_group"]["active_id"] is None
    assert row["root_cause_label"] == "hypothesis"
    stats = client.get("/api/v1/stats").json()[0]
    assert (stats["total"], stats["confirmed"], stats["hypothesis"]) == (2, 0, 2)
    costs = [get(client, i["id"])["cost"] for i in (other, one, two)]
    assert stats["cost"] == pytest.approx(sum(costs)) and all(costs)

    used = client.post(f"{API}/{two['id']}/runs/use", headers=OTHER)
    assert used.status_code == 200, used.text
    assert [r["stands"] for r in used.json()["runs"]] == [False, True]
    row = rows(client)[0]
    assert row["id"] == two["id"] and row["root_cause_label"] == "confirmed"
    assert row["run_group"]["started_by"] == "Test User" and row["run_number"] == 2
    stats = client.get("/api/v1/stats").json()[0]
    assert (stats["total"], stats["confirmed"], stats["hypothesis"]) == (2, 1, 1)
    assert events(client, two["id"])[-1]["data"] == {"number": 2, "by": "Someone Else"}
    client.post(f"{API}/{two['id']}/runs/use", headers=OTHER)  # again: nothing happens
    assert kinds(events(client, two["id"])).count("run_used") == 1
    alone = client.post(f"{API}/{other['id']}/runs/use", headers=USER)
    assert alone.status_code == 409
    assert db.scalars(select(Investigation.run_stands)).all().count(True) == 2


# --- Deleting ------------------------------------------------------------------------------------


def test_all_runs_go_together_or_one_alone(client, first, again, settings, admin_headers, db):
    one = first()
    two = again(one, second_opinion())
    three = again(two, second_opinion(), headers=OTHER)
    for inv in (one, two):
        r = delete(client, inv, "all")
        assert r.status_code == 403 and "Run 3 was started by Someone Else" in r.json()["detail"]
    client.post(f"{API}/{two['id']}/runs/use", headers=USER)

    url = f"{API}/{two['id']}"
    every = client.get(f"{url}/delete-plan").json()
    only = client.get(f"{url}/delete-plan?only_run=true").json()
    assert (every["investigations"], every["runs"], every["reports"]) == (1, 2, 3)
    assert (only["investigations"], only["runs"], only["reports"]) == (1, 0, 1)
    # The log and its index are there once for the three: one run alone frees neither.
    own = (folder(settings, two) / ".lumina/checkpoints.sqlite").stat().st_size
    assert only["files_bytes"] == own and every["files_bytes"] > 3 * own + len(LOG)

    done = client.delete(f"{url}?mode=all&only_run=true", headers=USER)
    assert done.status_code == 200, done.text
    assert client.get(url).status_code == 404 and not folder(settings, two).exists()
    left = get(client, one["id"])
    assert [(r["number"], r["stands"]) for r in left["runs"]] == [(1, True), (3, False)]
    assert get(client, three["id"])["run_from"]["id"] == two["id"]  # it says so, though it is gone
    log = client.get("/api/v1/admin/audit?entity=investigation", headers=admin_headers).json()
    assert log["events"][0]["summary"].startswith("Deleted run 2 of ")
    assert blobs(settings)

    # The number of a deleted run in the middle isn't given again.
    assert client.get(f"{API}/{one['id']}/runs/plan").json()["number"] == 4
    storage = client.get("/api/v1/admin/storage/investigations", headers=admin_headers).json()
    assert [(i["id"], i["runs"]) for i in storage["items"]] == [(one["id"], 2)]
    r = delete(client, one, "all", headers=admin_headers)
    assert r.status_code == 200 and r.json()["runs"] == 1, r.text
    assert blobs(settings) == [] and db.scalars(select(Investigation)).all() == []


def test_the_files_of_all_runs(client, first, again, settings, admin_headers):
    one = first()
    two = again(one)
    r = delete(client, one, "files")
    assert r.status_code == 409 and "Run 2 of it is still working" in r.json()["detail"]
    client.post(f"{API}/{two['id']}/cancel", headers=USER)
    r = client.delete(f"{API}/{one['id']}?mode=files&only_run=true", headers=USER)
    assert r.status_code == 200, r.text
    assert (folder(settings, two) / "inputs/uploads/tcu_main.log").is_file()
    url = "/api/v1/admin/storage/investigations"

    def kept(which: str) -> list[str]:
        got = client.get(url, params={"kept": which}, headers=admin_headers).json()
        return [i["id"] for i in got["items"]]

    assert kept("with_files") == [one["id"]] and kept("files_deleted") == []
    assert delete(client, one, "files").status_code == 200  # those of run 2 are still there
    assert blobs(settings) == [] and get(client, two["id"])["files_deleted_at"]
    assert kept("with_files") == [] and kept("files_deleted") == [one["id"]]
    assert delete(client, two, "files").status_code == 409


# --- Comparing -----------------------------------------------------------------------------------


def test_two_reports_side_by_side(client, first, again):
    one = first()
    alone = client.get(f"{API}/{one['id']}/compare")
    assert alone.status_code == 409 and "two reports" in alone.json()["detail"]
    two = again(one, second_opinion())
    got = client.get(f"{API}/{one['id']}/compare").json()
    assert got == client.get(f"{API}/{two['id']}/compare", params={"left": "1.1"}).json()
    assert [(c["run"], c["version"], c["model_name"]) for c in got["choices"]] == [
        (1, 1, "Model A"),
        (2, 1, "Model B"),
    ]
    assert (got["left"]["run"], got["right"]["run"]) == (1, 2)
    assert got["left"]["stands"] and not got["right"]["stands"]
    assert got["left"]["cost"] == pytest.approx(0.04) and got["left"]["seconds"] >= 0
    assert got["differs"] == ["model"]
    assert got["same"] == ["ticket", "agent", "files", "agent_setup"]
    assert got["findings"] == {"both": 1, "left": 1, "right": 1} and got["causes"] is None

    parts = {s["id"]: s for s in got["sections"]}
    assert list(parts) == [
        "root_cause",
        "failure_point",
        "findings",
        "alternatives",
        "next_steps",
    ]
    cause = parts["root_cause"]["rows"][0]
    assert cause["tag"] == "Label and log lines differ" and not cause["same"]
    assert (cause["left"]["label"], cause["right"]["label"]) == ("hypothesis", "confirmed")
    assert [p["title"] for p in cause["left"]["parts"]] == [
        "Evidence for",
        "Evidence against",
        "How to confirm",
    ]
    assert parts["failure_point"]["rows"][0]["same"]
    found = [
        (r["left"] and r["left"]["id"], r["right"] and r["right"]["id"], r["tag"], r["same"])
        for r in parts["findings"]["rows"]
    ]
    assert found == [
        ("F1", "F2", "In both", True),
        ("F2", None, "left", False),
        (None, "F1", "right", False),
    ]
    refs = parts["findings"]["rows"][0]["left"]["refs"]
    assert refs == [
        {"ref": f"{F}:303", "text": "tcu_main.log:303", "kind": "line", "both": True},
        {"ref": "#2", "text": "#2", "kind": "other", "both": False},
    ]

    swapped = client.get(
        f"{API}/{one['id']}/compare", params={"left": "2.1", "right": "1.1"}
    ).json()
    assert swapped["findings"] == {"both": 1, "left": 1, "right": 1}
    assert swapped["lines"] == {
        "both": got["lines"]["both"],
        "left": got["lines"]["right"],
        "right": got["lines"]["left"],
    }
    for bad, status in (("3.1", 404), ("2.9", 404), ("two", 422)):
        r = client.get(f"{API}/{one['id']}/compare", params={"left": bad})
        assert r.status_code == status, r.text


def test_what_else_differs_is_said(client, first, again, settings, model):
    one = first()
    two = again(one, second_opinion())
    client.post(f"{API}/{two['id']}/messages", json={"text": "Look at the timer."}, headers=USER)
    model.script = [
        AIMessage(
            content="",
            tool_calls=[
                call(
                    "report_fill_section",
                    {"section": "summary", "content": "The timer never runs."},
                )
            ],
        ),
        AIMessage(content="", tool_calls=[call("submit_report", {}, 1)]),
        AIMessage(content="Done."),
    ]
    run_turns(settings)
    # Version 1 of run 2 came before the message, version 2 after it.
    url = f"{API}/{one['id']}/compare"
    assert client.get(url, params={"right": "2.1"}).json()["differs"] == ["model"]
    got = client.get(url).json()
    assert got["right"]["version"] == 2 and got["differs"] == ["model", "messages"]
    # Two versions of one run compare as well.
    got = client.get(url, params={"left": "2.1", "right": "2.2"}).json()
    assert got["differs"] == ["messages"]
    assert got["right"]["cost"] > got["left"]["cost"] > 0


def test_a_report_in_luminas_own_layout(client, first):
    one = first()
    url = f"{API}/{one['id']}/reports/1/html"
    own = client.get(url, params={"own": True}, headers=USER)
    assert own.status_code == 200 and own.text == client.get(url, headers=USER).text
    assert "script-src" not in own.headers["content-security-policy"]


def test_two_fault_trees(client, admin_headers, run_jobs, settings):
    _demo_project(client, admin_headers)
    one = _finish_first_turn(client, settings, start(client, run_jobs, agent="rca_fta"))
    two = client.post(f"{API}/{one['id']}/runs", json={"agent": "rca_fta"}, headers=USER).json()
    run_jobs()
    two = _finish_first_turn(client, settings, two)
    assert two["status"] == "completed", two["status_detail"]
    got = client.get(f"{API}/{two['id']}/compare").json()
    assert got["differs"] == []  # the same model may run it again
    tree = next(s for s in got["sections"] if s["id"] == "fault_tree")
    assert tree["rows"][0]["left"]["id"] == "E1"
    assert got["causes"]["both"] and not got["causes"]["left"] and not got["causes"]["right"]


def report(**content) -> tuple[dict, dict, str]:
    return content, {}, "rca"


def finding(n: int, *refs: str, label: str = "confirmed") -> dict:
    return {"id": f"F{n}", "title": f"T{n}", "detail": "", "label": label, "refs": list(refs)}


def test_findings_are_paired_by_the_lines_they_cite():
    left = report(
        findings=[
            finding(1, f"{F}:10-90"),
            finding(2, f"{F}:20", label="ruled_out"),
            finding(3, "/inputs/ticket.md:4", "#7"),
        ]
    )
    right = report(
        findings=[
            finding(1, "/inputs/ticket.md:4", "#7"),
            finding(2, f"{F}:20-21"),
            finding(3, f"{F}:15-80"),
        ]
    )
    got = compare.compare(left, right)
    seen = [(r.left and r.left.id, r.right and r.right.id, r.tag) for r in got.sections[0].rows]
    # The closest ones belong together. The ticket and numbers of results say nothing.
    assert seen == [
        ("F1", "F3", "In both"),
        ("F2", "F2", "In both, other label"),
        ("F3", None, "left"),
        (None, "F1", "right"),
    ]
    assert got.findings == compare.Count(both=2, left=1, right=1)
    assert got.lines == compare.Count(both=1)  # all of them overlap


def test_what_each_found_with_the_good_run():
    good, bad = "/inputs/good.log", "/inputs/bad.log"

    def found(title: str, line: int | None) -> dict:
        def at(path: str, n: int) -> dict:
            return {"line": n, "at": 0.1, "ref": f"{path}:{n}"}

        first = {"title": title, "why": "Too early.", "kind": "order"}
        first |= {"good": [at(good, 9)], "problem": [at(bad, line or 1)]}
        comparison = {
            "good": {"path": good, "line": 5},
            "problem": {"path": bad, "line": 7},
            "lined_up_at": "the call ends",
            "summary": f"{title}.",
            "steps": [],
            "first": first if line else None,
            "follows": [],
            "set_aside": [],
            "not_looked": 1,
            "not_looked_at": [
                {"kind": "good", "title": "x", "good": [at(good, 77)], "problem": []}
            ],
        }
        return {**sections(), "good_run": {"comparisons": [comparison]}}

    def row(left: dict, right: dict):
        got = compare.compare((left, {}, "rca"), (right, {}, "rca"))
        return next((s.rows[0] for s in got.sections if s.id == "good_run"), None), got

    early = found("The sound comes back too early", 12)
    same, got = row(early, found("The music gets its sound back early", 12))
    assert (same.tag, same.same) == ("The same first difference", True)
    assert same.left.where == "Lined up at: the call ends"
    assert [r.text for r in same.left.refs] == ["good.log:9", "bad.log:12"]
    # What nobody looked at isn't cited.
    assert got.lines == compare.compare((early, {}, "rca"), (early, {}, "rca")).lines
    assert not any(77 in p for p in compare._Report(early, {}, "rca").places)
    other = found("Another service starts", 90)
    other["good_run"]["comparisons"][0]["first"]["good"] = []
    assert row(early, other)[0].tag == "Another first difference"
    none = row(early, found("Nothing", None))[0]
    assert none.right.title == "No difference that matters for the bug" and not none.same
    assert row(early, sections())[0].right is None  # only one run had a good run
    assert row(sections(), sections())[0] is None


def test_places_are_counted_and_not_lines():
    a = [("/inputs/a.log", 5, 5), ("/inputs/a.log", 100, 400), ("/inputs/b.log", 1, 1)]
    b = [("/inputs/a.log", 5, 6), ("/inputs/a.log", 300, 301), ("/inputs/a.log", 500, 500)]
    assert compare.count_places(a, b) == compare.Count(both=2, left=1, right=1)
    assert compare.count_places([], []) == compare.Count()


def test_reports_of_early_releases_compare_too():
    """Until 0.11.0 a report listed what was ruled out in a shape of its own."""
    old = report(
        root_cause={"statement": "X", "label": "confirmed", "evidence_for": []},
        ruled_out=[{"what": "The network", "why": "It answers", "refs": [f"{F}:7"]}],
    )
    new = report(
        root_cause={"statement": "x", "label": "confirmed", "evidence_for": []},
        alternatives=[
            {
                "id": "A1",
                "hypothesis": "The connection was gone",
                "label": "ruled_out",
                "evidence_against": [{"text": "It answers", "refs": [f"{F}:7"]}],
            }
        ],
    )
    cause, others = compare.compare(old, new).sections
    assert cause.rows[0].tag == "The same" and cause.rows[0].same
    assert others.rows[0].left.title == "The network" and others.rows[0].tag == "In both"


# --- MCP -----------------------------------------------------------------------------------------


def test_over_mcp_the_used_run_is_the_ticket(client, admin_headers, first, again, db):
    one = first()
    two = again(one, second_opinion())
    three = again(one)
    db.query(Investigation).update({"ticket_key": "DEMO-1"})
    db.commit()
    key = make_key(client, admin_headers)["key"]
    url = f"{API}/{two['id']}/runs/use"
    got = mcp_call(client, key, "get_investigation", investigation="DEMO-1")
    assert (got["id"], got["run"], got["run_used"]) == (one["id"], 1, True)
    assert {(i["run"], i["model"]) for i in got["other_investigations"]} == {
        (2, "Model B"),
        (3, "Model B"),
    }
    assert client.post(url, headers=USER).status_code == 200
    got = mcp_call(client, key, "get_investigation", investigation="DEMO-1")
    assert (got["id"], got["root_cause_label"]) == (two["id"], "confirmed")
    found = mcp_call(client, key, "search_investigations")
    assert found["total"] == 1 and found["investigations"][0]["id"] == two["id"]
    status = mcp_call(client, key, "get_status", investigation_id=one["id"])
    started = [e for e in status["events"] if e["kind"] == "run_started"]
    assert [e["number"] for e in started] == [2, 3] and started[1]["id"] == three["id"]


def test_said_counts_only_what_a_turn_knew(client, first, model, settings, db):
    one = first()
    client.post(f"{API}/{one['id']}/messages", json={"text": "One more thing."}, headers=USER)
    inv = db.get(Investigation, uuid.UUID(one["id"]))
    assert runs.said(db, inv, 1) == [] and len(runs.said(db, inv, 2)) == 1
    assert db.scalar(select(Turn.kind).where(Turn.number == 2)) == "message"
