"""The tag on tickets whose analysis is done (F-47). No real tracker: a made-up Jira and RTC."""

import json
import re
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from agent_helpers import call, connect, run_turns, start
from conftest import USER
from langchain_core.messages import AIMessage
from sqlalchemy import select, update
from test_redirects import after, stop
from test_reports import fill_and_submit, sections
from test_ticket_posts import add_report

from lumina import jobs
from lumina.db import get_sessionmaker
from lumina.models import AuditEvent, Investigation, Project, Ticket, TicketTag, Turn
from lumina.services import ticket_tags
from lumina.trackers import registry

JIRA = "https://jira.example.com"
RTC = "https://rtc.example.com/ccm"
TAG = "lumina-analysed"
ANA = {"X-Lumina-User": "Ana"}
BEN = {"X-Lumina-User": "Ben"}


class FakeTracker:
    """Jira and RTC, as far as the tags of one ticket go."""

    def __init__(self) -> None:
        self.tags = ["audio", "bench-3"]
        self.writes: list[httpx.Request] = []
        self.answer: httpx.Response | Exception | None = None  # instead of taking the tag
        self.may_edit = True
        self.version = 1  # of the work item in RTC
        self.before_write = lambda: None  # what somebody else does just before LUMINA writes
        self.names_tags = True  # RTC, when asked for that one property
        self.between = ", "  # RTC: how it writes several tags

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/mypermissions"):
            assert request.url.params["permissions"] == "EDIT_ISSUES"
            assert request.url.params["projectKey"] == "IVI"
            right = {"EDIT_ISSUES": {"havePermission": self.may_edit}}
            return httpx.Response(200, json={"permissions": right})
        rtc = "/oslc/" in path
        if request.method == "GET":
            return self.work_item(request) if rtc else self.issue(request)
        assert request.method == "PUT", path
        self.before_write()
        if isinstance(self.answer, Exception):
            raise self.answer
        if self.answer is not None:
            return self.answer
        return self.put_work_item(request) if rtc else self.put_issue(request)

    def issue(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/issue/IVI-342")
        assert request.url.params["fields"] == "labels"
        return httpx.Response(200, json={"key": "IVI-342", "fields": {"labels": self.tags}})

    def put_issue(self, request: httpx.Request) -> httpx.Response:
        self.writes.append(request)
        body = json.loads(request.content)
        [change] = body["update"]["labels"]
        assert body == {"update": {"labels": [change]}}  # nothing else of the ticket
        self.tags.append(change["add"])
        return httpx.Response(204)

    def work_item(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["accept"] == "application/rdf+xml"
        assert request.headers["oslc-core-version"] == "2.0"
        subject = f"<dcterms:subject>{self.between.join(self.tags)}</dcterms:subject>"
        if "oslc.properties" in request.url.params and not self.names_tags:
            subject = ""
        about = f"{RTC}/resource/itemName/com.ibm.team.workitem.WorkItem/48211"
        text = (
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
            'xmlns:dcterms="http://purl.org/dc/terms/">'
            f'<rdf:Description rdf:about="{about}">{subject}</rdf:Description></rdf:RDF>'
        )
        return httpx.Response(200, text=text, headers={"etag": f'"{self.version}"'})

    def put_work_item(self, request: httpx.Request) -> httpx.Response:
        # Without this, RTC would empty every other field of the work item.
        assert dict(request.url.params) == {"oslc.properties": "dcterms:subject"}
        assert request.headers["content-type"] == "application/rdf+xml"
        if request.headers["if-match"] != f'"{self.version}"':
            return httpx.Response(412)
        self.writes.append(request)
        self.version += 1
        body = request.content.decode()
        assert "WorkItem/48211" in body
        texts = re.findall(r"<dcterms:subject[^>]*>(.*?)</dcterms:subject>", body)
        self.tags = [tag for text in texts for tag in text.split(", ")]
        return httpx.Response(200, text="<rdf/>")


@pytest.fixture
def tracker():
    fake = FakeTracker()
    registry.transport = httpx.MockTransport(fake)
    yield fake
    registry.transport = None


@pytest.fixture
def setup(client, admin_headers, project, tracker):
    """Connects the project to a tracker and gives it a tag. Returns what the admin gets back."""

    def make(kind: str = "jira", **tag) -> dict:
        values = {"base_url": RTC, "auth_type": "basic", "username": "lumina"}
        if kind == "jira":
            values = {"base_url": JIRA, "auth_type": "bearer"}
        connect(client, admin_headers, project, tracker_type=kind, secret="s", **values)
        body = {"ticket_tag": TAG, "ticket_prefixes": ["IVI"] if kind == "jira" else [], **tag}
        return save(client, admin_headers, project, **body)

    return make


def save(client, admin_headers, project, expect: int = 200, **body) -> dict:
    r = client.patch(f"/api/v1/admin/projects/{project['id']}", json=body, headers=admin_headers)
    assert r.status_code == expect, r.text
    return r.json()


def give_ticket(db, inv: Investigation, kind: str = "jira") -> None:
    key, url = "IVI-342", f"{JIRA}/browse/IVI-342"
    if kind == "rtc":
        key, url = "48211", f"{RTC}/resource/itemName/com.ibm.team.workitem.WorkItem/48211"
    ticket = db.scalar(select(Ticket).where(Ticket.key == key))
    if ticket is None:
        ticket = Ticket(project_id=inv.project_id, key=key, url=url, summary="No sound")
        db.add(ticket)
        db.flush()
    inv.ticket_id, inv.ticket_key = ticket.id, key
    db.commit()


@pytest.fixture
def case(setup, db, project):
    """An investigation of a ticket with one report, which no agent wrote."""

    def make(kind: str = "jira", **tag) -> str:
        setup(kind, **tag)
        inv = Investigation(
            project_id=uuid.UUID(project["id"]),
            title="No sound",
            description="No sound after a call.",
            agent="rca",
            model_name="Model A",
            status="completed",
            started_by="Ana",
        )
        db.add(inv)
        give_ticket(db, inv, kind)
        add_report(db, inv, 1)
        return str(inv.id)

    return make


def press(client, inv_id: str, version: int = 1, headers=ANA, expect: int = 200) -> dict:
    path = f"/api/v1/investigations/{inv_id}/reports/{version}/ticket-tag"
    r = client.post(path, headers=headers)
    assert r.status_code == expect, r.text
    return r.json()


def tags(client, inv_id: str) -> list[dict | None]:
    """What each report says about the tag."""
    return [
        r["ticket_tag"] for r in client.get(f"/api/v1/investigations/{inv_id}").json()["reports"]
    ]


def states(client, inv_id: str) -> list[str | None]:
    return [t and t["state"] for t in tags(client, inv_id)]


# --- A person adds it -----------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["jira", "rtc"])
def test_a_person_adds_the_tag(client, case, tracker, db, kind):
    inv_id = case(kind)
    name, key = ("Jira", "IVI-342") if kind == "jira" else ("RTC", "48211")
    [shown] = tags(client, inv_id)
    assert (shown["state"], shown["tag"]) == ("open", TAG)
    assert (shown["tracker"], shown["ticket_key"]) == (name, key)
    assert tracker.writes == []  # looking at the page changes nothing
    done = press(client, inv_id)
    assert (done["state"], done["by"]) == ("added", "Ana") and done["at"]
    assert done["url"].startswith("https://") and done["url"].endswith(key)
    assert tracker.tags == ["audio", "bench-3", TAG]  # the others stay
    assert tags(client, inv_id) == [done]
    [event] = db.scalars(select(AuditEvent).where(AuditEvent.action == "ticket.tagged"))
    assert (event.actor, event.entity_id) == ("Ana", inv_id)
    assert event.summary == f"Added the tag {TAG} to {name} ticket {key} (report v1)"
    # Pressed once more, for example in a tab that was open: nothing happens.
    assert press(client, inv_id, headers=BEN)["by"] == "Ana"
    assert len(tracker.writes) == 1


@pytest.mark.parametrize("kind", ["jira", "rtc"])
def test_a_tag_that_is_there_is_not_added_again(client, case, tracker, db, kind):
    inv_id = case(kind)
    tracker.tags.append(TAG)
    done = press(client, inv_id)
    assert (done["state"], done["by"]) == ("there", "Ana")
    assert tracker.writes == [] and tracker.tags.count(TAG) == 1
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "ticket.tagged")) is None


