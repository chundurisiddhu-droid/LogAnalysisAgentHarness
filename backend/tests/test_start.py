"""The start of an investigation: its progress, Cancel from the first second, and Try again."""

import errno
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from agent_helpers import LOG, events, run_turns, start, upload
from conftest import USER
from langchain_core.messages import AIMessage
from sqlalchemy import func, select, update

from lumina import jobs
from lumina.db import get_sessionmaker
from lumina.files import archives
from lumina.harness import logindex, turns
from lumina.models import Investigation, Job, Turn
from lumina.services import investigations, starting

API = "/api/v1/investigations"
LINES = LOG.count(b"\n")


def create(client, run_jobs, **extra) -> dict:
    """Start investigation is pressed; no worker has looked at it yet."""
    files = extra.pop("files", None)
    if files is None:
        files = [{"source": "upload", "id": upload(client, "tcu_main.log", LOG)["id"]}]
        run_jobs()
    body = {"project_key": "SUZ", "description": "Upload stops.", "agent": "rca", "files": files}
    r = client.post(API, json={**body, **extra}, headers=USER)
    assert r.status_code == 201, r.text
    return r.json()


def get(client, inv_id: str) -> dict:
    return client.get(f"{API}/{inv_id}").json()


def progress(client, inv_id: str) -> dict:
    return client.get(f"{API}/{inv_id}/start").json()


def cancel(client, inv_id: str):
    return client.post(f"{API}/{inv_id}/cancel", headers=USER)


def retry(client, inv_id: str):
    return client.post(f"{API}/{inv_id}/retry", json={}, headers=USER)


def folder(settings, inv_id: str):
    return investigations.workspace(settings, uuid.UUID(inv_id))


def leftovers(settings, inv_id: str) -> list[str]:
    internal = folder(settings, inv_id) / ".lumina"
    return sorted(p.name for p in internal.iterdir()) if internal.is_dir() else []


@pytest.fixture
def every_tick(monkeypatch):
    """Progress is written, and Cancel is looked for, at every chunk."""
    monkeypatch.setattr(starting, "EVERY", 0.0)
    monkeypatch.setattr(logindex, "BATCH", 50)


@pytest.fixture
def on_tick(every_tick, monkeypatch):
    """Runs something once, the first time a long step says how far it is."""
    todo: list = []
    tick = starting.Progress.tick

    def spy(self, text, **numbers):
        if todo and numbers.get("done"):
            todo.pop()()
        tick(self, text, **numbers)

    monkeypatch.setattr(starting.Progress, "tick", spy)
    return todo.append


def test_every_step_is_recorded_until_the_agent_works(
    client, project, run_jobs, settings, model, every_tick, monkeypatch
):
    seen: list[tuple[str, int, str]] = []
    save = starting.Progress._save

    def spy(self, values, text):
        seen.append((values["step"], values.get("done", 0), text))
        save(self, values, text)

    monkeypatch.setattr(starting.Progress, "_save", spy)
    inv = create(client, run_jobs)
    first = inv["start"]
    assert (first["step"], first["logs"], first["file_count"]) == ("space", True, 1)
    assert first["files"] == ["tcu_main.log"] and first["queue"] is None

    run_jobs()
    waiting = progress(client, inv["id"])
    assert waiting["status"] == "queued" and waiting["start"]["step"] == "index"

    during: list[dict] = []
    model.script = [lambda _: during.append(progress(client, inv["id"])) or AIMessage(content="ok")]
    run_turns(settings)
    steps = list(dict.fromkeys(step for step, _, _ in seen))
    assert steps == ["logs", "index", "agent", "done"]  # no code graph in this project
    assert max(done for step, done, _ in seen if step == "index") == len(LOG)
    assert any(text.startswith("Indexing the logs: ") for _, _, text in seen)
    # The model is asked for the first time: the start is over.
    assert during[0]["start"]["step"] == "done" and during[0]["status"] == "running"
    assert during[0]["status_detail"] == "The agent is working."
    assert progress(client, inv["id"])["start"]["lines"] == LINES

    # A later turn has no start.
    client.post(f"{API}/{inv['id']}/messages", json={"text": "And now?"}, headers=USER)
    assert progress(client, inv["id"])["start"]["step"] == "done"


