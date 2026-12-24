"""LUMINA's own log: ids on every line, tracebacks kept, no secrets, rotation."""

import logging
import re

import httpx
import pytest
from agent_helpers import call, events, run_turns, start
from conftest import USER
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from pydantic import ValidationError
from sqlalchemy import update
from test_mcp import call_error, make_key

from lumina import cli, jobs, logs
from lumina.config import Settings
from lumina.db import get_sessionmaker
from lumina.harness import llm, logindex, runner
from lumina.main import create_app
from lumina.models import Investigation
from lumina.services import projects, stored_files

ENTRY = re.compile(
    r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}[+-]\d\d:\d\d (DEBUG|INFO|WARNING|ERROR) "
)
LOGGERS = ("", "lumina", "uvicorn", "openai")


@pytest.fixture
def log_file(settings):
    """The log set up as `lumina serve` does it. Returns a reader of the file."""
    levels = {name: logging.getLogger(name).level for name in LOGGERS}
    path = logs.setup(settings)
    assert path == settings.home / "logs" / "lumina.log"
    yield lambda: path.read_text(encoding="utf-8")
    logs.close()
    for name, level in levels.items():
        logging.getLogger(name).setLevel(level)


def entries(text: str) -> list[str]:
    """The log's entries, each with its indented lines (a traceback)."""
    out: list[str] = []
    for line in text.splitlines():
        if line.startswith("    "):
            out[-1] += "\n" + line
        else:
            assert ENTRY.match(line), line
            out.append(line)
    return out


def find(text: str, part: str) -> str:
    found = [e for e in entries(text) if part in e]
    assert len(found) == 1, (part, text)
    return found[0]


def test_a_crashed_tool_keeps_its_traceback(
    client, project, run_jobs, settings, model, log_file, monkeypatch
):
    def broken(*_: object, **__: object) -> None:
        raise OSError("disk is gone")

    monkeypatch.setattr(logindex.LogIndex, "leveled", broken)
    inv = start(client, run_jobs)
    model.script = [
        AIMessage(content="", tool_calls=[call("error_groups")]),
        AIMessage(content="Done without it."),
    ]
    run_turns(settings)
    text = log_file()
    crash = find(text, "Tool error_groups crashed")
    turn_id = client.get(f"/api/v1/investigations/{inv['id']}").json()["turns"][0]["id"]
    assert " ERROR " in crash.splitlines()[0]
    assert f"[investigation={inv['id']} turn=1 turn_id={turn_id}]" in crash
    assert "(call #1, agent main)" in crash
    assert "Traceback (most recent call last)" in crash and "in broken" in crash
    assert crash.endswith("OSError: disk is gone")
    # The agent still gets one line and goes on, as before.
    result = next(e for e in events(client, inv["id"]) if e["kind"] == "tool_result")
    assert result["data"]["preview"] == "Error: OSError: disk is gone"
    assert result["data"]["error"] is True
    assert "Turn 1 starts (start, model Model A, attempt 1)" in text
    assert " INFO " in find(text, "Turn 1 ended: done")


def test_a_failed_model_call_is_in_the_trace_and_the_log(
    client, admin_headers, project, run_jobs, settings, log_file, monkeypatch
):
    monkeypatch.setattr(runner, "remind_report", False)

    def refuse(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"message": "context too long", "type": "invalid_request_error"}},
            headers={"x-request-id": "proxy-77"},
        )

    monkeypatch.setattr(llm, "transport", httpx.MockTransport(refuse))
    client.put(
        "/api/v1/admin/llm-proxy",
        json={"base_url": "https://llm.example.internal", "key": "s3cret-key"},
        headers=admin_headers,
    )
    inv = start(client, run_jobs)
    run_turns(settings)
    evts = events(client, inv["id"])
    failed = [e["data"] for e in evts if e["kind"] == "model_call_failed"]
    assert len(failed) == 1
    assert failed[0]["agent"] == "main" and failed[0]["model"] == "Model A"
    assert failed[0]["status"] == 400 and failed[0]["proxy_request"] == "proxy-77"
    assert "context too long" in failed[0]["error"] and failed[0]["ms"] >= 0
    assert evts[-1]["kind"] == "turn_finished" and evts[-1]["data"]["status"] == "failed"

    text = log_file()
    line = find(text, "Model call failed after")
    assert f"investigation={inv['id']}" in line and ", HTTP 400" in line
    assert "proxy request proxy-77" in line
    assert "Traceback" in find(text, "Turn 1 failed")
    assert " WARNING " in find(text, "Turn 1 ended: failed")
    assert "s3cret-key" not in text
    # The ticket's text and the prompt stay out of the log.
    assert "Upload stops after the token expires." not in text


def test_requests_have_an_id_and_one_line_each(client, log_file):
    r = client.get("/api/v1/projects/NOPE?secret=abc", headers=USER)
    assert r.status_code == 404
    line = find(log_file(), "/api/v1/projects/NOPE")
    assert re.fullmatch(r"[0-9a-f]{12}", r.headers["X-Request-Id"])
    assert f"[request={r.headers['X-Request-Id']}]" in line
    assert re.search(r"GET /api/v1/projects/NOPE 404 in \d+ ms, from testclient$", line)
    assert "abc" not in line
    # A line break in the address can't start a line of its own.
    client.get("/api/v1/projects/A%0A2026-01-01%20forged", headers=USER)
    assert "/projects/A%0A2026-01-01%20forged 404" in entries(log_file())[-1]
    # Health checks are left out at INFO.
    client.get("/api/v1/health")
    assert "/health" not in log_file()


