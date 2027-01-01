"""Phase 4: report template checks, report versions, the HTML report, views, review, search."""

import copy
import re
from pathlib import Path

import pytest
from agent_helpers import LOG, call, events, run_turns, start
from conftest import USER
from langchain_core.messages import AIMessage

from lumina.harness import runner
from lumina.reports import checks, render, template

F = "/inputs/uploads/tcu_main.log"


def sections() -> dict:
    return {
        "summary": "The upload stops because the token expires and is never renewed.",
        "use_case": {
            "problem": "The upload stops during a long drive.",
            "result": "HTTP 401, then a crash",
            "scope": "One log of the uplink, from start to the crash.",
            "missing": "A log of a drive where the upload keeps going.",
            "steps": ["Start the upload", "Drive until the token expires"],
        },
        "expected_actual": {
            "expected": "The upload continues after the token expires (it is renewed).",
            "actual": "HTTP 401 and then a crash in Token.check.",
            "refs": [f"{F}:303"],
        },
        "failure_point": {
            "component": "UPLINK",
            "time": "12-10 10:14:02.100",
            "description": "First **401** with an expired token.",
            "refs": [f"{F}:303"],
        },
        "root_cause": {
            "statement": "Token.check throws when the token is expired instead of renewing it.",
            "label": "hypothesis",
            "evidence_for": [{"text": "401 then the exception", "refs": [f"{F}:303-306"]}],
            "evidence_against": [],
            "how_to_confirm": "Expire the token on the bench and watch Token.check.",
        },
        "findings": [
            {
                "id": "F1",
                "title": "Token expired",
                "detail": "The server answers 401.",
                "label": "confirmed",
                "refs": [f"{F}:303", "#2"],
            },
            {
                "id": "F2",
                "title": "Retry at start",
                "detail": "One retry at start, then heartbeats ok at 08:02:12.",
                "label": "ruled_out",
                "refs": [f"{F}:2"],
            },
        ],
        "timeline": [
            {"time": "08:02:11", "component": "UPLINK", "event": "start", "refs": [f"{F}:1"]},
            {
                "time": "10:14:02",
                "component": "UPLINK",
                "event": "401",
                "refs": [f"{F}:303"],
                "kind": "failure",
            },
        ],
        "sequences": [
            {
                "title": "Token renewal",
                "participants": ["UPLINK", "Server"],
                "steps": [
                    {"from": "UPLINK", "to": "Server", "text": "start", "refs": [f"{F}:1"]},
                ],
                "expected": [{"from": "UPLINK", "to": "Server", "text": "renew the token"}],
                "observed": [
                    {
                        "from": "Server",
                        "to": "UPLINK",
                        "text": "401",
                        "failed": True,
                        "refs": [f"{F}:303"],
                    }
                ],
            }
        ],
        "expected_path": {
            "stages": [
                {
                    "id": "S1",
                    "component": "UPLINK",
                    "function": "start",
                    "status": "healthy",
                    "refs": [f"{F}:1"],
                },
                {
                    "id": "S2",
                    "component": "UPLINK",
                    "function": "Token.check",
                    "status": "diverged",
                    "refs": [f"{F}:303"],
                },
            ],
            "fence": {
                "last_healthy": "S1",
                "first_divergent": "S2",
                "summary": "Between the start and the first 401.",
            },
        },
        "component_map": [
            {
                "name": "UPLINK",
                "role": "Keeps the upload going and should renew the token.",
                "methods": ["Token.check"],
                "refs": [f"{F}:303"],
            }
        ],
        "log_evidence": [{"ref": f"{F}:303-306", "why": "The 401 and the crash."}],
        "alternatives": [
            {
                "id": "A1",
                "hypothesis": "The connection was already gone.",
                "label": "ruled_out",
                "evidence_against": [{"text": "The server answers", "refs": [f"{F}:303"]}],
            }
        ],
        "next_steps": [
            {
                "action": "Renew the token before it expires.",
                "owner": "UPLINK",
                "priority": "P1",
                "validation": "The upload goes on after the token's end.",
            }
        ],
        "verification": {
            "steps": [{"step": "Expire the token on the bench.", "expected": "It is renewed."}]
        },
    }


