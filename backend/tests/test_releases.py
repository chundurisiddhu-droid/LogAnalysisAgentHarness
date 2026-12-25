"""Releases share one central folder and one database (Siddhu, 18 Dec 2026)."""

import gzip
import json
import os
import shutil
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from conftest import TEST_DB, USER, sign_in
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from lumina import __version__, cli, migrate, secret_box
from lumina.config import load_settings
from lumina.db import get_engine, get_sessionmaker
from lumina.home import LAYOUT, ensure_layout, write_config_template
from lumina.main import create_app
from lumina.models import (
    AuditEvent,
    Project,
    Release,
    ReleaseHeartbeat,
    Tracker,
    TrackerConnection,
)
from lumina.releases import OtherReleaseRunning
from lumina.security import hash_password, token_hash, verify_password
from lumina.services import trackers


def _set_db_revision(revision: str) -> None:
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = :r"), {"r": revision})


def _downgrade_to(revision: str) -> None:
    cfg = migrate.alembic_config(TEST_DB)
    with get_engine().begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, revision)


@pytest.fixture
def restore_schema():
    yield
    head = migrate.status(TEST_DB).head
    try:
        migrate.upgrade(TEST_DB)  # after a real downgrade
    except Exception:
        _set_db_revision(head)  # only the version stamp was changed


# --- Central folder and config -------------------------------------------------------------


def test_config_file_in_the_central_folder_is_read(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "config").mkdir(parents=True)
    (home / "config" / "lumina.env").write_text("LUMINA_ADMIN_SESSION_HOURS=3\n")
    monkeypatch.delenv("LUMINA_ADMIN_SESSION_HOURS", raising=False)
    assert load_settings(home=home).admin_session_hours == 3
    # An environment variable wins over the file.
    monkeypatch.setenv("LUMINA_ADMIN_SESSION_HOURS", "5")
    assert load_settings(home=home).admin_session_hours == 5


def test_layout_and_config_template(tmp_path):
    home = tmp_path / "home"
    ensure_layout(home)
    for sub in LAYOUT:
        assert (home / sub).is_dir()
    assert (home / "README.txt").read_text().startswith("LUMINA central folder")
    written = write_config_template(home, "postgresql+psycopg://u:p@db/lumina")
    assert written is not None
    assert "LUMINA_DATABASE_URL=postgresql+psycopg://u:p@db/lumina" in written.read_text()
    if os.name == "posix":
        assert written.stat().st_mode & 0o777 == 0o600
    written.write_text("# edited\n")
    assert write_config_template(home, "other") is None  # never overwrites
    assert written.read_text() == "# edited\n"


def test_cli_init_home_and_status(tmp_path, capsys):
    home = tmp_path / "home"
    assert cli.main(["init-home", "--home", str(home), "--database-url", TEST_DB]) == 0
    assert (home / "config" / "lumina.env").is_file()
    assert cli.main(["status", "--home", str(home)]) == 0
    out = capsys.readouterr().out
    assert f"Release:        {__version__}" in out
    assert "(up to date)" in out


# --- Start-up -------------------------------------------------------------------------------


def test_start_creates_the_layout_and_records_the_release(settings, db):
    with TestClient(create_app(settings)):
        assert (settings.home / "data" / "graphs").is_dir()
        beats = list(db.scalars(select(ReleaseHeartbeat)))
        assert [(b.version, b.pid) for b in beats] == [(__version__, os.getpid())]
    db.expire_all()
    assert list(db.scalars(select(ReleaseHeartbeat))) == []  # removed on clean shutdown
    release = db.get(Release, __version__)
    assert release is not None and release.schema_revision == migrate.status(TEST_DB).head

    # Starting the same release again is not a switch.
    with TestClient(create_app(settings)):
        pass
    switches = list(db.scalars(select(AuditEvent).where(AuditEvent.action == "release.switch")))
    assert len(switches) == 1
    assert switches[0].summary == f"Release {__version__} started on this data for the first time"


