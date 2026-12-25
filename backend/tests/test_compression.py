"""What LUMINA sends compressed, so that pages open quickly over a slow connection."""

import uuid

from agent_helpers import start
from conftest import USER
from fastapi.testclient import TestClient

from lumina.api import investigations as investigations_api
from lumina.harness import trace
from lumina.main import create_app

LINE = "12-18 10:02:33.480  1234  1251 E UPLINK  : upload failed: HTTP 401 token expired\n"


def add_steps(db, inv: dict, count: int = 50) -> None:
    for n in range(1, count + 1):
        data = {"n": n, "name": "log_search", "preview": LINE * 20}
        trace.add(db, uuid.UUID(inv["id"]), None, "tool_result", data)
    db.commit()


def sent(client, path: str, **headers: str) -> tuple[dict, int]:
    """The answer's headers, and how many bytes went over the wire."""
    with client.stream("GET", path, headers={**USER, **headers}) as r:
        assert r.status_code == 200
        return dict(r.headers), sum(len(part) for part in r.iter_raw())


def test_the_steps_of_an_investigation_are_compressed(client, run_jobs, project, db):
    inv = start(client, run_jobs)
    add_steps(db, inv)
    path = f"/api/v1/investigations/{inv['id']}/events"
    headers, small = sent(client, path, **{"Accept-Encoding": "gzip"})
    assert headers["content-encoding"] == "gzip"
    plain, full = sent(client, path, **{"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain
    assert full > 80_000 and small < full / 5
    steps = client.get(path, headers=USER).json()["events"]  # unpacked by the client
    assert [e["data"]["preview"] for e in steps if e["kind"] == "tool_result"] == [LINE * 20] * 50


def test_live_steps_come_at_once(client, run_jobs, project, db, monkeypatch):
    """Not compressed: an event would wait in the compressor for more to come."""
    inv = start(client, run_jobs)
    add_steps(db, inv, 3)
    monkeypatch.setattr(investigations_api, "STREAM_SECONDS", 0.5)
    path = f"/api/v1/investigations/{inv['id']}/stream"
    with client.stream("GET", path, headers={**USER, "Accept-Encoding": "gzip"}) as r:
        assert "content-encoding" not in r.headers
        assert r.headers["content-type"].startswith("text/event-stream")
        assert b"token expired" in b"".join(r.iter_raw())


def test_a_file_to_save_is_sent_as_it_is(client, run_jobs, project):
    """Logs can be gigabytes: compressing them would cost minutes, and hide how far it is."""
    log = (LINE * 1000).encode()
    inv = start(client, run_jobs, data=log)
    listed = client.get(
        f"/api/v1/investigations/{inv['id']}/workspace",
        params={"path": "/inputs/uploads"},
        headers=USER,
    ).json()
    path = f"/api/v1/investigations/{inv['id']}/workspace/file?path={listed[0]['path']}"
    headers, size = sent(client, f"{path}&download=true", **{"Accept-Encoding": "gzip"})
    assert "content-encoding" not in headers
    assert (int(headers["content-length"]), size) == (len(log), len(log))
    assert headers["content-disposition"].startswith("attachment")
    assert sent(client, path, **{"Accept-Encoding": "gzip"})[0]["content-encoding"] == "gzip"


def test_the_web_app_is_compressed(settings, tmp_path):
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<!doctype html><div id=root></div>")
    (web / "assets" / "app.js").write_text("console.log('LUMINA');\n" * 1000)
    (web / "assets" / "font.woff2").write_bytes(b"\0" * 5000)
    settings.web_dir = web
    with TestClient(create_app(settings)) as client:
        gzip = {"Accept-Encoding": "gzip"}
        headers, size = sent(client, "/assets/app.js", **gzip)
        assert headers["content-encoding"] == "gzip" and size < 5000
        assert "content-encoding" not in sent(client, "/assets/font.woff2", **gzip)[0]
        # The browser asks whether its copy is still good, and gets a short yes.
        again = client.get("/assets/app.js", headers={**gzip, "If-None-Match": headers["etag"]})
        assert again.status_code == 304
