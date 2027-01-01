"""The Health page of LUMINA Admin (F-50): what works, what failed, how long everything takes."""

import json
import os
import subprocess
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from agent_helpers import call, run_turns, start
from conftest import USER
from langchain_core.messages import AIMessage
from sqlalchemy import select, text, update
from test_tracker_connections import JIRA, _project, _tracker, admin  # noqa: F401

from lumina import load, migrate
from lumina.db import get_engine, get_sessionmaker
from lumina.harness import llm, sandbox
from lumina.harness.config import SET_UP
from lumina.meter import Meter, meter, percentile, quarter
from lumina.models import (
    AuditEvent,
    Event,
    HealthCheck,
    Investigation,
    Job,
    ModelCall,
    Release,
    RequestTime,
    StepTime,
    Turn,
    WorkTime,
)
from lumina.services import deletion, health, request_times, work_times
from lumina.services import health_numbers as numbers
from lumina.trackers import registry

URL = "/api/v1/admin/health"
NOW = datetime.now(UTC)
GB = 1024**3


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    """Room on the disk, a server that has little to do, and nothing counted yet."""
    monkeypatch.setattr(deletion, "disk", lambda _: deletion.Disk(total=1000 * GB, free=500 * GB))
    monkeypatch.setattr(load, "now", lambda: load.Load(12.5, 40.0, 64 * GB, 16))
    meter._take()


@pytest.fixture
def page(admin, settings):  # noqa: F811
    """Asks for the page, after looking at everything."""

    def ask(look: bool = True) -> dict:
        return admin("POST", f"{URL}/check") if look else admin("GET", URL)

    return ask


def part(page: dict, kind: str) -> dict:
    [found] = [p for p in page["parts"] if p["kind"] == kind]
    return found


def ago(**time: float) -> datetime:
    return datetime.now(UTC) - timedelta(**time)


def calls(db, inv_id: str, ms: list[int], at: datetime, model: str = "Model A", **values) -> None:
    turn = db.scalar(select(Turn.id).where(Turn.investigation_id == uuid.UUID(inv_id)))
    db.add_all(
        ModelCall(
            investigation_id=uuid.UUID(inv_id),
            turn_id=turn,
            model_name=model,
            duration_ms=n,
            created_at=at,
            **values,
        )
        for n in ms
    )
    db.commit()


def work(db, inv: Investigation, at: datetime, total: int = 60_000, **values) -> WorkTime:
    row = WorkTime(
        **{
            "investigation_id": inv.id,
            "kind": "start",
            "model_name": inv.model_name,
            "ended_at": at,
            "total_ms": total,
            **values,
        }
    )
    db.add(row)
    db.commit()
    return row


def investigation(db, project: dict, status: str = "completed", **values) -> Investigation:
    inv = Investigation(
        **{
            "project_id": uuid.UUID(project["id"]),
            "title": "Upload stops",
            "description": "x",
            "agent": "rca",
            "model_name": "Model A",
            "model_id": uuid.UUID(project["model"]["id"]),
            "status": status,
            "started_by": "Test User",
            **values,
        }
    )
    db.add(inv)
    db.commit()
    return inv


# -- what works --------------------------------------------------------------------------------
def test_the_page_is_only_for_lumina_admins(client, admin, page):  # noqa: F811
    for method, path in [
        ("GET", ""), ("POST", "/check"), ("GET", "/limits"), ("GET", "/failures"),
        ("GET", "/times"), ("GET", "/numbers"), ("GET", "/numbers/chart?key=whole"),
        ("GET", "/work/1"), ("GET", "/parts/disk/chart"),
    ]:  # fmt: skip
        assert client.request(method, URL + path, headers=USER).status_code == 401, path
    first = page(look=False)  # LUMINA has just started and didn't look yet
    assert first["checked_at"] is None
    assert {p["state"] for p in first["parts"]} == {"ok", "off"}
    got = page()
    assert got["checked_at"]
    assert [p["kind"] for p in got["parts"] if p["state"] == "off"] == ["sandbox", "graphs"]
    assert part(got, "server")["facts"]["memory"] == 40
    assert part(got, "database")["facts"]["bytes"] > 0
    assert part(got, "work")["facts"] == {"running": 0, "waiting": 0}
    assert got["days"][0] == {"done": 0, "failed": 0, "p50": None, "longest_wait": None}
    # This hour is looked at, the 23 before aren't.
    assert part(got, "disk")["hours"] == [""] * 23 + ["ok"]
    assert part(got, "graphs")["hours"][-1] == "idle"