def test_jira_cloud(client, case, tracker, admin_headers):
    inv_id = case()
    [connection] = client.get("/api/v1/admin/trackers", headers=admin_headers).json()
    change = {"auth_type": "basic", "username": "bot@example.com"}
    client.patch(f"/api/v1/admin/trackers/{connection['id']}", json=change, headers=admin_headers)
    assert press(client, inv_id)["state"] == "added"
    assert tracker.writes[0].url.path == "/rest/api/3/issue/IVI-342"


def test_a_newer_report_needs_no_second_tag(client, case, tracker, db):
    """Without the automatic: the tag from report v1 is on the ticket, so v2 offers no button."""
    inv_id = case()
    first = press(client, inv_id)
    inv = db.get(Investigation, uuid.UUID(inv_id))
    add_report(db, inv, 2)
    assert tags(client, inv_id) == [first, first]
    refused = press(client, inv_id, 1, expect=409)
    assert refused["detail"] == "There is a newer report, v2. Add the tag there."
    # Somebody took it away in Jira and wants it back: LUMINA looks at the ticket, not at its notes.
    tracker.tags.remove(TAG)
    assert press(client, inv_id, 2, headers=BEN)["by"] == "Ben" and TAG in tracker.tags
    # Another tag since then: that one is not on the ticket.
    add_report(db, inv, 3)
    db.execute(update(Project).values(ticket_tag="ai-analysis-done"))
    db.commit()
    assert [t["state"] for t in tags(client, inv_id)] == ["added", "added", "open"]


