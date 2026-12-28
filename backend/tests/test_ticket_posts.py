"""Post a report's summary to its Jira or RTC ticket (F-43). No real tracker: a made-up one."""

import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from agent_helpers import connect, run_turns, start
from conftest import USER
from sqlalchemy import select, update

from lumina.models import (
    AuditEvent,
    Investigation,
    InvestigationFile,
    Project,
    Report,
    Ticket,
    TicketPost,
    Tracker,
    Turn,
)
from lumina.services import investigations, ticket_posts
from lumina.trackers import registry
from lumina.trackers.comments import FOOT, Block, Span, by_lumina, spans, to_html, to_wiki

JIRA = "https://jira.example.com"
RTC = "https://rtc.example.com/ccm"
ANA = {"X-Lumina-User": "Ana"}
BEN = {"X-Lumina-User": "Ben"}
CONTENT = {
    "root_cause": {
        "statement": "The volume is given back too early.",
        "label": "hypothesis",
        "how_to_confirm": "Repeat it with a longer pause.",
    },
    "summary": "The call ends, and `audio_focus` stays **muted**.",
    "next_steps": [{"action": "Wait for the switch.", "owner": "Audio"}],
    "gaps": [
        {"missing": "A log of a good call", "would_decide": "If the order is the same."},
        {"missing": "The kernel log", "would_decide": "x", "stopped_by": "Ben"},
    ],
}


class FakeTracker:
    """Jira (both versions) and RTC, as far as comments go."""

    def __init__(self) -> None:
        self.comments: list[httpx.Request] = []
        self.answer: httpx.Response | Exception | None = None  # instead of taking the comment
        self.may_comment = {"IVI": True, "GW": True}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/myself"):
            return httpx.Response(200, json={"displayName": "LUMINA"})
        if path.endswith("/mypermissions"):
            assert request.url.params["permissions"] == "ADD_COMMENTS"
            may = self.may_comment[request.url.params["projectKey"]]
            return httpx.Response(
                200, json={"permissions": {"ADD_COMMENTS": {"havePermission": may}}}
            )
        if path.endswith("/rootservices"):
            return httpx.Response(200)
        if path.endswith("/authenticated/identity"):
            return httpx.Response(200, json={"userId": "lumina"})
        if request.method == "GET" and path.endswith("/rtc_cm:comments"):
            listed = '<oslc_cm:Collection oslc_cm:totalCount="3"/>'
            return httpx.Response(200, text=listed, headers={"etag": '"e1"'})
        assert request.method == "POST" and "comment" in path, path
        if isinstance(self.answer, Exception):
            raise self.answer
        if self.answer is not None:
            return self.answer
        self.comments.append(request)
        if "/oslc/" in path:
            place = f"{RTC}/oslc/workitems/48211/rtc_cm:comments/3"
            return httpx.Response(201, headers={"location": place})
        return httpx.Response(201, json={"id": "10077"})

    @property
    def body(self):
        return json.loads(self.comments[-1].content)["body"]


@pytest.fixture
def tracker():
    fake = FakeTracker()
    registry.transport = httpx.MockTransport(fake)
    yield fake
    registry.transport = None


