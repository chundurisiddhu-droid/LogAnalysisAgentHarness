from conftest import ADMIN_PASSWORD, USER

from lumina import admin_auth
from lumina.security import hash_password, verify_password


def test_password_hash_round_trip():
    stored = hash_password("a long password")
    assert stored.startswith("scrypt$")
    assert verify_password("a long password", stored)
    assert not verify_password("another password", stored)
    assert not verify_password("a long password", "garbage")


def test_status_says_when_no_password_is_set(client):
    assert client.get("/api/v1/admin/status").json() == {"password_set": False}
    r = client.post("/api/v1/admin/sign-in", json={"password": "anything"}, headers=USER)
    assert r.status_code == 409
    assert "set-admin-password" in r.json()["detail"]


def test_initial_password_from_settings_is_used_once(db):
    assert admin_auth.ensure_initial_password(db, "first password here")
    assert not admin_auth.ensure_initial_password(db, "second password here")
    assert admin_auth.check_password(db, "first password here")


def test_short_initial_password_is_skipped_not_fatal(settings):
    from fastapi.testclient import TestClient

    from lumina.main import create_app

    settings.admin_password = "short"
    settings.migrate_on_start = True
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/v1/admin/status").json() == {"password_set": False}


def test_sign_in_needs_a_name(client, admin_password):
    r = client.post("/api/v1/admin/sign-in", json={"password": admin_password})
    assert r.status_code == 401
    assert "name" in r.json()["detail"]


def test_sign_in_and_out(client, admin_password):
    r = client.post("/api/v1/admin/sign-in", json={"password": admin_password}, headers=USER)
    assert r.status_code == 200
    body = r.json()
    assert body["actor"] == "Test User"
    assert body["role"] == "lumina_admin"
    headers = {"Authorization": f"Bearer {body['token']}"}

    assert client.get("/api/v1/admin/session", headers=headers).json()["actor"] == "Test User"
    assert client.post("/api/v1/admin/sign-out", headers=headers).status_code == 204
    assert client.get("/api/v1/admin/session", headers=headers).status_code == 401


def test_admin_routes_need_a_token(client):
    for path in ("/api/v1/admin/projects", "/api/v1/admin/models", "/api/v1/admin/audit"):
        assert client.get(path).status_code == 401
        bad = client.get(path, headers={"Authorization": "Bearer not-a-token"})
        assert bad.status_code == 401


def test_wrong_password_is_refused_and_audited(client, admin_password, admin_headers):
    r = client.post("/api/v1/admin/sign-in", json={"password": "wrong"}, headers=USER)
    assert r.status_code == 401
    events = client.get("/api/v1/admin/audit", headers=admin_headers).json()["events"]
    assert any(e["action"] == "admin.sign_in_failed" for e in events)


def test_too_many_wrong_passwords_are_throttled(client, admin_password):
    for _ in range(10):
        client.post("/api/v1/admin/sign-in", json={"password": "wrong"}, headers=USER)
    r = client.post("/api/v1/admin/sign-in", json={"password": admin_password}, headers=USER)
    assert r.status_code == 429
    assert "Retry-After" in r.headers


def test_changing_the_password_ends_every_sign_in(client, admin_headers):
    other = client.post(
        "/api/v1/admin/sign-in", json={"password": ADMIN_PASSWORD}, headers=USER
    ).json()["token"]
    r = client.post(
        "/api/v1/admin/password",
        json={"current_password": ADMIN_PASSWORD, "new_password": "a brand new password"},
        headers=admin_headers,
    )
    assert r.status_code == 204
    assert client.get("/api/v1/admin/session", headers=admin_headers).status_code == 401
    assert (
        client.get(
            "/api/v1/admin/session", headers={"Authorization": f"Bearer {other}"}
        ).status_code
        == 401
    )
    r = client.post(
        "/api/v1/admin/sign-in", json={"password": "a brand new password"}, headers=USER
    )
    assert r.status_code == 200


def test_new_password_must_be_long_enough(client, admin_headers):
    r = client.post(
        "/api/v1/admin/password",
        json={"current_password": ADMIN_PASSWORD, "new_password": "short"},
        headers=admin_headers,
    )
    assert r.status_code == 422
    assert client.get("/api/v1/admin/session", headers=admin_headers).status_code == 200


def test_wrong_current_password_keeps_the_admin_signed_in(client, admin_headers):
    r = client.post(
        "/api/v1/admin/password",
        json={"current_password": "not it", "new_password": "a brand new password"},
        headers=admin_headers,
    )
    assert r.status_code == 403
    assert client.get("/api/v1/admin/session", headers=admin_headers).status_code == 200
