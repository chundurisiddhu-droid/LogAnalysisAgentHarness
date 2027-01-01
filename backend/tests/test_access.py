"""Project access (F-56): with its switch on, people open only the projects they were given access
to, ask for others, and Project Admins answer. The first tests walk every route and every MCP tool:
one that shows a project to somebody without access fails here."""

import re
import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import skill_data
from agent_helpers import LOG, connect, graph_bytes, run_turns, upload_graph
from conftest import USER
from oidc_service import ADMIN, ASHA, AUTH, RAVI, SETTINGS
from sqlalchemy import func, select, update
from test_identity import OPEN
from test_mcp import call, call_error, rpc
from test_people import KEYS, PEOPLE, give, other, signed_in, someone  # noqa: F401

from lumina.api import investigations as investigations_api
from lumina.models import (
    AccessRequest,
    AuditEvent,
    Login,
    Person,
    PersonRole,
    Ticket,
    TicketAttachment,
)
from lumina.services import logins

API = "/api/v1"
SWITCH = f"{API}/admin/project-access"
TOM = {"sub": "u-3", "name": "Tom Brandt", "email": "tom@example.com"}
# What the project that nobody may see is called. No other text has these words.
SECRET = {"key": "ZEBRA", "name": "Quokka cockpit"}


@pytest.fixture
def switched(signed_in, admin, other):  # noqa: F811
    """Company sign-in and project access are on. Asha may open Other (TOY), and nothing else."""

    def on(person=ASHA, project=other):
        b = signed_in(person)
        assert admin.put(SWITCH, json={"on": True}).status_code == 200
        if project:
            assert give(admin, person["name"], "user", project).status_code == 200
        return b

    return on


def with_password(db, project, role: str) -> uuid.UUID:
    """Someone with an ID and a password from before company sign-in, and no company account."""
    pia = logins.new_person("Pia")
    login = Login(person=pia, login_id="pia", password_hash="-", must_change=True, created_by="Ana")
    db.add(login)
    db.flush()
    where = uuid.UUID(project["id"])
    db.add(PersonRole(person_id=pia.id, project_id=where, role=role, given_by="Ana"))
    db.commit()
    return pia.id


def ask(b, *keys: str, text: str = "") -> dict:
    r = b.post(f"{API}/access/requests", json={"projects": list(keys), "text": text})
    assert r.status_code == 200, r.text
    return r.json()


def page_of(b, key: str = "SUZ") -> dict:
    r = b.get(f"{API}/projects/{key}/people")
    assert r.status_code == 200, r.text
    return r.json()


def keys_of(b) -> list[str]:
    return [p["key"] for p in b.get(f"{API}/projects").json()]


# --- Nothing opens without access ----------------------------------------------------------------


