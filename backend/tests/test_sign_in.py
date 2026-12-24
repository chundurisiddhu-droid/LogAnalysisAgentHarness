"""Company sign-in (F-37): the way to the company and back, what is refused, and the switch."""

import datetime as dt
import json
import uuid
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from oidc_service import ASHA, CLIENT_ID, ISSUER, LUMINA, RAVI, SECRET, SignInService, make_key
from sqlalchemy import select, update

from lumina import cli, oidc
from lumina.main import create_app
from lumina.models import AppSetting, AuditEvent, Person, SignIn
from lumina.services import sign_in, uploads

AUTH = "/api/v1/auth"
SETTINGS = "/api/v1/admin/company-sign-in"
WEB = {"X-Lumina-Web": "1"}
VALUES = {"address": LUMINA, "issuer": ISSUER, "client_id": CLIENT_ID, "credential": SECRET}


@pytest.fixture
def company(monkeypatch) -> SignInService:
    service = SignInService()
    monkeypatch.setattr(oidc, "transport", service.transport)
    oidc.forget()
    return service


@pytest.fixture
def browser(settings):
    """A new browser each time: no cookies, HTTPS, and it shows where it is sent."""
    app = create_app(settings)
    with TestClient(app):  # starts and stops LUMINA once

        def make() -> TestClient:
            return TestClient(app, base_url=LUMINA, follow_redirects=False)

        yield make


@pytest.fixture
def admin(browser, admin_password) -> TestClient:
    b = browser()
    r = b.post(
        "/api/v1/admin/sign-in", json={"password": admin_password}, headers={"X-Lumina-User": "Ana"}
    )
    b.headers.update({"Authorization": f"Bearer {r.json()['token']}", "X-Lumina-User": "Ana"})
    return b


def try_it(admin: TestClient, company: SignInService, person=ASHA) -> dict:
    url = admin.post(f"{SETTINGS}/try", headers={"Origin": LUMINA}).json()["url"]
    back = admin.get(company.sign_in(url, person))
    assert back.headers["location"] == "/admin/sign-in"
    return admin.get(SETTINGS).json()["test"]


def switch_on(admin: TestClient, company: SignInService, **values) -> None:
    assert admin.put(SETTINGS, json={**VALUES, **values}).status_code == 200
    assert admin.post(f"{SETTINGS}/mode", json={"mode": "test"}).status_code == 200
    assert try_it(admin, company)["ok"]
    assert admin.post(f"{SETTINGS}/mode", json={"mode": "on"}).status_code == 200


def go_in(b: TestClient, company: SignInService, person=ASHA, to="/"):
    """Sign in and return LUMINA's answer to the browser that comes back."""
    away = b.get(f"{AUTH}/sign-in", params={"to": to})
    assert away.status_code == 302 and away.headers["cache-control"] == "no-store"
    return b.get(company.sign_in(away.headers["location"], person))


def problem(answer) -> str:
    where = urlsplit(answer.headers["location"])
    assert where.path == "/signed-out", answer.headers["location"]
    return parse_qs(where.query)["problem"][0]


# --- The normal way ------------------------------------------------------------------------------


def test_off_changes_nothing(browser, company):
    b = browser()
    assert b.get(f"{AUTH}/session").json()["company"] is False
    assert b.get(f"{AUTH}/sign-in?to=/active").headers["location"] == "/active"
    assert b.get("/api/v1/me", headers={"X-Lumina-User": "Ana"}).json() == {"name": "Ana"}
    assert company.asked == []


def test_someone_signs_in_and_out(browser, admin, company, db):
    switch_on(admin, company)
    b = browser()
    state = b.get(f"{AUTH}/session").json()
    assert (state["company"], state["name"], state["address"]) == (True, None, LUMINA)
    closed = b.get("/api/v1/investigations", headers={"X-Lumina-User": "Ana"})
    assert closed.status_code == 401 and closed.headers["x-lumina-sign-in"] == "required"

    link = "/investigations/42/report/2#ft-E3"
    answer = go_in(b, company, to=link)
    assert answer.headers["location"] == link
    cookie = next(c for c in answer.headers.get_list("set-cookie") if "__Host-lumina=" in c)
    for rule in ("HttpOnly", "Secure", "SameSite=lax", "Path=/", "Max-Age=43200"):
        assert rule in cookie
    assert "Domain" not in cookie

    # The name is the one of the company account, whatever the browser claims.
    assert b.get("/api/v1/me", headers={"X-Lumina-User": "Ravi%20K"}).json() == {"name": "Asha Rao"}
    assert b.get(f"{AUTH}/session").json()["email"] == "asha@example.com"
    person = db.scalar(select(Person))
    assert (person.issuer, person.subject, person.name) == (ISSUER, "u-1", "Asha Rao")
    row = db.scalar(select(SignIn))
    assert b.cookies["__Host-lumina"] not in (row.token_hash, str(row.id))

    out = b.post(f"{AUTH}/sign-out", headers=WEB)
    assert urlsplit(out.json()["company_url"]).path == "/company/logout"
    assert b.get("/api/v1/me").status_code == 401
    db.refresh(row)
    assert row.ended_at is not None


