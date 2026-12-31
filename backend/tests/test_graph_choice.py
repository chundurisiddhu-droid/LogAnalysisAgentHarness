"""Several versions of a code graph live at the same time, and a person chooses one (docs/08,
F-57). Off until a LUMINA Admin switches it on, and then nothing is different."""

import httpx
import pytest
from agent_helpers import connect, graph_bytes, graph_data, run_turns, start, upload_graph
from conftest import USER
from langchain_core.messages import AIMessage
from sqlalchemy import select
from test_graphs import manager
from test_mcp import call as mcp_call
from test_mcp import call_error, make_key
from test_reports import fill_and_submit, sections
from test_trackers import RTC, FakeJira, FakeRtc, _jira, _rtc

from lumina.db import get_sessionmaker
from lumina.graphs import choice
from lumina.graphs import service as graphs
from lumina.harness import prompt
from lumina.models import AuditEvent, GraphVersion, Investigation, Ticket
from lumina.services import runs
from lumina.trackers.base import TrackerError, names_of
from lumina.trackers.demo import DemoAdapter

ADMIN = "/api/v1/admin/graph-choice"
GRAPHS = "/api/v1/projects/SUZ/graphs"
API = "/api/v1/investigations"


def turn(client, headers, on: bool):
    return client.put(ADMIN, json={"on": on}, headers=headers)


@pytest.fixture
def on(client, admin_headers, project) -> None:
    assert turn(client, admin_headers, True).json() == {"on": True, "projects": []}


@pytest.fixture
def add(client, run_jobs, admin_headers):
    """Uploads a graph, which goes live when its checks pass."""

    def make(software: str, date: str = "2026-12-12", **extra) -> dict:
        return upload_graph(
            client, run_jobs, admin_headers, software=software, code_date=date, **extra
        )

    return make


def live(client, headers, version: dict, **body):
    return client.post(f"{GRAPHS}/{version['id']}/live", json=body, headers=headers)


def out(client, headers, version: dict):
    return client.post(f"{GRAPHS}/{version['id']}/take-out", headers=headers)


def shown(client) -> tuple[int | None, list[int]]:
    """The default and what people can choose, by number."""
    p = client.get("/api/v1/projects/SUZ").json()
    assert client.get("/api/v1/projects").json()[0] == p
    return (p["graph"] or {}).get("number"), [g["number"] for g in p["graphs"]]


def fetch(client, ref: str) -> dict:
    r = client.post("/api/v1/projects/SUZ/tickets/fetch", json={"ref": ref}, headers=USER)
    assert r.status_code == 200, r.text
    return r.json()


def key_of(versions: list[str]) -> str:
    """A ticket for which the demo tracker names these versions."""
    return next(
        k
        for k in (f"SUZ-{i}" for i in range(1, 200))
        if DemoAdapter.fetch_versions(None, k) == versions
    )


# -- the switch --------------------------------------------------------------------------


def test_off_it_is_as_before(client, admin_headers, project, add, run_jobs, db) -> None:
    v1 = add("1.2.2")
    v2 = add("1.2.3")
    assert shown(client) == (v2["number"], [])
    page = client.get(GRAPHS, headers=admin_headers).json()
    assert [(v["status"], v["offered"]) for v in page["versions"]] == [
        ("live", False),
        ("retired", False),
    ]
    assert page["several"] is False
    # Nobody gets a choice, also not one who asks for it.
    body = {"project_key": "SUZ", "description": "x", "graph_version_id": v1["id"]}
    assert "can't be chosen" in client.post(API, json=body, headers=USER).json()["detail"]
    assert out(client, admin_headers, v1).status_code == 409
    assert live(client, admin_headers, v1, default=False).status_code == 409
    inv = start(client, run_jobs)
    assert (inv["graph"]["number"], inv["logs_versions"], inv["other_software"]) == (2, [], "")
    assert db.scalar(select(Investigation.logs_versions)) is None
    assert client.get(f"{API}/{inv['id']}/runs/plan").json()["graphs"] == []