@pytest.fixture
def full(client, admin_headers, run_jobs, settings, db) -> dict[str, str]:
    """A project that has one of everything, and the values for the places in the addresses."""
    m = client.post(
        f"{API}/admin/models",
        json={"name": "Demo", "deployment": "demo", "provider": "demo", "context_window": 200_000},
        headers=admin_headers,
    ).json()
    p = client.post(
        f"{API}/admin/projects",
        json={**SECRET, "tracker_type": "jira", "default_model_id": m["id"]},
        headers=admin_headers,
    ).json()
    key = SECRET["key"]
    connect(client, admin_headers, p)
    upload_graph(client, run_jobs, admin_headers, graph_bytes(), key=key)

    def post(path: str, **body) -> dict:
        r = client.post(f"{API}{path}", json=body, headers=USER)
        assert r.status_code < 300, r.text
        return r.json()

    ticket = post(f"/projects/{key}/tickets/fetch", ref=f"{key}-4821")
    attachment = ticket["attachments"][0]["id"]
    up = post("/uploads", project_key=key, filename="a.log", size=len(LOG))["id"]
    client.put(f"{API}/uploads/{up}?offset=0", content=LOG, headers=USER)
    post(f"/uploads/{up}/complete")
    run_jobs()
    inv = post(
        "/investigations",
        project_key=key,
        ticket_id=ticket["id"],
        description="It hangs.",
        files=[{"source": "upload", "id": up}],
    )["id"]
    run_jobs()
    run_turns(settings)
    asks = client.get(f"{API}/investigations/{inv}").json()["question"]
    post(f"/investigations/{inv}/questions/{asks['id']}/answer", answers=[], skipped=True)
    run_turns(settings)
    done = client.get(f"{API}/investigations/{inv}").json()
    assert done["report_version"] == 1, done["status_detail"]
    document = client.post(
        f"{API}/projects/{key}/documents?filename=SWAD.docx",
        content=skill_data.swad_bytes(),
        headers=USER,
    ).json()["id"]
    chat = post(f"/projects/{key}/skill-chats", text="Create a skill")["id"]
    run_jobs()
    graph = client.get(f"{API}/projects/{key}/graphs", headers=admin_headers).json()
    return {
        "key": key,
        "scope": key,
        "ticket_id": ticket["id"],
        "attachment_id": attachment,
        "upload_id": up,
        "investigation_id": inv,
        "version": "1",
        "number": "1",
        "version_id": graph["versions"][0]["id"],
        "document_id": document,
        "chat_id": chat,
        "name": "detection",
        "picture": "1",
        "question_id": asks["id"],
        "redirect_id": str(uuid.uuid4()),
        "request_id": str(uuid.uuid4()),
        "person_id": str(uuid.uuid4()),
        "key_id": str(uuid.uuid4()),
    }


def sample(schema: dict, refs: dict, values: dict[str, str]):
    """Something that fits a JSON schema: the smallest thing LUMINA takes."""
    while "$ref" in schema:
        schema = refs[schema["$ref"].rsplit("/", 1)[-1]]
    if "anyOf" in schema:
        return sample(schema["anyOf"][0], refs, values)
    if "enum" in schema:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]
    kind = schema.get("type")
    if kind == "object" or "properties" in schema:
        given = {"project_key": values["key"], **values}
        return {
            name: given.get(name) or sample(schema["properties"][name], refs, values)
            for name in schema.get("required", [])
        }
    if kind == "array":
        return [sample(schema["items"], refs, values)] * max(schema.get("minItems", 0), 1)
    if kind in ("integer", "number"):
        return max(schema.get("minimum", 1), 1)
    if kind == "boolean":
        return True
    formats = {"uuid": str(uuid.uuid4()), "date": "2026-12-01"}
    return formats.get(schema.get("format", ""), "x" * max(schema.get("minLength", 1), 1))


def test_no_route_shows_a_project_without_access(client, full, switched, admin):
    """Asha may open another project. She asks every address of LUMINA for things of this one."""
    doc = client.get("/openapi.json").json()
    refs = doc["components"]["schemas"]
    asha = switched()
    asha.headers.pop("X-Lumina-User", None)
    refused, asked = 0, []
    for path, item in doc["paths"].items():
        for method, route in item.items():
            if (method.upper(), path) in OPEN:
                continue
            address = re.sub(r"\{(\w+)\}", lambda m: full.get(m[1], "1"), path)
            query = {
                q["name"]: sample(q["schema"], refs, full)
                for q in route.get("parameters", [])
                if q["in"] == "query" and q["required"]
            }
            body = route.get("requestBody", {}).get("content", {}).get("application/json")
            r = asha.request(
                method.upper(),
                address,
                params=query,
                json=sample(body["schema"], refs, full) if body else None,
            )
            said = f"{method.upper()} {path}: {r.status_code} {r.text[:300]}"
            assert r.status_code < 500, said
            if path.startswith(f"{API}/admin/") or "/auth/" in path:
                assert r.status_code == 401, said
                continue
            told = r.json() if "json" in r.headers.get("content-type", "") else {}
            if isinstance(told, dict) and told.get("no_access") == SECRET:
                assert r.status_code == 403, said
                refused += 1
                continue
            # What isn't refused has nothing of the project. Only the page where people ask names
            # the projects.
            asked.append((method.upper(), path))
            if not path.startswith(f"{API}/access"):
                assert SECRET["key"] not in r.text and SECRET["name"] not in r.text, said
                assert full["investigation_id"] not in r.text, said
    assert refused > 100
    assert sorted(asked) == sorted(
        [
            ("GET", f"{API}/access"),
            ("POST", f"{API}/access/requests"),
            ("POST", f"{API}/access/requests/{{request_id}}/seen"),
            ("POST", f"{API}/access/requests/{{request_id}}/take-back"),
            ("GET", f"{API}/contact"),
            ("GET", f"{API}/feedback/question"),
            ("GET", f"{API}/investigations"),
            ("GET", f"{API}/investigations/search"),
            ("GET", f"{API}/limits"),
            ("GET", f"{API}/mcp-keys"),
            ("POST", f"{API}/mcp-keys"),
            ("POST", f"{API}/mcp-keys/{{key_id}}/revoke"),
            ("GET", f"{API}/me"),
            ("GET", f"{API}/models"),
            ("GET", f"{API}/projects"),
            ("GET", f"{API}/report-example"),
            ("GET", f"{API}/skill-builder"),
            ("GET", f"{API}/skill-builder/news"),
            ("GET", f"{API}/stats"),
        ]
    )
    assert keys_of(asha) == ["TOY"]


