"""Who is calling: one check in front of every route, and one rule for "is this mine?".

Signing in with a company account has tests of its own (test_sign_in.py). These switch it on
in the database, and stand in for signed-in people by replacing ``identity.caller``.
"""

import re
import uuid

import pytest
from agent_helpers import LOG, call, run_turns, start
from conftest import USER, add_person
from langchain_core.messages import AIMessage
from sqlalchemy import select
from test_reports import fill_and_submit, sections

from lumina import identity
from lumina.models import (
    AppSetting,
    AuditEvent,
    Investigation,
    Person,
    Question,
    ReportView,
    Turn,
)
from lumina.services import people
from lumina.services.people import Caller

# These answer whoever asks, also with company sign-in on. Think twice before adding one.
OPEN = {
    ("GET", "/api/v1/health"),
    ("GET", "/api/v1/admin/status"),
    ("POST", "/api/v1/auth/login"),  # it must work when the company sign-in doesn't
    ("GET", "/api/v1/auth/session"),
    ("GET", "/api/v1/auth/sign-in"),
    ("GET", "/api/v1/auth/callback"),
    ("POST", "/api/v1/auth/sign-out"),
}


def every_route(client) -> list[tuple[str, str]]:
    paths = client.get("/openapi.json").json()["paths"]
    return [(method.upper(), path) for path, item in paths.items() for method in item]


def fill(path: str) -> str:
    """A path with something in each {place}. Nobody gets far enough to look it up."""
    return re.sub(r"\{(\w+)\}", lambda m: str(uuid.uuid4()) if "id" in m[1] else "1", path)


def switch_on(db) -> None:
    db.add(AppSetting(key=people.SIGN_IN_KEY, value={"mode": "on"}))
    db.commit()


@pytest.fixture
def person(db):
    """Makes someone who signed in with a company account."""

    def make(name: str, subject: str) -> Caller:
        row = Person(issuer="https://sign-in.example.com", subject=subject, name=name)
        db.add(row)
        db.commit()
        return Caller(name, row.id)

    return make


@pytest.fixture
def act_as(client):
    """From now on every request comes from this caller."""

    def act(who: Caller | None) -> None:
        client.app.dependency_overrides[identity.caller] = lambda: who

    yield act
    client.app.dependency_overrides.clear()


# --- The check in front of every route -----------------------------------------------------------


def test_with_sign_in_on_every_route_is_closed(client, project, admin_headers, db):
    """Neither a typed name nor the login of a Project Admin opens anything. A new route that
    forgets the check is found here."""
    pia = add_person(client, admin_headers, "Pia", "pia", (project, "project_admin"))
    headers = pia["headers"]
    routes = every_route(client)
    assert len(routes) > 100 and set(routes) >= OPEN
    switch_on(db)
    answered = set()
    for method, path in routes:
        r = client.request(method, fill(path), headers=headers, follow_redirects=False)
        if r.status_code != 401 or "company account" not in r.json()["detail"]:
            answered.add((method, path))
    assert answered == OPEN


def test_with_sign_in_off_reading_needs_no_name_and_changes_do(client, project, db):
    assert client.get("/api/v1/investigations").status_code == 200
    assert client.get("/api/v1/me").json() == {"name": None}
    refused = client.post(
        "/api/v1/uploads", json={"project_key": "INFO", "filename": "a.log", "size": 1}
    )
    assert refused.status_code == 401 and "your name first" in refused.json()["detail"]
    # Any other value of the setting is not "on".
    db.add(AppSetting(key=people.SIGN_IN_KEY, value={"mode": "test"}))
    db.commit()
    assert client.get("/api/v1/me", headers=USER).json() == {"name": "Test User"}


def test_health_answers_without_the_database(client, monkeypatch):
    """The check in front of the routes asks the database, so health must not be behind it."""

    def broken(*_: object, **__: object) -> None:
        raise ConnectionError("no database")

    monkeypatch.setattr("lumina.db.Session.execute", broken)
    monkeypatch.setattr("lumina.db.Session.get", broken)
    r = client.get("/api/v1/health")
    assert r.status_code == 200 and r.json()["database"] == "unreachable"


def test_an_id_brings_a_name_and_keeps_what_was_typed_before(client, project, run_jobs, db):
    """Someone who typed "Test User" logs in with an ID and is Meera Iyer from now on."""
    path = f"/api/v1/investigations/{start(client, run_jobs)['id']}"
    named = {"X-Lumina-User": "Meera%20Iyer", "X-Lumina-Earlier": "test%20USER"}
    seen = [USER, named, {"X-Lumina-User": "Meera%20Iyer"}]
    assert [client.get(path, headers=h).json()["mine"] for h in seen] == [True, True, False]
    who = Caller("Meera Iyer", names=frozenset({"test user"}))
    assert db.scalars(select(Investigation).where(people.started_by(who))).all()
    # It proves nothing, so it counts for nothing once company sign-in is on.
    switch_on(db)
    assert client.get(path, headers=named).status_code == 401


