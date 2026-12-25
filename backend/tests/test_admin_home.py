"""The first page of LUMINA Admin, whether a connection works, and a project's changes (F-42)."""

import json

import httpx
import pytest
from agent_helpers import start, upload_graph
from conftest import USER
from sqlalchemy import select
from test_agent_setup import put
from test_setup_items import SCRIPT, SKILL, save
from test_tracker_connections import JIRA, RTC, _project, _tracker, admin  # noqa: F401

from lumina.models import AgentConfig
from lumina.services import deletion
from lumina.trackers import registry

URL = "/api/v1/admin/home"


@pytest.fixture(autouse=True)
def _room(monkeypatch):
    monkeypatch.setattr(deletion, "disk", lambda _: deletion.Disk(total=10**12, free=10**12))


def needs(page: dict) -> list[tuple]:
    return [(n["kind"], n["project_key"]) for n in page["needs"]]


def test_an_empty_lumina_says_what_is_missing(client, admin, monkeypatch):  # noqa: F811
    assert client.get(URL, headers=USER).status_code == 401
    assert needs(admin("GET", URL)) == [("no_model", None)]
    _project(admin, "AAA", tracker_type="jira")
    assert needs(admin("GET", URL)) == [
        ("no_model", None),
        ("no_graph", "AAA"),
        ("no_tracker", "AAA"),
    ]
    monkeypatch.setattr(deletion, "disk", lambda _: deletion.Disk(total=10**12, free=10**9))
    [disk] = [n for n in admin("GET", URL)["needs"] if n["kind"] == "disk"]
    assert (disk["level"], disk["count"]) == ("warn", 10**9)


def test_what_a_project_has_and_is_used_for(
    client, run_jobs, model, project, admin, admin_headers  # noqa: F811
):  # fmt: skip
    save(client, admin_headers, "SUZ", kind="skill", name="uplink-sessions",
         files={"a.md": SKILL}, live=True)  # fmt: skip
    save(client, admin_headers, "SUZ", kind="doc", name="a.md", text="waits")
    upload_graph(client, run_jobs, admin_headers, make_live=False)
    start(client, run_jobs)
    start(client, run_jobs)
    page = admin("GET", URL)
    [suz] = page["projects"]
    assert (suz["investigations"], suz["people"], suz["skills"]) == (2, 1, 1)
    assert suz["waiting_by"]
    assert suz["waiting_at"]
    assert (page["this_week"], page["running"]) == (2, 2)
    assert ("not_live", "SUZ") in needs(page)
    # A graph that is checked and not live waits for someone.
    [graph] = [n for n in page["needs"] if n["kind"] == "graph_checked"]
    assert (graph["project_key"], graph["count"]) == ("SUZ", 1)
    assert suz["graph_number"] is None
    # What stops work comes first, what can wait comes last.
    order = [("fail", "warn", "info").index(n["level"]) for n in page["needs"]]
    assert order == sorted(order)
    assert len(set(order)) > 1


def test_a_draft_like_the_live_version_is_nothing_to_do(
    client, db, project, admin, admin_headers  # noqa: F811
):  # fmt: skip
    save(client, admin_headers, "SUZ", kind="doc", name="a.md", text="x", live=True)
    put(client, admin_headers, "SUZ", "docs/a.md", "x")
    assert db.scalar(select(AgentConfig.draft).where(AgentConfig.live_number == 1))
    assert ("not_live", "SUZ") not in needs(admin("GET", URL))
    client.post("/api/v1/agent-setup/SUZ/draft/discard", headers=admin_headers)
    assert ("not_live", "SUZ") not in needs(admin("GET", URL))