def test_no_address_of_ones_own_project_shows_another(client, full, switched, admin, other):  # noqa: F811
    """As Project Admin of Other she asks for its pages, with the ids of the project she can't
    open."""
    doc = client.get("/openapi.json").json()
    refs = doc["components"]["schemas"]
    asha = switched()
    give(admin, "Asha Rao", "project_admin", other)
    mixed = {**full, "key": "TOY", "scope": "TOY"}
    asked = 0
    for path, item in doc["paths"].items():
        if not re.search(r"\{(key|scope)\}/.*\{\w+\}", path) or path.startswith(f"{API}/admin/"):
            continue
        for method, route in item.items():
            body = route.get("requestBody", {}).get("content", {}).get("application/json")
            r = asha.request(
                method.upper(),
                re.sub(r"\{(\w+)\}", lambda m: mixed[m[1]], path),
                json=sample(body["schema"], refs, mixed) if body else None,
            )
            said = f"{method.upper()} {path}: {r.status_code} {r.text[:300]}"
            assert r.status_code in (403, 404, 409, 422), said
            if r.status_code != 403:
                assert SECRET["name"] not in r.text and SECRET["key"] not in r.text, said
            asked += 1
    assert asked > 30


def test_no_mcp_tool_shows_a_project_without_access(client, full, switched, admin):
    asha = switched()
    who = someone(admin, "Asha Rao")["id"]
    key = admin.post(KEYS, json={"person_id": who}).json()["key"]
    listed = call(asha, key, "list_projects")["projects"]
    assert [p["key"] for p in listed] == ["TOY"]
    values = {**full, "project": full["key"], "ticket": f"{full['key']}-4821"}
    tools = rpc(asha, key, "tools/list").json()["result"]["tools"]
    checked = 0
    for tool in tools:
        if tool["name"] == "list_projects":
            continue
        schema = tool["inputSchema"]
        names = {n: values.get(n) for n in schema["properties"]}
        args = {
            n: values.get(n)
            or (full["investigation_id"] if n == "investigation" else None)
            or sample(schema["properties"][n], schema.get("$defs", {}), full)
            for n in schema.get("required", [])
        }
        if "project" in names:
            args["project"] = full["key"]
        said = call_error(asha, key, tool["name"], **args)
        assert "don't have access to Quokka cockpit" in said, (tool["name"], said)
        assert "/projects/ZEBRA " in said  # where to ask for it
        checked += 1
    assert checked >= 13
    # By its ticket, without the project: as if there was none.
    said = call_error(asha, key, "get_investigation", investigation=f"{full['key']}-4821")
    assert "has no investigation of" in said
    assert call(asha, key, "search_investigations", text="hangs")["total"] == 0