def test_rtc_somebody_else_changes_the_work_item(client, case, tracker):
    inv_id = case("rtc")

    def once() -> None:
        tracker.before_write = lambda: None
        tracker.tags.append("urgent")
        tracker.version += 1

    tracker.before_write = once
    assert press(client, inv_id)["state"] == "added"
    assert tracker.tags == ["audio", "bench-3", "urgent", TAG]  # nobody's tag is lost

    def always() -> None:
        tracker.version += 1

    tracker.tags.remove(TAG)
    tracker.before_write = always
    assert ticket_error(client, inv_id, tracker) == (
        "Someone else changed the work item at this moment. Try again."
    )


def ticket_error(client, inv_id: str, tracker: FakeTracker, answer=None) -> str:
    """Adds the tag again after the fault, and says what people read about it."""
    with get_sessionmaker()() as db:
        db.query(TicketTag).delete()
        db.commit()
    tracker.answer = answer
    failed = press(client, inv_id)
    assert failed["state"] == "failed" and tags(client, inv_id) == [failed]
    assert tracker.writes == [] or answer is None
    tracker.answer = None
    return failed["error"]


def test_rtc_that_names_the_tags_only_in_the_whole_work_item(client, case, tracker):
    inv_id = case("rtc")
    tracker.names_tags = False
    assert press(client, inv_id)["state"] == "added"
    assert tracker.tags == ["audio", "bench-3", TAG]


def test_rtc_that_has_an_element_for_each_tag(client, case, tracker):
    inv_id = case("rtc")
    tracker.between = "</dcterms:subject><dcterms:subject>"
    assert press(client, inv_id)["state"] == "added"
    assert tracker.tags == ["audio", "bench-3", TAG]
    assert tracker.writes[0].content.count(b"<dcterms:subject ") == 3


def test_rtc_work_item_without_tags(client, case, tracker):
    inv_id = case("rtc")
    tracker.tags = []
    assert press(client, inv_id)["state"] == "added"
    assert tracker.tags == [TAG]


def test_rtc_without_an_etag_or_with_a_change_that_did_not_stay(client, case, tracker):
    inv_id = case("rtc")
    take = tracker.work_item

    def no_etag(request: httpx.Request) -> httpx.Response:
        answer = take(request)
        del answer.headers["etag"]
        return answer

    tracker.work_item = no_etag
    assert "didn't say which version" in ticket_error(client, inv_id, tracker)
    tracker.work_item = take
    ignored = httpx.Response(200, text="<rdf/>")
    assert "doesn't have the tag" in ticket_error(client, inv_id, tracker, ignored)
    tracker.work_item = lambda request: httpx.Response(200, text="<html>login<br></html>")
    assert "isn't RDF" in ticket_error(client, inv_id, tracker)


# --- When it doesn't work -------------------------------------------------------------------


def test_a_refusal_says_why_and_can_be_tried_again(client, case, tracker):
    inv_id = case()
    why = "You do not have permission to edit this ticket"
    refused = httpx.Response(403, json={"errorMessages": [why], "errors": {}})
    said = f"Jira says: {why}. The LUMINA Admin can fix that."
    assert ticket_error(client, inv_id, tracker, refused) == said
    not_on_screen = httpx.Response(400, json={"errors": {"labels": "Field can't be set."}})
    assert "Field can't be set." in ticket_error(client, inv_id, tracker, not_on_screen)
    moved = httpx.Response(302, headers={"location": "https://other.example.com"})
    assert "another address" in ticket_error(client, inv_id, tracker, moved)
    broken = httpx.Response(503)
    assert "Jira answered 503" in ticket_error(client, inv_id, tracker, broken)
    assert "in time" in ticket_error(client, inv_id, tracker, httpx.ReadTimeout("slow"))
    assert press(client, inv_id, headers=BEN)["by"] == "Ben"  # Try again
    assert states(client, inv_id) == ["added"]