def test_switching_release_is_audited(settings, db):
    db.add(Release(version="0.0.9", schema_revision="0001", last_host="old"))
    db.commit()
    with TestClient(create_app(settings)):
        pass
    event = db.scalar(select(AuditEvent).where(AuditEvent.action == "release.switch"))
    assert event.before == {"version": "0.0.9"}
    assert f"Release {__version__} started on this data (was 0.0.9)" == event.summary


def test_refuses_to_start_while_another_release_runs(settings, db):
    db.add(ReleaseHeartbeat(version="9.9.9", host="server1", pid=4242))
    db.commit()
    with (
        pytest.raises(OtherReleaseRunning, match="9.9.9 is still running"),
        TestClient(create_app(settings)),
    ):
        pass


def test_a_crashed_release_stops_counting(settings, db):
    long_ago = datetime.now(UTC) - timedelta(minutes=10)
    db.add(ReleaseHeartbeat(version="9.9.9", host="server1", pid=4242, last_seen=long_ago))
    db.commit()
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/v1/health").status_code == 200


def test_same_release_processes_run_side_by_side(settings, db):
    db.add(ReleaseHeartbeat(version=__version__, host="server1", pid=4242))
    db.commit()
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/v1/health").status_code == 200


# --- Schema between releases ---------------------------------------------------------------


def test_refuses_a_database_changed_by_a_newer_release(settings, restore_schema):
    _set_db_revision("9999_from_the_future")
    with (
        pytest.raises(migrate.NewerSchemaError, match="a newer release has already changed it"),
        TestClient(create_app(settings)),
    ):
        pass
    settings.allow_newer_schema = True
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/v1/health").status_code == 200


def test_refuses_an_old_schema_when_not_allowed_to_migrate(settings, restore_schema):
    _set_db_revision("0001")
    with (
        pytest.raises(RuntimeError, match="Run `lumina migrate`"),
        TestClient(create_app(settings)),
    ):
        pass


@pytest.mark.skipif(shutil.which("pg_dump") is None, reason="needs the PostgreSQL client tools")
def test_migrating_makes_a_backup_first(settings, restore_schema):
    # Go back to the schema of the first release, as an older release would have left it.
    _downgrade_to("0001")

    saved = migrate.bring_up_to_date(TEST_DB, settings.home, allow_newer=False)
    assert saved is not None and saved.parent == settings.backups_dir
    assert saved.name.endswith(f"before-{__version__}.sql.gz")
    with gzip.open(saved, "rt") as dump:
        sql = dump.read()
    assert "CREATE TABLE public.projects" in sql
    assert "CREATE TABLE public.releases" not in sql  # taken before the change
    state = migrate.status(TEST_DB)
    assert state.up_to_date
    # Nothing to do the second time, so no second backup.
    assert migrate.bring_up_to_date(TEST_DB, settings.home, allow_newer=False) is None