def test_off_the_tracker_is_not_asked(client, admin_headers, project, monkeypatch, db) -> None:
    connect(client, admin_headers, project)
    asked = []
    monkeypatch.setattr(
        DemoAdapter, "fetch_versions", lambda self, key: asked.append(key) or ["1.2.2"]
    )
    ticket = fetch(client, "SUZ-7")
    assert (ticket["versions"], ticket["graph_version_id"], asked) == ([], None, [])
    assert db.scalar(select(Ticket.versions)) is None
    # Switched on, the ticket that LUMINA has already is asked for its version once.
    turn(client, admin_headers, True)
    assert fetch(client, "SUZ-7")["versions"] == ["1.2.2"]
    assert fetch(client, "SUZ-7")["versions"] == ["1.2.2"]
    assert asked == ["SUZ-7"]
    turn(client, admin_headers, False)
    assert fetch(client, "SUZ-7")["versions"] == []


def test_only_the_lumina_admin_has_the_switch(client, admin_headers, project, db) -> None:
    gm = manager(client, admin_headers, project)
    for headers in (USER, gm):
        assert client.get(ADMIN, headers=headers).status_code in (401, 403)
        assert turn(client, headers, True).status_code in (401, 403)
    assert client.get(ADMIN, headers=admin_headers).json()["on"] is False
    for state in (True, True, False):
        assert turn(client, admin_headers, state).json()["on"] is state
    actions = db.scalars(
        select(AuditEvent.action).where(AuditEvent.action.like("graph_choice%"))
    ).all()
    assert sorted(actions) == ["graph_choice.off", "graph_choice.on"]


# -- which versions people can choose ----------------------------------------------------


def test_versions_join_replace_and_leave(client, admin_headers, on, project, add, db) -> None:
    gm = manager(client, admin_headers, project)
    v1 = add("1.2.2", "2026-11-01")
    assert shown(client) == (1, [])  # one: nothing to choose
    v2 = add("1.2.3", "2026-12-01")
    assert shown(client) == (2, [2, 1])  # a new software version becomes the default
    admin = client.get(ADMIN, headers=admin_headers).json()
    assert [p["key"] for p in admin["projects"]] == ["SUZ"]
    assert admin["projects"][0]["default"] == v2["id"]
    assert [v["software_version"] for v in admin["projects"][0]["versions"]] == ["1.2.3", "1.2.2"]

    # A newer graph takes the place of the one of its software, and keeps its role.
    v3 = add("1.2.2", "2026-12-20")
    assert shown(client) == (2, [3, 2])
    v4 = add(" 1.2.3 ", "2026-12-24")
    assert shown(client) == (4, [4, 3])
    # A Graph Manager brings the older graph back, and it is only offered.
    r = live(client, gm, v1)
    assert (r.json()["status"], r.json()["offered"], r.json()["live_by"]) == (
        "retired",
        True,
        "Gustav",
    )
    assert shown(client) == (4, [4, 1])
    # Make it the default, and a new software version that shouldn't be.
    assert live(client, gm, v1, default=True).json()["status"] == "live"
    assert shown(client) == (1, [4, 1])
    v5 = add("1.3.0", "2026-12-28", make_live=False)
    assert shown(client) == (1, [4, 1])
    assert live(client, gm, v5, default=False).json()["offered"] is True
    assert shown(client) == (1, [5, 4, 1])

    # The default stays, the others can be taken out.
    assert out(client, gm, v1).status_code == 409
    assert out(client, gm, v5).json()["offered"] is False
    assert out(client, gm, v5).status_code == 200  # twice is no harm
    assert out(client, USER, v4).status_code == 401
    assert shown(client) == (1, [4, 1])
    # Only what nobody can choose is deleted.
    for version, status in ((v1, 409), (v4, 409), (v5, 200), (v3, 200), (v2, 200)):
        r = client.delete(f"{GRAPHS}/{version['id']}", headers=admin_headers)
        assert r.status_code == status, r.text
    audit = db.scalars(select(AuditEvent.summary).where(AuditEvent.action == "graph.live")).all()
    assert "Graph v3 of SUZ is live for 1.2.2, in place of v1" in audit
    assert "Graph v4 of SUZ is live for 1.2.3, in place of v2, and the default" in audit
    assert db.scalar(select(AuditEvent.summary).where(AuditEvent.action == "graph.taken_out"))