def test_cancel_before_a_worker_looks_at_it_and_try_again(
    client, project, run_jobs, settings, model
):
    inv = create(client, run_jobs)
    other = client.post(f"{API}/{inv['id']}/cancel", headers={"X-Lumina-User": "Someone else"})
    assert other.status_code == 409
    assert cancel(client, inv["id"]).status_code == 200
    got = get(client, inv["id"])
    assert (got["status"], got["status_detail"]) == ("cancelled", "Cancelled by Test User.")
    assert cancel(client, inv["id"]).status_code == 409  # nothing runs any more
    run_jobs()
    got = get(client, inv["id"])
    assert got["status"] == "cancelled" and got["turns"] == []
    assert not (folder(settings, inv["id"]) / "inputs").exists()

    # Without its files the agent has nothing to go on with.
    r = client.post(f"{API}/{inv['id']}/messages", json={"text": "Go on."}, headers=USER)
    assert r.status_code == 409 and "Try again" in r.json()["detail"]

    r = retry(client, inv["id"])
    assert r.status_code == 201 and r.json() is None
    again = get(client, inv["id"])
    assert again["status"] == "preparing" and again["start"]["attempt"] == 2
    run_jobs()
    run_turns(settings)
    got = get(client, inv["id"])
    assert got["status"] == "completed" and [t["kind"] for t in got["turns"]] == ["start"]
    assert any(
        f"Indexed {LINES} lines in 1 file " in str(e["data"]) for e in events(client, inv["id"])
    )


def test_cancel_while_the_files_are_unpacked(client, project, run_jobs, settings, on_tick):
    inv = create(client, run_jobs)
    on_tick(lambda: cancel(client, inv["id"]))
    run_jobs()
    got = get(client, inv["id"])
    assert got["status"] == "cancelled" and got["turns"] == []
    assert leftovers(settings, inv["id"]) == []


def test_try_again_while_the_cancelled_one_still_unpacks(
    client, project, run_jobs, settings, on_tick
):
    inv = create(client, run_jobs)
    on_tick(lambda: (cancel(client, inv["id"]), retry(client, inv["id"])))
    run_jobs()  # the first job stops, the second prepares the files
    got = get(client, inv["id"])
    assert got["status"] == "queued" and len(got["turns"]) == 1
    assert (folder(settings, inv["id"]) / "inputs/uploads/tcu_main.log").read_bytes() == LOG
    assert leftovers(settings, inv["id"]) == []


def test_deleted_while_the_files_are_unpacked(client, project, run_jobs, settings, on_tick, db):
    inv = create(client, run_jobs)

    def gone() -> None:
        cancel(client, inv["id"])
        r = client.delete(f"{API}/{inv['id']}?mode=all", headers=USER)
        assert r.status_code == 200, r.text

    on_tick(gone)
    run_jobs()
    assert client.get(f"{API}/{inv['id']}").status_code == 404
    assert not folder(settings, inv["id"]).exists()


def test_try_again_after_the_disk_was_full(client, project, run_jobs, settings, model, monkeypatch):
    def full(*_: object) -> None:
        raise OSError(errno.ENOSPC, "No space left on device", "/srv/secret/path")

    inv = create(client, run_jobs)
    with monkeypatch.context() as m:
        m.setattr(archives, "link_or_copy", full)
        run_jobs()
    got = progress(client, inv["id"])
    assert got["status"] == "failed" and got["start"]["step"] == "logs"
    assert got["status_detail"] == "Preparing the files failed: the server's disk is full"

    # The agent used to start here without any log file.
    assert retry(client, inv["id"]).json() is None
    run_jobs()
    model.script = [AIMessage(content="Read them.")]
    run_turns(settings)
    assert get(client, inv["id"])["status"] == "completed"
    assert progress(client, inv["id"])["start"]["lines"] == LINES


