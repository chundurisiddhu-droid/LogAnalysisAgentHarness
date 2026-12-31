"""An ID and a password for each LUMINA Admin, Project Admin and Graph Manager (F-40)."""

from datetime import UTC, datetime, timedelta

import pytest
from conftest import ADMIN_PASSWORD, LOGIN, USER, add_person, sign_in
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from lumina import cli
from lumina.api.logins import _Throttle
from lumina.main import create_app
from lumina.models import AdminSession, AuditEvent, Login, Person, Project
from lumina.security import hash_password, verify_password
from lumina.services import logins

PEOPLE = "/api/v1/admin/people"
SESSION = "/api/v1/admin/session"


@pytest.fixture
def other(db, project) -> dict:
    """A second project."""
    row = Project(key="TOY", name="Toyota", tracker_type="jira", created_by="t")
    db.add(row)
    db.commit()
    return {"id": str(row.id), "key": "TOY"}


def try_in(client, login_id: str, password: str, **more):
    return client.post(
        LOGIN, json={"login_id": login_id, "password": password, **more}, headers=USER
    )


def body(name: str, login_id: str, *roles, admin=False, password="a first password") -> dict:
    return {
        "name": name,
        "login_id": login_id,
        "password": password,
        "admin": admin,
        "roles": [{"project_id": p["id"], "role": role} for p, role in roles],
    }


def someone(client, headers, name: str) -> dict:
    return next(
        p for p in client.get(PEOPLE, headers=headers).json()["people"] if p["name"] == name
    )


def test_password_hash_round_trip():
    stored = hash_password("a long password")
    assert stored.startswith("scrypt$")
    assert verify_password("a long password", stored)
    assert not verify_password("another password", stored)
    assert not verify_password("a long password", "garbage")


# --- The first login, on the server ------------------------------------------------------------


def test_status_says_when_nobody_can_sign_in(client):
    status = client.get("/api/v1/admin/status").json()
    assert status == {"has_login": False}
    assert try_in(client, "admin", "anything").status_code == 401


def test_the_password_from_the_settings_makes_the_first_login_once(client, db):
    assert logins.ensure_first(db, "first password here")
    assert not logins.ensure_first(db, "second password here")
    status = client.get("/api/v1/admin/status").json()
    assert status == {"has_login": True}
    assert client.get(SESSION, headers=sign_in(client, "admin", "first password here")).json()[
        "shared"
    ]


def test_a_short_password_in_the_settings_is_skipped_not_fatal(settings):
    settings.admin_password = "short"
    settings.migrate_on_start = True
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/v1/admin/status").json()["has_login"] is False


def test_the_console_always_lets_someone_in(client, admin_headers, project, settings, monkeypatch):
    """Forgotten, blocked, or without the role: `lumina set-admin-password` repairs it."""
    lena = add_person(client, admin_headers, "Lena", "lena", (project, "graph_manager"))
    assert client.post(f"{PEOPLE}/{lena['id']}/block", headers=admin_headers).status_code == 200
    assert try_in(client, "lena", lena["password"]).status_code == 403

    def console(password: str, *args: str) -> int:
        monkeypatch.setattr("sys.stdin", iter_lines(password))
        home = ["--home", str(settings.home)]
        return cli.main(["set-admin-password", "--password-stdin", *home, *args])

    assert console("short", "--id", "lena") == 1
    assert console("from the console", "--id", "Lena") == 0
    headers = sign_in(client, "lena", "from the console")
    assert client.get(SESSION, headers=headers).json()["actor"] == "Lena"
    assert console("from the console", "--id", "siddhu", "--name", "Siddhu") == 0
    here = client.get(SESSION, headers=sign_in(client, "siddhu", "from the console")).json()
    assert (here["actor"], here["shared"]) == ("Siddhu", False)
    assert console("another one here") == 0  # without an ID: admin
    assert client.get(SESSION, headers=admin_headers).status_code == 401
    sign_in(client, "admin", "another one here")


def iter_lines(text: str):
    class Lines:
        def readline(self) -> str:
            return text + "\n"

    return Lines()


# --- Signing in --------------------------------------------------------------------------------


def test_admin_routes_need_a_sign_in(client):
    for path in ("/api/v1/admin/projects", "/api/v1/admin/models", "/api/v1/admin/audit", PEOPLE):
        assert client.get(path).status_code == 401
        bad = client.get(path, headers={"Authorization": "Bearer not-a-token"})
        assert bad.status_code == 401


