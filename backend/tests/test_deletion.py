"""Deleting investigations to free the disk: from their page, and in bulk in LUMINA Admin."""

import io
import os
import threading
import time
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from agent_helpers import LOG, call, events, run_turns, start, upload
from conftest import USER
from langchain_core.messages import AIMessage
from sqlalchemy import func, select, update
from test_mcp import call as mcp_call
from test_mcp import demo, investigate  # noqa: F401  (demo is a fixture)
from test_reports import fill_and_submit, sections

from lumina.db import get_sessionmaker
from lumina.models import (
    AgentConfigVersion,
    AuditEvent,
    CodeQuestion,
    Event,
    Investigation,
    InvestigationFile,
    ModelCall,
    Report,
    ReportView,
    StoredFile,
    Turn,
    Upload,
)
from lumina.services import deletion

OTHER = {"X-Lumina-User": "Someone%20Else"}


def folder(settings, inv: dict) -> Path:
    return settings.data_dir / "investigations" / inv["id"]


def blobs(settings) -> list[str]:
    """The stored attachments and uploads on disk."""
    return sorted(
        p.name
        for p in (settings.data_dir / "files").glob("??/*")
        if p.is_file() and "." not in p.name
    )


def disk_bytes(root: Path) -> int:
    """What the data folder takes, each file once however many names it has."""
    return sum({(s.st_dev, s.st_ino): s.st_size for s in deletion._stats(root)}.values())


def delete(client, inv: dict, mode: str, headers: dict = USER):
    return client.delete(f"/api/v1/investigations/{inv['id']}?mode={mode}", headers=headers)


def age(db, days: int, *, only: str | None = None) -> None:
    """Make everything (or one investigation) look ``days`` old."""
    then = datetime.now(UTC) - timedelta(days=days)
    inv = update(Investigation).values(created_at=then)
    turn = update(Turn).values(created_at=then, finished_at=then)
    if only:
        inv = inv.where(Investigation.id == uuid.UUID(only))
        turn = turn.where(Turn.investigation_id == uuid.UUID(only))
    else:
        db.execute(update(StoredFile).values(created_at=then))
        db.execute(update(Upload).values(created_at=then, completed_at=then))
    db.execute(inv)
    db.execute(turn)
    db.commit()


@pytest.fixture
def finished(client, project, run_jobs, settings, model):
    """Makes finished investigations with a report, each from its own log unless given one."""
    count = 0

    def make(data: bytes | None = None, **extra) -> dict:
        nonlocal count
        count += 1
        body = data if data is not None else LOG + b"# %d\n" % count
        inv = start(client, run_jobs, body, **extra)
        model.script = fill_and_submit(sections())
        run_turns(settings)
        inv = client.get(f"/api/v1/investigations/{inv['id']}").json()
        assert inv["status"] == "completed" and inv["report_version"] == 1, inv["status_detail"]
        return inv

    return make


# --- Files only ------------------------------------------------------------------------------


def test_deleting_the_files_keeps_what_people_read(client, finished, settings):
    inv = finished()
    root = folder(settings, inv)
    assert (root / "inputs/uploads/tcu_main.log").is_file() and blobs(settings)
    before = disk_bytes(settings.data_dir)
    plan = client.get(f"/api/v1/investigations/{inv['id']}/delete-plan").json()
    assert plan["investigations"] == 1 and plan["reports"] == 1 and plan["skipped"] == []
    assert 0 < plan["files_bytes"] < plan["all_bytes"]

    r = delete(client, inv, "files")
    assert r.status_code == 200, r.text
    # What it says it freed is what the disk got back.
    assert before - disk_bytes(settings.data_dir) == r.json()["freed_bytes"] == plan["files_bytes"]
    assert blobs(settings) == []
    assert list((settings.data_dir / "trash").iterdir()) == []
    assert sorted(p.name for p in (root / "inputs").iterdir()) == ["manifest.json", "ticket.md"]
    assert not (root / ".lumina").exists()

    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["files_deleted_by"] == "Test User" and got["files_deleted_at"]
    assert got["status"] == "completed" and got["file_count"] == 1
    html = client.get(f"/api/v1/investigations/{inv['id']}/reports/1/html", headers=USER)
    assert html.status_code == 200 and "token expired" in html.text  # the cited log lines
    assert (root / "history/tool-results/1.txt").is_file()
    evts = events(client, inv["id"])
    assert evts[-1]["kind"] == "files_deleted" and evts[-1]["data"] == {"by": "Test User"}
    gone = client.get(
        f"/api/v1/investigations/{inv['id']}/workspace/file?path=/inputs/uploads/tcu_main.log"
    )
    assert gone.status_code == 404 and "deleted on" in gone.json()["detail"]