def test_rtc_refuses(client, case, tracker):
    inv_id = case("rtc")
    refused = httpx.Response(403, json={"oslc:message": "CRJAZ1318E Permission denied."})
    said = "RTC says: CRJAZ1318E Permission denied. The LUMINA Admin can fix that."
    assert ticket_error(client, inv_id, tracker, refused) == said
    login = {"x-com-ibm-team-repository-web-auth-msg": "authrequired"}
    asks = httpx.Response(200, headers=login)
    assert "asks for a login" in ticket_error(client, inv_id, tracker, asks)
    assert "RTC answered 500" in ticket_error(client, inv_id, tracker, httpx.Response(500))


def test_a_refused_login_is_told_to_the_admin(client, case, tracker, admin_headers):
    inv_id = case()
    tracker.issue = lambda request: httpx.Response(401)
    assert "refused the service account" in press(client, inv_id)["error"]
    [connection] = client.get("/api/v1/admin/trackers", headers=admin_headers).json()
    assert not connection["state"]["ok"]


# --- Which tickets get none -----------------------------------------------------------------


def test_only_where_it_makes_sense(client, case, db, tracker):
    inv_id = case()

    def offered() -> bool:
        db.commit()
        [state] = states(client, inv_id)
        if state is None:
            press(client, inv_id, expect=409)
        return state == "open"

    inv = db.get(Investigation, uuid.UUID(inv_id))
    project = db.get(Project, inv.project_id)
    ticket = db.get(Ticket, inv.ticket_id)
    assert offered()
    project.ticket_tag = ""
    assert not offered()
    project.ticket_tag = TAG
    project.status = "locked"
    assert not offered()
    project.status = "active"
    inv.test_run = True
    assert not offered()
    inv.test_run = False
    ticket.url = "https://old.example.com/browse/IVI-342"
    assert not offered()
    ticket.url = f"{JIRA}/browse/IVI-342"
    inv.ticket_id = None
    assert not offered()
    inv.ticket_id = ticket.id
    assert offered()
    assert tracker.writes == []


def test_a_demo_ticket(client, case, db, admin_headers):
    inv_id = case()
    db.execute(update(Ticket).values(url="demo://IVI-342"))
    db.commit()
    [connection] = client.get("/api/v1/admin/trackers", headers=admin_headers).json()
    url = f"/api/v1/admin/trackers/{connection['id']}"
    client.patch(url, json={"mode": "demo"}, headers=admin_headers)
    done = press(client, inv_id)
    assert (done["state"], done["url"]) == ("added", "")


# --- By itself, when a report is ready ------------------------------------------------------


@pytest.fixture
def analyse(client, setup, project, run_jobs, settings, model, db):
    """Runs the first turn of an investigation of the ticket."""

    def run(script=None, kind="jira", **tag) -> dict:
        setup(kind, **{"auto_tag": True, **tag})
        inv = start(client, run_jobs)
        give_ticket(db, db.get(Investigation, uuid.UUID(inv["id"])), kind)
        model.script = script(inv) if script else fill_and_submit(sections())
        run_turns(settings)
        return inv

    return run


def say(client, inv: dict, text: str = "It also happens after a missed call.") -> None:
    r = client.post(
        f"/api/v1/investigations/{inv['id']}/messages", json={"text": text}, headers=USER
    )
    assert r.status_code == 201, r.text


@pytest.mark.parametrize("kind", ["jira", "rtc"])
def test_by_itself_when_the_report_is_ready(
    client, analyse, tracker, run_jobs, settings, model, db, kind
):
    inv = analyse(kind=kind)
    assert states(client, inv["id"]) == ["adding"] and tracker.writes == []
    assert run_jobs() == 1
    [done] = tags(client, inv["id"])
    assert (done["state"], done["by"]) == ("added", "")
    assert tracker.tags == ["audio", "bench-3", TAG]
    event = db.scalar(select(AuditEvent).where(AuditEvent.action == "ticket.tagged"))
    assert (event.actor, event.actor_role) == ("LUMINA", "system")
    # An answer without a new report: nothing to do.
    say(client, inv)
    model.script = [AIMessage(content="Yes, the same.")]
    run_turns(settings)
    assert run_jobs() == 0
    # Report v2: the tag is there already.
    say(client, inv)
    model.script = fill_and_submit(sections())
    run_turns(settings)
    assert states(client, inv["id"]) == ["added", "adding"]
    assert run_jobs() == 1
    assert states(client, inv["id"]) == ["added", "there"]
    assert len(tracker.writes) == 1