def test_a_new_person_chooses_their_own_password_first(client, admin_headers, project, db):
    made = client.post(
        PEOPLE,
        json=body("Asha Rao", " Asha.Rao ", (project, "project_admin")),
        headers=admin_headers,
    )
    assert made.status_code == 201
    assert made.json()["login"]["login_id"] == "asha.rao" and made.json()["login"]["must_change"]
    assert made.json()["roles"][0]["given_by"] == "Test User" and made.json()["company"] is False

    # The first password opens nothing but this.
    first = try_in(client, "ASHA.RAO", "a first password").json()
    assert (first["must_change"], first["token"], first["name"]) == (True, None, "Asha Rao")
    assert (
        db.scalar(select(AdminSession).where(AdminSession.person_id == made.json()["id"])) is None
    )
    short = try_in(client, "asha.rao", "a first password", new_password="short")
    assert short.status_code == 422
    same = try_in(client, "asha.rao", "a first password", new_password="a first password")
    assert same.status_code == 422 and "another password" in same.json()["detail"]

    done = try_in(client, "asha.rao", "a first password", new_password="only Asha knows this")
    assert done.json()["token"] and done.json()["must_change"] is False
    assert [(r["project_key"], r["role"]) for r in done.json()["roles"]] == [
        ("SUZ", "project_admin")
    ]
    assert try_in(client, "asha.rao", "a first password").status_code == 401
    who = someone(client, admin_headers, "Asha Rao")
    assert who["login"]["must_change"] is False and who["signed_in"] is True


def test_what_they_do_is_recorded_under_their_own_name(client, admin_headers, project, db):
    """Not under the name that is typed in this browser."""
    asha = add_person(client, admin_headers, "Asha Rao", "asha", (project, "project_admin"))
    file = "/api/v1/agent-setup/SUZ/draft/file?path=AGENTS.md"
    client.put(file, json={"content": "Use UTC."}, headers=asha["headers"])
    client.post("/api/v1/agent-setup/SUZ/publish", json={"note": ""}, headers=asha["headers"])
    page = client.get("/api/v1/agent-setup/SUZ", headers=asha["headers"]).json()
    assert page["versions"][0]["created_by"] == "Asha Rao"
    line = db.scalar(select(AuditEvent).order_by(AuditEvent.id.desc()))
    assert (line.actor, str(line.actor_id)) == ("Asha Rao", asha["id"])
    # A shared login says nothing about who it is, so the typed name is all there is.
    client.patch(
        f"/api/v1/admin/projects/{project['id']}", json={"name": "Suz"}, headers=admin_headers
    )
    line = db.scalar(select(AuditEvent).order_by(AuditEvent.id.desc()))
    assert (line.actor, line.actor_id) == ("Test User", None)


def test_a_shared_login_needs_a_name_and_a_personal_one_does_not(client, admin_headers):
    lena = add_person(client, admin_headers, "Lena", "lena", admin=True)
    shared = client.post(LOGIN, json={"login_id": "admin", "password": ADMIN_PASSWORD})
    assert (shared.json()["name_needed"], shared.json()["token"]) == (True, None)
    own = client.post(LOGIN, json={"login_id": "lena", "password": lena["password"]})
    assert own.status_code == 200 and own.json()["token"]


def test_the_browser_hears_what_a_login_opens_now(client, admin_headers, project, other):
    """Roles come and go while someone is logged in, and nobody else hears who the admins are."""
    session = "/api/v1/auth/session"
    lena = add_person(client, admin_headers, "Lena", "lena", admin=True)
    pia = add_person(client, admin_headers, "Pia", "pia", (project, "project_admin"))
    state = client.get(session, headers=pia["headers"]).json()
    assert (state["company"], state["name"]) == (False, None)
    login = state["login"]
    assert (login["name"], login["admin"], login["token"]) == ("Pia", False, None)
    assert [(r["project_key"], r["role"]) for r in login["roles"]] == [("SUZ", "project_admin")]
    assert login["roles"][0]["given_by"] == "Test User" and login["expires_at"]
    assert state["lumina_admins"] == ["Lena"]  # not the login that several people use

    role = f"{PEOPLE}/{pia['id']}/role"
    give = {"project_id": other["id"], "role": "graph_manager"}
    assert client.put(role, json=give, headers=lena["headers"]).status_code == 200
    login = client.get(session, headers=pia["headers"]).json()["login"]
    assert [r["project_key"] for r in login["roles"]] == ["SUZ", "TOY"]

    for headers in (USER, {"Authorization": "Bearer nothing"}):
        state = client.get(session, headers=headers).json()
        assert (state["login"], state["lumina_admins"]) == (None, [])


