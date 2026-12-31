"""People with a company account (F-37): roles by name, blocking, old names, MCP keys. Those with an
ID and a password are in test_logins.py."""

import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from agent_helpers import start
from conftest import add_person
from oidc_service import ASHA, AUTH, RAVI, SETTINGS, WEB, go_in, switch_on
from sqlalchemy import select, update
from test_mcp import call, rpc

from lumina.api import investigations as investigations_api
from lumina.models import AppSetting, AuditEvent, Investigation, Login, Person, Project
from lumina.services import people_admin

PEOPLE = "/api/v1/admin/people"
KEYS = "/api/v1/admin/mcp-keys"
MINE = "/api/v1/mcp-keys"  # one's own


@pytest.fixture
def signed_in(browser, admin, company):
    """Browsers in which someone signed in. The first one switches company sign-in on."""
    on = []

    def make(person):
        if not on:
            switch_on(admin, company)
            on.append(True)
        b = browser()
        assert go_in(b, company, person).status_code == 302
        b.headers.update(WEB)
        return b

    return make


@pytest.fixture
def other(db, project) -> str:
    """A second project."""
    row = Project(key="TOY", name="Other", tracker_type="jira", created_by="t")
    db.add(row)
    db.commit()
    return str(row.id)


def someone(admin, name: str) -> dict:
    return next(p for p in admin.get(PEOPLE).json()["people"] if p["name"] == name)


def give(admin, name: str, role: str | None, project_id: str | None = None):
    who = someone(admin, name)["id"]
    return admin.put(f"{PEOPLE}/{who}/role", json={"project_id": project_id, "role": role})


# --- Roles ---------------------------------------------------------------------------------------


def test_a_lumina_admin_by_name(signed_in, admin, db):
    asha = signed_in(ASHA)
    assert asha.get(f"{AUTH}/session").json()["admin"] is False
    refused = asha.get("/api/v1/admin/projects")
    assert refused.status_code == 401 and "X-Lumina-Sign-In" not in refused.headers

    assert give(admin, "Asha Rao", "lumina_admin").json()["admin"] is True
    assert asha.get(f"{AUTH}/session").json()["admin"] is True
    session = asha.get("/api/v1/admin/session").json()
    assert (session["actor"], session["by_password"]) == ("Asha Rao", False)
    made = asha.post(
        "/api/v1/admin/projects", json={"key": "NEW", "name": "New", "tracker_type": "rtc"}
    )
    assert made.status_code == 201
    line = db.scalar(select(AuditEvent).where(AuditEvent.action == "project.create"))
    assert (line.actor, line.actor_role) == ("Asha Rao", "lumina_admin")
    assert str(line.actor_id) == someone(admin, "Asha Rao")["id"]

    give(admin, "Asha Rao", None)
    assert asha.get("/api/v1/admin/projects").status_code == 401  # at once


def test_a_role_in_one_project(signed_in, admin, project, other):
    asha = signed_in(ASHA)
    graphs, setup = "/api/v1/projects/{}/graphs", "/api/v1/agent-setup/{}"
    assert asha.get(graphs.format("SUZ")).json()["access"] is None
    refused = asha.get(f"{setup.format('SUZ')}/file?path=AGENTS.md")
    assert refused.status_code == 403 and "on the page People" in refused.json()["detail"]

    give(admin, "Asha Rao", "graph_manager", project["id"])
    access = asha.get(graphs.format("suz")).json()["access"]
    assert (access["role"], access["actor"]) == ("graph_manager", "Asha Rao")
    assert access["by_password"] is False and access["can_delete"] is False
    assert asha.get(setup.format("SUZ")).json()["access"] is None
    refused = asha.get(f"{setup.format('SUZ')}/file?path=AGENTS.md")
    assert refused.status_code == 403 and "Project Admin of this project" in refused.text

    given = give(admin, "Asha Rao", "project_admin", project["id"]).json()["roles"]
    assert [(r["project_key"], r["role"], r["given_by"]) for r in given] == [
        ("SUZ", "project_admin", "Ana")
    ]
    assert asha.get(setup.format("SUZ")).json()["access"]["role"] == "project_admin"
    assert asha.get(graphs.format("SUZ")).json()["access"]["role"] == "project_admin"
    # Nothing of it elsewhere.
    assert asha.get(graphs.format("TOY")).json()["access"] is None
    assert asha.get(setup.format("TOY")).json()["access"] is None
    assert asha.get(setup.format("global")).status_code == 403
    assert asha.get("/api/v1/admin/projects").status_code == 401

    here = admin.get(PEOPLE, params={"project_id": project["id"]}).json()["people"]
    assert [p["name"] for p in here] == ["Asha Rao"]