def test_projects_with_the_same_login_share_one_connection_after_the_upgrade(
    settings, restore_schema
):
    """0017: nobody types a login again, and one login is kept once."""
    home = settings.home
    _downgrade_to("0016")

    def project(key: str, kind: str, secret: str | None = None, deleted=False, **values) -> None:
        old = {"mode": "live", "base_url": "", "auth_type": "form", "username": "", **values}
        if secret is not None:
            secret = secret_box.encrypt(home, secret)  # another text every time
        with get_engine().begin() as conn:
            made = conn.execute(
                text(
                    "INSERT INTO projects (id, key, name, description, tracker_type, default_agent,"
                    " status, locked_reason, created_by, deleted_at) VALUES (gen_random_uuid(),"
                    " :key, :key, '', :kind, 'rca', 'active', '', 't',"
                    " CASE WHEN :deleted THEN now() END) RETURNING id"
                ),
                {"key": key, "kind": kind, "deleted": deleted},
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO tracker_connections (project_id, mode, base_url, auth_type,"
                    " username, secret_encrypted, api_version, ticket_prefixes, verify_tls,"
                    " ca_bundle, timeout_seconds, extra, updated_by) VALUES (:id, :mode, :base_url,"
                    " :auth_type, :username, :secret, '', :prefixes, true, '', 60, '{}', 'Asha')"
                ),
                {"prefixes": f'["{key}"]', "secret": secret, "id": made, **old},
            )

    rtc = {"base_url": "https://rtc.example.com/ccm", "username": "bot"}
    project("AAA", "rtc", "one", **rtc)
    project("BBB", "rtc", "one", **{**rtc, "base_url": "https://rtc.example.com/ccm/"})
    project("CCC", "rtc", "another", **rtc)
    project("DDD", "jira", "one", base_url="https://jira.example.com", auth_type="bearer")
    project("EEE", "jira", mode="demo", auth_type="basic")
    project("FFF", "jira", mode="demo", auth_type="bearer")
    project("GGG", "rtc", "gone", deleted=True, **rtc)

    migrate.upgrade(TEST_DB, home=home)

    with get_sessionmaker()() as db:
        rows = db.scalars(select(Project).order_by(Project.key)).all()
        assert [(p.key, p.tracker.name if p.tracker else None) for p in rows] == [
            ("AAA", "RTC rtc.example.com"),
            ("BBB", "RTC rtc.example.com"),
            ("CCC", "RTC rtc.example.com (CCC)"),
            ("DDD", "Jira jira.example.com"),
            ("EEE", "Jira demo"),
            ("FFF", "Jira demo"),
            ("GGG", None),
        ]
        assert [p.ticket_prefixes for p in rows[:2]] == [["AAA"], ["BBB"]]
        configs = [trackers.config_for(settings, p.tracker) for p in rows[:4]]
        assert [c.secret for c in configs] == ["one", "one", "another", "one"]
        assert (configs[0].kind, configs[0].username, configs[0].auth_type) == (
            "rtc",
            "bot",
            "form",
        )
        assert rows[0].tracker.updated_by == "Asha"
        # What 0.19 reads is still there, for a rollback.
        assert len(db.scalars(select(TrackerConnection)).all()) == 7


def test_a_login_that_cannot_be_read_is_carried_over_too(settings, restore_schema):
    _downgrade_to("0016")
    with get_engine().begin() as conn:
        for key in ("AAA", "BBB"):
            conn.execute(
                text(
                    "WITH p AS (INSERT INTO projects (id, key, name, description, tracker_type,"
                    " default_agent, status, locked_reason, created_by) VALUES (gen_random_uuid(),"
                    " :key, :key, '', 'rtc', 'rca', 'active', '', 't') RETURNING id)"
                    " INSERT INTO tracker_connections (project_id, mode, base_url, auth_type,"
                    " username, secret_encrypted, api_version, ticket_prefixes, verify_tls,"
                    " ca_bundle, timeout_seconds, extra, updated_by) SELECT id, 'live',"
                    " 'https://rtc.example.com/ccm', 'form', '', :secret, '', '[]', true, '', 60,"
                    " '{}', '' FROM p"
                ),
                {"key": key, "secret": f"made with another key {key}"},
            )
    migrate.upgrade(TEST_DB, home=settings.home)
    with get_sessionmaker()() as db:
        found = db.scalars(select(Tracker).order_by(Tracker.name)).all()
        assert [t.name for t in found] == ["RTC rtc.example.com", "RTC rtc.example.com (BBB)"]
        assert all(t.secret_encrypted.startswith("made with another key") for t in found)