def test_one_sign_in_opens_all_their_projects(client, admin_headers, project, other):
    asha = add_person(
        client, admin_headers, "Asha", "asha", (project, "project_admin"), (other, "graph_manager")
    )

    def access(path: str, headers) -> str | None:
        found = client.get(path, headers=headers).json()["access"]
        return found and found["role"]

    assert access("/api/v1/projects/SUZ/graphs", asha["headers"]) == "project_admin"
    assert access("/api/v1/agent-setup/SUZ", asha["headers"]) == "project_admin"
    assert access("/api/v1/projects/TOY/graphs", asha["headers"]) == "graph_manager"
    assert access("/api/v1/agent-setup/TOY", asha["headers"]) is None

    # A project can have several of each, and a change of roles counts at once.
    ravi = add_person(client, admin_headers, "Ravi", "ravi", (project, "project_admin"))
    assert access("/api/v1/agent-setup/SUZ", ravi["headers"]) == "project_admin"
    role = {"project_id": project["id"], "role": None}
    client.put(f"{PEOPLE}/{asha['id']}/role", json=role, headers=admin_headers)
    assert access("/api/v1/agent-setup/SUZ", asha["headers"]) is None
    assert access("/api/v1/agent-setup/SUZ", ravi["headers"]) == "project_admin"
    client.put(f"{PEOPLE}/{asha['id']}/role", json={"role": "lumina_admin"}, headers=admin_headers)
    assert access("/api/v1/agent-setup/SUZ", asha["headers"]) == "lumina_admin"
    assert client.get(PEOPLE, headers=asha["headers"]).status_code == 200