# --- "Is this mine?" -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("starter", "asks", "mine"),
    [
        (("Ana M", None), ("ana m ", None), True),
        (("Ana M", None), ("Ravi K", None), False),
        (("Ana M", 1), ("Ana Miller", 1), True),  # the name changed, the person didn't
        (("Ana M", 1), ("Ana M", 2), False),  # two people with the same name
        (("Ana M", 1), ("Ana M", None), False),  # typing the name of someone who signed in
        (("Ana M", None), ("Ana M", 1), False),  # nobody checked the name typed back then
    ],
)
def test_people_are_compared_as_people_and_names_only_without_them(starter, asks, mine):
    ids = {None: None, 1: uuid.UUID(int=1), 2: uuid.UUID(int=2)}
    inv = Investigation(started_by=starter[0], started_by_id=ids[starter[1]])
    assert people.started(inv, Caller(asks[0], ids[asks[1]])) is mine
    assert people.started(inv, None) is False


def test_only_the_person_who_started_it_can_cancel_and_delete(
    client, project, run_jobs, person, act_as
):
    ana, other_ana = person("Ana M", "1"), person("Ana M", "2")
    act_as(ana)
    inv = start(client, run_jobs)
    url = f"/api/v1/investigations/{inv['id']}"
    assert client.get(url).json()["mine"] is True

    for who in (other_ana, Caller("Ana M"), None):
        act_as(who)
        assert client.get(url).json()["mine"] is False
        assert [i["mine"] for i in client.get("/api/v1/investigations").json()] == [False]
        assert client.post(f"{url}/cancel").status_code in (401, 409)
        assert client.delete(f"{url}?mode=all").status_code in (401, 403)

    act_as(ana)
    assert client.post(f"{url}/cancel").status_code == 200
    assert client.delete(f"{url}?mode=all").status_code == 200


# --- What is recorded ----------------------------------------------------------------------------


def test_the_person_is_recorded_beside_the_name(
    client, project, run_jobs, settings, model, db, person, act_as
):
    ana, ravi = person("Ana M", "1"), person("Ravi K", "2")
    act_as(ana)
    inv = start(client, run_jobs, LOG)
    url = f"/api/v1/investigations/{inv['id']}"
    model.script = fill_and_submit(sections())
    run_turns(settings)
    act_as(ravi)
    assert client.get(f"{url}/reports/1/html").status_code == 200
    assert client.post(f"{url}/messages", json={"text": "And why?"}).status_code == 201
    model.script = [AIMessage(content="Because.")]
    run_turns(settings)
    act_as(ana)
    assert client.delete(f"{url}?mode=files").status_code == 200

    row = db.scalar(select(Investigation))
    assert (row.started_by, row.started_by_id) == ("Ana M", ana.person_id)
    # The first turn is made by a background job, for the person who started it.
    asked = select(Turn.requested_by, Turn.requested_by_id).order_by(Turn.number)
    assert db.execute(asked).all() == [("Ana M", ana.person_id), ("Ravi K", ravi.person_id)]
    seen = db.execute(select(ReportView.viewer, ReportView.viewer_id)).all()
    assert seen == [("Ravi K", ravi.person_id)]
    deleted = db.scalar(select(AuditEvent).where(AuditEvent.action == "investigation.delete_files"))
    assert (deleted.actor, deleted.actor_id) == ("Ana M", ana.person_id)


def test_an_answer_records_the_person(
    client, project, run_jobs, settings, model, db, person, act_as
):
    ana, ravi = person("Ana M", "1"), person("Ravi K", "2")
    act_as(ana)
    inv = start(client, run_jobs)
    ask = {
        "questions": [
            {"text": "Which build?", "why": "x", "options": ["A", "B"], "assumption": "A"}
        ]
    }
    model.script = [AIMessage(content="", tool_calls=[call("ask_user", ask)])]
    run_turns(settings)
    url = f"/api/v1/investigations/{inv['id']}"
    question = client.get(url).json()["question"]
    act_as(ravi)
    r = client.post(
        f"{url}/questions/{question['id']}/answer", json={"answers": [{"choices": ["A"]}]}
    )
    assert r.status_code == 200, r.text
    q = db.scalar(select(Question))
    assert (q.answered_by, q.answered_by_id) == ("Ravi K", ravi.person_id)


def test_a_typed_name_points_to_nobody(client, project, run_jobs, db):
    start(client, run_jobs)
    row = db.scalar(select(Investigation))
    assert (row.started_by, row.started_by_id) == ("Test User", None)
    assert db.scalar(select(Turn.requested_by_id)) is None
    assert db.scalar(select(Person).where(Person.name == "Test User")) is None