def test_a_key_of_a_mere_name_opens_nothing(project, switched, admin, client, admin_headers):
    old = client.post(KEYS, json={"user_name": "Some One"}, headers=admin_headers).json()["key"]
    asha = switched()
    assert admin.get(KEYS).json()[0]["opens_nothing"] is True
    listed = call(asha, old, "list_projects")
    assert listed["projects"] == [] and "belongs to nobody" in listed["note"]
    said = call_error(asha, old, "fetch_ticket", project="SUZ", ticket="1")
    assert "belongs to nobody" in said and said.endswith("/guide/mcp")


def test_an_assistant_says_where_to_ask_for_a_project(project, switched, admin, other):  # noqa: F811
    asha = switched(project=None)
    key = asha.post(f"{API}/mcp-keys", json={}).json()["key"]  # also without a project
    listed = call(asha, key, "list_projects")
    assert listed["projects"] == [] and "Choose yours and ask" in listed["note"]
    ask(asha, "SUZ")
    assert "You asked for Suzuki, and nobody has" in call(asha, key, "list_projects")["note"]
    # A yes counts at once, for the same key.
    give(admin, "Asha Rao", "user", project["id"])
    listed = call(asha, key, "list_projects")
    assert [p["key"] for p in listed["projects"]] == ["SUZ"] and "Ask for others" in listed["note"]
    give(admin, "Asha Rao", "lumina_admin")
    listed = call(asha, key, "list_projects")
    assert len(listed["projects"]) == 2 and "note" not in listed


def test_the_live_steps_end_with_the_access(full, switched, admin, monkeypatch):
    monkeypatch.setattr(investigations_api, "PING_SECONDS", 0)
    asha = switched()
    address = f"{API}/investigations/{full['investigation_id']}/stream"
    assert asha.get(address).status_code == 403
    project = page_of(admin, full["key"])
    who = someone(admin, "Asha Rao")["id"]
    assert admin.put(f"{API}/projects/{full['key']}/people/{who}").status_code == 200
    assert project["members"] == []
    reading = threading.Thread(target=asha.get, args=(address,), daemon=True)
    reading.start()
    reading.join(3)
    assert reading.is_alive()
    assert admin.delete(f"{API}/projects/{full['key']}/people/{who}").status_code == 200
    reading.join(10)
    assert not reading.is_alive()
    assert asha.get(address).status_code == 403  # and at once for everything else


# --- The two switches ----------------------------------------------------------------------------


def test_without_company_sign_in_nothing_changes(client, project, admin, db):
    assert client.get(f"{API}/access", headers=USER).json() == {
        "on": False,
        "everything": True,
        "projects": [],
        "lumina_admins": [],
        "news": [],
        "decides": [],
    }
    page = admin.get(SWITCH).json()
    assert (page["on"], page["sign_in_on"]) == (False, False)
    assert page["projects"] == [{"key": "SUZ", "name": "Suzuki", "admins": []}]
    refused = admin.put(SWITCH, json={"on": True})
    assert refused.status_code == 409 and "company sign-in on first" in refused.json()["detail"]
    said = client.post(f"{API}/access/requests", json={"projects": ["SUZ"]}, headers=USER)
    assert said.status_code == 409 and "everyone opens every project" in said.json()["detail"]
    assert db.scalar(select(func.count(AccessRequest.id))) == 0


def test_company_sign_in_alone_opens_every_project(signed_in, admin, project, other):  # noqa: F811
    asha = signed_in(ASHA)
    assert asha.get(f"{AUTH}/session").json()["limited"] is False
    assert sorted(keys_of(asha)) == ["SUZ", "TOY"]
    state = asha.get(f"{API}/access").json()
    assert (state["on"], state["everything"]) == (False, True)
    # A LUMINA Admin can make people Users before the switch: that changes nothing yet.
    assert give(admin, "Asha Rao", "user", other).status_code == 200
    assert sorted(keys_of(asha)) == ["SUZ", "TOY"]
    assert admin.get(PEOPLE).json()["access_on"] is False