def test_a_change_needs_the_web_apps_own_header(browser, admin, company, project):
    """Another site can make the browser send the cookie, but not the header."""
    switch_on(admin, company)
    b = browser()
    go_in(b, company)
    body = {"project_key": project["key"], "filename": "a.log", "size": 1}
    refused = b.post("/api/v1/uploads", json=body)
    assert refused.status_code == 403 and "X-Lumina-Web" in refused.json()["detail"]
    assert b.post(f"{AUTH}/sign-out").status_code == 403
    assert b.post("/api/v1/uploads", json=body, headers=WEB).status_code == 201


def test_the_name_follows_the_company_account(browser, admin, company, db):
    switch_on(admin, company)
    go_in(browser(), company)
    b = browser()
    go_in(b, company, {**ASHA, "name": "  Asha\n Miller "})
    assert b.get("/api/v1/me").json() == {"name": "Asha Miller"}
    assert db.scalars(select(Person.name)).all() == ["Asha Miller"]  # still one person


@pytest.mark.parametrize(
    ("sent", "userinfo", "field", "name", "name_from"),
    [
        ({"name": "Asha Rao"}, None, "name", "Asha Rao", "name"),
        (
            {"name": "arao", "displayName": "Asha Rao"},
            None,
            "displayName",
            "Asha Rao",
            "displayName",
        ),
        (
            {"given_name": "Asha", "family_name": "Rao"},
            None,
            "name",
            "Asha Rao",
            "given_name, family_name",
        ),
        # A service that keeps the ID token small has the name at another address.
        ({}, {"sub": "u-1", "name": "Asha Rao"}, "name", "Asha Rao", "name"),
        ({}, {"sub": "someone else", "name": "Eve"}, "name", "arao", "preferred_username"),
        # The login name only when there is nothing better, and the test page says so.
        ({}, None, "name", "arao", "preferred_username"),
    ],
)
def test_where_the_name_comes_from(admin, company, sent, userinfo, field, name, name_from):
    company.userinfo = userinfo
    admin.put(SETTINGS, json={**VALUES, "name_field": field})
    admin.post(f"{SETTINGS}/mode", json={"mode": "test"})
    test = try_it(admin, company, {"sub": "u-1", "preferred_username": "arao", **sent})
    assert (test["name"], test["name_from"]) == (name, name_from)


def test_two_tabs_can_sign_in_at_the_same_time(browser, admin, company):
    switch_on(admin, company)
    b = browser()
    first = b.get(f"{AUTH}/sign-in?to=/active").headers["location"]
    second = b.get(f"{AUTH}/sign-in?to=/new").headers["location"]
    assert b.get(company.sign_in(first, ASHA)).headers["location"] == "/active"
    assert b.get(company.sign_in(second, ASHA)).headers["location"] == "/new"
    assert [c for c in b.cookies if c.startswith("__Host-lumina-try")] == []


# --- What is refused -----------------------------------------------------------------------------


def wrong_key(service: SignInService):
    def make(person, nonce):
        return jwt.encode(service.id_token(person, nonce), make_key(), "RS256", {"kid": "k1"})

    return make


def with_the_secret(service: SignInService):
    """Signed with something LUMINA and the service both know: anyone with the secret could."""

    def make(person, nonce):
        return jwt.encode(service.id_token(person, nonce), SECRET.ljust(32, "x"), "HS256")

    return make


def unsigned(service: SignInService):
    return lambda person, nonce: jwt.encode(service.id_token(person, nonce), None, "none")