def test_switched_off_and_on_again(client, admin_headers, on, project, add) -> None:
    v1, v2 = add("1.2.2", "2026-11-01"), add("1.2.3", "2026-12-01")
    turn(client, admin_headers, False)
    assert shown(client) == (2, [])
    add("1.2.2", "2026-12-20")  # takes the place of all, as before
    assert shown(client) == (3, [])
    turn(client, admin_headers, True)
    # v1 stands for the same software as v3, and v2 was retired while there was no choice.
    assert shown(client) == (3, [])
    live(client, admin_headers, v2)
    turn(client, admin_headers, False)
    turn(client, admin_headers, True)
    assert shown(client) == (3, [3, 2])
    assert live(client, admin_headers, v1).json()["status"] == "live"
    assert shown(client) == (1, [2, 1])


def test_a_new_graph_is_compared_with_its_own_software(client, on, project, add) -> None:
    few = graph_data()
    few["nodes"] = [n for n in few["nodes"] if n.get("type") != "log" or "TAG" in n["id"]]
    few["links"] = [
        e for e in few["links"] if "TAG" in e["target"] or e["relation"] != "PRINTS_LOG"
    ]
    v1 = add("1.2.2")
    assert add("1.2.3")["diff"]["compared_to"] == 1
    v3 = add("1.2.2", data=graph_bytes(few))
    assert v3["diff"]["compared_to"] == v1["number"] and v3["result"] == "warn"
    assert shown(client) == (2, [2, 1])  # the warning waits for a person


def test_who_has_read_the_checks_is_not_asked_again(client, admin_headers, on, add) -> None:
    few = graph_data()
    few["nodes"] = [n for n in few["nodes"] if n.get("type") != "log" or "TAG" in n["id"]]
    few["links"] = [
        e for e in few["links"] if "TAG" in e["target"] or e["relation"] != "PRINTS_LOG"
    ]
    add("1.2.2")
    v2 = add("1.2.3", data=graph_bytes(few))
    assert live(client, admin_headers, v2).status_code == 409
    r = live(client, admin_headers, v2, confirm_warnings=True, default=False)
    assert r.status_code == 200 and shown(client) == (1, [2, 1])
    assert live(client, admin_headers, v2, default=True).status_code == 200
    assert shown(client) == (2, [2, 1])


def test_software_of_before_does_not_become_the_default(
    client, admin_headers, project, add
) -> None:
    """A graph from the branch of an older release, soon after the choice is switched on."""
    add("1.2.2", "2026-11-01")
    v2 = add("1.2.3", "2026-12-01")
    turn(client, admin_headers, True)
    add("1.2.2", "2026-12-20")
    assert shown(client) == (2, [3, 2])
    # The same after someone took it out, and when they bring it back.
    add("1.3.0", "2026-12-22")
    out(client, admin_headers, v2)
    assert live(client, admin_headers, v2).json()["offered"] is True
    assert shown(client) == (4, [4, 3, 2])


def test_graphs_without_a_software_version_are_one(client, admin_headers, on, project, add) -> None:
    add("1.2.2", "2026-11-01")
    for number, date in ((2, "2026-12-01"), (3, "2026-12-05")):
        version = add("-", date, make_live=False)
        with get_sessionmaker()() as db:
            db.get(GraphVersion, version["id"]).software_version = ""
            db.commit()
        assert live(client, admin_headers, version).json()["status"] == "live"
        assert shown(client) == (number, [number, 1])


@pytest.mark.parametrize(
    ("names", "found"),
    [
        (["1.2.2"], "1.2.2"),
        (["1.2.1", "1.2.3"], "1.2.3"),
        (["IVI 1.2.2"], "1.2.2"),
        (["v1.2.3"], "1.2.3"),
        (["1.2"], None),
        (["1.2.21"], None),
        (["Radio 7"], None),  # two graphs of a 7
        (["cluster  7"], "Cluster 7"),
        (["main"], None),
        ([], None),
        ([""], None),
    ],
)
def test_the_version_of_a_ticket_is_found(names, found) -> None:
    versions = [
        GraphVersion(software_version=s) for s in ("1.2.3", "1.2.2", "Cluster 7", "TCU_7", "")
    ]
    hit = choice.find(names, versions)
    assert (hit.software_version if hit else None) == found