def test_the_switch(signed_in, admin, project, other, db):  # noqa: F811
    asha = signed_in(ASHA)
    page = admin.put(SWITCH, json={"on": True}).json()
    assert (page["on"], page["without"]) == (True, 1)  # Meera is LUMINA Admin
    assert keys_of(asha) == []
    session = asha.get(f"{AUTH}/session").json()
    assert (session["limited"], session["admin"]) == (True, False)
    # A LUMINA Admin opens every project, by their company account and by their login.
    meera = signed_in(ADMIN)
    assert sorted(keys_of(meera)) == ["SUZ", "TOY"]
    assert meera.get(f"{AUTH}/session").json()["limited"] is False
    assert sorted(keys_of(admin)) == ["SUZ", "TOY"]
    both = {"Authorization": admin.headers["Authorization"]}
    assert len(asha.get(f"{API}/projects", headers=both).json()) == 2

    # Without company sign-in it doesn't count, and it stays where it is.
    assert admin.post(f"{SETTINGS}/mode", json={"mode": "test"}).status_code == 200
    assert len(asha.get(f"{API}/projects", headers=USER).json()) == 2
    page = admin.get(SWITCH).json()
    assert (page["on"], page["sign_in_on"]) == (True, False)
    assert admin.post(f"{SETTINGS}/mode", json={"mode": "on"}).status_code == 200

    asha = signed_in(ASHA)
    assert keys_of(asha) == []
    assert admin.put(SWITCH, json={"on": False}).json()["on"] is False
    assert len(keys_of(asha)) == 2
    lines = db.scalars(select(AuditEvent.summary).where(AuditEvent.action == "access.switch"))
    assert list(lines) == ["Project access switched on", "Project access switched off"]


# --- Asking and answering ------------------------------------------------------------------------


@pytest.fixture
def omar(switched, admin, project):
    """The Project Admin of SUZ, with a company account."""
    b = switched(RAVI, None)
    assert give(admin, "Ravi K", "project_admin", project["id"]).status_code == 200
    return b


def test_asking_and_a_yes(switched, omar, project, admin, db):
    asha = switched(project=None)
    state = asha.get(f"{API}/access").json()
    assert (state["on"], state["everything"], state["news"], state["decides"]) == (
        True,
        False,
        [],
        [],
    )
    toy, suz = state["projects"]
    assert (toy["key"], toy["open"], toy["admins"]) == ("TOY", False, [])
    # Names, but no addresses before somebody asks.
    assert suz["admins"] == [{"name": "Ravi K", "email": ""}]
    assert state["lumina_admins"] == [{"name": "Meera Iyer", "email": ""}]

    state = ask(asha, "SUZ", "toy", text=" I test Bluetooth. ")
    toy, suz = state["projects"]
    assert suz["request"]["status"] == toy["request"]["status"] == "waiting"
    assert suz["admins"][0]["email"] == "ravi@example.com"
    assert state["lumina_admins"][0]["email"] == "meera@example.com"
    ask(asha, "SUZ")  # asking twice is one request
    assert db.scalar(select(func.count(AccessRequest.id))) == 2

    assert omar.get(f"{API}/access").json()["decides"] == [
        {"key": "SUZ", "name": "Suzuki", "waiting": 1}
    ]
    page = page_of(omar)
    assert (page["on"], page["access"]["role"]) == (True, "project_admin")
    [r] = page["waiting"]
    assert (r["person"]["name"], r["person"]["email"]) == ("Asha Rao", "asha@example.com")
    assert (r["text"], r["has"], r["admins"], r["late"]) == (
        "I test Bluetooth.",
        [],
        ["Ravi K"],
        False,
    )
    page = omar.post(f"{API}/projects/SUZ/people/requests/give", json={"requests": [r["id"]]})
    page = page.json()
    assert page["waiting"] == []
    assert [(m["person"]["name"], m["role"]) for m in page["members"]] == [
        ("Ravi K", "project_admin"),
        ("Asha Rao", "user"),
    ]
    assert page["members"][1]["given_by"] == "Ravi K"
    again = omar.post(f"{API}/projects/SUZ/people/requests/give", json={"requests": [r["id"]]})
    assert again.status_code == 409

    assert keys_of(asha) == ["SUZ"]
    state = asha.get(f"{API}/access").json()
    [news] = state["news"]
    assert (news["project_name"], news["by"]) == ("Suzuki", "Ravi K")
    state = asha.post(f"{API}/access/requests/{news['id']}/seen").json()
    assert state["news"] == [] and state["projects"][1]["open"] is True
    lines = db.scalars(
        select(AuditEvent).where(AuditEvent.action.like("access.%")).order_by(AuditEvent.id)
    )
    assert [(e.actor, e.actor_role, e.summary) for e in lines][1:] == [
        ("Asha Rao", "user", "Asha Rao asked for access to TOY"),
        ("Asha Rao", "user", "Asha Rao asked for access to SUZ"),
        ("Ravi K", "project_admin", "Asha Rao got access to SUZ"),
    ]
    # The changes of a project in LUMINA Admin have them too.
    log = admin.get(f"{API}/admin/audit", params={"project_id": project["id"]}).json()
    assert "Asha Rao got access to SUZ" in str(log)


