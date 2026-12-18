"""Jira, RTC and demo adapters, against fake servers (the real ones come with F-13)."""

import base64
import io
import json

import httpx
import pytest

from lumina.trackers.base import ConnectionConfig, TicketNotFound, TrackerError, parse_ref
from lumina.trackers.demo import DemoAdapter
from lumina.trackers.jira import JiraAdapter, adf_to_text
from lumina.trackers.rtc import RtcAdapter, html_to_text

JIRA = "https://jira.example.com"
RTC = "https://rtc.example.com/ccm"
ATTACHMENT_77 = "resource/itemName/com.ibm.team.workitem.Attachment/77"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("SUZ-4821", "SUZ-4821"),
        (" suz-4821 ", "SUZ-4821"),
        ("https://jira.example.com/browse/SUZ-4821?focusedCommentId=1", "SUZ-4821"),
        ("Bug SUZ-4821: upload stops", "SUZ-4821"),
    ],
)
def test_parse_jira_refs(text, expected):
    assert parse_ref(text, []) == expected


def test_parse_ref_checks_the_project_prefix():
    assert parse_ref("SUZ-1", ["SUZ"]) == "SUZ-1"
    with pytest.raises(TrackerError, match="not a ticket of this project"):
        parse_ref("INF-1", ["SUZ"])
    with pytest.raises(TrackerError):
        parse_ref("hello", [])


@pytest.mark.parametrize(
    "text",
    [
        "48211",
        "#48211",
        f"{RTC}/web/projects/X#action=com.ibm.team.workitem.viewWorkItem&id=48211",
        f"{RTC}/resource/itemName/com.ibm.team.workitem.WorkItem/48211",
    ],
)
def test_parse_rtc_refs(text):
    assert parse_ref(text, [], numeric=True) == "48211"


# --- Jira --------------------------------------------------------------------------------


def _adf(text: str) -> dict:
    return {
        "type": "doc",
        "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": text}]},
            {
                "type": "bulletList",
                "content": [
                    {
                        "type": "listItem",
                        "content": [
                            {"type": "paragraph", "content": [{"type": "text", "text": "one"}]}
                        ],
                    }
                ],
            },
        ],
    }


class FakeJira:
    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        auth = request.headers.get("authorization", "")
        if auth != "Basic " + base64.b64encode(b"bot@example.com:token").decode():
            return httpx.Response(401)
        path = request.url.path
        if path == "/rest/api/3/myself":
            return httpx.Response(200, json={"displayName": "LUMINA bot"})
        if path == "/rest/api/3/issue/SUZ-404":
            return httpx.Response(404, json={"errorMessages": ["Issue does not exist"]})
        if path == "/rest/api/3/issue/SUZ-1":
            assert "attachment" in request.url.params["fields"]
            return httpx.Response(
                200,
                json={
                    "key": "SUZ-1",
                    "fields": {
                        "summary": "Upload stops",
                        "description": _adf("After ignition"),
                        "status": {"name": "Open"},
                        "priority": {"name": "High"},
                        "components": [{"name": "Uplink"}, {"name": "TCU"}],
                        "reporter": {"displayName": "Reporter"},
                        "created": "2026-12-10T09:00:00.000+0100",
                        "attachment": [
                            {
                                "id": "10001",
                                "filename": "main.log",
                                "size": 11,
                                "mimeType": "text/plain",
                                "author": {"displayName": "Tester"},
                                "created": "2026-12-10T10:00:00.000+0100",
                                "content": f"{JIRA}/rest/api/3/attachment/content/10001",
                            }
                        ],
                        "comment": {
                            "comments": [{"id": "1", "body": _adf("first"), "author": {}}],
                            "total": 2,
                        },
                    },
                },
            )
        if path == "/rest/api/3/issue/SUZ-1/comment":
            assert request.url.params["startAt"] == "1"
            return httpx.Response(
                200,
                json={
                    "comments": [
                        {
                            "id": "2",
                            "body": _adf("second"),
                            "author": {"displayName": "Dev"},
                            "created": "2026-12-11T10:00:00.000Z",
                        }
                    ]
                },
            )
        if path == "/rest/api/3/attachment/content/10001":
            return httpx.Response(200, content=b"log content")
        return httpx.Response(500)


def _jira(handler, secret="token", **kw) -> JiraAdapter:
    config = ConnectionConfig(
        kind="jira", mode="live", base_url=JIRA, username="bot@example.com", secret=secret, **kw
    )
    return JiraAdapter(config, httpx.MockTransport(handler))


def test_jira_fetches_a_ticket_with_paged_comments():
    ticket = _jira(FakeJira()).fetch_ticket("SUZ-1")
    assert ticket.summary == "Upload stops"
    assert ticket.description.startswith("After ignition")
    assert "- one" in ticket.description
    assert (ticket.status, ticket.priority, ticket.component) == ("Open", "High", "Uplink, TCU")
    assert ticket.url == f"{JIRA}/browse/SUZ-1"
    assert ticket.created is not None and ticket.created.utcoffset().total_seconds() == 3600
    assert [c.body.split("\n")[0] for c in ticket.comments] == ["first", "second"]
    assert ticket.attachments[0].filename == "main.log" and ticket.attachments[0].size == 11


def test_jira_downloads_and_tests_the_connection():
    jira = _jira(FakeJira())
    ticket = jira.fetch_ticket("SUZ-1")
    out = io.BytesIO()
    seen = []
    assert jira.download(ticket.attachments[0], out, seen.append) == 11
    assert out.getvalue() == b"log content" and seen[-1] == 11
    assert jira.test_connection() == "Connected to Jira as LUMINA bot (REST API v3)."