def test_the_shared_passwords_are_logins_after_the_upgrade(settings, restore_schema):
    """0018: whoever knew a password gets in with it, and with an ID that the sign-in page names."""
    _downgrade_to("0017")
    hashed = {name: hash_password(f"the {name} password") for name in ("admin", "pa", "gm", "old")}
    with get_engine().begin() as conn:
        conn.execute(
            text("INSERT INTO app_settings (key, value) VALUES ('lumina_admin_password', :value)"),
            {"value": json.dumps({"hash": hashed["admin"]})},
        )
        for key, pa, gm, deleted in (
            ("SUZ", hashed["pa"], hashed["gm"], False),
            ("TOY", None, hashed["gm"], False),
            ("NEW", None, None, False),
            ("OLD", hashed["old"], None, True),
        ):
            conn.execute(
                text(
                    "INSERT INTO projects (id, key, name, description, tracker_type, default_agent,"
                    " status, locked_reason, created_by, admin_password_hash, graph_password_hash,"
                    " deleted_at) VALUES (gen_random_uuid(), :key, :name, '', 'rtc', 'rca',"
                    " 'active', '', 't', :pa, :gm, CASE WHEN :deleted THEN now() END)"
                ),
                {"key": key, "name": f"{key} " + "x" * 76, "pa": pa, "gm": gm, "deleted": deleted},
            )
        conn.execute(  # someone is signed in with the password while LUMINA is updated
            text(
                "INSERT INTO admin_sessions (id, token_hash, role, actor_name, expires_at) VALUES"
                " (gen_random_uuid(), :hash, 'lumina_admin', 'Ana', now() + interval '1 hour')"
            ),
            {"hash": token_hash("before")},
        )

    migrate.upgrade(TEST_DB, home=settings.home)

    with TestClient(create_app(settings)) as c:
        assert c.get("/api/v1/admin/status").json() == {"has_login": True, "shared_ids": ["admin"]}
        page = c.get("/api/v1/projects/SUZ/graphs").json()
        assert page["shared_ids"] == ["suz-admin", "suz-graph"]
        assert c.get("/api/v1/agent-setup/SUZ").json()["shared_ids"] == ["suz-admin"]
        assert c.get("/api/v1/projects/TOY/graphs").json()["shared_ids"] == ["toy-graph"]

        admin = sign_in(c, "admin", "the admin password")
        here = c.get("/api/v1/admin/session", headers=admin).json()
        assert (here["role"], here["actor"], here["shared"]) == ("lumina_admin", "Test User", True)
        before = {**USER, "Authorization": "Bearer before"}
        assert c.get("/api/v1/admin/session", headers=before).status_code == 401
        people = c.get("/api/v1/admin/people", headers=admin).json()["people"]
        assert {
            (p["login"]["login_id"], p["admin"], tuple(r["role"] for r in p["roles"]))
            for p in people
        } == {
            ("admin", True, ()),
            ("suz-admin", False, ("project_admin",)),
            ("suz-graph", False, ("graph_manager",)),
            ("toy-graph", False, ("graph_manager",)),
        }
        for login_id, password in (("suz-admin", "pa"), ("suz-graph", "gm"), ("toy-graph", "gm")):
            headers = sign_in(c, login_id, f"the {password} password")
            key = login_id[:3].upper()
            access = c.get(f"/api/v1/projects/{key}/graphs", headers=headers).json()["access"]
            assert access["actor"] == "Test User"
    # What 0.20 reads is still there, for a rollback.
    with get_sessionmaker()() as db:
        suz = db.scalar(select(Project).where(Project.key == "SUZ"))
        assert verify_password("the gm password", suz.graph_password_hash)


def test_migrate_command_refuses_while_another_release_runs(settings, db, capsys, monkeypatch):
    monkeypatch.setenv("LUMINA_HOME", str(settings.home))
    db.add(ReleaseHeartbeat(version="9.9.9", host="server1", pid=4242))
    db.commit()
    assert cli.main(["migrate", "--home", str(settings.home)]) == 1
    assert "9.9.9 is still running" in capsys.readouterr().err