# -- investigations ----------------------------------------------------------------------


@pytest.fixture
def two(client, admin_headers, on, project, add) -> dict[str, dict]:
    connect(client, admin_headers, project)
    return {"1.2.2": add("1.2.2", "2026-11-01"), "1.2.3": add("1.2.3", "2026-12-01")}


@pytest.mark.parametrize(
    ("in_ticket", "chosen", "number", "logs", "other"),
    [
        (["1.2.2"], None, 1, ["1.2.2"], ""),  # LUMINA takes the one in the ticket
        (["1.2.2"], "1.2.2", 1, ["1.2.2"], ""),
        (["1.2.2"], "1.2.3", 2, ["1.2.2"], "1.2.2"),  # a person wanted another one
        (["1.2.1"], None, 2, ["1.2.1"], "1.2.1"),  # no graph of it: the default
        ([], None, 2, ["1.2.3"], ""),
        ([], "1.2.2", 1, ["1.2.2"], ""),
    ],
)
def test_an_investigation_gets_its_version(
    client, run_jobs, settings, two, model, in_ticket, chosen, number, logs, other
) -> None:
    key = key_of(in_ticket)
    ticket = fetch(client, key)
    assert ticket["versions"] == in_ticket
    fits = two.get(in_ticket[0]) if in_ticket else None
    assert ticket["graph_version_id"] == (fits["id"] if fits else None)
    inv = start(
        client,
        run_jobs,
        ticket_id=ticket["id"],
        graph_version_id=two[chosen]["id"] if chosen else None,
    )
    assert (inv["graph"]["number"], inv["logs_versions"]) == (number, logs)
    assert inv["other_software"] == other
    folder = next((settings.home / "data").glob(f"**/{inv['id']}"))
    said = "\n".join(p.read_text() for p in folder.rglob("ticket.md"))
    assert (
        (f"- Software version: {in_ticket[0]}\n" in said)
        if in_ticket
        else ("Software version" not in said)
    )
    # The agent hears about it only when the logs are from another version than the code.
    model.script = [AIMessage(content="Done.")]
    run_turns(settings)
    system = str(model.seen[0][0].content)
    assert ("# The code is of another software version" in system) is bool(other)
    if other:
        assert f"The bug was seen in software {other}, but the code graph is of 1.2.3." in system


def test_a_version_that_was_taken_out(client, admin_headers, run_jobs, two, db, settings) -> None:
    old = two["1.2.2"]
    inv = start(client, run_jobs, graph_version_id=old["id"])
    out(client, admin_headers, old)
    body = {"project_key": "SUZ", "description": "x", "graph_version_id": old["id"]}
    r = client.post(API, json=body, headers=USER)
    assert r.status_code == 409 and r.json()["detail"] == choice.TAKEN_OUT
    # What has it, keeps it, and can run again with it.
    assert client.get(f"{API}/{inv['id']}").json()["graph"]["number"] == 1
    plan = client.get(f"{API}/{inv['id']}/runs/plan").json()
    assert [g["number"] for g in plan["graphs"]] == [2, 1]
    # Deleted, the investigation goes on with the graph of the same software, if there is one.
    newer = upload_graph(client, run_jobs, admin_headers, software="1.2.2")
    assert client.delete(f"{GRAPHS}/{old['id']}", headers=admin_headers).status_code == 200
    version, note = graphs.for_turn(db, settings, db.get(Investigation, inv["id"]))
    assert version.number == newer["number"] == 3 and note.startswith("Graph v1 was deleted")
    assert shown(client) == (2, [3, 2])


