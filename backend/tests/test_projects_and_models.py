import pytest
from conftest import USER

pytestmark = pytest.mark.usefixtures("endpoint")


def _model(client, headers, **overrides):
    body = {"name": "Model A", "deployment": "proxy-model-a", "context_window": 400_000}
    body.update(overrides)
    r = client.post("/api/v1/admin/models", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def _project(client, headers, **overrides):
    body = {"key": "suz", "name": "Suzuki", "tracker_type": "jira"}
    body.update(overrides)
    r = client.post("/api/v1/admin/projects", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


# --- Models -----------------------------------------------------------------------------


def test_model_gets_default_limits_that_fit_its_window(client, admin_headers):
    big = _model(client, admin_headers)
    assert (big["soft_limit_tokens"], big["hard_limit_tokens"]) == (250_000, 275_000)
    small = _model(client, admin_headers, name="Model B", context_window=128_000)
    assert small["hard_limit_tokens"] == 128_000
    assert small["soft_limit_tokens"] < small["hard_limit_tokens"]


def test_model_limits_are_checked(client, admin_headers):
    r = client.post(
        "/api/v1/admin/models",
        json={
            "name": "Model C",
            "deployment": "c",
            "context_window": 200_000,
            "soft_limit_tokens": 150_000,
            "hard_limit_tokens": 250_000,
        },
        headers=admin_headers,
    )
    assert r.status_code == 422
    assert "context window" in r.json()["detail"]


def test_model_names_are_unique(client, admin_headers):
    _model(client, admin_headers)
    r = client.post(
        "/api/v1/admin/models",
        json={"name": "Model A", "deployment": "x", "context_window": 200_000},
        headers=admin_headers,
    )
    assert r.status_code == 409


def test_users_only_see_enabled_models(client, admin_headers):
    a = _model(client, admin_headers)
    _model(client, admin_headers, name="Model B", enabled=False)
    assert [m["name"] for m in client.get("/api/v1/models").json()] == ["Model A"]
    r = client.patch(
        f"/api/v1/admin/models/{a['id']}", json={"enabled": False}, headers=admin_headers
    )
    assert r.status_code == 200
    assert client.get("/api/v1/models").json() == []


def test_a_default_model_cannot_be_disabled(client, admin_headers):
    model = _model(client, admin_headers)
    _project(client, admin_headers, default_model_id=model["id"])
    r = client.patch(
        f"/api/v1/admin/models/{model['id']}", json={"enabled": False}, headers=admin_headers
    )
    assert r.status_code == 409
    assert "Suzuki" in r.json()["detail"]


# --- Projects ---------------------------------------------------------------------------


def test_create_project_and_users_see_it(client, admin_headers):
    model = _model(client, admin_headers)
    created = _project(client, admin_headers, default_model_id=model["id"])
    assert created["key"] == "SUZ"
    assert created["agent_choice"] is False
    assert created["status"] == "active"
    assert created["created_by"] == "Test User"

    listed = client.get("/api/v1/projects", headers=USER).json()
    assert [(p["key"], p["name"], p["default_model"]["name"]) for p in listed] == [
        ("SUZ", "Suzuki", "Model A")
    ]
    assert client.get("/api/v1/projects/suz").json()["name"] == "Suzuki"


def test_project_key_and_name_are_unique(client, admin_headers):
    _project(client, admin_headers)
    again = client.post(
        "/api/v1/admin/projects",
        json={"key": "SUZ", "name": "Other", "tracker_type": "rtc"},
        headers=admin_headers,
    )
    assert again.status_code == 409
    same_name = client.post(
        "/api/v1/admin/projects",
        json={"key": "OTH", "name": "suzuki", "tracker_type": "rtc"},
        headers=admin_headers,
    )
    assert same_name.status_code == 409


def test_project_key_format(client, admin_headers):
    for bad in ("S", "1AB", "SU-Z", "A" * 17):
        r = client.post(
            "/api/v1/admin/projects",
            json={"key": bad, "name": f"P {bad}", "tracker_type": "jira"},
            headers=admin_headers,
        )
        assert r.status_code == 422, bad


def test_project_cannot_default_to_a_disabled_model(client, admin_headers):
    model = _model(client, admin_headers, enabled=False)
    r = client.post(
        "/api/v1/admin/projects",
        json={
            "key": "SUZ",
            "name": "Suzuki",
            "tracker_type": "jira",
            "default_model_id": model["id"],
        },
        headers=admin_headers,
    )
    assert r.status_code == 422


def test_update_project(client, admin_headers):
    model = _model(client, admin_headers)
    project = _project(client, admin_headers)
    r = client.patch(
        f"/api/v1/admin/projects/{project['id']}",
        json={
            "agent_choice": True,
            "default_model_id": model["id"],
            "description": "Telematics unit",
        },
        headers=admin_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["agent_choice"] is True
    assert body["default_model"]["name"] == "Model A"
    assert body["description"] == "Telematics unit"

    r = client.patch(
        f"/api/v1/admin/projects/{project['id']}",
        json={"clear_default_model": True},
        headers=admin_headers,
    )
    assert r.json()["default_model"] is None


def test_lock_and_unlock(client, admin_headers):
    project = _project(client, admin_headers)
    r = client.post(
        f"/api/v1/admin/projects/{project['id']}/lock",
        json={"reason": "Graph being rebuilt"},
        headers=admin_headers,
    )
    assert r.json()["status"] == "locked"
    listed = client.get("/api/v1/projects").json()
    assert listed[0]["status"] == "locked"
    assert listed[0]["locked_reason"] == "Graph being rebuilt"

    r = client.post(f"/api/v1/admin/projects/{project['id']}/unlock", headers=admin_headers)
    assert r.json()["status"] == "active"
    assert r.json()["locked_reason"] == ""


def test_delete_asks_about_reports_and_frees_the_key(client, admin_headers):
    project = _project(client, admin_headers)
    missing_choice = client.delete(f"/api/v1/admin/projects/{project['id']}", headers=admin_headers)
    assert missing_choice.status_code == 422

    r = client.delete(
        f"/api/v1/admin/projects/{project['id']}?keep_reports=true", headers=admin_headers
    )
    assert r.status_code == 200
    assert r.json()["status"] == "deleted"
    assert r.json()["keep_reports"] is True

    assert client.get("/api/v1/projects").json() == []
    assert client.get("/api/v1/projects/SUZ").status_code == 404
    with_deleted = client.get(
        "/api/v1/admin/projects?include_deleted=true", headers=admin_headers
    ).json()
    assert len(with_deleted) == 1

    # A deleted project can't be changed, and its key and name can be used again.
    r = client.patch(
        f"/api/v1/admin/projects/{project['id']}", json={"name": "X"}, headers=admin_headers
    )
    assert r.status_code == 409
    _project(client, admin_headers)


# --- Audit ------------------------------------------------------------------------------


def test_every_admin_change_is_audited(client, admin_headers):
    model = _model(client, admin_headers)
    project = _project(client, admin_headers)
    client.patch(
        f"/api/v1/admin/projects/{project['id']}",
        json={"default_model_id": model["id"]},
        headers=admin_headers,
    )
    client.post(f"/api/v1/admin/projects/{project['id']}/lock", json={}, headers=admin_headers)

    events = client.get("/api/v1/admin/audit", headers=admin_headers).json()["events"]
    actions = [e["action"] for e in events]
    assert actions[:4] == ["project.lock", "project.update", "project.create", "model.create"]
    update = events[1]
    assert update["actor"] == "Test User"
    assert update["before"]["default_model"] is None
    assert update["after"]["default_model"]["name"] == "Model A"


def test_unchanged_update_is_not_audited(client, admin_headers):
    project = _project(client, admin_headers)
    client.patch(
        f"/api/v1/admin/projects/{project['id']}", json={"name": "Suzuki"}, headers=admin_headers
    )
    page = client.get("/api/v1/admin/audit?entity=project", headers=admin_headers).json()
    assert [e["action"] for e in page["events"]] == ["project.create"]


def test_audit_pages_and_filters(client, admin_headers):
    for i in range(5):
        _model(client, admin_headers, name=f"Model {i}")
    first = client.get("/api/v1/admin/audit?entity=model&limit=2", headers=admin_headers).json()
    assert len(first["events"]) == 2
    second = client.get(
        f"/api/v1/admin/audit?entity=model&limit=2&before_id={first['next_before_id']}",
        headers=admin_headers,
    ).json()
    assert {e["id"] for e in first["events"]}.isdisjoint({e["id"] for e in second["events"]})
    by_actor = client.get("/api/v1/admin/audit?actor=test%25", headers=admin_headers).json()
    assert by_actor["events"] == []  # % is matched literally