def test_switched_off_nothing_goes_out(client, analyse, tracker, run_jobs):
    inv = analyse(auto_tag=False)
    assert states(client, inv["id"]) == ["open"]
    assert run_jobs() == 0 and tracker.writes == []


def test_a_stopped_analysis_gets_no_tag(client, analyse, tracker, run_jobs, settings, model):
    def script(inv: dict) -> list:
        content = sections()
        gap = {"missing": "The audio service.", "would_decide": "x", "not_checked": True}
        content["gaps"] = [gap]
        content["findings"][0]["refs"] = [content["findings"][0]["refs"][0]]
        _search, fill, submit, reply = fill_and_submit(content)
        search = after(lambda: stop(client, inv), call("log_search", {"pattern": "401"}))
        first = AIMessage(content="", tool_calls=[call("log_inventory")])
        return [first, search, fill, submit, reply]

    inv = analyse(script)
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["report_version"] == 1
    [shown] = tags(client, inv["id"])
    assert (shown["state"], shown["by"]) == ("stopped", "Test User")
    assert run_jobs() == 0
    refused = press(client, inv["id"], expect=409)
    assert refused["detail"] == "No tag: Test User stopped this analysis before it was done."
    # It goes on, and this time to the end.
    say(client, inv, "Check the audio service too.")
    model.script = fill_and_submit(sections())
    run_turns(settings)
    run_jobs()
    assert states(client, inv["id"]) == [None, "added"]


def test_a_failed_analysis_gets_no_tag_until_it_is_done(
    client, analyse, tracker, run_jobs, settings, model
):
    def script(_inv: dict) -> list:
        return [*fill_and_submit(sections())[:-1], RuntimeError("the model is gone")]

    inv = analyse(script)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert (got["status"], got["report_version"]) == ("failed", 1)
    assert states(client, inv["id"]) == [None] and run_jobs() == 0
    assert "failed" in press(client, inv["id"], expect=409)["detail"]
    r = client.post(f"/api/v1/investigations/{inv['id']}/retry", json={}, headers=USER)
    assert r.status_code == 201
    model.script = [AIMessage(content="Report v1 is there.")]
    run_turns(settings)
    assert run_jobs() == 1
    assert states(client, inv["id"]) == ["added"]


def test_a_cancelled_analysis_gets_no_tag(client, analyse, run_jobs, db):
    inv = analyse()
    db.execute(update(Turn).values(status="cancelled"))
    db.query(TicketTag).delete()
    db.commit()
    assert states(client, inv["id"]) == [None]
    run_jobs()  # what was asked for before finds nothing to do


def test_the_tracker_is_away(client, analyse, tracker, run_jobs):
    inv = analyse()
    tracker.answer = httpx.ConnectError("no route")
    run_jobs()
    [failed] = tags(client, inv["id"])
    assert failed["state"] == "failed" and "Can't reach" in failed["error"]
    tracker.answer = None
    done = press(client, inv["id"])
    assert (done["state"], done["by"]) == ("added", "Ana")


def test_the_world_changes_before_the_job_runs(client, analyse, tracker, run_jobs, db):
    inv = analyse()
    db.execute(update(Project).values(ticket_tag="", auto_tag=False))
    db.commit()
    run_jobs()
    assert tracker.writes == [] and states(client, inv["id"]) == [None]
    assert db.scalars(select(TicketTag)).all() == []


def test_a_person_is_faster_than_the_job(client, analyse, tracker, run_jobs):
    inv = analyse()
    press(client, inv["id"])
    run_jobs()
    [done] = tags(client, inv["id"])
    assert (done["state"], done["by"]) == ("added", "Ana") and len(tracker.writes) == 1


def test_a_cut_off_job_doesnt_hide_the_button_forever(client, analyse, db):
    inv = analyse()
    old = datetime.now(UTC) - timedelta(hours=2)
    db.execute(update(TicketTag).values(at=old))
    db.commit()
    [shown] = tags(client, inv["id"])
    assert (shown["state"], shown["error"]) == ("failed", ticket_tags.CUT_OFF)