def test_roles_that_make_no_sense(signed_in, admin, project):
    signed_in(ASHA)
    assert give(admin, "Asha Rao", "project_admin").status_code == 422
    assert give(admin, "Asha Rao", "lumina_admin", project["id"]).status_code == 422
    assert give(admin, "Asha Rao", "graph_manager", str(uuid.uuid4())).status_code == 404
    nobody = f"{PEOPLE}/{uuid.uuid4()}/role"
    assert admin.put(nobody, json={"role": "lumina_admin"}).status_code == 404


def test_only_a_lumina_admin_gives_roles(signed_in, admin, project):
    asha = signed_in(ASHA)
    give(admin, "Asha Rao", "project_admin", project["id"])
    me = someone(admin, "Asha Rao")["id"]
    assert asha.get(PEOPLE).status_code == 401
    assert asha.put(f"{PEOPLE}/{me}/role", json={"role": "lumina_admin"}).status_code == 401
    assert someone(admin, "Asha Rao")["admin"] is False


def test_the_browser_hears_who_looks_after_what(signed_in, admin, project, other, db):
    asha = signed_in(ASHA)
    assert asha.get(f"{AUTH}/session").json()["roles"] == []
    give(admin, "Asha Rao", "graph_manager", project["id"])
    give(admin, "Asha Rao", "user", other)  # opens the project, and looks after nothing
    state = asha.get(f"{AUTH}/session").json()
    [role] = state["roles"]
    assert (role["project_key"], role["role"], role["given_by"]) == ("SUZ", "graph_manager", "Ana")
    assert (state["login"], state["lumina_admins"]) == (None, ["Meera Iyer"])


def test_roles_from_before_company_sign_in(
    client, admin_headers, project, other, browser, admin, company, signed_in
):
    """Whoever had an ID gets the same with their company account, when a LUMINA Admin says so."""
    before = add_person(
        client,
        admin_headers,
        "Asha Rao",
        "asha",
        (project, "project_admin"),
        ({"id": other}, "graph_manager"),
    )
    add_person(client, admin_headers, "Gustav Lind", "gustav.lind", (project, "graph_manager"))
    assert admin.get(PEOPLE).json()["earlier"] == []  # company sign-in is off

    signed_in(RAVI)
    page = admin.get(PEOPLE).json()
    waiting = [(e["name"], e["login_id"], e["accounts"]) for e in page["earlier"]]
    assert waiting == [("Asha Rao", "asha", []), ("Gustav Lind", "gustav.lind", [])]
    # The ID opens nothing now, so the person isn't in the list twice.
    assert [p["name"] for p in page["people"]] == ["LUMINA Admin", "Meera Iyer", "Ravi K"]

    signed_in({**ASHA, "name": "Rao, Asha (XY-1)"})
    [asha, _] = admin.get(PEOPLE).json()["earlier"]
    [account] = asha["accounts"]
    assert (account["name"], account["email"]) == ("Rao, Asha (XY-1)", "asha@example.com")
    give(admin, "Rao, Asha (XY-1)", "graph_manager", project["id"])  # this one stays
    path = f"{PEOPLE}/{account['id']}/earlier-roles"
    given = admin.post(path, json={"from_id": before["id"]}).json()
    assert given == [{"project_id": other, "role": "graph_manager"}]
    page = admin.get(PEOPLE).json()
    assert [e["name"] for e in page["earlier"]] == ["Gustav Lind"]
    account = next(p for p in page["people"] if p["name"].startswith("Rao"))
    assert [(r["project_key"], r["role"]) for r in account["roles"]] == [
        ("TOY", "graph_manager"),
        ("SUZ", "graph_manager"),
    ]
    assert (
        admin.post(
            f"{PEOPLE}/{before['id']}/earlier-roles", json={"from_id": before["id"]}
        ).status_code
        == 422
    )
    # Switched off again, the ID opens the same as before.
    admin.post(f"{SETTINGS}/mode", json={"mode": "off"})
    page = client.get("/api/v1/agent-setup/SUZ", headers=before["headers"]).json()
    assert page["access"]["role"] == "project_admin"