@pytest.fixture
def case(client, admin_headers, db, tracker):
    """An investigation of a ticket with one report. Returns a function that makes it."""

    def make(kind: str = "jira", **changes) -> str:
        key, url = ("48211", f"{RTC}/resource/itemName/com.ibm.team.workitem.WorkItem/48211")
        connection = {"base_url": RTC, "auth_type": "basic", "username": "lumina"}
        if kind == "jira":
            key, url = "IVI-342", f"{JIRA}/browse/IVI-342"
            connection = {"base_url": JIRA, "auth_type": "bearer"}
        body = {"name": kind, "tracker_type": kind, "secret": "s", "post_summaries": True}
        r = client.post(
            "/api/v1/admin/trackers",
            json={**body, **connection, **changes},
            headers=admin_headers,
        )
        assert r.status_code == 201, r.text
        project = {"key": "IVI", "name": "Infotainment", "tracker_id": r.json()["id"]}
        project["agent_choice"] = True
        if kind == "jira":
            project["ticket_prefixes"] = ["IVI", "GW"]
        r = client.post("/api/v1/admin/projects", json=project, headers=admin_headers)
        assert r.status_code == 201, r.text
        project_id = uuid.UUID(r.json()["id"])
        ticket = Ticket(project_id=project_id, key=key, url=url, summary="No sound")
        db.add(ticket)
        db.flush()
        inv = Investigation(
            project_id=project_id,
            ticket_id=ticket.id,
            ticket_key=key,
            title="No sound",
            description="No sound after a call.",
            agent="rca",
            model_name="Model A",
            status="completed",
            started_by="Ana",
        )
        db.add(inv)
        db.flush()
        add_report(db, inv, 1)
        return str(inv.id)

    return make


def add_report(
    db, inv: Investigation, version: int, template_id: str = "lumina-rca", **content
) -> Report:
    content = {**CONTENT, **content}
    report = Report(
        investigation_id=inv.id,
        version=version,
        turn_number=version,
        requested_by="Ana",
        agent=inv.agent,
        model_name="Model A",
        template_id=template_id,
        template_version="1",
        content=content,
        excerpts={},
        root_cause_label=content["root_cause"]["label"],
        root_cause=content["root_cause"]["statement"],
        summary=content["summary"],
        html_path=f"reports/v{version}.html",
    )
    db.add(report)
    inv.report_version = version
    db.commit()
    return report


def add_files(db, inv_id: str, name: str, *members: str, **changes) -> list[InvestigationFile]:
    """One attachment of the ticket: a plain file, or an archive with these files taken from it."""
    inv = db.get(Investigation, uuid.UUID(inv_id))
    source_id, first = uuid.uuid4(), len(inv.files)
    rows = [
        InvestigationFile(
            position=first + i,
            **{"source": "attachment", "source_id": source_id, "source_name": name, **changes},
            sha256=source_id.hex * 2,
            member=member,
            size=5,
            input_path=f"ticket/{name}/{member}".rstrip("/"),
        )
        for i, member in enumerate(members or [""])
    ]
    inv.files.extend(rows)
    db.commit()
    return rows


def comment(client, inv_id: str, version: int = 1, headers=ANA, expect: int = 200, **body):
    """The draft without ``body``, else post it."""
    path = f"/api/v1/investigations/{inv_id}/reports/{version}/ticket-comment"
    r = client.post(path, json=body, headers=headers) if body else client.get(path, headers=headers)
    assert r.status_code == expect, r.text
    return r.json()


def reports(client, inv_id: str) -> list[dict]:
    return client.get(f"/api/v1/investigations/{inv_id}").json()["reports"]


def text_of(draft: dict) -> list[str]:
    return ["".join(s["text"] for s in line) for b in draft["blocks"] for line in b["lines"]]


# --- What the comment says ------------------------------------------------------------------


def test_the_draft_says_what_the_report_found(client, case, tracker):
    inv_id = case()
    [brief] = reports(client, inv_id)
    assert (brief["post_to"], brief["posted"]) == ("Jira", None)
    draft = comment(client, inv_id)
    assert (draft["tracker"], draft["ticket_key"]) == ("Jira", "IVI-342")
    assert (draft["label"], draft["replaces"], draft["posted"]) == ("hypothesis", None, None)
    assert text_of(draft) == [
        "Possible root cause (Hypothesis, not proven yet)",
        "The volume is given back too early.",
        "The call ends, and audio_focus stays muted.",
        "How to confirm it: Repeat it with a longer pause.",
        "Next steps",
        "Wait for the switch.",
        "Please add to this ticket, if you have it",
        "A log of a good call",  # not the one that nobody looked at because of a Stop
        "Logs and files taken for this analysis: none, only the text of this ticket.",
        "Open the full report (LUMINA, report v1)",
        f"Ana posted this from LUMINA. {FOOT}",
    ]
    link = draft["blocks"][-2]["lines"][0][0]
    assert link["href"] == f"http://testserver/investigations/{inv_id}/report/1"
    assert tracker.comments == []  # nothing goes out before somebody presses Post