def fill_and_submit(content: dict, reply: str = "Done, see the report.") -> list:
    return [
        AIMessage(
            content="",
            tool_calls=[call("log_inventory"), call("log_search", {"pattern": "401"}, 1)],
        ),
        AIMessage(
            content="",
            tool_calls=[
                call("report_fill_section", {"section": k, "content": v}, i)
                for i, (k, v) in enumerate(content.items())
            ],
        ),
        AIMessage(content="", tool_calls=[call("submit_report", {}, 99)]),
        AIMessage(content=reply),
    ]


# --- checks without an agent ---------------------------------------------------------------


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "inputs" / "uploads").mkdir(parents=True)
    (tmp_path / "inputs" / "uploads" / "tcu_main.log").write_bytes(LOG)
    (tmp_path / "history" / "tool-results").mkdir(parents=True)
    (tmp_path / "history" / "tool-results" / "2.txt").write_text("2 matching lines\nline\n")
    return tmp_path


def test_a_complete_draft_passes_and_collects_the_cited_lines(root):
    checked = checks.check_draft(sections(), checks.EvidenceReader(root))
    assert checked.ok, checked.problems
    ex = checked.excerpts[f"{F}:303-306"]
    assert ex["kind"] == "lines" and ex["first"] == 303 and len(ex["lines"]) == 4
    assert "401 token expired" in ex["lines"][0]
    assert checked.excerpts["#2"]["kind"] == "tool"


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda s: s.pop("root_cause"), "root_cause: required"),
        (lambda s: s["failure_point"].update(refs=[f"{F}:9999"]), "only 307 lines"),
        (lambda s: s["failure_point"].update(refs=["/inputs/nope.log:1"]), "no such input file"),
        (lambda s: s["failure_point"].update(refs=["/etc/passwd:1"]), "is not a reference"),
        (lambda s: s["failure_point"].update(refs=["/inputs/../../x:1"]), "no such input file"),
        (lambda s: s["findings"][0].update(refs=["#77"]), "no tool result #77"),
        (lambda s: s["findings"][0].update(refs=[]), "at least 1 item"),
        (lambda s: s["root_cause"].update(label="ruled_out"), "root_cause.label"),
        (lambda s: s["root_cause"].update(how_to_confirm=""), "say how to confirm"),
        (lambda s: s["findings"][0].update(confidence=0.9), "unknown field"),
        (
            lambda s: s.update(summary="We are highly confident the token is the cause here."),
            "confidence rating",
        ),
        (
            lambda s: s["root_cause"].update(statement="Token expiry, 90% likely the cause."),
            "confidence rating",
        ),
        (
            lambda s: s["findings"][1].update(detail="Ruled out: no log line shows a retry."),
            "missing line never rules",
        ),
        (lambda s: s["log_evidence"][0].update(ref="#2"), "give a log line or range"),
        (lambda s: s["timeline"][0].update(refs=[f"{F}:1-400"]), "at most 200 lines"),
        (lambda s: s.update(extra="x"), "not a section of the template"),
        (
            lambda s: s["sequences"][0]["steps"][0].update(to="Modem"),
            "'Modem' is not one of the participants",
        ),
        (lambda s: s["sequences"][0]["observed"][0].update(refs=[]), "at least 1 item"),
        (lambda s: s["expected_path"]["stages"][1].update(refs=[]), "S2"),
        (lambda s: s["expected_path"]["fence"].update(first_divergent="S9"), "S9"),
        (
            lambda s: s["alternatives"][0].update(evidence_against=[]),
            "ruled_out needs evidence_against",
        ),
        (
            lambda s: s["alternatives"][0].update(label="hypothesis"),
            "needs evidence_for and would_decide",
        ),
        (lambda s: s.update(ruled_out=[]), "is now part of alternatives"),
    ],
)
def test_the_checks_name_what_to_fix(root, change, problem):
    draft = copy.deepcopy(sections())
    change(draft)
    checked = checks.check_draft(draft, checks.EvidenceReader(root))
    assert not checked.ok
    assert any(problem in p for p in checked.problems), checked.problems


def test_rca_fta_takes_the_expected_path_from_the_tree(root):
    """A draft that was started as RCA may still hold one after Add FTA."""
    draft = {**sections(), "root_cause": {**sections()["root_cause"], "event": "E2"}}
    checked = checks.check_draft(draft, checks.EvidenceReader(root), template.RCA_FTA)
    assert checked.ok, checked.problems
    assert "expected_path" not in checked.content


