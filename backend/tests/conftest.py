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

from lumina import admin_auth, jobs, migrate  # noqa: E402
from lumina.api.admin import sign_in_throttle  # noqa: E402
from lumina.config import Settings  # noqa: E402
from lumina.db import Base, get_engine, get_sessionmaker  # noqa: E402
from lumina.main import create_app  # noqa: E402

# Fixtures for tests that run the agent (``model``, ``project``), and for company sign-in
# (``company``, ``browser``, ``admin``).
pytest_plugins = ["agent_helpers", "oidc_service"]

ADMIN_PASSWORD = "correct horse battery"
USER = {"X-Lumina-User": "Test%20User"}


@pytest.fixture(scope="session", autouse=True)
def _schema() -> None:
    migrate.upgrade(TEST_DB)


@pytest.fixture(autouse=True)
def _clean_tables() -> None:
    names = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    sign_in_throttle.reset()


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
    admin_auth.set_password(db, ADMIN_PASSWORD, actor="tests")
    db.commit()
    return ADMIN_PASSWORD


@pytest.fixture
def admin_headers(client, admin_password) -> dict[str, str]:
    r = client.post("/api/v1/admin/sign-in", json={"password": admin_password}, headers=USER)
    assert r.status_code == 200, r.text
    return {**USER, "Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture
def run_jobs(settings):
    """Run every queued background job now. Returns how many ran."""

    def run() -> int:
        return jobs.run_all(get_sessionmaker(), settings)

    return run