def test_a_refused_login_is_remembered(client, admin):  # noqa: F811
    jira = _tracker(admin, JIRA)
    _project(admin, "AAA", tracker_id=jira["id"])
    assert jira["state"] is None
    answer = {"code": 401}

    def handler(request: httpx.Request) -> httpx.Response:
        key = request.url.path.rsplit("/", 1)[-1]
        body = {"key": key, "fields": {"summary": "x"}, "displayName": "bot"}
        return httpx.Response(answer["code"], json=body)

    def fetch() -> int:
        path = "/api/v1/projects/AAA/tickets/fetch"
        body = {"ref": "AAA-1", "refresh": True}
        return client.post(path, json=body, headers=USER).status_code

    def state() -> dict:
        return admin("GET", "/api/v1/admin/trackers")[0]["state"]

    registry.transport = httpx.MockTransport(handler)
    try:
        assert fetch() == 502
        first = state()
        assert not first["ok"]
        assert "refused the service account" in first["message"]
        assert fetch() == 502
        assert state()["since"] == first["since"]
        [need] = [n for n in admin("GET", URL)["needs"] if n["kind"] == "tracker"]
        assert (need["name"], need["count"], need["level"]) == ("Company Jira", 1, "fail")
        # A missing ticket says nothing about the login.
        answer["code"] = 404
        assert fetch() == 404
        assert not state()["ok"]
        answer["code"] = 200
        assert fetch() == 200
        assert state()["ok"]
        assert "tracker" not in [n["kind"] for n in admin("GET", URL)["needs"]]
        # A test counts too, and another password starts from nothing.
        answer["code"] = 401
        assert not admin("POST", f"/api/v1/admin/trackers/{jira['id']}/test")["ok"]
        assert not state()["ok"]
        changed = admin("PATCH", f"/api/v1/admin/trackers/{jira['id']}", {"secret": "new"})
        assert changed["state"] is None
    finally:
        registry.transport = None


def test_a_refused_login_while_downloading(client, run_jobs, db, admin):  # noqa: F811
    rtc = _tracker(admin, {**JIRA, "name": "J2"})
    _project(admin, "AAA", tracker_id=rtc["id"])
    issue = {
        "key": "AAA-1",
        "fields": {
            "summary": "x",
            "attachment": [
                {
                    "id": "7",
                    "filename": "a.log",
                    "size": 3,
                    "content": "https://jira.example.com/secure/attachment/7/a.log",
                }
            ],
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if "attachment" in request.url.path:
            return httpx.Response(401)
        return httpx.Response(200, content=json.dumps(issue))

    registry.transport = httpx.MockTransport(handler)
    try:
        path = "/api/v1/projects/AAA/tickets/fetch"
        ticket = client.post(path, json={"ref": "AAA-1"}, headers=USER).json()
        assert admin("GET", "/api/v1/admin/trackers")[0]["state"]["ok"]
        ids = [a["id"] for a in ticket["attachments"]]
        r = client.post(
            f"/api/v1/tickets/{ticket['id']}/downloads",
            json={"attachment_ids": ids},
            headers=USER,
        )
        assert r.status_code < 300, r.text
        run_jobs()
        assert not admin("GET", "/api/v1/admin/trackers")[0]["state"]["ok"]
    finally:
        registry.transport = None


def test_the_changes_of_one_project(client, admin, admin_headers):  # noqa: F811
    one = _project(admin, "AAA", tracker_type="jira")
    _project(admin, "BBB", tracker_type="rtc")
    _tracker(admin, RTC)
    save(client, admin_headers, "AAA", kind="script", name="count", description="Count",
         text=SCRIPT, live=True)  # fmt: skip
    save(client, admin_headers, "BBB", kind="doc", name="b.md", text="x", live=True)
    at_one = {"project_id": one["id"], "role": "graph_manager"}
    person = admin(
        "POST",
        "/api/v1/admin/people",
        {"name": "Pia", "login_id": "pia", "password": "p" * 12, "roles": [at_one]},
        201,
    )
    admin(
        "PUT",
        f"/api/v1/admin/people/{person['id']}/role",
        {"project_id": one["id"], "role": "project_admin"},
    )
    said = admin("GET", f"/api/v1/admin/audit?project_id={one['id']}")["events"]
    assert {e["entity"] for e in said} == {"project", "agent_setup", "person"}
    people = [e["action"] for e in said if e["entity"] == "person"]
    assert people == ["person.role", "person.role"]
    assert not any("BBB" in e["summary"] or "RTC" in e["summary"] for e in said)
    kinds = admin("GET", "/api/v1/admin/audit?entity=project,tracker")["events"]
    assert {e["entity"] for e in kinds} == {"project", "tracker"}