def test_cancel_while_the_logs_are_indexed(client, project, run_jobs, settings, model, on_tick):
    inv = start(client, run_jobs)
    on_tick(lambda: cancel(client, inv["id"]))
    run_turns(settings)
    got = get(client, inv["id"])
    assert got["status"] == "cancelled" and got["turns"][0]["error"] == "Cancelled by Test User."
    assert got["start"]["step"] == "index"
    assert model.seen == [] and leftovers(settings, inv["id"]) == []

    # The files are there, so the agent goes on: with a new index.
    assert retry(client, inv["id"]).json()["kind"] == "retry"
    assert progress(client, inv["id"])["start"]["step"] == "index"
    run_turns(settings)
    assert get(client, inv["id"])["status"] == "completed"
    assert progress(client, inv["id"])["start"]["step"] == "done"


def test_a_failure_of_the_agent_itself_does_not_bring_the_start_back(
    client, project, run_jobs, settings, model
):
    inv = start(client, run_jobs)
    model.script = [RuntimeError("proxy said 503")]
    run_turns(settings)
    assert progress(client, inv["id"])["start"]["step"] == "done"
    retry(client, inv["id"])
    assert progress(client, inv["id"])["start"]["step"] == "done"


def test_the_place_in_the_queue(client, project, run_jobs, settings, db):
    ids = [start(client, run_jobs, name=f"{n}.log")["id"] for n in "abc"]
    rows = [db.scalar(select(Turn).where(Turn.investigation_id == i)) for i in ids]
    assert turns.queue(db, rows[0], 1) is None  # its place is free, it starts in a moment
    with get_sessionmaker()() as s:
        assert turns.claim(s, "w1") == rows[0].id
    db.expire_all()
    assert turns.queue(db, rows[1], 2) is None
    db.execute(
        update(Turn)
        .where(Turn.id == rows[2].id)
        .values(created_at=datetime.now(UTC) - timedelta(minutes=3))
    )
    db.commit()
    second, third = turns.queue(db, rows[1], 1), turns.queue(db, rows[2], 1)
    assert (second.places, second.before) == (1, 0)
    assert third.before == 1 and 179 < third.seconds < 200
    # The page gets it as long as it waits, and only then.
    one = settings.model_copy(update={"agent_workers": 1})
    assert starting.view(db, one, db.get(Investigation, uuid.UUID(ids[2]))).queue.before == 1
    assert starting.view(db, one, db.get(Investigation, uuid.UUID(ids[0]))).queue is None


def test_an_fta_without_logs_adds_the_ticket(client, project, run_jobs, settings, model, db):
    inv = create(client, run_jobs, agent="fta", files=[])
    assert inv["start"]["logs"] is False and inv["start"]["files"] == []
    run_jobs()
    assert progress(client, inv["id"])["start"]["step"] == "agent"
    run_turns(settings)
    assert progress(client, inv["id"])["start"]["step"] == "done"


def test_investigations_of_an_earlier_release(client, project, run_jobs, settings, model, db):
    """No progress was recorded for them, and their jobs don't say which attempt it is."""
    inv = create(client, run_jobs)
    db.execute(update(Investigation).values(start_progress=None))
    db.execute(
        update(Job)
        .where(Job.kind == "prepare_investigation")
        .values(payload={"investigation_id": inv["id"]})
    )
    db.commit()
    (folder(settings, inv["id"]) / "inputs/uploads").mkdir(parents=True)  # half-prepared
    run_jobs()
    run_turns(settings)
    got = get(client, inv["id"])
    assert got["status"] == "completed" and got["start"] is None
    assert progress(client, inv["id"])["start"] is None


def test_a_job_that_runs_twice_changes_nothing(client, project, run_jobs, settings, db):
    inv = start(client, run_jobs)
    jobs.enqueue(db, "prepare_investigation", {"investigation_id": inv["id"], "attempt": 1})
    db.commit()
    run_jobs()
    assert db.scalar(select(func.count()).select_from(Turn)) == 1
    assert (folder(settings, inv["id"]) / "inputs/uploads/tcu_main.log").exists()