def test_jira_errors_are_plain_words():
    with pytest.raises(TicketNotFound, match="doesn't exist"):
        _jira(FakeJira()).fetch_ticket("SUZ-404")
    with pytest.raises(TrackerError, match="refused the service account"):
        _jira(FakeJira(), secret="wrong").fetch_ticket("SUZ-1")


def test_jira_data_center_uses_a_bearer_token_and_v2():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"name": "lumina"})

    jira = _jira(handler, auth_type="bearer", secret="pat")
    assert "v2" in jira.test_connection()
    assert seen[0].headers["authorization"] == "Bearer pat"
    assert seen[0].url.path == "/rest/api/2/myself"


def test_adf_to_text():
    node = {
        "type": "doc",
        "content": [
            {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "T"}]},
            {"type": "codeBlock", "content": [{"type": "text", "text": "x = 1"}]},
            {
                "type": "paragraph",
                "content": [
                    {"type": "mention", "attrs": {"text": "@Dev"}},
                    {"type": "text", "text": " see "},
                    {"type": "text", "text": "cfg", "marks": [{"type": "code"}]},
                ],
            },
        ],
    }
    text = adf_to_text(node)
    assert "## T" in text and "```\nx = 1\n```" in text and "@Dev see `cfg`" in text


# --- RTC ---------------------------------------------------------------------------------


class FakeRtc:
    def __init__(self) -> None:
        self.logged_in = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/ccm/rootservices":
            return httpx.Response(200, text="<rdf/>")
        if path == "/ccm/authenticated/j_security_check":
            form = dict(x.split("=") for x in request.content.decode().split("&"))
            if form == {"j_username": "bot", "j_password": "secret"}:
                self.logged_in = True
                return httpx.Response(200, headers={"set-cookie": "JSESSIONID=1; Path=/"})
            return httpx.Response(
                200, headers={"x-com-ibm-team-repository-web-auth-msg": "authfailed"}
            )
        if not self.logged_in:
            return httpx.Response(
                200, headers={"x-com-ibm-team-repository-web-auth-msg": "authrequired"}
            )
        if path == "/ccm/authenticated/identity":
            return httpx.Response(200, json={"userId": "bot"})
        if path == "/ccm/oslc/workitems/48211":
            assert request.headers["oslc-core-version"] == "2.0"
            return httpx.Response(
                200,
                json={
                    "dcterms:title": "Cluster clock drifts",
                    "dcterms:description": (
                        "<p>After <b>deep</b> sleep</p><ul><li>bench 3</li></ul>"
                    ),
                    "dcterms:created": "2026-12-01T08:00:00.000Z",
                    "dcterms:creator": {"foaf:name": "Reporter"},
                    "rtc_cm:state": {"dcterms:title": "New"},
                    "oslc_cmx:priority": {"dcterms:title": "High"},
                    "rtc_cm:filedAgainst": {"dcterms:title": "TimeSync"},
                    "rtc_cm:comments": [
                        {
                            "dcterms:identifier": "0",
                            "dcterms:description": "Seen&nbsp;twice",
                            "dcterms:creator": {"foaf:name": "Tester"},
                        }
                    ],
                    "rtc_cm:com.ibm.team.workitem.linktype.attachment.attachment": [
                        {
                            "rdf:resource": f"{RTC}/{ATTACHMENT_77}",
                            "oslc:label": "77: trace.log",
                        }
                    ],
                },
            )
        if path == f"/ccm/{ATTACHMENT_77}":
            return httpx.Response(200, content=b"rtc bytes")
        if path == "/ccm/oslc/workitems/1":
            return httpx.Response(404)
        return httpx.Response(500)


def _rtc(fake: FakeRtc, password: str = "secret") -> RtcAdapter:
    config = ConnectionConfig(
        kind="rtc",
        mode="live",
        base_url=RTC,
        auth_type="form",
        username="bot",
        secret=password,
    )
    return RtcAdapter(config, httpx.MockTransport(fake))


def test_rtc_form_login_and_work_item():
    rtc = _rtc(FakeRtc())
    item = rtc.fetch_ticket("48211")
    assert item.summary == "Cluster clock drifts"
    assert item.description == "After deep sleep\n\n- bench 3"
    assert (item.status, item.priority, item.component) == ("New", "High", "TimeSync")
    assert item.comments[0].body == "Seen\xa0twice" and item.comments[0].author == "Tester"
    att = item.attachments[0]
    assert (att.id, att.filename) == ("77", "trace.log")
    out = io.BytesIO()
    assert rtc.download(att, out, lambda n: None) == 9
    assert rtc.test_connection() == "Connected to RTC as bot."


def test_rtc_errors():
    with pytest.raises(TrackerError, match="refused the service account"):
        _rtc(FakeRtc(), password="wrong").fetch_ticket("48211")
    with pytest.raises(TicketNotFound):
        _rtc(FakeRtc()).fetch_ticket("1")


def test_html_to_text():
    assert html_to_text("a<br>b<p>c</p>&amp;") == "a\nbc\n&"


# --- Demo --------------------------------------------------------------------------------


def test_demo_tracker_is_stable_and_has_files():
    demo = DemoAdapter(ConnectionConfig(kind="jira", mode="demo"))
    one, two = demo.fetch_ticket("SUZ-4821"), demo.fetch_ticket("SUZ-4821")
    assert one.summary == two.summary
    assert len(one.comments) == 7
    names = [a.filename for a in one.attachments]
    assert any(n.endswith(".zip") for n in names) and "screenshot_dashboard.png" in names
    out = io.BytesIO()
    demo.download(one.attachments[1], out, lambda n: None)
    assert out.getvalue()[:2] == b"PK" and len(out.getvalue()) == one.attachments[1].size
    with pytest.raises(TicketNotFound):
        demo.fetch_ticket("SUZ-0")
    json.dumps([c.to_json() for c in one.comments])
