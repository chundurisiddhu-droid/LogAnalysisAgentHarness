"""Jira and RTC connections: kept once by the LUMINA Admin, chosen by each project (F-39)."""

import json
import uuid

import httpx
import pytest
from agent_helpers import connect
from conftest import USER
from sqlalchemy import select

from lumina import secret_box
from lumina.models import Tracker, TrackerConnection
from lumina.trackers import registry

URL = "/api/v1/admin/trackers"
PROJECTS = "/api/v1/admin/projects"
JIRA = {
    "name": "Company Jira",
    "tracker_type": "jira",
    "base_url": "https://jira.example.com/",
    "username": "bot@example.com",
    "secret": "api-token-123",
}
RTC = {
    "name": "Cluster RTC",
    "tracker_type": "rtc",
    "base_url": "https://rtc.example.com/ccm",
    "username": "bot",
    "secret": "rtc-password-456",
}


@pytest.fixture
def admin(client, admin_headers):
    """Calls the API as the LUMINA Admin."""

    def call(method: str, path: str, body: dict | None = None, expect: int = 200):
        r = client.request(method, path, json=body, headers=admin_headers)
        assert r.status_code == expect, r.text
        return r.json() if r.content else None

    return call


def _project(admin, key: str, expect: int = 201, **values) -> dict:
    return admin("POST", PROJECTS, {"key": key, "name": f"Project {key}", **values}, expect)


def _tracker(admin, body: dict, **values) -> dict:
    return admin("POST", URL, {**body, **values}, 201)


# --- One login for many projects ------------------------------------------------------------


def test_projects_share_one_login(client, admin):
    jira = _tracker(admin, JIRA)
    one = _project(admin, "AAA", tracker_id=jira["id"], ticket_prefixes=["aaa", " "])
    two = _project(admin, "BBB", tracker_id=jira["id"])
    assert one["tracker"] == {"id": jira["id"], "name": "Company Jira", "mode": "live"}
    assert (one["tracker_type"], one["ticket_prefixes"]) == ("jira", ["AAA"])
    assert two["ticket_prefixes"] == []
    [listed] = admin("GET", URL)
    assert [p["key"] for p in listed["projects"]] == ["AAA", "BBB"]

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["authorization"])
        key = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, json={"key": key, "fields": {"summary": "x"}})

    registry.transport = httpx.MockTransport(handler)
    try:

        def fetch(project: str, ref: str) -> int:
            path = f"/api/v1/projects/{project}/tickets/fetch"
            return client.post(path, json={"ref": ref}, headers=USER).status_code

        assert fetch("AAA", "AAA-1") == 200
        assert fetch("AAA", "BBB-1") == 422  # not one of its ticket keys
        assert fetch("BBB", "BBB-1") == 200
        # A new token, typed once, is used by both.
        admin("PATCH", f"{URL}/{jira['id']}", {"secret": "a-newer-token"})
        assert fetch("AAA", "AAA-2") == 200
        assert fetch("BBB", "BBB-2") == 200
    finally:
        registry.transport = None
    assert seen[0] == seen[1] != seen[2] == seen[3]


def test_a_project_changes_its_connection(admin):
    jira, rtc = _tracker(admin, JIRA), _tracker(admin, RTC)
    project = _project(admin, "AAA", tracker_id=jira["id"])
    url = f"{PROJECTS}/{project['id']}"
    changed = admin("PATCH", url, {"tracker_id": rtc["id"]})
    assert (changed["tracker"]["name"], changed["tracker_type"]) == ("Cluster RTC", "rtc")
    # The connection says which of the two it is.
    assert (
        "Choose another connection" in admin("PATCH", url, {"tracker_type": "jira"}, 422)["detail"]
    )
    # Changing something else leaves it alone.
    assert admin("PATCH", url, {"name": "Renamed"})["tracker"]["name"] == "Cluster RTC"
    off = admin("PATCH", url, {"clear_tracker": True, "tracker_type": "jira"})
    assert (off["tracker"], off["tracker_type"]) == (None, "jira")

    [event, *_] = admin("GET", "/api/v1/admin/audit?entity=project")["events"]
    assert event["before"]["tracker"]["name"] == "Cluster RTC"
    assert event["after"]["tracker"] is None


def test_a_project_can_wait_for_its_connection(admin):
    assert _project(admin, "AAA", tracker_type="rtc")["tracker"] is None
    assert "Choose a Jira or RTC connection" in _project(admin, "BBB", 422)["detail"]
    gone = _tracker(admin, JIRA)["id"]
    admin("DELETE", f"{URL}/{gone}", expect=204)
    assert "doesn't exist any more" in _project(admin, "BBB", 422, tracker_id=gone)["detail"]


# --- The connection itself --------------------------------------------------------------------