def test_a_crashed_request_names_its_id(settings, log_file, monkeypatch):
    def broken(*_: object, **__: object) -> None:
        raise RuntimeError("no such luck")

    monkeypatch.setattr(projects, "list_projects", broken)
    with TestClient(create_app(settings), raise_server_exceptions=False) as c:
        r = c.get("/api/v1/projects", headers=USER)
    assert r.status_code == 500
    request_id = r.headers["X-Request-Id"]
    assert request_id in r.json()["detail"] and "no such luck" not in r.text
    line = find(log_file(), "GET /api/v1/projects 500")
    assert " WARNING " in line and f"[request={request_id}]" in line


def test_a_crashed_mcp_tool_is_logged(client, admin_headers, log_file, monkeypatch):
    key = make_key(client, admin_headers)["key"]

    def broken(*_: object, **__: object) -> None:
        raise RuntimeError("mcp trouble")

    monkeypatch.setattr(projects, "list_projects", broken)
    call_error(client, key, "list_projects")
    text = log_file()
    crash = find(text, "An MCP tool crashed")
    assert "Traceback" in crash and crash.endswith("RuntimeError: mcp trouble")
    request = re.search(r"\[request=\w+\]", find(text, "POST /mcp 200"))
    assert request and request[0] in crash
    assert key not in text


def test_a_failed_job_keeps_its_traceback(client, project, run_jobs, model, log_file, monkeypatch):
    def broken(*_: object, **__: object) -> None:
        raise RuntimeError("cannot\ncopy")

    inv = start(client, run_jobs)
    assert f"[investigation={inv['id']} job=" in find(log_file(), "(prepare_investigation) done in")
    monkeypatch.setattr(stored_files, "limits", broken)
    with get_sessionmaker()() as db:
        db.execute(update(Investigation).values(status="preparing"))
        jobs.enqueue(db, "prepare_investigation", {"investigation_id": inv["id"]})
        db.commit()
    run_jobs()
    failed = find(log_file(), "(prepare_investigation) failed: cannot")
    assert f"investigation={inv['id']}" in failed and "Traceback" in failed


def test_the_file_rotates_and_old_ones_go(settings):
    small = settings.model_copy(update={"log_file_mb": 1, "log_files_kept": 2})
    level = logging.getLogger("lumina").level
    path = logs.setup(small)
    try:
        for _ in range(45):
            logging.getLogger("lumina.test").info("x" * 100_000)
    finally:
        logs.close()
        logging.getLogger("lumina").setLevel(level)
    names = sorted(p.name for p in path.parent.iterdir())
    assert names == ["lumina.log", "lumina.log.1", "lumina.log.2"]
    assert all(p.stat().st_size <= 1024**2 for p in path.parent.iterdir())


def test_the_same_traceback_is_written_once_a_minute(log_file, monkeypatch):
    log = logging.getLogger("lumina.test")

    def fail(text: str = "Worker error") -> None:
        try:
            raise ConnectionError("database is down")
        except ConnectionError:
            log.exception(text)

    for _ in range(5):
        fail()
    with logs.bind(investigation="a"):
        fail()  # something else: its ids differ
    fail("Another message")
    shown = [e.splitlines()[0] for e in entries(log_file())]
    assert [s.split("lumina.test")[1].strip() for s in shown] == [
        "Worker error",
        "[investigation=a] Worker error",
        "Another message",
    ]
    monkeypatch.setattr(logs, "REPEAT_SECONDS", 0)
    fail()
    last = entries(log_file())[-1]
    assert "(4 more like this since the last one shown) Worker error" in last
    assert last.endswith("ConnectionError: database is down")


def test_lumina_runs_without_a_writable_log_folder(settings, capsys):
    settings.home.mkdir(parents=True)
    (settings.home / "logs").write_text("a file where the folder should be")
    try:
        assert logs.setup(settings) is None
    finally:
        logs.close()
    assert "LUMINA logs to stderr only" in capsys.readouterr().err


def test_log_settings():
    assert Settings(log_level="debug").log_level == "DEBUG"
    with pytest.raises(ValidationError):
        Settings(log_level="loud")
    with pytest.raises(ValidationError):
        Settings(log_files_kept=0)


def test_serve_sets_the_log_up_before_the_web_server(tmp_path, monkeypatch, log_file):
    seen: dict[str, object] = {}

    def run(app: str, **kwargs: object) -> None:
        logging.getLogger("uvicorn.error").info("Started server process")
        seen.update(kwargs, app=app)

    monkeypatch.setattr("uvicorn.run", run)
    monkeypatch.setenv("LUMINA_HOME", "")
    assert cli.main(["serve", "--home", str(tmp_path / "h")]) == 0
    assert seen["log_config"] is None and seen["access_log"] is False
    text = (tmp_path / "h" / "logs" / "lumina.log").read_text()
    assert "INFO    uvicorn Started server process" in text