@pytest.mark.parametrize(
    ("login_id", "name", "account", "email", "same"),
    [
        ("meera.iyer", "Meera Iyer", "Iyer, Meera (XY/ABC-1)", "", True),
        ("jose", "José Peña", "Jose Maria Pena", "", True),
        ("x1", "M. Iyer", "Meera Iyer", "", False),
        ("miyer", "M. Iyer", "Meera Iyer", "MIyer@example.com", True),
        ("meera", "Meera", "Meera Iyer", "m@example.com", False),  # a first name says too little
        ("ravi", "Ravi K", "Ravi N", "ravi.n@example.com", False),
    ],
)
def test_who_looks_like_the_same_person(login_id, name, account, email, same):
    person = Person(issuer="https://x", subject="1", name=account, email=email)
    assert people_admin._same_person(Login(login_id=login_id), name, person) is same


def test_while_people_sign_in_only_a_lumina_admin_gets_an_id(signed_in, admin, project):
    signed_in(ASHA)
    body = {
        "name": "Lena",
        "login_id": "lena",
        "password": "a first password",
        "roles": [{"project_id": project["id"], "role": "project_admin"}],
    }
    refused = admin.post(PEOPLE, json=body)
    assert refused.status_code == 409 and "company account" in refused.json()["detail"]
    assert admin.post(PEOPLE, json={**body, "roles": [], "admin": True}).status_code == 201


def test_only_admins_logins_open_something_while_people_sign_in(
    client, admin_headers, project, browser, admin, company
):
    """The others have their role with their company account then."""
    gustav = add_person(client, admin_headers, "Gustav", "gustav", (project, "graph_manager"))
    lena = add_person(client, admin_headers, "Lena", "lena", admin=True)
    page = "/api/v1/projects/SUZ/graphs"
    assert client.get(page, headers=gustav["headers"]).json()["access"]["by_password"] is True

    switch_on(admin, company)
    asha = browser()
    go_in(asha, company)
    body = {"login_id": "gustav", "password": gustav["password"]}
    refused = asha.post("/api/v1/auth/login", json=body, headers=WEB)
    assert refused.status_code == 403 and "on the page People" in refused.json()["detail"]
    again = asha.get(page, headers={"Authorization": gustav["headers"]["Authorization"]})
    assert again.json()["access"] is None
    assert client.get(page, headers=gustav["headers"]).status_code == 401
    # Lena gets in without a company sign-in, and LUMINA knows who it was.
    body = {"login_id": "lena", "password": lena["password"]}
    token = client.post("/api/v1/auth/login", json=body).json()["token"]
    session = client.get("/api/v1/admin/session", headers={"Authorization": f"Bearer {token}"})
    assert (session.json()["actor"], session.json()["login_id"]) == ("Lena", "lena")
    key = client.post(KEYS, json={"person_id": lena["id"]}, headers=lena["headers"])
    assert key.status_code == 422 and "no company account" in key.json()["detail"]

    admin.post(f"{SETTINGS}/mode", json={"mode": "off"})
    assert client.get(page, headers=gustav["headers"]).json()["access"]["role"] == "graph_manager"


def test_someone_stays_lumina_admin(signed_in, admin):
    signed_in(ASHA)
    refused = give(admin, "Meera Iyer", None)
    assert refused.status_code == 409 and "only LUMINA Admin" in refused.json()["detail"]
    meera = someone(admin, "Meera Iyer")["id"]
    assert admin.post(f"{PEOPLE}/{meera}/block").status_code == 409
    give(admin, "Asha Rao", "lumina_admin")
    assert give(admin, "Meera Iyer", None).status_code == 200
    # While it is off, the logins do, so nobody with a company account has to be left.
    admin.post(f"{SETTINGS}/mode", json={"mode": "off"})
    assert give(admin, "Asha Rao", None).status_code == 200