def test_a_confirmed_cause_asks_for_nothing(client, case, db):
    inv_id = case()
    inv = db.get(Investigation, uuid.UUID(inv_id))
    root_cause = {**CONTENT["root_cause"], "label": "confirmed"}
    add_report(db, inv, 2, "lumina-fta", root_cause=root_cause, next_steps=[])
    draft = comment(client, inv_id, 2)
    assert text_of(draft)[0] == "Leading cause found (Confirmed)"
    assert {b["part"] for b in draft["blocks"]} == {"main"}


def test_long_texts_are_cut_and_the_rest_is_in_the_report(client, case, db):
    inv_id = case()
    inv = db.get(Investigation, uuid.UUID(inv_id))
    steps = [{"action": f"Step {i} " + "word " * 1500, "owner": "x"} for i in range(30)]
    root_cause = {**CONTENT["root_cause"], "statement": "a " * 4000}
    add_report(db, inv, 2, next_steps=steps, root_cause=root_cause)
    lines = text_of(comment(client, inv_id, 2))
    assert "18 more in the report" in lines
    assert sum(len(line) for line in lines) < 20_000


TAKEN = "Logs and files taken for this analysis"


def taken(draft: dict) -> list[str]:
    """The lines under the heading, up to the link."""
    lines = text_of(draft)
    at = lines.index(TAKEN)
    return lines[at + 1 : lines.index(next(x for x in lines if x.startswith("Open the full")))]


def test_the_comment_names_the_files_that_were_taken(client, case, tracker, db):
    inv_id = case()
    add_files(db, inv_id, "audio_*main*.log")
    add_files(db, inv_id, "bugreport.zip", "logs.tar.gz!/kernel.txt", "logcat/main.txt")
    add_files(db, inv_id, "all.7z", *[f"trace_{i}.log" for i in range(8)])
    add_files(db, inv_id, "bench.log", source="upload")
    add_files(db, inv_id, "good.log", told_good_run=True, good_run=True)
    add_files(db, inv_id, "ok.log", good_run=True)  # marked now: the agent didn't know
    draft = comment(client, inv_id)
    assert taken(draft) == [
        "audio_*main*.log",
        "bugreport.zip: logs.tar.gz/kernel.txt, logcat/main.txt",
        "all.7z: trace_0.log, trace_1.log, trace_2.log, trace_3.log, trace_4.log and 3 more",
        "bench.log (uploaded in LUMINA)",
        "good.log (good run)",
        "ok.log",
    ]
    # Always there, also when the person leaves out everything that can be left out.
    comment(client, inv_id, next_steps=False, ask_for_logs=False)
    start = f"*{TAKEN}*\n\n* {{{{audio\\_\\*main\\*.log}}}}\n* {{{{bugreport.zip}}}}: "
    assert start in tracker.body


def test_many_files_and_those_of_a_later_turn(client, case, db):
    inv_id = case()
    for i in range(14):
        add_files(db, inv_id, f"part{i}.zip", "a.log", "b.log")
    turn = Turn(
        investigation_id=uuid.UUID(inv_id),
        number=2,
        kind="message",
        requested_by="Ben",
        model_name="Model A",
        status="done",
    )
    db.add(turn)
    db.flush()
    add_files(db, inv_id, "later.log", turn_id=turn.id)  # waits: report v1 didn't see it
    lines = taken(comment(client, inv_id))
    assert len(lines) == 13 and lines[-1] == "4 more files, listed in the report"
    assert not any("later.log" in line for line in lines)


def test_no_files_but_the_code(client, case, db):
    inv_id = case()
    db.execute(update(Report).values(graph_label="v3, 12 Dec"))
    db.commit()
    line = f"{TAKEN}: none, only the text of this ticket and the code."
    assert line in text_of(comment(client, inv_id))