def test_it_can_no_longer_be_continued(client, finished, settings, db, admin_headers):
    inv = finished()
    assert delete(client, inv, "files").status_code == 200
    base = f"/api/v1/investigations/{inv['id']}"
    tries = [
        client.post(f"{base}/messages", json={"text": "And now?"}, headers=USER),
        client.post(f"{base}/add-fta", json={}, headers=USER),
        client.post(
            f"{base}/reports/1/review", json={"changes": [], "comment": "Why?"}, headers=USER
        ),
    ]
    for r in tries:
        assert r.status_code == 409, r.text
        assert "can't be continued" in r.json()["detail"]
    assert db.scalar(select(func.count()).select_from(Turn)) == 1
    assert client.get(base).json()["agent"] == "rca"  # Add FTA changed nothing
    # Nor copied for a test run of an agent setup.
    assert (
        client.get("/api/v1/agent-setup/global/investigations", headers=admin_headers).json() == []
    )
    r = client.post(
        "/api/v1/agent-setup/global/test-runs",
        json={"investigation_id": inv["id"], "source": "draft"},
        headers=admin_headers,
    )
    assert r.status_code == 409 and "were deleted" in r.json()["detail"]
    again = delete(client, inv, "files")
    assert again.status_code == 409 and "already deleted" in again.json()["detail"]


# --- Everything ------------------------------------------------------------------------------


def test_deleting_everything_leaves_nothing_but_the_audit_log(client, finished, settings, db):
    inv, other = finished(), finished()
    client.get(f"/api/v1/investigations/{inv['id']}/reports/1/html", headers=USER)
    before = disk_bytes(settings.data_dir)
    r = delete(client, inv, "all")
    assert r.status_code == 200, r.text
    assert r.json() | {"freed_bytes": 0} == {
        "investigations": 1,
        "runs": 0,
        "test_runs": 0,
        "freed_bytes": 0,
        "skipped": [],
    }
    assert before - disk_bytes(settings.data_dir) == r.json()["freed_bytes"]
    assert not folder(settings, inv).exists() and folder(settings, other).is_dir()
    assert client.get(f"/api/v1/investigations/{inv['id']}").status_code == 404
    page = client.get(f"/api/v1/investigations/{inv['id']}/reports/1/html", headers=USER)
    assert page.status_code == 404
    gone = uuid.UUID(inv["id"])
    for table in (Turn, Event, ModelCall, Report, InvestigationFile):
        rows = db.scalars(select(table.investigation_id)).all()
        assert gone not in rows and uuid.UUID(other["id"]) in rows, table
    assert db.scalar(select(func.count()).select_from(ReportView)) == 0
    entry = db.scalar(select(AuditEvent).where(AuditEvent.action == "investigation.delete"))
    assert entry.actor == "Test User" and entry.actor_role == "user"
    assert entry.entity_id == inv["id"] and entry.before["reports"] == 1
    assert entry.before["title"] == inv["title"] and "KB" in entry.summary


def test_an_earlier_question_about_the_code_loses_its_log_lines(
    client, finished, project, settings, db
):
    """Releases 0.19 to 0.30 had *Ask the code*. What was asked stays and still counts as spent;
    what it had of an investigation's log files goes with them."""
    kept, inv = finished(), finished()
    before = client.get("/api/v1/stats").json()[0]["cost"]
    rows = [
        CodeQuestion(
            project_id=uuid.UUID(project["id"]),
            investigation_id=uuid.UUID(i["id"]),
            question="Which code handles login?",
            asked_by="Test User",
            model_name="A",
            status="done",
            answer={"outcome": "answered"},
            logs={"status": "done", "found_lines": 3},
            cost=0.25,
        )
        for i in (kept, inv)
    ]
    db.add_all(rows)
    db.commit()
    assert client.get("/api/v1/stats").json()[0]["cost"] == pytest.approx(before + 0.5)
    lines = [folder(settings, i) / ".lumina" / "code-lines" / "q.sqlite" for i in (kept, inv)]
    for path in lines:
        path.parent.mkdir(parents=True)
        path.write_bytes(b"lines of the log")

    assert delete(client, kept, "files").status_code == 200
    assert delete(client, inv, "all").status_code == 200
    assert not any(path.exists() for path in lines)
    db.expire_all()
    one, two = rows
    assert (one.investigation_id, one.logs["found_lines"]) == (uuid.UUID(kept["id"]), 3)
    assert (two.investigation_id, two.logs, two.answer) == (None, None, {"outcome": "answered"})