def test_the_audit_log_tells_who_got_what(signed_in, admin, project, db):
    signed_in(ASHA)
    give(admin, "Asha Rao", "graph_manager", project["id"])
    give(admin, "Asha Rao", "graph_manager", project["id"])  # nothing changes, nothing is written
    give(admin, "Asha Rao", None, project["id"])
    lines = db.scalars(select(AuditEvent).where(AuditEvent.action == "person.role")).all()
    assert [line.summary for line in lines] == [
        "Meera Iyer is now LUMINA Admin",
        "Asha Rao is now Graph Manager of SUZ",
        "Asha Rao is no longer Graph Manager of SUZ",
    ]


# --- Blocking ------------------------------------------------------------------------------------


def test_blocking_works_at_once(signed_in, admin, client, browser, company, db):
    asha = signed_in(ASHA)
    who = someone(admin, "Asha Rao")
    assert who["signed_in"] is True
    give(admin, "Asha Rao", "lumina_admin")
    key = admin.post(KEYS, json={"person_id": who["id"]}).json()["key"]
    assert "tools" in rpc(client, key, "tools/list").json()["result"]

    own = asha.post(f"{PEOPLE}/{who['id']}/block")
    assert own.status_code == 409 and "can't block yourself" in own.json()["detail"]
    blocked = admin.post(f"{PEOPLE}/{who['id']}/block").json()
    assert (blocked["blocked_by"], blocked["signed_in"]) == ("Ana", False)
    assert asha.get("/api/v1/me").status_code == 401
    assert go_in(browser(), company).headers["location"] == "/signed-out?problem=blocked"
    refused = rpc(client, key, "tools/list")
    assert refused.status_code == 401 and "is blocked" in refused.json()["error"]
    assert admin.get(KEYS).json()[0]["state"] == "blocked"
    assert admin.post(f"{PEOPLE}/{who['id']}/block").status_code == 409

    back = admin.post(f"{PEOPLE}/{who['id']}/unblock").json()
    assert back["blocked_at"] is None and back["admin"] is True
    assert asha.get("/api/v1/me").status_code == 401  # the old sign-in stays over
    assert go_in(browser(), company).headers["location"] == "/"
    assert rpc(client, key, "tools/list").status_code == 200


def test_blocking_ends_what_a_shared_login_opened(signed_in, admin, admin_password):
    """That sign-in knows only a name, so it can't be told whose it is."""
    asha = signed_in(ASHA)
    r = asha.post("/api/v1/auth/login", json={"login_id": "admin", "password": admin_password})
    token = {"Authorization": f"Bearer {r.json()['token']}"}
    assert asha.get("/api/v1/admin/session", headers=token).json()["actor"] == "Asha Rao"
    assert asha.get("/api/v1/admin/projects", headers=token).status_code == 200
    admin.post(f"{PEOPLE}/{someone(admin, 'Asha Rao')['id']}/block")
    assert asha.get("/api/v1/admin/projects", headers=token).status_code == 401
    assert admin.get(PEOPLE).status_code == 200  # the one who blocked them goes on


def test_live_steps_end_with_the_sign_in(signed_in, admin, db, project, monkeypatch):
    """That answer stays open for half an hour, so it has to notice that someone was blocked."""
    inv = Investigation(
        project_id=project["id"],
        title="t",
        description="d",
        agent="rca",
        model_name="m",
        started_by="Asha Rao",
    )
    db.add(inv)
    db.commit()
    monkeypatch.setattr(investigations_api, "PING_SECONDS", 0)
    asha = signed_in(ASHA)
    reading = threading.Thread(
        target=asha.get, args=(f"/api/v1/investigations/{inv.id}/stream",), daemon=True
    )
    reading.start()
    reading.join(3)
    assert reading.is_alive()
    admin.post(f"{PEOPLE}/{someone(admin, 'Asha Rao')['id']}/block")
    reading.join(10)
    assert not reading.is_alive()


# --- Names that were typed before ----------------------------------------------------------------