def test_run_again_with_another_version(client, run_jobs, settings, two, model) -> None:
    ticket = fetch(client, key_of(["1.2.2"]))
    inv = start(client, run_jobs, ticket_id=ticket["id"])
    model.script = [AIMessage(content="Done.")]
    run_turns(settings)
    plan = client.get(f"{API}/{inv['id']}/runs/plan").json()
    assert [(g["number"], g["software_version"]) for g in plan["graphs"]] == [
        (2, "1.2.3"),
        (1, "1.2.2"),
    ]

    def again(**body) -> dict:
        r = client.post(f"{API}/{inv['id']}/runs", json=body, headers=USER)
        assert r.status_code == 201, r.text
        run_jobs()
        model.script = [AIMessage(content="Done.")]
        run_turns(settings)
        return client.get(f"{API}/{r.json()['id']}").json()

    same = again()
    assert (same["graph"]["number"], same["logs_versions"]) == (1, ["1.2.2"])
    assert [r["software"] for r in same["runs"]] == ["", ""]
    other = again(graph_version_id=two["1.2.3"]["id"])
    assert (other["graph"]["number"], other["other_software"]) == (2, "1.2.2")
    assert [r["software"] for r in other["runs"]] == ["1.2.2", "1.2.2", "1.2.3"]


def test_an_older_investigation_runs_again(
    client, admin_headers, project, add, run_jobs, settings, model, db
) -> None:
    """It started before there was a choice, so LUMINA didn't write down where its logs are from."""
    add("1.2.2", "2026-11-01")
    inv = start(client, run_jobs)
    model.script = [AIMessage(content="Done.")]
    run_turns(settings)
    turn(client, admin_headers, True)
    v2 = add("1.2.3", "2026-12-01")
    row = db.get(Investigation, inv["id"])
    assert [v.number for v in runs.plan(db, row).graphs] == [2, 1]
    r = client.post(
        f"{API}/{inv['id']}/runs", json={"graph_version_id": v2["id"]}, headers=USER
    ).json()
    run_jobs()
    new = client.get(f"{API}/{r['id']}").json()
    assert (new["graph"]["number"], new["logs_versions"]) == (2, ["1.2.2"])
    assert new["other_software"] == "1.2.2"


def test_the_report_names_both_versions(client, run_jobs, settings, two, model) -> None:
    ticket = fetch(client, key_of(["1.2.2"]))
    labels = []
    for chosen in ("1.2.2", "1.2.3"):
        inv = start(
            client,
            run_jobs,
            ticket_id=ticket["id"],
            graph_version_id=two[chosen]["id"],
            agent="rca",
        )
        model.script = fill_and_submit(sections())
        run_turns(settings)
        labels.append(client.get(f"{API}/{inv['id']}/reports/1").json()["graph_label"])
        page = client.get(f"{API}/{inv['id']}/reports/1/html", headers=USER).text
        assert labels[-1] in page
    assert "software 1.2.2 · commit" in labels[0] and "seen in" not in labels[0]
    assert "software 1.2.3" in labels[1]
    assert labels[1].endswith(" (the problem was seen in software 1.2.2)")


# -- the ticket --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "names"),
    [
        (None, []),
        ([], []),
        ([{"name": "1.2.2"}, {"name": "1.2.3"}, {"name": "1.2.2"}], ["1.2.2", "1.2.3"]),
        ({"value": "IVI 1.2.2"}, ["IVI 1.2.2"]),
        (" 1.2.2\n", ["1.2.2"]),
        (12.4, ["12.4"]),
        ([True, {"id": "7"}, ""], []),
    ],
)
def test_names_in_a_field(value, names) -> None:
    assert names_of(value) == names


def test_jira_names_the_version() -> None:
    class Versions(FakeJira):
        fields: dict = {"versions": [{"id": "1", "name": "1.2.2"}]}

        def __call__(self, request: httpx.Request) -> httpx.Response:
            asked = request.url.params.get("fields", "")
            if "attachment" in asked or not asked:
                return super().__call__(request)
            return httpx.Response(200, json={"fields": {asked: self.fields.get(asked)}})

    fake = Versions()
    jira = _jira(fake)
    assert jira.fetch_versions("SUZ-1") == ["1.2.2"]
    fake.fields = {"versions": [], "customfield_10042": {"value": "IVI 1.2.3"}}
    assert jira.fetch_versions("SUZ-1") == []
    jira.config.extra["version_field"] = " customfield_10042 "
    assert jira.fetch_versions("SUZ-1") == ["IVI 1.2.3"]