def test_only_the_starter_or_the_admin(client, finished, project, admin_headers):
    inv = finished()
    r = delete(client, inv, "all", OTHER)
    assert r.status_code == 403 and "Only Test User" in r.json()["detail"]
    assert client.delete(f"/api/v1/investigations/{inv['id']}?mode=all").status_code == 401
    assert client.delete(f"/api/v1/investigations/{inv['id']}", headers=USER).status_code == 422
    # In a locked project only the admin.
    client.post(
        f"/api/v1/admin/projects/{project['id']}/lock", json={"reason": ""}, headers=admin_headers
    )
    r = delete(client, inv, "files")
    assert r.status_code == 409 and "locked" in r.json()["detail"]
    admin = {**admin_headers, **OTHER}
    assert delete(client, inv, "all", admin).status_code == 200


def test_not_while_the_agent_works(client, project, run_jobs, settings, model, db):
    inv = start(client, run_jobs)  # its first turn is queued
    r = delete(client, inv, "all")
    assert r.status_code == 409 and "Cancel it first" in r.json()["detail"]
    question = {"text": "Which build?", "why": "It matters", "assumption": "The latest"}
    model.script = [
        AIMessage(content="", tool_calls=[call("ask_user", {"questions": [question]})]),
    ]
    run_turns(settings)
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["status"] == "waiting"
    # Nobody has to answer first: deleting ends the question too.
    assert delete(client, inv, "files").status_code == 200
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "cancelled" and got["question"] is None


# --- Shared files ----------------------------------------------------------------------------


def test_a_shared_file_stays_until_its_last_investigation(client, finished, settings, db):
    first, second = finished(LOG), finished(LOG)  # the same bytes: stored once
    age(db, 3)
    assert len(blobs(settings)) == 1
    log = Path("inputs/uploads/tcu_main.log")
    blob = settings.data_dir / "files" / blobs(settings)[0][:2] / blobs(settings)[0]
    before = disk_bytes(settings.data_dir)
    freed = delete(client, first, "files").json()["freed_bytes"]
    assert before - disk_bytes(settings.data_dir) == freed  # the log itself isn't in it
    assert blob.is_file() and (folder(settings, second) / log).read_bytes() == LOG

    before = disk_bytes(settings.data_dir)
    freed = delete(client, second, "all").json()["freed_bytes"]
    assert before - disk_bytes(settings.data_dir) == freed >= len(LOG)
    assert blobs(settings) == [] and db.scalar(select(func.count()).select_from(StoredFile)) == 0


def test_a_file_someone_just_uploaded_stays(client, finished, run_jobs, settings):
    inv = finished(LOG)
    mine = upload(client, "same.log", LOG)  # ticked on someone's New investigation page
    run_jobs()
    delete(client, inv, "all")
    assert len(blobs(settings)) == 1
    r = client.post(
        "/api/v1/investigations",
        json={
            "project_key": "SUZ",
            "description": "Same log.",
            "agent": "rca",
            "files": [{"source": "upload", "id": mine["id"]}],
        },
        headers=USER,
    )
    assert r.status_code == 201, r.text