def test_a_user_is_no_admin(switched, project, admin):
    asha = switched(project=project["id"])
    assert asha.get(f"{API}/projects/SUZ").status_code == 200
    assert asha.get(f"{API}/projects/SUZ/graphs").json()["access"] is None
    assert asha.get(f"{API}/agent-setup/SUZ").json()["access"] is None
    for method, path in (
        ("GET", "/projects/SUZ/people"),
        ("GET", "/projects/SUZ/people/others"),
        ("PUT", f"/projects/SUZ/people/{someone(admin, 'Asha Rao')['id']}"),
        ("GET", "/agent-setup/SUZ/file?path=AGENTS.md"),
        ("POST", "/projects/SUZ/people/requests/give"),
    ):
        body = {"requests": [str(uuid.uuid4())]} if method == "POST" else None
        r = asha.request(method, API + path, json=body)
        assert r.status_code == 403 and "don't have a role" in r.json()["detail"], path


def test_a_graph_manager_opens_the_project_but_answers_nobody(switched, project, admin):
    asha = switched(project=None)
    give(admin, "Asha Rao", "graph_manager", project["id"])
    assert keys_of(asha) == ["SUZ"]
    assert asha.get(f"{API}/access").json()["decides"] == []
    assert asha.get(f"{API}/projects/SUZ/people").status_code == 403


def test_a_no_with_its_reason(switched, omar, db):
    asha = switched(project=None)
    ask(asha, "SUZ")
    [r] = page_of(omar)["waiting"]
    no = f"{API}/projects/SUZ/people/requests/{r['id']}/decline"
    assert omar.post(no, json={"reason": " Ask for Other. "}).json()["waiting"] == []
    assert omar.post(no, json={}).status_code == 409
    mine = asha.get(f"{API}/access").json()["projects"][1]["request"]
    assert (mine["status"], mine["reason"], mine["decided_by"]) == (
        "declined",
        "Ask for Other.",
        "Ravi K",
    )
    assert keys_of(asha) == []
    # Asking again is a new request, and the old answer is gone from the page.
    assert ask(asha, "SUZ")["projects"][1]["request"]["status"] == "waiting"
    old = omar.post(f"{API}/projects/SUZ/people/requests/{r['id']}/undo")
    assert old.status_code == 409 and "asked again" in old.json()["detail"]
    line = db.scalar(select(AuditEvent).where(AuditEvent.action == "access.decline"))
    assert line.after == {"project": "SUZ", "reason": "Ask for Other."}


def test_closing_a_no_hides_it(switched, omar):
    asha = switched(project=None)
    ask(asha, "SUZ")
    [r] = page_of(omar)["waiting"]
    assert asha.post(f"{API}/access/requests/{r['id']}/seen").json()["projects"][1]["request"]
    omar.post(f"{API}/projects/SUZ/people/requests/{r['id']}/decline", json={})
    state = asha.post(f"{API}/access/requests/{r['id']}/seen").json()
    assert state["projects"][1]["request"] is None