def test_an_old_typed_name_gets_a_person(client, run_jobs, project, admin, signed_in, db):
    inv = start(client, run_jobs)
    typed = inv["started_by"]
    key = admin.post(KEYS, json={"user_name": f" {typed.upper()} "}).json()["key"]
    page = f"/api/v1/investigations/{inv['id']}"
    asha, ravi = signed_in(ASHA), signed_in(RAVI)
    assert asha.get(page).json()["mine"] is False
    old = admin.get(PEOPLE).json()["typed_names"]
    assert [(n["name"], n["investigations"], n["mcp_keys"]) for n in old] == [(typed, 1, 1)]

    names = f"{PEOPLE}/{someone(admin, 'Asha Rao')['id']}/typed-names"
    linked = admin.post(names, json={"name": f"{typed.lower()} "}).json()
    assert (linked["typed_names"], linked["mcp_keys"]) == ([typed.lower()], 1)
    assert admin.get(PEOPLE).json()["typed_names"] == []
    # It is hers now, and nobody else's. The name on the page stays the one that was typed.
    mine = asha.get(page).json()
    assert (mine["mine"], mine["started_by"]) == (True, typed)
    search = "/api/v1/investigations/search?mine=true"
    assert [i["id"] for i in asha.get(search).json()["items"]] == [inv["id"]]
    assert ravi.get(search).json() == {"items": [], "total": 0}
    assert ravi.get(page).json()["mine"] is False
    refused = ravi.post(f"{page}/cancel")
    assert refused.status_code == 409 and "who started this investigation" in refused.text
    call(
        client, key, "cancel_investigation", investigation_id=inv["id"]
    )  # their old key stands for them too
    again = asha.post(f"{page}/cancel")
    assert again.status_code == 409 and "Nothing is running" in again.text

    # One name, one person.
    ravis = f"{PEOPLE}/{someone(admin, 'Ravi K')['id']}/typed-names"
    taken = admin.post(ravis, json={"name": typed})
    assert taken.status_code == 409 and "belongs to Asha Rao already" in taken.json()["detail"]
    assert admin.delete(ravis, params={"name": typed}).status_code == 404
    assert admin.delete(names, params={"name": typed}).json()["typed_names"] == []
    assert asha.get(page).json()["mine"] is False


def test_typing_someones_name_makes_nothing_theirs(client, run_jobs, project, admin, signed_in):
    """An old investigation of a typed name "Asha Rao" may be anybody's."""
    inv = start(client, run_jobs)
    assert (
        signed_in({**ASHA, "name": inv["started_by"]})
        .get(f"/api/v1/investigations/{inv['id']}")
        .json()["mine"]
        is False
    )


def test_finding_people(signed_in, admin):
    for person in (ASHA, RAVI):
        signed_in(person)

    def names(q):
        return [p["name"] for p in admin.get(PEOPLE, params={"q": q}).json()["people"]]

    # Those with a role first. LUMINA Admin is the shared login.
    assert names("") == ["LUMINA Admin", "Meera Iyer", "Asha Rao", "Ravi K"]
    assert names("ASHA@") == ["Asha Rao"]
    assert names("%") == []
    ravi = someone(admin, "Ravi K")["id"]
    admin.post(f"{PEOPLE}/{ravi}/typed-names", json={"name": "Kay"})
    assert names("kay") == ["Ravi K"]
    page = admin.get(PEOPLE, params={"limit": 1}).json()
    assert (len(page["people"]), page["total"], page["sign_in_on"]) == (1, 4, True)


# --- MCP keys ------------------------------------------------------------------------------------


def test_a_key_belongs_to_a_person(signed_in, admin, client, project, run_jobs, db):
    asha = signed_in(ASHA)
    nobody = admin.post(KEYS, json={"user_name": "Asha Rao"})
    assert nobody.status_code == 422 and "Choose the person" in nobody.json()["detail"]
    who = someone(admin, "Asha Rao")["id"]
    assert admin.post(KEYS, json={"person_id": str(uuid.uuid4())}).status_code == 404
    made = admin.post(KEYS, json={"person_id": who, "note": "laptop"}).json()
    assert (made["user_name"], made["person_id"], made["state"]) == ("Asha Rao", who, "active")

    started = call(
        client,
        made["key"],
        "start_investigation",
        project=project["key"],
        description="Upload stops after the token expires.",
        agent="fta",
    )
    inv = asha.get(f"/api/v1/investigations/{started['id']}").json()
    assert (inv["started_by"], inv["mine"]) == ("Asha Rao", True)