def test_a_ticket_attachment_is_downloaded_again_when_needed(
    client,
    admin_headers,
    run_jobs,
    settings,
    demo,  # noqa: F811
):
    inv_id = investigate(client, demo, run_jobs, settings)
    inv = client.get(f"/api/v1/investigations/{inv_id}").json()
    ticket = client.post(
        "/api/v1/projects/SUZ/tickets/fetch", json={"ref": "SUZ-4821"}, headers=USER
    ).json()
    used = {f["source_name"] for f in inv["files"]}
    r = delete(client, inv, "files", admin_headers)
    assert r.status_code == 200, r.text
    ticket = client.get(f"/api/v1/tickets/{ticket['id']}").json()
    states = {a["filename"]: a["download_status"] for a in ticket["attachments"]}
    assert used and {states[n] for n in used} == {"none"}

    got = mcp_call(client, demo, "get_investigation", investigation="SUZ-4821")
    assert got["can_continue"] is False and got["files_deleted_by"]
    assert "can't be continued" in got["next"] and "To ask about it" not in got["next"]
    assert got["report"]["sections"] and got["evidence"]["items"]

    # A new investigation of the ticket simply downloads them again.
    assert investigate(client, demo, run_jobs, settings) != inv_id


def test_a_file_cannot_go_while_an_investigation_with_it_is_created(
    client, finished, run_jobs, settings, db
):
    """The new investigation holds the stored file until it is saved; the delete waits."""
    from lumina.services import stored_files  # noqa: PLC0415

    inv = finished(LOG)
    sha = blobs(settings)[0]
    result: list[deletion.Outcome] = []

    def remove() -> None:
        with get_sessionmaker()() as other:
            result.append(
                deletion.delete_one(
                    other, settings, uuid.UUID(inv["id"]), "all", by="A", role="user"
                )
            )

    assert stored_files.hold(db, sha) is not None
    thread = threading.Thread(target=remove)
    thread.start()
    time.sleep(0.5)
    assert thread.is_alive() and blobs(settings) == [sha]
    project_id = db.scalar(select(Upload.project_id).limit(1))
    new = Investigation(
        project_id=project_id,
        title="New",
        description="New",
        agent="rca",
        model_name="Model A",
        started_by="B",
    )
    new.files.append(
        InvestigationFile(
            source="upload",
            source_id=uuid.uuid4(),
            source_name="x.log",
            sha256=sha,
            size=1,
            input_path="uploads/x.log",
        )
    )
    db.add(new)
    db.commit()
    thread.join(10)
    assert result and result[0].investigations == 1
    assert blobs(settings) == [sha]  # the new one needs it


# --- Test runs, and what goes wrong -----------------------------------------------------------


def test_test_runs_go_with_their_investigation(
    client, finished, settings, model, admin_headers, db
):
    inv = finished()
    r = client.post(
        "/api/v1/agent-setup/global/test-runs",
        json={"investigation_id": inv["id"], "source": "draft"},
        headers=admin_headers,
    )
    assert r.status_code == 201, r.text
    test = r.json()
    blocked = delete(client, inv, "all")
    assert blocked.status_code == 409 and "test run" in blocked.json()["detail"]
    model.script = [AIMessage(content="Test done.")]
    run_turns(settings)

    page = client.get("/api/v1/admin/storage/investigations", headers=admin_headers).json()
    assert [(i["id"], i["test_runs"]) for i in page["items"]] == [(inv["id"], 1)]
    before = disk_bytes(settings.data_dir)
    done = delete(client, inv, "all").json()
    assert done["investigations"] == 1 and done["test_runs"] == 1
    assert (
        before - disk_bytes(settings.data_dir) == done["freed_bytes"] == page["items"][0]["bytes"]
    )
    assert not folder(settings, test).exists()
    kind = select(func.count()).where(AgentConfigVersion.kind == "test")
    assert db.scalar(kind.select_from(AgentConfigVersion)) == 0


def test_nothing_is_half_deleted_when_a_file_cannot_move(client, finished, settings, monkeypatch):
    inv = finished()
    before = disk_bytes(settings.data_dir)
    real = os.rename

    def rename(src, dst):
        if str(src).endswith(".lumina"):
            raise PermissionError(13, "The file is open")
        real(src, dst)

    monkeypatch.setattr(deletion.os, "rename", rename)
    r = delete(client, inv, "files")
    assert r.status_code == 409 and "in use" in r.json()["detail"]
    monkeypatch.undo()
    assert disk_bytes(settings.data_dir) == before
    assert (folder(settings, inv) / "inputs/uploads/tcu_main.log").is_file()
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["files_deleted_at"] is None
    assert delete(client, inv, "files").status_code == 200


def test_a_cut_off_delete_is_finished_at_start(settings):
    left = settings.data_dir / "trash" / "abc" / "0"
    left.mkdir(parents=True)
    (left / "big.log").write_bytes(b"x")
    deletion.purge_trash(settings)
    assert list((settings.data_dir / "trash").iterdir()) == []


