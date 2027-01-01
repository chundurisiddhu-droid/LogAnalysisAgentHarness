"""Tests run against a real PostgreSQL database (LUMINA_TEST_DATABASE_URL)."""

import os

TEST_DB = os.environ.get(
    "LUMINA_TEST_DATABASE_URL", "postgresql+psycopg://lumina:lumina@localhost:5432/lumina_test"
)
os.environ["LUMINA_DATABASE_URL"] = TEST_DB
os.environ.pop("LUMINA_ADMIN_PASSWORD", None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from lumina import jobs, migrate  # noqa: E402
from lumina.api.logins import throttle  # noqa: E402
from lumina.config import Settings  # noqa: E402
from lumina.db import Base, get_engine, get_sessionmaker  # noqa: E402
from lumina.main import create_app  # noqa: E402
from lumina.services import logins  # noqa: E402

# Fixtures for tests that run the agent (``model``, ``project``), and for company sign-in
# (``company``, ``browser``, ``admin``).
pytest_plugins = ["agent_helpers", "oidc_service", "source_helpers"]

ADMIN_PASSWORD = "correct horse battery"
USER = {"X-Lumina-User": "Test%20User"}
LOGIN = "/api/v1/auth/login"


@pytest.fixture(scope="session", autouse=True)
def _schema() -> None:
    migrate.upgrade(TEST_DB)


@pytest.fixture(autouse=True)
def _clean_tables() -> None:
    names = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    throttle.reset()


@pytest.fixture
def settings(tmp_path) -> Settings:
    # No job or agent threads: tests run background jobs and turns themselves.
    return Settings(
        database_url=TEST_DB,
        home=tmp_path / "home",
        migrate_on_start=False,
        job_workers=0,
        agent_workers=0,
    )


@pytest.fixture
def client(settings) -> TestClient:
    with TestClient(create_app(settings)) as c:
        yield c


@pytest.fixture
def db():
    with get_sessionmaker()() as session:
        yield session


@pytest.fixture
def admin_password(db) -> str:
    """The password of the shared login "admin"."""
    logins.set_admin(db, "admin", ADMIN_PASSWORD, actor="tests")
    db.commit()
    return ADMIN_PASSWORD


@pytest.fixture
def admin_headers(client, admin_password) -> dict[str, str]:
    return sign_in(client, "admin", admin_password)


def sign_in(client, login_id: str, password: str, new_password: str | None = None) -> dict:
    """The headers of someone who signed in with an ID and a password."""
    body = {"login_id": login_id, "password": password, "new_password": new_password}
    r = client.post(LOGIN, json=body, headers=USER)
    assert r.status_code == 200 and r.json()["token"], r.text
    return {**USER, "Authorization": f"Bearer {r.json()['token']}"}


def add_person(client, admin_headers, name: str, login_id: str, *roles, admin=False) -> dict:
    """Someone with a login of their own, who has chosen their password. ``roles`` are pairs of
    project and role. Returns the person, with their ``headers`` and ``password``."""
    body = {
        "name": name,
        "login_id": login_id,
        "password": "a first password",
        "admin": admin,
        "roles": [{"project_id": str(p["id"]), "role": role} for p, role in roles],
    }
    r = client.post("/api/v1/admin/people", json=body, headers=admin_headers)
    assert r.status_code == 201, r.text
    own = f"the own password of {login_id}"
    return {
        **r.json(),
        "password": own,
        "headers": sign_in(client, login_id, "a first password", own),
    }


@pytest.fixture
def endpoint(client, admin_headers) -> dict:
    """Where models that aren't demo ones are called. The only one, so a model needn't name it."""
    r = client.post(
        "/api/v1/admin/llm-endpoints",
        json={"name": "Company LLM", "base_url": "https://llm.example", "key": "s3cret-key"},
        headers=admin_headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def run_jobs(settings):
    """Run every queued background job now. Returns how many ran."""

    def run() -> int:
        return jobs.run_all(get_sessionmaker(), settings)

    return run