def test_lumina_signs_in_to_jira_by_itself_until_it_is_refused(
    client, admin, page, db  # noqa: F811
):  # fmt: skip
    jira = _tracker(admin, JIRA)
    _project(admin, "AAA", tracker_id=jira["id"])
    answer = {"code": 200, "asked": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        answer["asked"] += 1
        return httpx.Response(answer["code"], json={"displayName": "bot"})

    registry.transport = httpx.MockTransport(handler)
    try:
        works = part(page(), "tracker")
        assert (works["state"], works["name"]) == ("ok", "Company Jira")
        assert works["facts"]["projects"] == ["Project AAA"]
        assert works["facts"]["ms"] >= 0
        # It doesn't answer: LUMINA asks again and again.
        answer["code"] = 503
        gone = part(page(), "tracker")
        assert gone["state"] == "fail"
        assert not gone["facts"]["refused"]
        assert gone["since"] > works["since"]
        assert part(page(), "tracker")["since"] == gone["since"]
        answer["code"] = 200
        assert part(page(), "tracker")["state"] == "ok"
        # It refuses the login: trying that again by itself could lock the account.
        answer["code"] = 401
        refused = part(page(), "tracker")
        assert refused["state"] == "fail"
        assert refused["facts"]["refused"]
        assert "refused" in refused["facts"]["message"]
        asked = answer["asked"]
        got = page()
        assert answer["asked"] == asked
        assert part(got, "tracker")["hours"][-1] == "fail"
        [on_home] = admin("GET", "/api/v1/admin/home")["health"]
        assert (on_home["kind"], on_home["name"]) == ("tracker", "Company Jira")
        # A test by an admin says at once that it works again, without another look.
        answer["code"] = 200
        assert admin("POST", f"/api/v1/admin/trackers/{jira['id']}/test")["ok"]
        assert part(page(look=False), "tracker")["state"] == "ok"
        assert admin("GET", "/api/v1/admin/home")["health"] == []
    finally:
        registry.transport = None
    counted = db.scalar(select(RequestTime).where(RequestTime.kind == f"tracker:{jira['id']}"))
    assert counted.count > 0
    assert "secret" not in json.dumps(got) and "api-token-123" not in json.dumps(got)


def test_a_model_that_fails_and_what_can_be_tried_again(
    client, admin, page, project, run_jobs, settings, model, monkeypatch  # noqa: F811
):  # fmt: skip
    class Refused(RuntimeError):
        status_code = 503

    inv = start(client, run_jobs)
    model.script = [Refused("proxy said 503")]
    run_turns(settings)
    work_times.measure_new(get_sessionmaker())
    got = page()
    broken = part(got, "model")
    assert (broken["state"], broken["name"]) == ("fail", "Model A")
    assert (broken["facts"]["failed"], broken["facts"]["problem"]) == (1, "503")
    assert got["again"] == []
    assert got["days"][0]["failed"] == 1
    # One that LUMINA asked for something wrong says nothing about the model.
    with get_sessionmaker()() as db:
        db.execute(update(StepTime).values(problem="400"))
        db.commit()
        assert part(page(look=False), "model")["state"] == "ok"
        db.execute(update(StepTime).values(problem="503"))
        db.commit()

    # A test that works says that it is over.
    tested = {"ok": True, "message": "Model A answered."}
    monkeypatch.setattr(llm, "test_model", lambda *_: tested)
    test = f"/api/v1/admin/models/{project['model']['id']}/test"
    assert admin("POST", test) == tested
    got = page(look=False)
    assert part(got, "model")["state"] == "ok"
    [again] = got["again"]
    assert (again["name"], again["investigations"]) == ("Model A", [inv["id"]])
    r = client.post(f"{URL}/try-again", json={"investigation_ids": [inv["id"]]}, headers=USER)
    assert r.status_code == 401
    ids = {"investigation_ids": [inv["id"], str(uuid.uuid4())]}
    done = admin("POST", f"{URL}/try-again", ids)
    assert done["count"] == 1
    assert len(done["problems"]) == 1
    assert page(look=False)["again"] == []
    model.script = [AIMessage(content="It worked.")]
    run_turns(settings)
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["status"] == "completed"

    # A test that fails says that it doesn't work.
    tested = {"ok": False, "message": "The call failed: x", "problem": "APITimeoutError"}
    assert not admin("POST", test)["ok"]
    assert part(page(look=False), "model")["facts"]["problem"] == "APITimeoutError"


def test_a_model_slower_than_usual(client, page, project, run_jobs, db):
    inv = start(client, run_jobs)
    calls(db, inv["id"], [4000] * 20, ago(days=3))
    calls(db, inv["id"], [11_000] * 3, ago(minutes=5))
    assert part(page(), "model")["state"] == "ok"  # not 3 times slower
    calls(db, inv["id"], [14_000] * 5, ago(minutes=5))
    slow = part(page(), "model")
    assert slow["state"] == "warn"
    assert (slow["facts"]["now_ms"], slow["facts"]["usual_ms"]) == (14_000, 4000)


def test_disk_memory_pages_and_backups(admin, page, settings, db, monkeypatch):  # noqa: F811
    db.add_all(
        HealthCheck(
            at=ago(days=d), busy=1, connections=2, disk_free=(500 + 10 * d) * GB,
            memory=95.0, states={}, facts={},
        )
        for d in range(1, 11)
    )  # fmt: skip
    db.commit()
    disk = part(page(), "disk")
    assert disk["state"] == "ok"
    assert 45 < disk["facts"]["days"] < 55  # 10 GB a day, 500 GB left
    points = admin("GET", f"{URL}/parts/disk/chart")
    assert points[0]["value"] == 600 * GB
    monkeypatch.setattr(deletion, "disk", lambda _: deletion.Disk(total=1000 * GB, free=90 * GB))
    assert part(page(look=False), "disk")["state"] == "warn"  # full in 9 days
    monkeypatch.setattr(deletion, "disk", lambda _: deletion.Disk(total=1000 * GB, free=GB // 2))
    assert part(page(look=False), "disk")["state"] == "fail"

    # Memory: only when it stays full for a while.
    assert part(page(look=False), "server")["state"] == "ok"
    monkeypatch.setattr(load, "now", lambda: load.Load(5.0, 95.0, 64 * GB, 16))
    db.execute(text("DELETE FROM health_checks"))
    db.commit()
    assert [part(page(), "server")["state"] for _ in range(3)] == ["ok", "ok", "warn"]

    for _ in range(25):
        meter.add("web", 2500)
    slow = part(page(), "app")
    assert slow["state"] == "warn"
    assert slow["facts"]["p95_now"] > 2000

    # A new LUMINA has some days for its first backup.
    assert part(page(look=False), "backup")["state"] == "ok"
    db.execute(update(Release).values(first_started_at=ago(days=3)))
    db.commit()
    late = part(page(look=False), "backup")
    assert (late["state"], late["facts"]["at"]) == ("warn", None)
    settings.backups_dir.mkdir(parents=True, exist_ok=True)
    (settings.backups_dir / "lumina-db-20261227-020000-manual.sql.gz").write_bytes(b"x" * 10)
    now = part(page(look=False), "backup")
    assert (now["state"], now["facts"]["bytes"]) == ("ok", 10)


def test_the_sandbox_and_its_image(admin, page, db, monkeypatch):  # noqa: F811
    cfg = sandbox.SandboxConfig(engine="podman", image="lumina-sandbox:1")
    monkeypatch.setattr(sandbox, "get_sandbox", lambda _: cfg)
    monkeypatch.setattr(sandbox.shutil, "which", lambda _: None)
    broken = part(page(), "sandbox")
    assert broken["state"] == "fail"
    assert "isn't installed" in broken["facts"]["message"]
    monkeypatch.setattr(sandbox.shutil, "which", lambda name: f"/usr/bin/{name}")
    said = {"code": 125, "error": b"Error: lumina-sandbox:1: image not known\n"}

    def run(argv, **_):  # noqa: ANN001, ANN003, ANN202
        assert argv[:3] == ["podman", "image", "inspect"]
        return subprocess.CompletedProcess(argv, said["code"], b"", said["error"])

    monkeypatch.setattr(sandbox.subprocess, "run", run)
    assert "image not known" in part(page(), "sandbox")["facts"]["message"]
    said["code"] = 0
    assert part(page(), "sandbox")["state"] == "ok"


# -- the investigations now ----------------------------------------------------------------------
def test_an_investigation_that_stands_still_or_waits(page, project, db):
    inv = investigation(db, project, "running")
    turn = Turn(
        investigation_id=inv.id, number=1, kind="start", status="running", requested_by="T",
        model_name="Model A", started_at=ago(minutes=40),
    )  # fmt: skip
    db.add(turn)
    db.flush()
    data = {"n": 1, "name": "run_python", "args": {}, "agent": "main"}
    event = Event(investigation_id=inv.id, turn_id=turn.id, kind="tool_call", data=data)
    event.created_at = ago(minutes=10)
    db.add(event)
    db.commit()
    got = page(look=False)
    [one] = got["running"]
    assert (one["doing"], one["name"]) == ("tool", "run_python")
    assert 2390 < one["seconds"] < 2410
    assert part(got, "work")["facts"]["running"] == 1
    event.created_at = ago(minutes=25)
    db.commit()
    still = part(page(look=False), "still")
    assert (still["state"], still["facts"]["title"]) == ("warn", "Upload stops")
    # Another one waits for a place.
    other = investigation(db, project, "queued")
    db.add(
        Turn(
            investigation_id=other.id, number=1, kind="start", requested_by="T",
            model_name="Model A", created_at=ago(minutes=45),
        )
    )  # fmt: skip
    db.commit()
    got = page(look=False)
    assert part(got, "wait")["facts"]["count"] == 1
    assert got["waiting"] == 1
    assert not [p for p in got["parts"] if p["kind"] == "work"]
    # Many that failed within an hour.
    for _ in range(3):
        work(db, investigation(db, project, "failed"), ago(minutes=20), reason="model")
    assert part(page(look=False), "failed")["facts"]["count"] == 3


def test_when_to_warn(client, admin, page, db):  # noqa: F811
    got = admin("GET", f"{URL}/limits")
    assert got["limits"]["disk_days"] == 14
    assert got["choices"]["backup_days"] == [1, 2, 7, 0]
    changed = {**got["limits"], "backup_days": 0}
    assert admin("PUT", f"{URL}/limits", changed)["limits"]["backup_days"] == 0
    wrong = {**changed, "memory_percent": 5}
    assert "80, 90, 95" in admin("PUT", f"{URL}/limits", wrong, 422)["detail"]
    db.execute(update(Release).values(first_started_at=ago(days=30)))
    db.commit()
    assert part(page(), "backup")["state"] == "ok"
    logged = db.scalars(select(AuditEvent).where(AuditEvent.action == "health_limits.update")).all()
    assert [e.after["backup_days"] for e in logged] == [0]


def test_the_watcher_looks_every_five_minutes(client, settings, db, monkeypatch):
    watcher = health.Watcher(get_sessionmaker(), settings)
    watcher.start()
    assert watcher._thread is None  # tests have no background threads
    assert watcher.tick(1000.0)
    assert not watcher.tick(1030.0)
    assert watcher.tick(1301.0)
    assert len(db.scalars(select(HealthCheck)).all()) == 2


# -- what is measured ----------------------------------------------------------------------------
def test_percentiles_from_counts_are_close_to_the_real_ones():
    one = Meter()
    for ms in range(1, 1001):
        one.add("web", ms)
    ranges = one._take()["web"].ranges
    for share in (0.5, 0.95, 0.99):
        assert percentile(ranges, share) == pytest.approx(share * 1000, rel=0.1)
    assert percentile({}, 0.5) is None


def test_requests_are_counted_and_kept_until_they_are_written(client, db):
    one, sessions = Meter(), get_sessionmaker()
    one.add("web", 10)
    one.save(sessions)
    one.add("web", 1000, failed=True)

    def broken():  # noqa: ANN202
        raise RuntimeError("no database")

    with pytest.raises(RuntimeError):
        one.save(broken)
    one.save(sessions)
    one.save(sessions)  # nothing new
    # A run that begins in one quarter of an hour can end in the next.
    counted = request_times.between(db, quarter(NOW) - timedelta(hours=1), ago(hours=-1))["web"]
    assert (counted.count, counted.failed, counted.longest_ms) == (2, 1, 1000)
    assert sum(counted.ranges.values()) == 2


def test_pages_are_counted_without_waiting_on_purpose(client, admin):  # noqa: F811
    meter._take()
    client.get("/api/v1/projects", headers=USER)
    client.get("/api/v1/health")
    taken = meter._take()
    assert taken["web"].count == 1
    assert taken["db"].count > 0
    assert taken["db"].longest_ms < taken["web"].longest_ms + 1


def test_where_the_time_of_an_investigation_went(client, project, run_jobs, settings, model, db):
    inv = start(client, run_jobs)
    model.script = [
        AIMessage(content="", tool_calls=[call("log_search", {"pattern": "HTTP 401"})]),
        AIMessage(content="The token was too old."),
    ]
    run_turns(settings)
    sessions = get_sessionmaker()
    assert work_times.measure_new(sessions) == 1
    assert work_times.measure_new(sessions) == 0
    row = db.scalar(select(WorkTime))
    assert (row.kind, row.reason, row.model_name) == ("start", "", "Model A")
    parts = [getattr(row, f"{name}_ms") for name in numbers.STEPS]
    assert sum(parts) <= row.total_ms
    lanes = {b.lane for b in numbers.timeline(db, row.id).bars}
    assert {"wait", "files", "index", "model", "tools"} <= lanes
    [tool] = db.scalars(select(StepTime).where(StepTime.kind == "tool"))
    assert (tool.name, tool.problem) == ("log_search", "")
    # Deleting an investigation takes its times too.
    deletion.delete_one(db, settings, uuid.UUID(inv["id"]), "all", by="T", role="admin")
    db.expire_all()
    assert db.scalar(select(WorkTime)) is None
    assert db.scalar(select(StepTime)) is None


def test_steps_side_by_side_count_once():
    def step(lane: str, begin: int, end: int) -> work_times.Step:
        return work_times.Step(lane, NOW + timedelta(seconds=begin), NOW + timedelta(seconds=end))

    steps = [
        step("wait", 0, 5),
        step("model", 5, 25),
        step("model", 10, 30),  # a sub-agent, at the same time
        step("tools", 20, 40),
        step("report", 28, 32),
        step("answer", 40, 100),  # a person took a minute
    ]
    one = work_times.Work("start", NOW, NOW + timedelta(seconds=110), steps)
    assert work_times.add_up(one) == {
        "total_ms": 50_000,
        "wait_ms": 5000,
        "files_ms": 0,
        "index_ms": 0,
        "model_ms": 23_000,  # 5 to 28
        "tools_ms": 8000,  # 32 to 40
        "report_ms": 4000,
    }


@pytest.mark.parametrize(
    ("said", "model_error", "status", "reason"),
    [
        ("Refused: no", "Refused: no", 401, "key"),
        ("Slow down", "Slow down", 429, "limit"),
        ("Too long", "Too long", 400, "request"),
        ("Timeout", "Timeout", None, "model"),
        ("Broken", "Broken", 502, "model"),
        ("The LLM proxy is not set up.", "", None, "setup"),  # until 0.47
        (f"The endpoint of Model A has no key yet. {SET_UP}", "", None, "setup"),
        ("The model X is no longer available. Pick another one.", "", None, "setup"),
        ("LUMINA stopped while it worked, three times.", "", None, "stopped"),
        ("The disk is full. Ask your LUMINA Admin.", "", None, "disk"),
        ("KeyError: 'x'", "Timeout", None, "other"),
    ],
)
def test_why_it_failed(said, model_error, status, reason):
    one = work_times.Work(
        "start", NOW, NOW, [], error=said, model_error=model_error, model_status=status
    )
    assert one.reason == reason


def test_files_that_cannot_be_prepared(client, admin, project, db):  # noqa: F811
    inv = investigation(db, project, "failed", status_detail="The file a.zip is broken.")
    job = Job(
        kind="prepare_investigation", payload={"investigation_id": str(inv.id)}, status="done",
        created_at=ago(minutes=3), started_at=ago(minutes=2), finished_at=ago(minutes=1),
    )  # fmt: skip
    db.add(job)
    db.commit()
    assert work_times.measure_new(get_sessionmaker()) == 1
    assert work_times.measure_new(get_sessionmaker()) == 0
    [one] = admin("GET", f"{URL}/failures?days=1")["failures"]
    assert (one["reason"], one["error"], one["can"]) == ("files", "The file a.zip is broken.", True)
    shown = admin("GET", f"{URL}/work/{one['id']}")
    assert [b["lane"] for b in shown["bars"]] == ["wait", "files"]
    assert shown["took"]["files"] == pytest.approx(60_000, abs=50)


# -- the numbers -----------------------------------------------------------------------------------
def test_what_failed(admin, project, db):  # noqa: F811
    good, bad, old = (investigation(db, project, s) for s in ("completed", "failed", "failed"))
    test = investigation(db, project, "failed", test_run=True)
    work(db, good, ago(hours=2))
    for hours in (3, 5):  # tried twice
        work(db, bad, ago(hours=hours), reason="model", error="Timeout", model_name="Model A")
    work(db, good, ago(hours=1), kind="message")  # an answer in the chat isn't one more
    work(db, old, ago(hours=30), reason="limit")
    work(db, test, ago(hours=1), reason="model")
    db.add_all(
        StepTime(kind="tool", investigation_id=good.id, name="run_python", ms=5, problem=p)
        for p in ("", "error", "time")
    )
    db.commit()
    day = admin("GET", f"{URL}/failures?days=1")
    assert (day["now"], day["before"]) == ({"done": 1, "failed": 1}, {"done": 0, "failed": 1})
    assert len(day["parts"]) == 25  # by the clock, so the first and the last hour aren't full
    assert sum(p["failed"] for p in day["parts"]) == 2  # in two different hours
    [one] = day["failures"]
    assert (one["investigation_id"], one["reason"], one["can"]) == (str(bad.id), "model", True)
    assert (day["tool_errors"], day["time_limits"], day["downloads"], day["tags"]) == (1, 1, 0, 0)
    week = admin("GET", f"{URL}/failures?days=7&zone=Asia/Kolkata&project_id={project['id']}")
    assert len(week["failures"]) == 2
    assert len(week["parts"]) == 7
    assert week["edges"][0].endswith(("18:30:00Z", "00:00:00+05:30"))
    assert admin("GET", f"{URL}/failures?zone=Not/There")["now"]["failed"] == 2


def test_how_long_it_takes(admin, project, db):  # noqa: F811
    for minutes in range(1, 101):
        inv = investigation(db, project, input_bytes=1000)
        work(db, inv, ago(hours=1), minutes * 60_000, wait_ms=1000, model_ms=minutes * 30_000)
    work(db, investigation(db, project), ago(days=2), 600_000)
    work(db, investigation(db, project, "failed"), ago(hours=1), 5, reason="model")
    got = admin("GET", f"{URL}/times?days=1")
    assert got["done"] == 100
    [whole] = [n for n in got["numbers"] if n["key"] == "whole"]
    assert (whole["count"], whole["errors"]) == (101, 1)
    assert whole["now"]["p50"] == pytest.approx(50.5 * 60_000)
    assert whole["now"]["p95"] == pytest.approx(95 * 60_000, rel=0.01)
    assert whole["now"]["longest"] == 100 * 60_000
    # A step that wasn't needed isn't one that took no time.
    [index] = [n for n in got["numbers"] if n["key"] == "index"]
    assert index["now"]["count"] == 0
    steps = {s["step"]: s["now"] for s in got["steps"]}
    assert steps["wait"] == 1000
    assert sum(steps.values()) == pytest.approx(50.5 * 60_000)
    assert got["logs"][0] == {"name": "", "now": 1000, "before": None}
    assert [x["total_ms"] // 60_000 for x in got["longest"]] == [100, 99, 98, 97, 96, 95]
    shown = admin("GET", f"{URL}/work/{got['longest'][0]['id']}", expect=404)
    assert "steps" in shown["detail"]


def test_all_numbers(client, admin, page, project, run_jobs, db):  # noqa: F811
    inv = start(client, run_jobs)
    values = {"output_tokens": 100, "input_tokens": 1000, "cached_tokens": 500}
    calls(db, inv["id"], [2000] * 10, ago(hours=1), **values)
    calls(db, inv["id"], [1000] * 10, ago(hours=30), **values)
    inv_id = uuid.UUID(inv["id"])
    db.add(StepTime(kind="model", investigation_id=inv_id, name="Model A", ms=9, problem="503"))
    db.add(StepTime(kind="tool", investigation_id=inv_id, name="log_search", ms=40))
    db.commit()
    meter.add("limited:Model A", 5)
    page()
    got = admin("GET", f"{URL}/numbers?days=1")
    by_key = {n["key"]: n for n in got["numbers"]}
    model = by_key["model:Model A"]
    assert (model["count"], model["errors"], model["limited"]) == (11, 1, 1)
    assert (model["now"]["p50"], model["before"]["p50"]) == (2000, 1000)
    assert (model["tokens_per_second"], model["cached_share"]) == (50, 0.5)
    assert [v for v in model["trend"] if v] == [2000]
    assert by_key["tool:log_search"]["now"]["p50"] == 40
    assert by_key["web"]["count"] > 0
    assert by_key["db"]["now"]["p95"] > 0
    assert by_key["mcp"]["count"] == 0
    assert {x["kind"]: x["now"] for x in got["server"]}["cpu"] == 12.5
    chart = admin("GET", f"{URL}/numbers/chart?days=1&key=model:Model%20A")
    assert len(chart["parts"]) == 25 == len(chart["edges"]) - 1
    assert [p["p95"] for p in chart["parts"] if p["count"]] == [2000]
    for key in ("whole", "tool:log_search", "web", "db"):
        assert len(admin("GET", f"{URL}/numbers/chart?key={key}")["parts"]) == 7
    admin("GET", f"{URL}/numbers/chart?key=nothing", expect=404)
    shown = admin("GET", f"{URL}/parts/model:{project['model']['id']}/chart")
    assert [p["value"] for p in shown if p["value"]] == [2000]
    # Only one project: nothing of the pages and the database, which are of all.
    one = admin("GET", f"{URL}/numbers?days=1&project_id={project['id']}")["numbers"]
    assert {n["group"] for n in one} == {"work", "models", "tools"}


# -- numbers of earlier releases -------------------------------------------------------------------
def test_an_upgrade_fills_in_the_steps_of_the_last_weeks(db, project):
    """The migration reads them from the trace."""
    inv = investigation(db, project)
    rows = [
        ("tool_result", {"n": 1, "name": "log_search", "ms": 5, "error": False, "preview": "x"}),
        ("tool_result", {"n": 2, "name": "run_python", "ms": 9, "error": True, "preview": "x"}),
        ("tool_result", {"n": 3, "name": "run_python", "ms": 7, "error": False,
                         "preview": "Stopped after 60 s: the time limit"}),
        ("model_call_failed", {"model": "Model A", "ms": 3, "error": "Timeout: x", "status": None}),
        ("model_call_failed", {"model": "Model A", "ms": 4, "error": "Refused: x", "status": 503}),
        ("status", {"text": "x"}),
    ]  # fmt: skip
    db.add_all(Event(investigation_id=inv.id, kind=k, data=d) for k, d in rows)
    db.commit()
    db.close()
    url = get_engine().url.render_as_string(hide_password=False)
    script = migrate.alembic_config(url)
    from alembic import command  # noqa: PLC0415

    command.downgrade(script, "0027")
    command.upgrade(script, "head")
    with get_sessionmaker()() as new:
        found = new.scalars(select(StepTime).order_by(StepTime.id)).all()
        assert [(s.kind, s.name, s.ms, s.problem) for s in found] == [
            ("tool", "log_search", 5, ""),
            ("tool", "run_python", 9, "error"),
            ("tool", "run_python", 7, "time"),
            ("model", "Model A", 3, "Timeout"),
            ("model", "Model A", 4, "503"),
        ]


@pytest.mark.skipif(not os.path.exists("/proc/stat"), reason="only Linux says it")
def test_how_busy_the_server_is(monkeypatch):
    monkeypatch.undo()
    now = load.now()
    assert 0 <= now.cpu <= 100
    assert 0 < now.memory < 100
    assert now.cores > 0