def test_engineer_statements_count_as_evidence(root):
    draft = sections()
    draft["root_cause"]["label"] = "confirmed"
    draft["root_cause"]["evidence_for"].append(
        {"text": "Seen on the bench.", "refs": ["engineer: Bench tester, review of v1"]}
    )
    assert checks.check_draft(draft, checks.EvidenceReader(root)).ok


def test_the_html_report_escapes_everything(root):
    (root / "inputs" / "uploads" / "evil.log").write_text("<script>alert(1)</script>\nok\n")
    draft = sections()
    draft["summary"] = "A <img src=x onerror=alert(1)> summary that is long enough to pass."
    draft["log_evidence"].append({"ref": "/inputs/uploads/evil.log:1", "why": "**bold** `x`"})
    checked = checks.check_draft(draft, checks.EvidenceReader(root))
    assert checked.ok, checked.problems
    from datetime import UTC, datetime

    page = render.render(
        checked.content,
        checked.excerpts,
        render.Meta(
            project_key="SUZ",
            project_name="Suzuki",
            ticket_key="SUZ-1",
            ticket_url="javascript:alert(1)",
            title="<b>t</b>",
            started_by="Bench tester",
            started_at=datetime.now(UTC),
            version=1,
            created_at=datetime.now(UTC),
            agent="rca",
            model_name="Model A",
            turn_number=1,
            requested_by="Bench tester",
            lumina_version="0.4.0",
            cost=0.1,
            cost_missing=False,
            input_tokens=1,
            output_tokens=1,
        ),
    )
    assert "<script>" not in page and "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    # The only image is LUMINA's own logo, inline (data:); the injected one is text.
    assert page.count("<img") == 1 and '<img src="data:image/png;base64,' in page
    assert "&lt;img src=x onerror=alert(1)&gt;" in page and "&lt;b&gt;t&lt;/b&gt;" in page
    assert "javascript:" not in page  # not an http(s) link, so no link at all
    assert "<b>bold</b> <code>x</code>" in page
    assert 'href="#ev-1"' in page and 'id="ev-1"' in page
    # What the web app needs to open a cited line in the log (frontend/src/reportLinks.ts).
    assert f'<details open data-ref="{F}:303-306">' in page
    assert page.count('<meta http-equiv="Content-Security-Policy" content="') == 1
    assert page.index("<head") < page.index("Content-Security-Policy") < page.index("<style")
    assert (
        "Content-Security-Policy" in page
        and "confiden" not in page.split("<body>")[1].split("Made by")[0].lower()
    )


# --- with the agent ------------------------------------------------------------------------


def test_a_turn_makes_report_v1_and_the_page_can_read_it(
    client, project, model, run_jobs, settings
):
    inv = start(client, run_jobs)
    model.script = fill_and_submit(sections())
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "completed", got["status_detail"]
    assert got["report_version"] == 1 and got["root_cause_label"] == "hypothesis"
    assert got["root_cause"].startswith("Token.check throws")
    assert [r["version"] for r in got["reports"]] == [1]
    assert any(
        e["kind"] == "report" and e["data"]["version"] == 1 for e in events(client, inv["id"])
    )
    assert {"report_fill_section", "submit_report"} <= set(model.tool_names)

    r = client.get(f"/api/v1/investigations/{inv['id']}/reports/0").json()
    assert r["version"] == 1 and r["content"]["root_cause"]["label"] == "hypothesis"
    assert {i["item"] for i in r["items"]} == {
        "root_cause",
        "finding:F1",
        "finding:F2",
        "alternative:A1",
    }

    html = client.get(f"/api/v1/investigations/{inv['id']}/reports/1/html", headers=USER)
    assert (
        html.status_code == 200 and "default-src 'none'" in html.headers["content-security-policy"]
    )
    assert "Token.check throws" in html.text and "401 token expired" in html.text
    dl = client.get(
        f"/api/v1/investigations/{inv['id']}/reports/1/html?download=true", headers=USER
    )
    assert dl.text == html.text
    assert re.fullmatch(
        r'attachment; filename="lumina-[^"/]+-v1\.html"', dl.headers["content-disposition"]
    )
    views = client.get(f"/api/v1/investigations/{inv['id']}/reports/1/views").json()
    assert [(v["viewer"], v["kind"]) for v in views] == [
        ("Test User", "download"),
        ("Test User", "view"),
    ]
    assert client.get(f"/api/v1/investigations/{inv['id']}/reports").json()[0]["views"] == 2
    assert client.get(f"/api/v1/investigations/{inv['id']}/reports/1/html").status_code == 401
    assert client.get(f"/api/v1/investigations/{inv['id']}/reports/7").status_code == 404

    # The agent can't write the draft by hand.
    model.script = [
        AIMessage(
            content="",
            tool_calls=[
                call("write_file", {"file_path": "/notes/report-draft.json", "content": "{}"})
            ],
        ),
        AIMessage(content="ok"),
    ]
    client.post(f"/api/v1/investigations/{inv['id']}/messages", json={"text": "hi"}, headers=USER)
    run_turns(settings)
    denied = [e for e in events(client, inv["id"]) if e["kind"] == "tool_result"][-1]
    assert denied["data"]["error"] is True