@pytest.mark.parametrize(
    ("claims", "token"),
    [
        ({"iss": "https://sign-in.example.com/other"}, None),
        ({"aud": "another-app"}, None),
        ({"aud": [CLIENT_ID, "another-app"], "azp": "another-app"}, None),
        ({"aud": [CLIENT_ID, "another-app"]}, None),  # doesn't say which of the two asked
        ({"azp": "another-app"}, None),
        ({"exp": 1_700_000_000}, None),
        ({"exp": None}, None),
        ({"nonce": "of another sign-in"}, None),
        ({"nonce": None}, None),
        ({"sub": None}, None),
        ({"sub": ""}, None),
        ({}, wrong_key),
        ({}, with_the_secret),
        ({}, unsigned),
        ({}, lambda _: lambda *_: ""),
        ({}, lambda _: lambda *_: "not.a.token"),
    ],
)
def test_a_wrong_id_token_lets_nobody_in(browser, admin, company, db, claims, token):
    switch_on(admin, company)
    company.claims = claims
    if token:
        company.make_token = token(company)
    b = browser()
    assert problem(go_in(b, company)) == "failed"
    assert "__Host-lumina" not in b.cookies and db.scalar(select(SignIn)) is None


def test_an_answer_that_this_browser_did_not_start(browser, admin, company):
    """Somebody else's link must not sign this browser in as somebody else."""
    switch_on(admin, company)
    eve, victim = browser(), browser()
    link = company.sign_in(eve.get(f"{AUTH}/sign-in").headers["location"], RAVI)
    assert problem(victim.get(link)) == "expired"
    assert problem(victim.get(f"{AUTH}/callback")) == "expired"
    assert problem(victim.get(f"{AUTH}/callback?code=1&state=x")) == "expired"
    assert eve.get(link).headers["location"] == "/"
    assert problem(eve.get(link)) == "expired"  # it works once


def test_a_slow_sign_in_is_over(browser, admin, company, monkeypatch):
    switch_on(admin, company)
    monkeypatch.setattr(sign_in, "ATTEMPT_SECONDS", -1)
    assert problem(go_in(browser(), company)) == "expired"


def test_an_answer_from_another_service(browser, admin, company):
    switch_on(admin, company)
    b = browser()
    link = company.sign_in(b.get(f"{AUTH}/sign-in").headers["location"], ASHA)
    assert problem(b.get(f"{link}&iss=https://evil.example.com")) == "failed"


@pytest.mark.parametrize(
    "to",
    [
        "https://evil.example.com",
        "//evil.example.com",
        "/\\evil.example.com",
        "/\t/evil.example.com",
        "evil",
        "",
        "/api/v1/auth/sign-out",
        "/signed-out?problem=failed",
        "/" + "x" * 1001,
    ],
)
def test_back_only_to_luminas_own_pages(browser, admin, company, to):
    switch_on(admin, company)
    assert go_in(browser(), company, to=to).headers["location"] == "/"


def test_refused_by_the_company_and_unreachable(browser, admin, company):
    switch_on(admin, company)
    b = browser()
    away = b.get(f"{AUTH}/sign-in?to=/active").headers["location"]
    state = parse_qs(urlsplit(away).query)["state"][0]
    back = b.get(f"{AUTH}/callback?error=access_denied&error_description=No+role&state={state}")
    assert back.headers["location"] == "/signed-out?problem=refused&to=%2Factive"

    link = company.sign_in(b.get(f"{AUTH}/sign-in").headers["location"], ASHA)
    company.down = True
    assert problem(b.get(link)) == "unreachable"
    oidc.forget()
    assert problem(b.get(f"{AUTH}/sign-in")) == "unreachable"


def test_new_keys_of_the_service_are_read_once(browser, admin, company):
    switch_on(admin, company)
    company.keys["k2"], company.kid = make_key(), "k2"
    company.asked.clear()
    assert go_in(browser(), company).headers["location"] == "/"
    assert go_in(browser(), company, RAVI).headers["location"] == "/"
    assert company.asked.count("/keys") == 1


# --- How LUMINA proves itself --------------------------------------------------------------------


@pytest.mark.parametrize("methods", [["client_secret_post"], ["client_secret_basic"], None])
def test_the_client_secret_goes_the_way_the_service_wants(admin, company, methods):
    company.auth_methods = methods
    switch_on(admin, company)