def test_the_secret_is_write_only(client, admin, settings, db):
    made = _tracker(admin, JIRA)
    assert made["has_secret"] is True and "secret" not in made
    assert made["auth_type"] == "basic"  # the usual one for Jira
    row = db.scalar(select(Tracker))
    assert "api-token-123" not in row.secret_encrypted
    assert secret_box.decrypt(settings.home, row.secret_encrypted) == "api-token-123"

    url = f"{URL}/{made['id']}"
    # What isn't sent stays as it is, the secret too.
    renamed = admin("PATCH", url, {"name": "Jira"})
    assert (renamed["name"], renamed["has_secret"]) == ("Jira", True)
    assert renamed["base_url"] == "https://jira.example.com/"
    assert admin("PATCH", url, {"secret": "newer-token"})["has_secret"] is True
    assert admin("PATCH", url, {"clear_secret": True})["has_secret"] is False

    events = admin("GET", "/api/v1/admin/audit?entity=tracker")["events"]
    assert [e["action"] for e in events] == ["tracker.update"] * 3 + ["tracker.create"]
    assert events[1]["after"]["secret_changed"] is True
    for secret in ("api-token-123", "newer-token"):
        assert secret not in json.dumps(events)
    assert client.get(URL, headers=USER).status_code == 401


def test_what_is_refused(admin):
    made = _tracker(admin, JIRA)
    admin("POST", URL, {**RTC, "name": "company jira"}, 409)
    admin("POST", URL, {**JIRA, "name": "Other", "auth_type": "form"}, 422)
    admin("POST", URL, {**JIRA, "name": "Other", "base_url": "jira.example.com"}, 422)
    admin("PATCH", f"{URL}/{made['id']}", {"base_url": ""}, 422)
    admin("PATCH", f"{URL}/{made['id']}", {"name": " "}, 422)
    _tracker(admin, RTC)
    taken = admin("PATCH", f"{URL}/{made['id']}", {"name": "Cluster RTC"}, 409)
    assert "already exists" in taken["detail"]
    assert [t["name"] for t in admin("GET", URL)] == ["Cluster RTC", "Company Jira"]


def test_a_connection_in_use_cannot_be_deleted(admin):
    jira = _tracker(admin, JIRA)
    project = _project(admin, "AAA", tracker_id=jira["id"])
    refused = admin("DELETE", f"{URL}/{jira['id']}", expect=409)
    assert "used by Project AAA" in refused["detail"]
    # A deleted project doesn't count.
    admin("DELETE", f"{PROJECTS}/{project['id']}?keep_reports=true")
    assert admin("GET", URL)[0]["projects"] == []
    admin("DELETE", f"{URL}/{jira['id']}", expect=204)
    assert admin("GET", URL) == []


def test_test_says_whether_the_login_works(admin):
    demo = _tracker(admin, {"name": "Demo", "tracker_type": "rtc", "mode": "demo"})
    ok = admin("POST", f"{URL}/{demo['id']}/test")
    assert ok["ok"] is True and "Demo tracker" in ok["message"]

    jira = _tracker(admin, JIRA)
    registry.transport = httpx.MockTransport(lambda r: httpx.Response(401))
    try:
        failed = admin("POST", f"{URL}/{jira['id']}/test")
    finally:
        registry.transport = None
    assert failed["ok"] is False and "refused the service account" in failed["message"]
    [event, *_] = admin("GET", "/api/v1/admin/audit?action=tracker.test")["events"]
    assert event["after"]["ok"] is False


def test_a_wrong_path_of_the_company_ca_is_explained(admin, tmp_path):
    empty = tmp_path / "empty.pem"
    empty.write_text("not a certificate")
    for path in (tmp_path / "missing.pem", empty):
        made = _tracker(admin, JIRA, name=path.name, ca_bundle=str(path))
        answer = admin("POST", f"{URL}/{made['id']}/test")
        assert answer["ok"] is False and f"CA bundle {path} can't be used" in answer["message"]


# --- The copies that 0.19 left per project ----------------------------------------------------


def _old_copy(project: dict) -> TrackerConnection:
    return TrackerConnection(project_id=uuid.UUID(project["id"]), secret_encrypted="old")


@pytest.mark.parametrize(
    ("change", "kept"),
    [
        ({"name": "Jira"}, True),
        ({"timeout_seconds": 90}, True),
        ({"secret": "newer"}, False),
        ({"clear_secret": True}, False),
        ({"username": "other"}, False),
    ],
)
def test_an_old_copy_of_a_login_goes_when_the_login_changes(admin, db, change, kept):
    jira = _tracker(admin, JIRA)
    mine = _project(admin, "AAA", tracker_id=jira["id"])
    other = _project(admin, "BBB", tracker_type="jira")
    for p in (mine, other):
        db.add(_old_copy(p))
    db.commit()
    admin("PATCH", f"{URL}/{jira['id']}", change)
    db.expire_all()
    assert (db.get(TrackerConnection, mine["id"]).secret_encrypted == "old") is kept
    assert db.get(TrackerConnection, other["id"]).secret_encrypted == "old"


def test_an_old_copy_goes_when_the_project_changes_its_connection(client, admin, admin_headers, db):
    project = _project(admin, "AAA", tracker_type="jira")
    db.add(_old_copy(project))
    db.commit()
    connect(client, admin_headers, project)
    db.expire_all()
    assert db.get(TrackerConnection, project["id"]).secret_encrypted is None