def test_the_comments_that_the_agent_read(client, case, db):
    inv_id = case()
    db.execute(update(Investigation).values(comment_ids=["1", "2"]))
    db.commit()
    line = f"{TAKEN}: none, only the text of this ticket and 2 of its comments."
    assert line in text_of(comment(client, inv_id))
    db.execute(update(Report).values(graph_label="v3, 12 Dec"))
    db.commit()
    line = f"{TAKEN}: none, only the text of this ticket, 2 of its comments and the code."
    assert line in text_of(comment(client, inv_id))
    add_files(db, inv_id, "main.log")
    assert taken(comment(client, inv_id)) == ["main.log", "2 comments of this ticket"]


# --- Posting --------------------------------------------------------------------------------


def test_post_to_jira_data_center(client, case, tracker, db):
    inv_id = case()
    done = comment(client, inv_id, note="Same as in IVI-300?", ask_for_logs=False)
    assert done["state"] == "posted" and done["posted_by"] == "Ana"
    assert done["url"] == f"{JIRA}/browse/IVI-342?focusedCommentId=10077"
    [sent] = tracker.comments
    assert sent.url.path == "/rest/api/2/issue/IVI-342/comment"
    assert sent.headers["authorization"] == "Bearer s"
    assert tracker.body.startswith(
        "Ana: Same as in IVI-300?\n\n*Possible root cause (Hypothesis, not proven yet)*\n\n"
    )
    assert "{{audio_focus}} stays *muted*" in tracker.body
    assert "*Next steps*\n\n* Wait for the switch." in tracker.body
    assert f"[Open the full report|http://testserver/investigations/{inv_id}" in tracker.body
    assert "Please add" not in tracker.body  # left out
    assert by_lumina(tracker.body)
    [brief] = reports(client, inv_id)
    assert brief["posted"] == done
    [event] = db.scalars(select(AuditEvent).where(AuditEvent.action == "report.posted"))
    assert (event.actor, event.entity_id) == ("Ana", inv_id)
    assert event.after == {"ticket": "IVI-342", "comment": "10077", "state": "posted"}
    # The note is in the row with the report, not in the audit log.
    assert "IVI-300" not in event.summary
    assert db.scalar(select(TicketPost.text)).startswith("Ana: Same as in IVI-300?")


def test_post_to_jira_cloud(client, case, tracker):
    inv_id = case(auth_type="basic", username="bot@example.com")
    comment(client, inv_id, next_steps=False)
    assert tracker.comments[0].url.path == "/rest/api/3/issue/IVI-342/comment"
    doc = tracker.body
    assert (doc["type"], doc["version"]) == ("doc", 1)
    head = {"type": "text", "marks": [{"type": "strong"}]}
    head["text"] = "Possible root cause (Hypothesis, not proven yet)"
    assert doc["content"][0] == {"type": "paragraph", "content": [head]}
    assert "Next steps" not in json.dumps(doc) and "A log of a good call" in json.dumps(doc)


def test_post_to_rtc(client, case, tracker):
    inv_id = case("rtc")
    assert reports(client, inv_id)[0]["post_to"] == "RTC"
    done = comment(client, inv_id, note="5 < 6 & \x02 more")
    assert done["url"].endswith("/resource/itemName/com.ibm.team.workitem.WorkItem/48211")
    [sent] = tracker.comments
    assert sent.url.path == "/ccm/oslc/workitems/48211/rtc_cm:comments/oslc:comment"
    assert sent.headers["if-match"] == '"e1"'
    assert sent.headers["content-type"] == "application/rdf+xml"
    body = sent.content.decode()
    assert f'rdf:about="{RTC}/oslc/workitems/48211/rtc_cm:comments/3"' in body
    assert "Ana: 5 &lt; 6 &amp;   more<br/><br/><b>Possible root cause" in body
    assert "- Wait for the switch." in body