def pem(key, certificate_key=None, days=100) -> str:
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "lumina")])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key((certificate_key or key).public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=days))
        .sign(certificate_key or key, hashes.SHA256())
    )
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return private.decode() + cert.public_bytes(serialization.Encoding.PEM).decode()


def test_a_certificate_instead_of_a_secret(admin, company):
    key = make_key()
    company.certificate = key.public_key()
    switch_on(admin, company, credential=pem(key, days=20))
    saved = admin.get(SETTINGS).json()
    assert saved["credential_kind"] == "certificate"
    assert saved["expires_in_days"] in (19, 20) and saved["expires_soon"] is True
    assert "PRIVATE KEY" not in json.dumps(saved)


def test_a_certificate_that_does_not_fit(admin, company):
    key = make_key()
    whole = pem(key)
    halves = whole.partition("-----BEGIN CERTIFICATE")
    for text, says in [
        (pem(key, certificate_key=make_key()), "doesn't belong"),
        (halves[0], "no certificate"),
        (halves[1] + halves[2], "no private key"),
    ]:
        r = admin.put(SETTINGS, json={**VALUES, "credential": text})
        assert r.status_code == 422 and says in r.json()["detail"], r.text


# --- The switch ----------------------------------------------------------------------------------


def test_on_needs_a_sign_in_that_worked_with_these_values(admin, company):
    def on():
        return admin.post(f"{SETTINGS}/mode", json={"mode": "on"})

    assert "Enter the issuer" in on().json()["detail"]
    assert admin.post(f"{SETTINGS}/mode", json={"mode": "test"}).status_code == 409
    assert admin.post(f"{SETTINGS}/try").status_code == 409  # it is off

    admin.put(SETTINGS, json={**VALUES, "credential": "wrong"})
    admin.post(f"{SETTINGS}/mode", json={"mode": "test"})
    failed = try_it(admin, company)
    assert failed["ok"] is False and "invalid_client Wrong secret." in failed["message"]
    assert on().status_code == 409

    admin.put(SETTINGS, json={"credential": SECRET})
    test = try_it(admin, company)
    assert test["ok"] and test["name"] == "Asha Rao" and test["by"] == "Ana"
    admin.put(SETTINGS, json={"scopes": "openid profile"})  # so the test counts no more
    assert admin.get(SETTINGS).json()["test"]["current"] is False
    assert on().status_code == 409
    try_it(admin, company)
    assert on().status_code == 200


def test_trying_it_signs_nobody_in(browser, admin, company, db):
    admin.put(SETTINGS, json=VALUES)
    admin.post(f"{SETTINGS}/mode", json={"mode": "test"})
    try_it(admin, company)
    assert db.scalar(select(Person)) is None and "__Host-lumina" not in admin.cookies
    b = browser()
    assert b.get(f"{AUTH}/session").json()["company"] is False
    assert b.get(f"{AUTH}/sign-in").headers["location"] == "/"
    assert b.get("/api/v1/me", headers={"X-Lumina-User": "Ravi"}).json() == {"name": "Ravi"}


def test_trying_it_from_another_address_says_so(admin, company):
    admin.put(SETTINGS, json=VALUES)
    admin.post(f"{SETTINGS}/mode", json={"mode": "test"})
    r = admin.post(f"{SETTINGS}/try", headers={"Origin": "https://lumina-old.test"})
    assert r.status_code == 409 and f"Open LUMINA at {LUMINA}" in r.json()["detail"]


def test_the_password_opens_lumina_admin_when_the_company_sign_in_is_down(
    browser, admin, company, admin_password, db
):
    switch_on(admin, company)
    company.down = True
    oidc.forget()
    b = browser()
    typed = {"X-Lumina-User": "Ana"}
    wrong = b.post("/api/v1/admin/sign-in", json={"password": "x"}, headers=typed)
    assert wrong.status_code == 401
    r = b.post("/api/v1/admin/sign-in", json={"password": admin_password}, headers=typed)
    assert r.json()["actor"] == "password only"  # not the name that was typed
    token = {"Authorization": f"Bearer {r.json()['token']}"}
    assert b.get(SETTINGS, headers=token).json()["mode"] == "on"
    off = b.post(f"{SETTINGS}/mode", json={"mode": "off"}, headers=token)
    assert off.json()["mode"] == "off"
    line = db.scalar(select(AuditEvent).order_by(AuditEvent.id.desc()))
    assert (line.action, line.actor) == ("sign_in.mode", "password only")