def test_a_review_goes_to_the_agent_and_makes_v2(client, project, model, run_jobs, settings):
    inv = start(client, run_jobs)
    model.script = fill_and_submit(sections())
    run_turns(settings)

    bad = client.post(
        f"/api/v1/investigations/{inv['id']}/reports/1/review",
        json={"changes": [{"item": "finding:F9", "label": "confirmed"}]},
        headers=USER,
    )
    assert bad.status_code == 422
    empty = client.post(
        f"/api/v1/investigations/{inv['id']}/reports/1/review",
        json={"changes": [{"item": "root_cause", "label": "hypothesis"}]},
        headers=USER,
    )
    assert empty.status_code == 422  # nothing changed and no comment
    r = client.post(
        f"/api/v1/investigations/{inv['id']}/reports/1/review",
        json={
            "changes": [
                {"item": "root_cause", "label": "confirmed", "why": "Reproduced on the bench"},
                {"item": "finding:F2", "label": "hypothesis"},
            ],
            "comment": "Please also check the retry at start.",
        },
        headers=USER,
    )
    assert r.status_code == 201, r.text
    confirmed = copy.deepcopy(sections())
    confirmed["root_cause"]["label"] = "confirmed"
    confirmed["root_cause"]["evidence_for"].append(
        {"text": "Reproduced on the bench.", "refs": ["engineer: Test User, review of v1"]}
    )
    model.script = [
        AIMessage(
            content="",
            tool_calls=[
                call(
                    "report_fill_section",
                    {"section": "root_cause", "content": confirmed["root_cause"]},
                )
            ],
        ),
        AIMessage(content="", tool_calls=[call("submit_report", {}, 1)]),
        # Submitting again in the same turn replaces this turn's version.
        AIMessage(content="", tool_calls=[call("submit_report", {}, 2)]),
        AIMessage(content="Confirmed by the review."),
    ]
    before = len(model.seen)
    run_turns(settings)
    seen = model.seen[before][-1].content
    assert "Review of report v1" in seen and "Root cause: Hypothesis -> Confirmed" in seen
    assert (
        "(Reproduced on the bench)" in seen
        and "Finding F2: Retry at start: Ruled out -> Hypothesis" in seen
    )
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert [r["version"] for r in got["reports"]] == [1, 2]
    assert got["root_cause_label"] == "confirmed"
    v1 = client.get(f"/api/v1/investigations/{inv['id']}/reports/1").json()
    assert v1["label"] == "hypothesis"  # earlier versions never change
    reports_events = [e for e in events(client, inv["id"]) if e["kind"] == "report"]
    assert [e["data"]["replaced"] for e in reports_events] == [False, False, True]


def test_the_first_turn_is_reminded_once_to_submit(
    client, project, model, run_jobs, settings, monkeypatch
):
    monkeypatch.setattr(runner, "remind_report", True)
    inv = start(client, run_jobs)
    model.script = [AIMessage(content="I think it's the token."), *fill_and_submit(sections())]
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["report_version"] == 1
    assert "haven't submitted a report" in model.seen[1][-1].content
    statuses = [e["data"]["text"] for e in events(client, inv["id"]) if e["kind"] == "status"]
    assert any("No report yet" in s for s in statuses)