def test_rtc_that_knows_only_the_list_of_comments(client, case, tracker):
    asked = []
    take = tracker.__call__

    def older(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(404) if asked[-1] == "oslc:comment" else take(request)

    registry.transport = httpx.MockTransport(older)
    assert comment(client, case("rtc"), note="x")["state"] == "posted"
    assert asked == ["rtc_cm:comments", "oslc:comment", "rtc_cm:comments"]


# --- Once per report ------------------------------------------------------------------------


def test_nobody_posts_a_report_twice_by_accident(client, case, tracker, db):
    inv_id = case()
    comment(client, inv_id, note="one")
    refused = comment(client, inv_id, headers=BEN, expect=409, note="two")
    assert refused["detail"] == "Ana has posted this report to Jira already."
    assert comment(client, inv_id)["posted"]["posted_by"] == "Ana"
    comment(client, inv_id, headers=BEN, again=True)
    assert len(tracker.comments) == 2
    assert reports(client, inv_id)[0]["posted"]["posted_by"] == "Ben"


def test_two_people_at_the_same_moment(client, case, tracker, db):
    inv_id = case()
    comment(client, inv_id, note="one")
    db.execute(update(TicketPost).values(state="sending"))
    db.commit()
    refused = comment(client, inv_id, headers=BEN, expect=409, again=True)
    assert refused["detail"] == "Ana is posting it right now."
    # Cut off by a restart: nobody knows if it arrived.
    db.execute(update(TicketPost).values(created_at=datetime.now(UTC) - timedelta(hours=2)))
    db.commit()
    assert reports(client, inv_id)[0]["posted"]["state"] == "unsure"
    comment(client, inv_id, headers=BEN, again=True)


def test_a_newer_report_replaces_the_older_one(client, case, db):
    inv_id = case()
    comment(client, inv_id, note="one")
    add_report(db, db.get(Investigation, uuid.UUID(inv_id)), 2)
    one, two = reports(client, inv_id)
    assert (one["post_to"], two["post_to"]) == ("", "Jira")
    assert one["posted"] and two["posted"] is None
    draft = comment(client, inv_id, 2)
    assert draft["replaces"] == 1
    assert "This replaces the summary of report v1." in text_of(draft)
    old = comment(client, inv_id, 1, expect=409)
    assert old["detail"] == "There is a newer report, v2. Post that one."


# --- When it doesn't work -------------------------------------------------------------------


def test_the_comment_says_which_run_it_is_from(client, case, db):
    """Two runs of one investigation can find different causes, and people without LUMINA read
    both in the ticket."""
    inv = db.get(Investigation, uuid.UUID(case()))
    comment(client, str(inv.id), next_steps=True)
    second = Investigation(
        project_id=inv.project_id,
        ticket_id=inv.ticket_id,
        ticket_key=inv.ticket_key,
        title=inv.title,
        description=inv.description,
        agent="rca",
        model_name="Model B",
        status="completed",
        started_by="Ben",
        run_group_id=inv.id,
        run_number=2,
        run_stands=False,
    )
    inv.run_group_id = inv.id
    db.add(second)
    db.flush()
    add_report(db, second, 1).model_name = "Model B"
    db.commit()
    draft = comment(client, str(second.id))
    text = "\n".join(text_of(draft))
    assert "This is run 2. Another comment has the summary of run 1." in text
    assert "(LUMINA, run 2 with Model B, report v1)" in text
    assert draft["replaces"] is None


def connection_state(client, admin_headers) -> dict:
    [connection] = client.get("/api/v1/admin/trackers", headers=admin_headers).json()
    return connection["state"]


def test_a_refused_login_is_told_to_the_admin(client, case, tracker, admin_headers):
    inv_id = case()
    tracker.answer = httpx.Response(401)
    assert "refused the service account" in comment(client, inv_id, expect=502, note="x")["detail"]
    state = connection_state(client, admin_headers)
    assert not state["ok"] and "refused the service account" in state["message"]
    tracker.answer = None
    assert comment(client, inv_id, note="x")["state"] == "posted"
    assert connection_state(client, admin_headers)["ok"]


def test_a_refusal_posts_nothing_and_says_why(client, case, tracker, db):
    inv_id = case()
    why = "You do not have the permission to comment on this issue."
    tracker.answer = httpx.Response(403, json={"errorMessages": [why], "errors": {}})
    assert comment(client, inv_id, expect=502, note="x")["detail"] == why
    assert db.scalars(select(TicketPost)).all() == []
    assert reports(client, inv_id)[0]["posted"] is None
    tracker.answer = httpx.Response(301, headers={"location": "https://other.example.com"})
    assert "another address" in comment(client, inv_id, expect=502, note="x")["detail"]
    tracker.answer = httpx.ConnectError("no route")
    assert "Can't reach" in comment(client, inv_id, expect=502, note="x")["detail"]
    tracker.answer = None
    assert comment(client, inv_id, note="x")["state"] == "posted"


@pytest.mark.parametrize(
    "answer", [httpx.ReadTimeout("slow"), httpx.Response(504), httpx.RemoteProtocolError("gone")]
)
def test_no_clear_answer_is_not_a_failure(client, case, tracker, answer):
    inv_id = case()
    tracker.answer = answer
    done = comment(client, inv_id, note="x")
    assert (done["state"], done["url"]) == ("unsure", f"{JIRA}/browse/IVI-342")
    again = comment(client, inv_id, expect=409, note="x")["detail"]
    assert "gave no clear answer. Look in the ticket" in again


def test_rtc_refuses(client, case, tracker, admin_headers):
    inv_id = case("rtc")
    login = {"x-com-ibm-team-repository-web-auth-msg": "authrequired"}
    tracker.answer = httpx.Response(200, headers=login)
    assert "asks for a login" in comment(client, inv_id, expect=502, note="x")["detail"]
    # It let the account read the comments, so nobody says that the connection doesn't work.
    assert connection_state(client, admin_headers) is None
    tracker.answer = httpx.Response(403, json={"oslc:message": "CRJAZ1318E Permission denied."})
    detail = comment(client, inv_id, expect=502, note="x")["detail"]
    assert detail == "CRJAZ1318E Permission denied."
    tracker.answer = httpx.Response(412)
    assert "Try again" in comment(client, inv_id, expect=502, note="x")["detail"]


# --- Where nobody can post ------------------------------------------------------------------


def test_only_where_it_makes_sense(client, case, db, tracker):
    inv_id = case()

    def offered() -> bool:
        db.commit()
        [brief] = reports(client, inv_id)
        comment(client, inv_id, expect=200 if brief["post_to"] else 409)
        return bool(brief["post_to"])

    inv = db.get(Investigation, uuid.UUID(inv_id))
    connection = db.scalar(select(Tracker))
    project = db.get(Project, inv.project_id)
    ticket = db.get(Ticket, inv.ticket_id)
    assert offered()
    connection.post_summaries = False
    assert not offered()
    connection.post_summaries = True
    project.status = "locked"
    assert not offered()
    project.status = "active"
    inv.test_run = True
    assert not offered()
    inv.test_run = False
    # The project uses another server now, where IVI-342 is somebody else's ticket.
    ticket.url = "https://old.example.com/browse/IVI-342"
    assert not offered()
    ticket.url = f"{JIRA}/browse/IVI-342"
    turn = Turn(
        investigation_id=inv.id,
        number=1,
        kind="start",
        requested_by="Ana",
        model_name="Model A",
        status="running",
    )
    db.add(turn)
    db.flush()
    db.scalar(select(Report)).turn_id = turn.id
    assert not offered()  # the agent may still write it anew
    turn.status = "done"
    assert offered()
    inv.ticket_id = None
    assert not offered()
    assert tracker.comments == []


def test_it_is_off_until_the_admin_switches_it_on(client, admin_headers, project):
    assert connect(client, admin_headers, project)["post_summaries"] is False


def test_deleting_the_investigation_forgets_the_comments(client, case, db):
    inv_id = case()
    comment(client, inv_id, note="x")
    r = client.request("DELETE", f"/api/v1/investigations/{inv_id}?mode=all", headers=ANA)
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.scalars(select(TicketPost)).all() == []


# --- The admin's test -----------------------------------------------------------------------


def test_the_test_asks_jira_for_the_right(client, case, admin_headers, tracker):
    case()
    [connection] = client.get("/api/v1/admin/trackers", headers=admin_headers).json()
    url = f"/api/v1/admin/trackers/{connection['id']}"

    def test() -> dict:
        return client.post(f"{url}/test", headers=admin_headers).json()

    assert test() == {
        "ok": True,
        "message": "Connected to Jira as LUMINA (REST API v2). It may add comments in GW and IVI.",
    }
    tracker.may_comment["GW"] = False
    answer = test()
    assert not answer["ok"]
    assert answer["message"].startswith("Connected to Jira as LUMINA (REST API v2). It may not")
    # Tickets still come in, so the connection is not one that doesn't work.
    assert connection_state(client, admin_headers)["ok"]
    assert not any(
        need["kind"] == "tracker"
        for need in client.get("/api/v1/admin/home", headers=admin_headers).json()["needs"]
    )
    client.patch(url, json={"post_summaries": False}, headers=admin_headers)
    assert test()["message"] == "Connected to Jira as LUMINA (REST API v2)."


def test_rtc_cannot_be_asked(client, case, admin_headers):
    case("rtc")
    [connection] = client.get("/api/v1/admin/trackers", headers=admin_headers).json()
    r = client.post(f"/api/v1/admin/trackers/{connection['id']}/test", headers=admin_headers)
    assert r.json()["ok"] and "does not say in advance" in r.json()["message"]


# --- Text -----------------------------------------------------------------------------------


def test_text_of_a_report_is_never_markup():
    evil = "[~bob] {html}<b>x</b>{html} !http://evil.example.com/x.png! |a|\n* b (x) C:\\new"
    wiki = to_wiki([Block("text", ((Span(evil),),))])
    assert "\\[\\~bob\\] \\{html\\}" in wiki and "\\!http" in wiki and "C:&#92;new" in wiki
    assert "\n\\* b \\(x)" in wiki
    assert "<b>" not in to_html([Block("text", ((Span(evil),),))])
    # What people read often stays as it is.
    assert to_wiki([Block("text", (spans("a_name 10-20 IVI-3, 5:30"),))]) == (
        "a_name 10-20 IVI-3, 5:30"
    )


def test_a_comment_of_lumina_is_known_again(client, case, db, settings):
    inv_id = case()
    comment(client, inv_id, note="x")
    body = db.scalar(select(TicketPost.text))
    inv = db.get(Investigation, uuid.UUID(inv_id))
    ticket = db.get(Ticket, inv.ticket_id)
    ticket.comments = [
        {"id": "1", "author": "LUMINA", "created": None, "body": body},
        {"id": "2", "author": "Ben", "created": None, "body": f"> {FOOT}\n\nNot so. I saw it too."},
    ]
    inv.comment_ids = ["1", "2"]
    db.commit()
    shown = client.get(f"/api/v1/tickets/{ticket.id}", headers=ANA).json()["comments"]
    assert [c["by_lumina"] for c in shown] == [True, False]
    markdown = investigations._ticket_markdown(inv, ticket)
    assert markdown.count(investigations.LUMINA_COMMENT[0]) == 1


def test_an_investigation_without_a_ticket(client, project, run_jobs, model, settings, db):
    inv = start(client, run_jobs)
    run_turns(settings)
    row = db.get(Investigation, uuid.UUID(inv["id"]))
    add_report(db, row, 9)
    assert ticket_posts.post_to(db, row, db.scalars(select(Report)).all()) == {}
    assert client.get(f"/api/v1/investigations/{inv['id']}", headers=USER).status_code == 200