def test_switched_off_everybody_is_signed_out(browser, admin, company, capsys, monkeypatch):
    switch_on(admin, company)
    b = browser()
    go_in(b, company)
    monkeypatch.setattr(cli, "_settings", lambda _: None)
    assert cli.main(["sign-in", "off"]) == 0
    assert "open to everyone" in capsys.readouterr().out
    assert b.get(f"{AUTH}/session").json()["company"] is False
    assert b.get("/api/v1/me", headers={"X-Lumina-User": "Ravi"}).json() == {"name": "Ravi"}
    assert admin.post(f"{SETTINGS}/mode", json={"mode": "on"}).status_code == 200
    assert b.get("/api/v1/me").status_code == 401  # the old cookie doesn't come back to life


def test_while_it_is_on_the_service_cannot_be_exchanged(admin, company):
    switch_on(admin, company)
    r = admin.put(SETTINGS, json={"issuer": "https://other.example.com"})
    assert r.status_code == 409 and "Set it to Test" in r.json()["detail"]
    assert admin.put(SETTINGS, json={"credential": "a new one"}).status_code == 200  # it expires


@pytest.mark.parametrize(
    ("values", "says"),
    [
        ({"address": "http://lumina.example.com"}, "https://"),
        ({"address": "https://lumina.example.com/app"}, "only https:// and the name"),
        ({"issuer": "http://sign-in.example.com"}, "https://"),
        ({"hours": 0}, "between 1 and 168"),
        ({"scopes": "profile"}, "openid"),
        ({"credential_expires_on": "30.6.2027"}, "2027-06-30"),
    ],
)
def test_wrong_values_are_refused(admin, values, says):
    r = admin.put(SETTINGS, json=values)
    assert r.status_code == 422 and says in r.json()["detail"]


def test_the_issuer_can_be_pasted_as_its_settings_page(admin):
    r = admin.put(SETTINGS, json={"issuer": f"{ISSUER}/.well-known/openid-configuration"})
    assert r.json()["issuer"] == ISSUER


def test_the_secret_stays_secret(admin, company, db, caplog):
    switch_on(admin, company)
    assert SECRET not in admin.get(SETTINGS).text
    assert SECRET not in json.dumps(db.get(AppSetting, "sign_in").value)
    audit = db.scalars(select(AuditEvent).where(AuditEvent.action.startswith("sign_in"))).all()
    assert [a.action for a in audit] == [
        "sign_in.update",
        "sign_in.mode",
        "sign_in.test",
        "sign_in.mode",
    ]
    assert SECRET not in str([(a.summary, a.before, a.after) for a in audit]) + caplog.text


def test_the_address_of_one_upload_works_without_a_sign_in(browser, admin, company, project):
    """The curl commands of the MCP server: whoever has the address can send that file."""
    switch_on(admin, company)
    b, curl = browser(), browser()
    go_in(b, company)
    ids = [
        b.post(
            "/api/v1/uploads",
            json={"project_key": project["key"], "filename": "a.log", "size": 3},
            headers=WEB,
        ).json()["id"]
        for _ in range(2)
    ]
    key = uploads.link_key(curl.app.state.settings, uuid.UUID(ids[0]))
    mine, other = (f"/api/v1/uploads/{i}" for i in ids)
    assert curl.put(f"{mine}?offset=0", content=b"abc").status_code == 401
    assert curl.put(f"{other}?offset=0&key={key}", content=b"abc").status_code == 401
    assert curl.put(f"{mine}?offset=0&key={key}", content=b"abc").status_code == 200
    assert curl.post(f"{mine}/complete?key={key}").status_code == 200
    assert curl.get(f"/api/v1/investigations?key={key}").status_code == 401


# --- How a sign-in ends --------------------------------------------------------------------------


def test_a_sign_in_ends_by_itself_and_when_someone_is_blocked(browser, admin, company, db):
    switch_on(admin, company, hours=1)
    b = browser()
    go_in(b, company)
    now = dt.datetime.now(dt.UTC)
    db.execute(update(SignIn).values(expires_at=now))
    db.commit()
    assert b.get("/api/v1/me").status_code == 401

    go_in(b, company)
    assert b.get("/api/v1/me").status_code == 200
    db.execute(update(Person).values(blocked_at=now))
    db.commit()
    assert b.get("/api/v1/me").status_code == 401
    assert problem(go_in(b, company)) == "blocked"