def test_rtc_names_the_version() -> None:
    class Found(FakeRtc):
        asked = ""
        answer: dict = {}

        def __call__(self, request: httpx.Request) -> httpx.Response:
            self.asked = request.url.params.get("oslc.properties", "")
            if self.logged_in and self.asked and "title" not in self.asked.split("{")[0]:
                return httpx.Response(200, json=self.answer)
            return super().__call__(request)

    fake = Found()
    rtc = _rtc(fake)
    link = f"{RTC}/oslc/releases/_kT8x0"
    fake.answer = {"rtc_cm:foundIn": {"rdf:resource": link, "dcterms:title": "IVI &amp; 1.2.2"}}
    assert rtc.fetch_versions("48211") == ["IVI & 1.2.2"]
    assert fake.asked == "rtc_cm:foundIn{dcterms:title}"
    # Only an address, or nothing: no version, and no made-up name.
    fake.answer = {"rtc_cm:foundIn": {"rdf:resource": link}}
    assert rtc.fetch_versions("48211") == []
    fake.answer = {}
    assert rtc.fetch_versions("48211") == []
    rtc.config.extra["version_field"] = "rtc_cm:com.example.swversion"
    fake.answer = {"rtc_cm:com.example.swversion": "1.2.3"}
    assert rtc.fetch_versions("48211") == ["1.2.3"]


def test_a_ticket_comes_also_without_its_version(client, two, monkeypatch, caplog) -> None:
    def refuse(self, key: str) -> list[str]:
        raise TrackerError("Jira answered 400.")

    monkeypatch.setattr(DemoAdapter, "fetch_versions", refuse)
    assert fetch(client, "SUZ-7")["versions"] == []
    assert "The software version of SUZ-7 couldn't be read: Jira answered 400." in caplog.text


# -- what the agent and MCP get ------------------------------------------------------------


def test_the_prompt_says_which_code_it_is() -> None:
    label = "v2 · code date 2026-12-01 · software 1.2.3"
    text = prompt.system_prompt("flow", True, label, versions=("1.2.2", "1.2.3"))
    assert "The bug was seen in software 1.2.2, but the code graph is of 1.2.3." in text
    assert "rules nothing out for 1.2.2" in text and "{" + "logs}" not in text
    assert "another software version" not in prompt.system_prompt("flow", True, label)


def test_mcp_names_and_takes_a_version(client, admin_headers, run_jobs, two) -> None:
    key = make_key(client, admin_headers)["key"]
    listed = mcp_call(client, key, "list_projects")["projects"][0]
    assert [(v["software_version"], v["default"]) for v in listed["software_versions"]] == [
        ("1.2.3", True),
        ("1.2.2", False),
    ]
    ticket = key_of(["1.2.1"])
    assert mcp_call(client, key, "fetch_ticket", project="SUZ", ticket=ticket)[
        "software_versions"
    ] == ["1.2.1"]
    text = {"project": "SUZ", "description": "Upload stops.", "mode": "new"}
    said = call_error(client, key, "start_investigation", software_version="1.1", **text)
    assert "LUMINA has no code graph of '1.1'. It has: 1.2.3, 1.2.2." in said
    made = mcp_call(client, key, "start_investigation", software_version="1.2.2", **text)
    assert "software 1.2.2" in made["code_graph"] and "code_graph_note" not in made
    # The ticket's own files are loaded first, and then the same call starts it.
    assert "code_graph" not in mcp_call(client, key, "start_investigation", ticket=ticket, **text)
    run_jobs()
    made = mcp_call(client, key, "start_investigation", ticket=ticket, **text)
    assert "software 1.2.3" in made["code_graph"] and "1.2.1" in made["code_graph_note"]


def test_mcp_says_nothing_while_it_is_off(client, admin_headers, project, add) -> None:
    add("1.2.2")
    key = make_key(client, admin_headers)["key"]
    assert "software_versions" not in mcp_call(client, key, "list_projects")["projects"][0]
    made = mcp_call(
        client,
        key,
        "start_investigation",
        project="SUZ",
        description="Upload stops.",
        mode="new",
        software_version="9",
    )
    assert "code_graph" not in made


def test_one_graph_in_the_database_is_live(client, two) -> None:
    """An earlier release, and whatever asks for the live graph, sees one: the default."""
    with get_sessionmaker()() as db:
        rows = db.scalars(select(GraphVersion).order_by(GraphVersion.number)).all()
        assert [(v.status, v.offered) for v in rows] == [("retired", True), ("live", False)]