def test_a_key_rests_when_its_person_stays_away(signed_in, admin, client, browser, company, db):
    signed_in(ASHA)
    who = someone(admin, "Asha Rao")["id"]
    key = admin.post(KEYS, json={"person_id": who}).json()["key"]

    def went_by(days: int) -> None:
        """Asha signed in, and company sign-in was switched on, so many days ago."""
        then = datetime.now(UTC) - timedelta(days=days)
        db.execute(update(Person).where(Person.id == who).values(last_sign_in_at=then))
        row = db.get(AppSetting, "sign_in", populate_existing=True)
        row.value = {**row.value, "on_since": then.isoformat()}
        db.commit()

    went_by(89)
    assert rpc(client, key, "tools/list").status_code == 200
    went_by(91)
    refused = rpc(client, key, "tools/list")
    assert refused.status_code == 401 and "in the browser once" in refused.json()["error"]
    assert admin.get(KEYS).json()[0]["state"] == "asleep"
    go_in(browser(), company)
    assert rpc(client, key, "tools/list").status_code == 200

    went_by(91)
    admin.post(f"{SETTINGS}/mode", json={"mode": "off"})
    assert rpc(client, key, "tools/list").status_code == 200  # as before there was a sign-in
    admin.post(f"{SETTINGS}/mode", json={"mode": "on"})
    assert rpc(client, key, "tools/list").status_code == 200  # the days count from now


def test_an_old_key_of_nobody_stops_after_a_while(signed_in, admin, client, db):
    key = admin.post(KEYS, json={"user_name": "Ravi"}).json()["key"]
    signed_in(ASHA)
    row = admin.get(KEYS).json()[0]
    until = datetime.fromisoformat(row["works_until"]) - datetime.now(UTC)
    assert (row["state"], row["person_id"], until.days) == ("active", None, 89)
    assert rpc(client, key, "tools/list").status_code == 200
    setting = db.get(AppSetting, "sign_in", populate_existing=True)
    then = datetime.now(UTC) - timedelta(days=91)
    setting.value = {**setting.value, "on_since": then.isoformat()}
    db.commit()
    refused = rpc(client, key, "tools/list")
    assert refused.status_code == 401 and "belongs to nobody" in refused.json()["error"]
    assert "/guide/mcp" in refused.json()["error"]


# --- One's own keys (F-59) -----------------------------------------------------------------------


def test_everyone_makes_their_own_keys(signed_in, admin, client, project, db):
    asha, ravi = signed_in(ASHA), signed_in(RAVI)
    assert asha.get(MINE).json() == {"can_make": True, "keys": []}
    made = asha.post(MINE, json={"note": " my laptop "}).json()
    assert made["key"].startswith("lmn_") and made["prefix"] == made["key"][:12]
    assert call(client, made["key"], "list_projects")["you"] == "Asha Rao"
    second = asha.post(MINE, json={}).json()  # another computer
    listed = asha.get(MINE).json()["keys"]
    assert [(k["id"], k["note"], bool(k["last_used_at"])) for k in listed] == [
        (made["id"], "my laptop", True),
        (second["id"], "", False),
    ]
    assert made["key"] not in str(listed) and "key" not in listed[0]

    # Nobody else sees or removes them, but a LUMINA Admin does. The key itself is hers alone.
    assert ravi.get(MINE).json()["keys"] == []
    assert ravi.post(f"{MINE}/{made['id']}/revoke").status_code == 404
    everyones = admin.get(KEYS)
    assert [(k["user_name"], k["by_themselves"]) for k in everyones.json()] == [
        ("Asha Rao", True),
        ("Asha Rao", True),
    ]
    assert made["key"] not in everyones.text
    given = admin.post(KEYS, json={"person_id": someone(admin, "Ravi K")["id"]}).json()
    assert (given["by_themselves"], given["opens_nothing"]) == (False, False)
    assert [k["id"] for k in ravi.get(MINE).json()["keys"]] == [given["id"]]

    assert asha.post(f"{MINE}/{made['id']}/revoke").status_code == 204
    assert asha.post(f"{MINE}/{made['id']}/revoke").status_code == 404
    assert rpc(client, made["key"], "tools/list").status_code == 401
    assert rpc(client, second["key"], "tools/list").status_code == 200
    assert [k["id"] for k in asha.get(MINE).json()["keys"]] == [second["id"]]
    lines = db.scalars(select(AuditEvent).where(AuditEvent.entity_id == made["id"])).all()
    assert [(e.action, e.actor, e.actor_role) for e in lines] == [
        ("mcp_key.create", "Asha Rao", "user"),
        ("mcp_key.revoke", "Asha Rao", "user"),
    ]
    assert all(str(e.actor_id) == someone(admin, "Asha Rao")["id"] for e in lines)
    assert made["key"] not in str([(e.before, e.after, e.summary) for e in lines])