def test_a_sign_in_ends(client, admin_headers, db):
    assert client.get(SESSION, headers=admin_headers).json()["actor"] == "Test User"
    assert client.post("/api/v1/auth/logout", headers=admin_headers).status_code == 204
    assert client.get(SESSION, headers=admin_headers).status_code == 401
    headers = sign_in(client, "admin", ADMIN_PASSWORD)
    db.execute(update(AdminSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    db.commit()
    assert client.get(SESSION, headers=headers).status_code == 401


def test_a_wrong_id_and_a_wrong_password_look_the_same(client, admin_headers, db):
    wrong_id, wrong_password = try_in(client, "my secret", "x"), try_in(client, "admin", "x")
    assert wrong_id.status_code == wrong_password.status_code == 401
    assert wrong_id.json() == wrong_password.json()
    lines = db.scalars(select(AuditEvent).where(AuditEvent.action == "login.failed")).all()
    # People type their password into the wrong field, so an ID that doesn't exist isn't kept.
    assert [(line.entity_id, line.summary) for line in lines] == [
        ("", "Wrong ID"),
        ("admin", "Wrong password for the login admin"),
    ]


def test_guessing_is_slowed_down_for_that_id_only(client, admin_headers):
    lena = add_person(client, admin_headers, "Lena", "lena", admin=True)
    for _ in range(10):
        assert try_in(client, "admin", "wrong").status_code == 401
    refused = try_in(client, "admin", ADMIN_PASSWORD)
    assert refused.status_code == 429 and "Retry-After" in refused.headers
    assert try_in(client, "lena", lena["password"]).status_code == 200


def test_guessing_at_many_ids_is_slowed_down_too():
    throttle = _Throttle(per_id=2, overall=4)
    for who in ("a", "b", "c"):
        throttle.failed(who)
    assert throttle.retry_after("a") == 0
    throttle.failed("a")
    assert throttle.retry_after("a") > 0 and throttle.retry_after("new") > 0
    throttle.passed("a")
    assert throttle.retry_after("a") == 0


# --- Passwords ----------------------------------------------------------------------------------


def test_changing_ones_password_ends_the_other_sign_ins(client, admin_headers, project):
    asha = add_person(client, admin_headers, "Asha", "asha", (project, "graph_manager"))
    elsewhere = sign_in(client, "asha", asha["password"])
    change = {"current_password": asha["password"], "new_password": "a brand new password"}

    def put(**values):
        return client.post(
            "/api/v1/auth/password", json={**change, **values}, headers=asha["headers"]
        )

    assert put(current_password="not it").status_code == 403
    assert put(new_password="short").status_code == 422
    page = "/api/v1/projects/SUZ/graphs"
    assert client.get(page, headers=elsewhere).json()["access"]
    assert put().status_code == 204
    assert client.get(page, headers=asha["headers"]).json()["access"]
    assert client.get(page, headers=elsewhere).json()["access"] is None
    assert try_in(client, "asha", asha["password"]).status_code == 401
    sign_in(client, "asha", "a brand new password")
    assert client.post("/api/v1/auth/password", json=change, headers=USER).status_code == 401


def test_a_forgotten_password(client, admin_headers, project):
    asha = add_person(client, admin_headers, "Asha", "asha", (project, "graph_manager"))
    lena = add_person(client, admin_headers, "Lena", "lena", admin=True)
    path, new = f"{PEOPLE}/{asha['id']}/password", {"password": "a second password"}
    assert client.put(path, json=new, headers=asha["headers"]).status_code == 403
    assert client.put(path, json=new, headers=lena["headers"]).json()["login"]["must_change"]
    page = client.get("/api/v1/projects/SUZ/graphs", headers=asha["headers"]).json()
    assert page["access"] is None and page["signed_in_as"] is None
    assert try_in(client, "asha", asha["password"]).status_code == 401
    assert try_in(client, "asha", "a second password").json()["must_change"] is True
    own = client.put(f"{PEOPLE}/{lena['id']}/password", json=new, headers=lena["headers"])
    assert own.status_code == 409 and "My password" in own.json()["detail"]
    # Nobody has to choose their own for a login that several people use.
    admin = someone(client, admin_headers, "LUMINA Admin")
    path = f"{PEOPLE}/{admin['id']}/password"
    assert client.put(path, json=new, headers=lena["headers"]).json()["login"]["shared"] is True
    assert try_in(client, "admin", "a second password").json()["must_change"] is False


def test_one_of_many_cannot_change_the_password_of_a_projects_shared_login(
    client, admin_headers, db, project
):
    suz = add_person(client, admin_headers, "Suzuka", "suz-graph", (project, "graph_manager"))
    db.execute(update(Login).where(Login.login_id == "suz-graph").values(shared=True))
    db.commit()
    change = {"current_password": suz["password"], "new_password": "a brand new password"}
    refused = client.post("/api/v1/auth/password", json=change, headers=suz["headers"])
    assert refused.status_code == 403 and "Several people" in refused.json()["detail"]
    change["current_password"] = ADMIN_PASSWORD
    path = "/api/v1/auth/password"
    assert client.post(path, json=change, headers=admin_headers).status_code == 204


def test_no_password_reaches_the_audit_log(client, admin_headers, project):
    asha = add_person(client, admin_headers, "Asha", "asha", (project, "graph_manager"))
    new = {"password": "a second password"}
    client.put(f"{PEOPLE}/{asha['id']}/password", json=new, headers=admin_headers)
    events = client.get("/api/v1/admin/audit", headers=admin_headers).json()["events"]
    assert {"person.add", "person.password", "person.role", "login.sign_in"} <= {
        e["action"] for e in events
    }
    for secret in (ADMIN_PASSWORD, "a first password", asha["password"], "a second password"):
        assert secret not in str(events)


# --- Making, blocking, removing ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("values", "code", "says"),
    [
        ({"login_id": "a"}, 422, "2 to 64 characters"),
        ({"login_id": "asha rao"}, 422, "2 to 64 characters"),
        ({"login_id": "Admin"}, 409, "is taken"),
        ({"name": "  "}, 422, "Type the person's name"),
        ({"password": "short"}, 422, "at least 10"),
        ({"admin": False}, 422, "Choose what the person looks after"),
        ({"roles": [{"project_id": "0" * 32, "role": "project_admin"}]}, 404, "doesn't exist"),
    ],
)
def test_what_a_new_person_needs(client, admin_headers, db, values, code, says):
    refused = client.post(
        PEOPLE, json={**body("Asha", "asha", admin=True), **values}, headers=admin_headers
    )
    assert refused.status_code == code and says in refused.json()["detail"]
    assert db.scalars(select(Login.login_id)).all() == ["admin"]


def test_a_blocked_login_opens_nothing(client, admin_headers, project):
    asha = add_person(client, admin_headers, "Asha", "asha", (project, "graph_manager"))
    lena = add_person(client, admin_headers, "Lena", "lena", admin=True)
    assert client.post(f"{PEOPLE}/{lena['id']}/block", headers=lena["headers"]).status_code == 409
    blocked = client.post(f"{PEOPLE}/{asha['id']}/block", headers=lena["headers"]).json()
    assert blocked["blocked_by"] == "Lena" and blocked["signed_in"] is False
    page = "/api/v1/projects/SUZ/graphs"
    assert client.get(page, headers=asha["headers"]).json()["access"] is None
    refused = try_in(client, "asha", asha["password"])
    assert refused.status_code == 403 and "blocked" in refused.json()["detail"]
    assert try_in(client, "asha", "wrong").status_code == 401  # says so only to who knows it
    # Asha may know the password of the shared login, so its sign-ins ended too.
    assert client.get(SESSION, headers=admin_headers).status_code == 401
    client.post(f"{PEOPLE}/{asha['id']}/unblock", headers=lena["headers"])
    again = sign_in(client, "asha", asha["password"])
    assert client.get(page, headers=again).json()["access"]["role"] == "graph_manager"


def test_a_removed_login_makes_its_id_free(client, admin_headers, project, db):
    asha = add_person(client, admin_headers, "Asha", "asha", (project, "graph_manager"))
    removed = client.delete(f"{PEOPLE}/{asha['id']}/login", headers=admin_headers)
    assert removed.status_code == 204
    assert try_in(client, "asha", asha["password"]).status_code == 401
    page = client.get("/api/v1/projects/SUZ/graphs", headers=asha["headers"]).json()
    assert page["access"] is None and page["signed_in_as"] is None
    names = [p["name"] for p in client.get(PEOPLE, headers=admin_headers).json()["people"]]
    assert names == ["LUMINA Admin"]
    assert db.get(Person, asha["id"]).name == "Asha"  # the audit log points to her
    assert client.delete(f"{PEOPLE}/{asha['id']}/login", headers=admin_headers).status_code == 404
    new = add_person(client, admin_headers, "Asha", "asha", (project, "graph_manager"))
    assert new["id"] != asha["id"]


def test_someone_can_always_open_lumina_admin(client, admin_headers, project):
    """From the shared login to personal ones, without a moment in which nobody gets in."""
    admin = someone(client, admin_headers, "LUMINA Admin")
    own = client.delete(f"{PEOPLE}/{admin['id']}/login", headers=admin_headers)
    assert own.status_code == 409 and "signed in with this login" in own.json()["detail"]
    lena = add_person(client, admin_headers, "Lena", "lena", admin=True)
    assert (
        client.delete(f"{PEOPLE}/{admin['id']}/login", headers=lena["headers"]).status_code == 204
    )
    assert client.get(SESSION, headers=admin_headers).status_code == 401
    assert client.get("/api/v1/admin/status").json() == {"has_login": True}

    role = f"{PEOPLE}/{lena['id']}/role"
    last = client.put(role, json={"role": None}, headers=lena["headers"])
    assert last.status_code == 409 and "only login that opens LUMINA Admin" in last.json()["detail"]
    siddhu = add_person(client, lena["headers"], "Siddhu", "siddhu", admin=True)
    assert client.put(role, json={"role": None}, headers=siddhu["headers"]).status_code == 200
    assert client.get(SESSION, headers=lena["headers"]).status_code == 403


def test_finding_someone_by_their_id(client, admin_headers, project):
    add_person(client, admin_headers, "Asha Rao", "uid4711", (project, "graph_manager"))

    def names(**params) -> list[str]:
        found = client.get(PEOPLE, params=params, headers=admin_headers).json()["people"]
        return [p["name"] for p in found]

    assert names(q="UID47") == ["Asha Rao"] and names(q="nobody") == []
    assert names(project_id=project["id"]) == ["Asha Rao"]
