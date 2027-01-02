"""What goes wrong only now and then: two people at the same moment, a slow line, a restart, and a
failure that nobody was told about."""

import threading
from collections.abc import Callable

import httpx
import pytest
from agent_helpers import call, connect, run_turns, start
from conftest import USER
from fastapi.responses import FileResponse
from langchain_core.messages import AIMessage
from sqlalchemy import select
from starlette.requests import ClientDisconnect

from lumina import jobs
from lumina.db import get_engine, get_sessionmaker
from lumina.harness import runner, trace, turns
from lumina.models import (
    Event,
    InventoryStatus,
    Investigation,
    Job,
    JobStatus,
    StoredFile,
    Ticket,
    TicketAttachment,
    Turn,
    Upload,
)
from lumina.services import stored_files, trackers, uploads
from lumina.trackers import registry

API = "/api/v1"
LOG = b"12-17 10:15:00.123  1234  1250 I Uplink: tick\n" * 200


def together(*do: Callable[[], object]) -> list[object]:
    """Run them at the same moment; what each gave, or the error it ended with."""
    at = threading.Barrier(len(do))
    got: list[object] = [None] * len(do)

    def one(n: int) -> None:
        at.wait()
        try:
            got[n] = do[n]()
        except Exception as exc:
            got[n] = exc

    threads = [threading.Thread(target=one, args=(n,)) for n in range(len(do))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    return got


# --- The live steps -------------------------------------------------------------------------------


def test_a_step_that_appears_late_still_reaches_the_page(client, project, run_jobs, db):
    inv = start(client, run_jobs)
    follower = trace.Follower(inv["id"], 0)
    had = [e.id for e in follower.new(db)]
    assert had
    sessions = get_sessionmaker()
    with sessions() as slow:
        slow.add(Event(investigation_id=inv["id"], kind="status", data={"text": "first"}))
        slow.flush()
        trace.record(sessions, inv["id"], None, "status", {"text": "second"})
        assert [e.data["text"] for e in follower.new(db)] == ["second"]
        slow.commit()
    assert [e.data["text"] for e in follower.new(db)] == ["first"]
    assert follower.new(db) == []
    # A page that comes back says what it had last. It gets the last seconds once more.
    again = trace.Follower(inv["id"], had[-1] + 2)
    assert {"first", "second"} <= {e.data.get("text") for e in again.new(db)}


def test_old_steps_are_not_sent_twice(client, project, run_jobs, db):
    inv = start(client, run_jobs)
    ids = list(db.scalars(select(Event.id).where(Event.investigation_id == inv["id"])))
    db.query(Event).update({Event.created_at: Event.created_at - trace.SETTLED * 2})
    db.commit()
    assert trace.Follower(inv["id"], max(ids)).new(db) == []
    follower = trace.Follower(inv["id"], 0)
    assert [e.id for e in follower.new(db, 1)] == ids[:1]
    assert [e.id for e in follower.new(db)] == ids[1:]
    assert follower.new(db) == []


# --- Connections to the database ------------------------------------------------------------------


def test_bytes_on_their_way_hold_no_connection(client, project, run_jobs, monkeypatch):
    """There are 15 for everyone, and a slow line takes minutes."""
    inv = start(client, run_jobs)
    held = []

    async def body(*args) -> int:
        held.append(get_engine().pool.checkedout())
        return len(LOG)

    monkeypatch.setattr(uploads, "append_chunk", body)
    new = {"project_key": "SUZ", "filename": "a.log", "size": len(LOG)}
    made = client.post(f"{API}/uploads", json=new, headers=USER).json()
    r = client.put(f"{API}/uploads/{made['id']}?offset=0", content=LOG, headers=USER)
    assert r.json()["received"] == len(LOG)

    original = FileResponse.__call__

    async def send(self, scope, receive, send_):
        held.append(get_engine().pool.checkedout())
        await original(self, scope, receive, send_)

    monkeypatch.setattr(FileResponse, "__call__", send)
    path = f"{API}/investigations/{inv['id']}/workspace/file"
    got = client.get(path, params={"path": "/inputs/manifest.json", "download": True})
    assert got.status_code == 200, got.text
    assert held == [0, 0]


def test_closing_the_page_during_an_upload_is_no_fault(client, project, monkeypatch):
    async def gone(*args) -> int:
        raise ClientDisconnect

    monkeypatch.setattr(uploads, "append_chunk", gone)
    new = {"project_key": "SUZ", "filename": "a.log", "size": len(LOG)}
    made = client.post(f"{API}/uploads", json=new, headers=USER).json()
    r = client.put(f"{API}/uploads/{made['id']}?offset=0", content=LOG, headers=USER)
    assert r.status_code == 499


# --- Two at the same moment -----------------------------------------------------------------------


def test_the_same_file_twice_at_once(client, project, settings, db):
    def store(n: int) -> Callable[[], None]:
        part = settings.data_dir / f"{n}.part"
        part.write_bytes(LOG)
        sha = stored_files.sha256_of(part)

        def run() -> None:
            with get_sessionmaker()() as s:
                stored_files.store(s, settings, part, sha, "a.log")
                s.commit()

        return run

    assert together(*[store(n) for n in range(4)]) == [None] * 4
    assert len(db.scalars(select(StoredFile)).all()) == 1


def test_a_new_ticket_fetched_by_two_people(client, admin_headers, project, db):
    connect(client, admin_headers, project)

    def fetch() -> int:
        body = {"ref": "SUZ-4821"}
        return client.post(f"{API}/projects/SUZ/tickets/fetch", json=body, headers=USER).status_code

    assert together(fetch, fetch, fetch) == [200] * 3
    assert len(db.scalars(select(Ticket)).all()) == 1


def test_a_connection_used_for_the_first_time_by_two(client, admin_headers, project, db):
    connect(client, admin_headers, project)
    tracker = db.scalar(select(trackers.Tracker.id))

    def remember() -> None:
        with get_sessionmaker()() as s:
            trackers._remember(s, tracker, True)
            s.commit()

    trackers._forget_state(db, tracker)
    db.commit()
    assert together(*[remember] * 4) == [None] * 4


def test_a_ticket_that_was_moved_in_jira_can_be_fetched_again(client, admin_headers, project):
    """Jira answers to the old key too, with the new one."""
    live = {"base_url": "https://jira.example.com", "username": "bot@example.com"}
    connect(client, admin_headers, project, secret="token", **live)
    moved = {"key": "NEW-5", "fields": {"summary": "Moved", "comment": {"comments": []}}}
    registry.transport = httpx.MockTransport(lambda _: httpx.Response(200, json=moved))
    try:
        for _ in range(2):
            r = client.post(
                f"{API}/projects/SUZ/tickets/fetch",
                json={"ref": "SUZ-7", "refresh": True},
                headers=USER,
            )
            assert (r.status_code, r.json()["key"]) == (200, "NEW-5")
    finally:
        registry.transport = None


# --- Uploads --------------------------------------------------------------------------------------


@pytest.fixture
def upload(client, project, db) -> Upload:
    new = {"project_key": "SUZ", "filename": "a.log", "size": len(LOG)}
    made = client.post(f"{API}/uploads", json=new, headers=USER).json()
    client.put(f"{API}/uploads/{made['id']}?offset=0", content=LOG, headers=USER)
    client.post(f"{API}/uploads/{made['id']}/complete", headers=USER)
    return db.get_one(Upload, made["id"])


def test_a_file_taken_out_while_it_is_stored_stays_out(
    client, upload, run_jobs, settings, db, monkeypatch
):
    hashed = stored_files.sha256_of

    def then_removed(path):
        sha = hashed(path)
        assert client.delete(f"{API}/uploads/{upload.id}", headers=USER).status_code == 204
        return sha

    monkeypatch.setattr(stored_files, "sha256_of", then_removed)
    run_jobs()
    db.refresh(upload)
    assert upload.status == "removed"
    assert not uploads.part_path(settings, upload.id).exists()


def test_a_file_taken_out_before_it_is_stored_leaves_nothing(
    client, upload, run_jobs, settings, db
):
    part = uploads.part_path(settings, upload.id)
    assert part.is_file()
    client.delete(f"{API}/uploads/{upload.id}", headers=USER)
    run_jobs()
    db.refresh(upload)
    assert upload.status == "removed" and not part.exists()


def test_a_look_inside_that_failed_is_tried_again(
    client, admin_headers, upload, run_jobs, db, settings, monkeypatch
):
    def full(*args, **kwargs):
        raise OSError("No space left on device")

    with monkeypatch.context() as m:
        m.setattr(stored_files.archives, "inventory", full)
        run_jobs()
    (stored,) = db.scalars(select(StoredFile)).all()
    assert stored.inventory_status == InventoryStatus.failed
    part = settings.data_dir / "again.part"
    part.write_bytes(LOG)
    stored_files.store(db, settings, part, stored.sha256, "a.log")
    db.commit()
    run_jobs()
    db.refresh(stored)
    assert (stored.inventory_status, stored.inventory_error) == (InventoryStatus.ready, "")


# --- Restarts and failures ------------------------------------------------------------------------


def test_a_download_given_up_after_restarts_says_so(client, admin_headers, project, db, settings):
    connect(client, admin_headers, project)
    body = {"ref": "SUZ-4821"}
    ticket = client.post(f"{API}/projects/SUZ/tickets/fetch", json=body, headers=USER).json()
    att = ticket["attachments"][0]["id"]
    path = f"{API}/tickets/{ticket['id']}/downloads"
    client.post(path, json={"attachment_ids": [att]}, headers=USER)
    job = db.scalar(select(Job))
    # The name of this very process: in a container each one has the same.
    job.status, job.worker, job.attempts = JobStatus.running, jobs.worker_name(), jobs.MAX_ATTEMPTS
    db.commit()
    assert jobs.recover(get_sessionmaker(), settings) == 1
    row = db.get_one(TicketAttachment, att, populate_existing=True)
    assert row.download_status == "failed" and "LUMINA stopped" in row.download_error


def test_a_turn_given_up_after_restarts_ends_on_the_page(client, project, run_jobs, db):
    inv = start(client, run_jobs)
    turn = db.scalar(select(Turn))
    turn.status, turn.attempts, turn.worker = "running", turns.MAX_ATTEMPTS, jobs.worker_name()
    db.commit()
    assert turns.recover(db) == 1
    last = db.scalars(select(Event).order_by(Event.id.desc())).first()
    assert (last.kind, last.data["status"]) == ("turn_finished", "failed")
    assert "LUMINA stopped" in last.data["error"]
    assert db.get_one(Investigation, inv["id"]).status == "failed"


def test_answers_do_not_count_as_restarts(client, project, run_jobs, settings, model, db):
    inv = start(client, run_jobs)
    ask = {"text": "Every time?", "why": "w", "options": ["Yes", "No"], "assumption": "Yes"}
    for n in range(turns.MAX_ATTEMPTS):
        model.script = [
            AIMessage(content="", tool_calls=[call("ask_user", {"questions": [ask]}, n)])
        ]
        run_turns(settings)
        got = client.get(f"{API}/investigations/{inv['id']}").json()
        r = client.post(
            f"{API}/investigations/{inv['id']}/questions/{got['question']['id']}/answer",
            json={"answers": [{"choices": ["Yes"]}]},
            headers=USER,
        )
        assert r.status_code == 200, r.text
    with get_sessionmaker()() as s:
        turn_id = turns.claim(s, "w")
    assert turns.recover(db) == 1
    assert db.get_one(Turn, turn_id, populate_existing=True).status == "queued"


def test_a_turn_that_cannot_start_says_so(client, project, run_jobs, settings, monkeypatch):
    inv = start(client, run_jobs)

    def broken(*args):
        raise RuntimeError("the graph's file is damaged")

    monkeypatch.setattr(runner, "run_turn", broken)
    assert turns.run_one(get_sessionmaker(), settings)
    got = client.get(f"{API}/investigations/{inv['id']}").json()
    assert got["status"] == "failed" and "the graph's file is damaged" in got["status_detail"]


def test_an_old_investigation_goes_on_when_its_model_is_switched_off(
    client, admin_headers, project, run_jobs, settings, model
):
    inv = start(client, run_jobs)
    model.script = [RuntimeError("proxy said 503")]
    run_turns(settings)
    models = f"{API}/admin/models"
    new = {"name": "Model B", "deployment": "gpt-b", "context_window": 400_000}
    other = client.post(models, json=new, headers=admin_headers).json()
    old = project["model"]["id"]
    page = f"{API}/investigations/{inv['id']}"
    client.patch(
        f"{API}/admin/projects/{project['id']}",
        json={"default_model_id": other["id"]},
        headers=admin_headers,
    )
    off = client.patch(f"{models}/{old}", json={"enabled": False}, headers=admin_headers)
    assert off.status_code == 200, off.text
    r = client.post(f"{page}/messages", json={"text": "Go on", "model_id": old}, headers=USER)
    assert r.status_code == 422 and "no longer available" in r.json()["detail"]
    r = client.post(f"{page}/retry", json={}, headers=USER)
    assert (r.status_code, r.json()["model_name"]) == (201, "Model B"), r.text


# --- Searching ------------------------------------------------------------------------------------


@pytest.mark.parametrize(("q", "found"), [("can_gateway", 1), ("100%", 1), ("can%gateway", 0)])
def test_a_search_takes_every_character_as_it_is(client, project, run_jobs, db, q, found):
    inv = start(client, run_jobs)
    row = db.get_one(Investigation, inv["id"])
    row.title = "can_gateway stops at 100% load"
    db.commit()
    got = client.get(f"{API}/investigations/search", params={"q": q}).json()
    assert got["total"] == found