def test_undo(switched, omar, project, admin):
    asha = switched(project=None)
    ask(asha, "SUZ")
    [r] = page_of(omar)["waiting"]
    at = f"{API}/projects/SUZ/people/requests"
    undo = f"{at}/{r['id']}/undo"
    assert omar.post(undo).status_code == 409  # nothing to undo
    omar.post(f"{at}/give", json={"requests": [r["id"]]})
    assert keys_of(asha) == ["SUZ"]
    page = omar.post(undo).json()
    assert [w["id"] for w in page["waiting"]] == [r["id"]] and len(page["members"]) == 1
    assert keys_of(asha) == []
    omar.post(f"{at}/{r['id']}/decline", json={"reason": "No"})
    page = omar.post(undo).json()
    assert page["waiting"][0]["reason"] == ""
    # A role that a LUMINA Admin gave in the meantime isn't taken away by it.
    omar.post(f"{at}/give", json={"requests": [r["id"]]})
    give(admin, "Asha Rao", "graph_manager", project["id"])
    assert "another role" in omar.post(undo).json()["detail"]


def test_several_at_once_and_taking_back(switched, omar, project):
    asha, tom = switched(project=None), switched(TOM, None)
    ask(asha, "SUZ")
    ask(tom, "SUZ")
    ids = [r["id"] for r in page_of(omar)["waiting"]]
    mine = asha.get(f"{API}/access").json()["projects"][1]["request"]["id"]
    assert tom.post(f"{API}/access/requests/{mine}/take-back").status_code == 404
    state = asha.post(f"{API}/access/requests/{mine}/take-back").json()
    assert state["projects"][1]["request"] is None
    page = omar.post(f"{API}/projects/SUZ/people/requests/give", json={"requests": ids}).json()
    assert [m["person"]["name"] for m in page["members"]] == ["Ravi K", "Tom Brandt"]
    late = tom.post(f"{API}/access/requests/{ids[-1]}/take-back")
    assert late.status_code == 409 and keys_of(asha) == []


def test_giving_without_a_request_and_removing(switched, omar, project, admin, db):
    asha = switched(project=None)
    others = f"{API}/projects/SUZ/people/others"
    assert [p["name"] for p in omar.get(others).json()] == ["Asha Rao"]  # no LUMINA Admins
    assert [p["name"] for p in omar.get(others, params={"q": "asha exam"}).json()] == ["Asha Rao"]
    assert omar.get(others, params={"q": "nobody"}).json() == []
    who = someone(admin, "Asha Rao")["id"]
    ask(asha, "SUZ")
    page = omar.put(f"{API}/projects/SUZ/people/{who}").json()
    assert page["waiting"] == [] and len(page["members"]) == 2  # the request has its answer
    assert omar.put(f"{API}/projects/SUZ/people/{who}").status_code == 200
    assert omar.get(others).json() == []

    assert len(omar.delete(f"{API}/projects/SUZ/people/{who}").json()["members"]) == 1
    refused = asha.get(f"{API}/projects/SUZ")
    assert refused.status_code == 403
    assert refused.json()["no_access"] == {"key": "SUZ", "name": "Suzuki"}
    assert omar.delete(f"{API}/projects/SUZ/people/{who}").status_code == 409
    ask(asha, "SUZ")  # they can ask again
    # Whoever looks after the project is up to the LUMINA Admins.
    ravi = someone(admin, "Ravi K")["id"]
    for b in (omar, admin):
        r = b.delete(f"{API}/projects/SUZ/people/{ravi}")
        assert r.status_code == 409 and "LUMINA Admin takes that role away" in r.json()["detail"]
    # Someone with only an ID and a password can't sign in.
    pia = with_password(db, project, "project_admin")
    assert omar.put(f"{API}/projects/SUZ/people/{pia}").status_code == 404