# --- LUMINA Admin: Storage -------------------------------------------------------------------


def test_the_storage_page_filters_and_deletes_in_bulk(
    client, finished, run_jobs, settings, admin_headers, project, db
):
    old, middle, new = finished(), finished(), finished()
    working = start(client, run_jobs, LOG + b"working\n")
    age(db, 200, only=old["id"])
    age(db, 40, only=middle["id"])
    url = "/api/v1/admin/storage/investigations"
    assert client.get(url, headers=USER).status_code == 401

    def ids(**params) -> list[str]:
        page = client.get(url, params=params, headers=admin_headers).json()
        assert [i["id"] for i in page["items"]] == page["ids"][:50]
        return page["ids"]

    assert ids() == [old["id"], middle["id"], new["id"], working["id"]]  # oldest first
    assert ids(older_than_days=30) == [old["id"], middle["id"]]
    assert ids(older_than_days=90, project_id=project["id"]) == [old["id"]]
    assert ids(project_id=str(uuid.uuid4())) == [] and ids(q="nothing like it") == []
    page = client.get(url, params={"limit": 1, "offset": 1}, headers=admin_headers).json()
    assert [i["id"] for i in page["items"]] == [middle["id"]] and len(page["ids"]) == 4

    picked = [old["id"], middle["id"], working["id"]]
    plan = client.post(f"{url}/plan", json={"ids": picked}, headers=admin_headers).json()
    assert plan["investigations"] == 2 and [s["id"] for s in plan["skipped"]] == [working["id"]]
    before = disk_bytes(settings.data_dir)
    done = client.post(
        f"{url}/delete", json={"ids": picked, "mode": "files"}, headers=admin_headers
    ).json()
    assert done["investigations"] == 2 and "Cancel it first" in done["skipped"][0]["reason"]
    assert before - disk_bytes(settings.data_dir) == done["freed_bytes"] == plan["files_bytes"]
    assert ids() == [new["id"], working["id"]]
    assert ids(kept="files_deleted") == [old["id"], middle["id"]]

    done = client.post(
        f"{url}/delete", json={"ids": picked[:2], "mode": "all"}, headers=admin_headers
    ).json()
    assert done["investigations"] == 2 and done["skipped"] == []
    assert ids(kept="any") == [new["id"], working["id"]]
    log = client.get("/api/v1/admin/audit?entity=investigation", headers=admin_headers).json()
    assert [e["action"] for e in log["events"]] == [
        "investigation.delete",
        "investigation.delete",
        "investigation.delete_files",
        "investigation.delete_files",
    ]


def test_downloads_and_uploads_nobody_uses(client, finished, run_jobs, settings, admin_headers, db):
    inv = finished(LOG)
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as z:
        z.writestr("a.log", LOG * 3)
    never_used = upload(client, "never.zip", packed.getvalue())
    run_jobs()
    unfinished = client.post(
        "/api/v1/uploads",
        json={"project_key": "SUZ", "filename": "big.log", "size": 100},
        headers=USER,
    ).json()
    part = settings.data_dir / "uploads" / f"{unfinished['id']}.part"
    part.write_bytes(b"half")

    def page() -> dict:
        return client.get("/api/v1/admin/storage", headers=admin_headers).json()

    got = page()
    assert got["stored_files"] == 2 and got["investigations"] == 1
    assert 0 < got["disk_free"] <= got["disk_total"]
    assert got["unused_files"] == 0  # all from today: someone may be about to start with them
    age(db, 2)
    two_days = time.time() - 2 * 86_400
    os.utime(part, (two_days, two_days))
    got = page()
    assert got["unused_files"] == 2 and got["unused_bytes"] > len(packed.getvalue())

    before = disk_bytes(settings.data_dir)
    r = client.delete("/api/v1/admin/storage/unused", headers=admin_headers)
    assert r.json()["freed_bytes"] == before - disk_bytes(settings.data_dir) == got["unused_bytes"]
    assert len(blobs(settings)) == 1 and not part.exists()
    assert (folder(settings, inv) / "inputs/uploads/tcu_main.log").is_file()
    for u in (never_used, unfinished):
        assert client.get(f"/api/v1/uploads/{u['id']}").status_code == 404
    assert page()["unused_files"] == 0