def test_another_site_makes_no_key(signed_in):
    asha = signed_in(ASHA)
    del asha.headers["X-Lumina-Web"]
    assert asha.post(MINE, json={}).status_code == 403


def test_nobody_makes_a_key_with_a_typed_name(client, admin):
    typed = {"X-Lumina-User": "Asha Rao"}
    admin.post(KEYS, json={"user_name": "Asha Rao"})
    assert client.get(MINE, headers=typed).json() == {"can_make": False, "keys": []}
    refused = client.post(MINE, json={}, headers=typed)
    assert refused.status_code == 403
    assert admin.get(f"{KEYS}/makers").json() == {"makers": "everyone"}
    refused = admin.put(f"{KEYS}/makers", json={"makers": "admins"})
    assert refused.status_code == 409 and "company sign-in" in refused.json()["detail"]


def test_only_lumina_admins_make_keys(signed_in, admin, client, db):
    asha = signed_in(ASHA)
    first = asha.post(MINE, json={}).json()
    assert asha.put(f"{KEYS}/makers", json={"makers": "admins"}).status_code == 401
    for _ in range(2):  # the second time changes nothing
        r = admin.put(f"{KEYS}/makers", json={"makers": "admins"})
        assert r.json() == {"makers": "admins"}
    assert asha.get(MINE).json()["can_make"] is False
    refused = asha.post(MINE, json={})
    assert refused.status_code == 403 and "Ask your LUMINA Admin" in refused.json()["detail"]
    # Those that people have go on, and whoever loses one can still stop it.
    assert rpc(client, first["key"], "tools/list").status_code == 200
    assert asha.post(f"{MINE}/{first['id']}/revoke").status_code == 204
    assert admin.post(KEYS, json={"person_id": someone(admin, "Asha Rao")["id"]}).is_success
    lines = db.scalars(select(AuditEvent).where(AuditEvent.action == "mcp_key.makers")).all()
    assert [(e.before, e.after) for e in lines] == [({"makers": "everyone"}, {"makers": "admins"})]
    admin.put(f"{KEYS}/makers", json={"makers": "everyone"})
    assert asha.get(MINE).json()["can_make"] is True


def test_the_key_of_a_name_that_is_theirs_now(signed_in, admin):
    old = admin.post(KEYS, json={"user_name": "Ash"}).json()
    asha = signed_in(ASHA)
    assert asha.get(MINE).json()["keys"] == []
    who = someone(admin, "Asha Rao")["id"]
    assert admin.post(f"{PEOPLE}/{who}/typed-names", json={"name": "Ash"}).is_success
    assert [k["id"] for k in asha.get(MINE).json()["keys"]] == [old["id"]]
    assert asha.post(f"{MINE}/{old['id']}/revoke").status_code == 204


def test_a_login_without_a_company_account_has_no_key_of_its_own(signed_in, admin):
    signed_in(ASHA)  # switches company sign-in on
    assert admin.get(MINE).json() == {"can_make": False, "keys": []}
    refused = admin.post(MINE, json={})
    assert refused.status_code == 403 and "company account" in refused.json()["detail"]