def test_a_fault_of_luminas_own(client, analyse, run_jobs, monkeypatch, settings, model):
    inv = analyse()

    def broken(*_args) -> None:
        raise RuntimeError("a bug")

    monkeypatch.setattr(ticket_tags, "add", broken)
    run_jobs()
    [failed] = tags(client, inv["id"])
    assert (failed["state"], failed["error"]) == ("failed", "a bug")
    # Also while a turn ends: the report must not suffer from it.
    monkeypatch.setattr(ticket_tags, "_target", broken)
    say(client, inv)
    model.script = fill_and_submit(sections())
    run_turns(settings)
    monkeypatch.undo()
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert (got["status"], got["report_version"]) == ("completed", 2)


def test_deleting_the_investigation_forgets_it(client, case, db, run_jobs):
    inv_id = case()
    press(client, inv_id)
    r = client.request("DELETE", f"/api/v1/investigations/{inv_id}?mode=all", headers=ANA)
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.scalars(select(TicketTag)).all() == []
    # A job for a report that is gone does nothing.
    ids = {"investigation_id": inv_id, "report_id": str(uuid.uuid4())}
    jobs.enqueue(db, ticket_tags.JOB, ids)
    db.commit()
    assert run_jobs() >= 1


# --- LUMINA Admin ---------------------------------------------------------------------------


def test_the_admin_sets_the_tag(client, setup, admin_headers, project, db):
    before = client.get(f"/api/v1/admin/projects/{project['id']}", headers=admin_headers).json()
    assert (before["ticket_tag"], before["auto_tag"]) == ("", False)  # nothing changes by itself
    saved = setup(ticket_tag=f" {TAG} ", auto_tag=True)
    assert (saved["ticket_tag"], saved["auto_tag"]) == (TAG, True)
    event = db.scalars(
        select(AuditEvent).where(AuditEvent.action == "project.update").order_by(AuditEvent.id)
    ).all()[-1]
    assert (event.before["ticket_tag"], event.after["ticket_tag"]) == ("", TAG)
    # Something else is saved: the tag stays.
    assert save(client, admin_headers, project, name="Infotainment")["auto_tag"] is True
    # Without a tag there is nothing to add by itself.
    empty = save(client, admin_headers, project, ticket_tag="")
    assert (empty["ticket_tag"], empty["auto_tag"]) == ("", False)
    refused = save(client, admin_headers, project, expect=422, auto_tag=True)
    assert refused["detail"].startswith("Type a tag first.")


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("lumina analysed", "A tag can't have spaces. Write lumina-analysed for example."),
        ("lumina, done", "A tag can't have a comma. Write lumina-done for example."),
        (",", "A tag can't have a comma. Write lumina-analysed for example."),
        ("lumina\u200b", "The tag has a character that nobody can see. Type it again."),
    ],
)
def test_a_tag_is_one_word(client, admin_headers, project, text, says):
    assert save(client, admin_headers, project, expect=422, ticket_tag=text)["detail"] == says
    save(client, admin_headers, project, expect=422, ticket_tag="x" * 101)


def check(client, admin_headers, project) -> dict:
    url = f"/api/v1/admin/projects/{project['id']}/ticket-tag/check"
    r = client.post(url, headers=admin_headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_the_admin_hears_if_the_account_may_do_it(client, setup, admin_headers, project, tracker):
    setup()
    said = check(client, admin_headers, project)
    assert said == {"ok": True, "message": "The service account may edit tickets in IVI."}
    tracker.may_edit = False
    said = check(client, admin_headers, project)
    assert not said["ok"] and said["message"].startswith("The service account may not edit tickets")
    save(client, admin_headers, project, ticket_prefixes=[])
    assert "with the first tag" in check(client, admin_headers, project)["message"]
    save(client, admin_headers, project, ticket_tag="")
    assert check(client, admin_headers, project)["message"].startswith("LUMINA adds no tag")
    assert client.post(
        f"/api/v1/admin/projects/{project['id']}/ticket-tag/check", headers=USER
    ).status_code in (401, 403)


def test_rtc_cannot_be_asked(client, setup, admin_headers, project):
    setup("rtc")
    said = check(client, admin_headers, project)
    assert said["ok"] and said["message"].startswith("RTC shows with the first tag")


def test_a_project_without_a_connection(client, admin_headers, project):
    save(client, admin_headers, project, ticket_tag=TAG)
    said = check(client, admin_headers, project)
    assert not said["ok"] and "no Jira connection yet" in said["message"]