def test_search_filters_and_project_stats(client, project, model, run_jobs, settings):
    a = start(client, run_jobs)
    model.script = fill_and_submit(sections())
    run_turns(settings)
    b = start(client, run_jobs, data=LOG, name="other.log")

    def search(**params) -> list[str]:
        r = client.get("/api/v1/investigations/search", params=params)
        assert r.status_code == 200, r.text
        return [i["id"] for i in r.json()["items"]]

    assert search() == [b["id"], a["id"]]
    assert search(label="hypothesis") == [a["id"]]
    assert search(label="none") == [b["id"]]
    assert search(status="active") == [b["id"]]
    assert search(q="Token.check") == [a["id"]]
    assert search(q="upload token", project="SUZ") == [b["id"], a["id"]]
    assert search(started_by="test user", agent="rca", days=1) == [b["id"], a["id"]]
    assert search(agent="rca_fta") == []
    # What the person who asks started. A request without a name asks for nobody.
    path = "/api/v1/investigations/search?mine=true"
    own = client.get(path, headers=USER).json()["items"]
    assert [i["id"] for i in own] == [b["id"], a["id"]]
    for headers in ({}, {"X-Lumina-User": "Somebody Else"}):
        assert client.get(path, headers=headers).json() == {"items": [], "total": 0}
    assert client.get("/api/v1/investigations/search", params={"label": "maybe"}).status_code == 422
    one = client.get("/api/v1/investigations/search", params={"limit": 1, "offset": 1}).json()
    assert one["total"] == 2 and [i["id"] for i in one["items"]] == [a["id"]]
    assert one["items"][0]["root_cause_label"] == "hypothesis"

    stats = client.get("/api/v1/stats").json()
    assert stats == [
        {
            "key": "SUZ",
            "name": "Suzuki",
            "status": "active",
            "total": 2,
            "active": 1,
            "completed": 1,
            "failed": 0,
            "confirmed": 0,
            "hypothesis": 1,
            "no_report": 1,
            "cost": pytest.approx(stats[0]["cost"]),
            "last_at": stats[0]["last_at"],
        }
    ]
    assert stats[0]["cost"] > 0


def test_the_template_guide_is_in_the_system_prompt():
    from lumina.harness import prompt

    text = prompt.system_prompt("rca", True)
    assert "report_fill_section" in text and template.TEMPLATE_ID in text
    for s in template.SECTIONS:  # the gap in the code only with the source code
        assert (f"- {s.id} (" in text) == (s.id != "implementation_gap")


def test_the_demo_model_makes_a_report_and_follows_a_review(
    client, admin_headers, run_jobs, settings
):
    demo = client.post(
        "/api/v1/admin/models",
        json={"name": "Demo", "deployment": "demo", "context_window": 200_000, "provider": "demo"},
        headers=admin_headers,
    ).json()
    client.post(
        "/api/v1/admin/projects",
        json={
            "key": "SUZ",
            "name": "Suzuki",
            "tracker_type": "jira",
            "default_model_id": demo["id"],
            "agent_choice": True,
        },
        headers=admin_headers,
    )
    inv = start(client, run_jobs)
    run_turns(settings)
    q = client.get(f"/api/v1/investigations/{inv['id']}").json()["question"]
    client.post(
        f"/api/v1/investigations/{inv['id']}/questions/{q['id']}/answer",
        json={"answers": [{"choices": ["Every time"]}]},
        headers=USER,
    )
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["report_version"] == 1 and got["root_cause_label"] == "hypothesis"
    report = client.get(f"/api/v1/investigations/{inv['id']}/reports/1").json()
    assert report["content"]["findings"][0]["refs"][0].startswith("/inputs/uploads/tcu_main.log:")
    r = client.post(
        f"/api/v1/investigations/{inv['id']}/reports/1/review",
        json={
            "changes": [
                {"item": "root_cause", "label": "confirmed"},
                {"item": "finding:F1", "label": "ruled_out", "why": "Seen in good runs too"},
            ]
        },
        headers=USER,
    )
    assert r.status_code == 201, r.text
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["report_version"] == 2 and got["root_cause_label"] == "confirmed", got
    v2 = client.get(f"/api/v1/investigations/{inv['id']}/reports/2").json()
    assert v2["content"]["findings"][0]["label"] == "ruled_out"
    assert "engineer: Test User" in v2["content"]["findings"][0]["refs"][-1]