def test_a_project_admin_answers_only_for_their_project(omar, switched, admin, other):  # noqa: F811
    asha = switched(project=None)
    ask(asha, "TOY", "SUZ")
    [toy] = [r for r in admin.get(SWITCH).json()["waiting"] if r["project_key"] == "TOY"]
    assert omar.get(f"{API}/projects/TOY/people").status_code == 403
    # Also not with the address of their own project and a request of the other.
    for path, body in (("give", {"requests": [toy["id"]]}), (f"{toy['id']}/decline", {})):
        r = omar.post(f"{API}/projects/SUZ/people/requests/{path}", json=body)
        assert r.status_code == 409, r.text
    # A Project Admin with only an ID and a password can't answer with sign-in on.
    r = admin.post(f"{API}/projects/TOY/people/requests/give", json={"requests": [toy["id"]]})
    assert r.status_code == 200 and keys_of(asha) == ["TOY"]


def test_blocked_people_and_deleted_projects_wait_for_nobody(switched, omar, admin, other):  # noqa: F811
    asha, tom = switched(project=None), switched(TOM, None)
    ask(asha, "SUZ", "TOY")
    ask(tom, "SUZ")
    assert len(admin.get(SWITCH).json()["waiting"]) == 3
    admin.post(f"{PEOPLE}/{someone(admin, 'Tom Brandt')['id']}/block")
    gone = admin.delete(f"{API}/admin/projects/{other}", params={"keep_reports": True})
    assert gone.status_code in (200, 204), gone.text
    assert [r["person"]["name"] for r in admin.get(SWITCH).json()["waiting"]] == ["Asha Rao"]
    assert len(page_of(omar)["waiting"]) == 1
    assert [p["key"] for p in asha.get(f"{API}/access").json()["projects"]] == ["SUZ"]


# --- LUMINA Admin --------------------------------------------------------------------------------


def test_the_page_people_knows_users(signed_in, admin, project, other, db):  # noqa: F811
    signed_in(ASHA)
    who = give(admin, "Asha Rao", "user", project["id"]).json()
    assert [(r["project_key"], r["role"]) for r in who["roles"]] == [("SUZ", "user")]
    assert give(admin, "Asha Rao", "user").status_code == 422
    signed_in(TOM)
    listed = admin.get(PEOPLE, params={"no_role": True}).json()
    assert [p["name"] for p in listed["people"]] == ["Tom Brandt"] and listed["total"] == 1
    pia = with_password(db, project, "graph_manager")
    r = admin.put(f"{PEOPLE}/{pia}/role", json={"project_id": other, "role": "user"})
    assert r.status_code == 422 and "no company account" in r.json()["detail"]


def test_a_role_from_a_lumina_admin_answers_the_request(switched, admin, project):
    asha = switched(project=None)
    ask(asha, "SUZ")
    give(admin, "Asha Rao", "graph_manager", project["id"])
    page = admin.get(SWITCH).json()
    assert page["waiting"] == []
    assert [(r["status"], r["decided_by"]) for r in page["decided"]] == [("given", "Ana")]
    assert len(asha.get(f"{API}/access").json()["news"]) == 1


def test_what_needs_a_lumina_admin(switched, omar, admin, db, other):  # noqa: F811
    asha = switched(project=None)
    ask(asha, "SUZ", "TOY")

    def needs() -> list[tuple]:
        home = admin.get(f"{API}/admin/home").json()
        assert home["asking"] == 2
        return [
            (n["kind"], n["project_key"], n["count"], n["by"], n["message"])
            for n in home["needs"]
            if n["kind"].startswith("access")
        ]

    alone = ("access_alone", "TOY", 1, "Asha Rao", "")
    assert needs() == [alone]
    db.execute(update(AccessRequest).values(asked_at=datetime.now(UTC) - timedelta(days=4)))
    db.commit()
    assert sorted(needs()) == [alone, ("access_late", "SUZ", 1, "Asha Rao", "Ravi K")]
    assert all(r["late"] for r in admin.get(SWITCH).json()["waiting"])


def test_the_tables_of_the_walk_are_real(full, db):
    """The walk means something only while its project has one of everything."""
    assert db.scalar(select(func.count(Ticket.id))) == 1
    assert db.scalar(select(func.count(TicketAttachment.id))) >= 1
    assert db.scalar(select(func.count(Person.id))) >= 1
    assert db.scalar(select(func.count(PersonRole.id))) >= 1
