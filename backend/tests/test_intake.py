"""Phase 2 end to end: tracker settings, fetch, download, files, uploads, investigations."""

import io
import json
import zipfile

import httpx
import pytest
from conftest import USER
from sqlalchemy import select

from lumina import jobs
from lumina.db import get_sessionmaker
from lumina.models import Job, JobStatus, TicketAttachment, TrackerConnection
from lumina.services import investigations
from lumina.trackers import registry

LOG = b"".join(b"12-17 10:15:%02d.123  1234  1250 I Uplink: tick\n" % (i % 60) for i in range(500))


@pytest.fixture
def project(client, admin_headers):
    model = client.post(
        "/api/v1/admin/models",
        json={"name": "Model A", "deployment": "gpt-a", "context_window": 400_000},
        headers=admin_headers,
    ).json()
    created = client.post(
        "/api/v1/admin/projects",
        json={
            "key": "SUZ",
            "name": "Suzuki",
            "tracker_type": "jira",
            "default_model_id": model["id"],
        },
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    return created.json()


@pytest.fixture
def demo_project(client, admin_headers, project):
    r = client.put(
        f"/api/v1/admin/projects/{project['id']}/tracker",
        json={"mode": "demo"},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    return project


def _fetch(client, ref="SUZ-4821", **body):
    return client.post(
        "/api/v1/projects/SUZ/tickets/fetch", json={"ref": ref, **body}, headers=USER
    )


def _leaves(node):
    if node["type"] == "file":
        yield node
    for child in node["children"]:
        yield from _leaves(child)


def _download_all(client, run_jobs, ticket):
    ids = [a["id"] for a in ticket["attachments"] if not a["locked"]]
    r = client.post(
        f"/api/v1/tickets/{ticket['id']}/downloads", json={"attachment_ids": ids}, headers=USER
    )
    assert r.status_code == 200, r.text
    assert {a["download_status"] for a in r.json()["attachments"] if a["id"] in ids} == {"queued"}
    run_jobs()
    return client.get(f"/api/v1/tickets/{ticket['id']}").json()


def _ticked_picks(client, ticket):
    picks = []
    for att in ticket["attachments"]:
        if att["download_status"] != "ready":
            continue
        tree = client.get(f"/api/v1/attachments/{att['id']}/tree").json()
        assert tree["state"] == "ready", tree
        picks += [
            {"source": "attachment", "id": att["id"], "member": leaf["id"]}
            for leaf in _leaves(tree["tree"])
            if leaf["ticked"]
        ]
    return picks


# --- Admin: tracker connection and file rules -------------------------------------------------


def test_tracker_settings_keep_the_secret_write_only(client, admin_headers, project, settings, db):
    url = f"/api/v1/admin/projects/{project['id']}/tracker"
    empty = client.get(url, headers=admin_headers).json()
    assert empty["configured"] is False and empty["auth_types"] == ["basic", "bearer"]

    body = {
        "base_url": "https://jira.example.com/",
        "auth_type": "basic",
        "username": "bot@example.com",
        "secret": "api-token-123",
        "ticket_prefixes": ["suz", " "],
    }
    saved = client.put(url, json=body, headers=admin_headers).json()
    assert saved["has_secret"] is True and "secret" not in saved
    assert saved["ticket_prefixes"] == ["SUZ"]
    row = db.get(TrackerConnection, project["id"])
    assert row is not None and "api-token-123" not in (row.secret_encrypted or "")
    assert (settings.home / "config" / "secret.key").is_file()

    # Saving again without a secret keeps it; clear_secret removes it.
    again = client.put(url, json={**body, "secret": None}, headers=admin_headers).json()
    assert again["has_secret"] is True
    cleared = client.put(url, json={**body, "clear_secret": True}, headers=admin_headers).json()
    assert cleared["has_secret"] is False

    audit = client.get("/api/v1/admin/audit?action=tracker", headers=admin_headers).json()
    assert "api-token-123" not in json.dumps(audit)
    assert audit["events"][-1]["after"]["secret_changed"] is True

    bad = client.put(url, json={**body, "auth_type": "form"}, headers=admin_headers)
    assert bad.status_code == 422


def test_tracker_test_reports_success_and_failure(client, admin_headers, project):
    url = f"/api/v1/admin/projects/{project['id']}/tracker"
    client.put(url, json={"mode": "demo"}, headers=admin_headers)
    ok = client.post(f"{url}/test", headers=admin_headers).json()
    assert ok["ok"] is True and "Demo tracker" in ok["message"]

    client.put(
        url,
        json={"base_url": "https://jira.example.com", "username": "u", "secret": "bad"},
        headers=admin_headers,
    )
    registry.transport = httpx.MockTransport(lambda r: httpx.Response(401))
    try:
        failed = client.post(f"{url}/test", headers=admin_headers).json()
    finally:
        registry.transport = None
    assert failed["ok"] is False and "refused the service account" in failed["message"]


def test_file_rules_can_be_changed_and_reset(client, admin_headers, project):
    url = f"/api/v1/admin/projects/{project['id']}/file-rules"
    rules = client.get(url, headers=admin_headers).json()
    assert rules["is_default"] is True and "*.log" in rules["include"]

    changed = client.put(
        url,
        json={"include": ["*.trace"], "exclude": [], "log_patterns": [r"^#\d+"], "peek": True},
        headers=admin_headers,
    ).json()
    assert changed["is_default"] is False and changed["include"] == ["*.trace"]
    bad = client.put(url, json={"include": [], "log_patterns": ["("]}, headers=admin_headers)
    assert bad.status_code == 422 and "not a valid regex" in bad.json()["detail"]
    reset = client.delete(url, headers=admin_headers).json()
    assert reset["is_default"] is True


# --- Fetching tickets ----------------------------------------------------------------------


def test_fetch_needs_a_tracker_connection(client, project):
    r = _fetch(client)
    assert r.status_code == 409 and "no tracker connection" in r.json()["detail"]


def test_fetch_a_demo_ticket(client, demo_project):
    r = _fetch(client, "https://jira.example.com/browse/suz-4821")
    assert r.status_code == 200, r.text
    ticket = r.json()
    assert ticket["key"] == "SUZ-4821" and ticket["summary"]
    assert len(ticket["comments"]) == 7
    tags = {a["filename"]: (a["tag"], a["suggested"], a["locked"]) for a in ticket["attachments"]}
    assert tags["uplink_debug.zip"] == ("Archive", True, False)
    assert tags["diag_dump.bin"] == ("Not matched", False, False)
    assert tags["screenshot_dashboard.png"] == ("Images: later", False, True)
    assert ticket["investigations"] == []
    # Cached: the second fetch returns the same snapshot.
    assert _fetch(client).json()["fetched_at"] == ticket["fetched_at"]
    assert _fetch(client, refresh=True).json()["fetched_at"] != ticket["fetched_at"]
    assert _fetch(client, "SUZ-0").status_code == 404
    assert _fetch(client, "no key here").status_code == 422


def test_fetch_needs_a_name(client, demo_project):
    r = client.post("/api/v1/projects/SUZ/tickets/fetch", json={"ref": "SUZ-1"})
    assert r.status_code == 401


def test_live_jira_fetch_and_download_through_the_api(client, admin_headers, project, run_jobs):
    client.put(
        f"/api/v1/admin/projects/{project['id']}/tracker",
        json={
            "base_url": "https://jira.example.com",
            "username": "bot@example.com",
            "secret": "token",
        },
        headers=admin_headers,
    )
    zipped = io.BytesIO()
    with zipfile.ZipFile(zipped, "w") as zf:
        zf.writestr("logs/main.log", LOG)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rest/api/3/issue/SUZ-7":
            return httpx.Response(
                200,
                json={
                    "key": "SUZ-7",
                    "fields": {
                        "summary": "Live ticket",
                        "description": "plain v2-style text",
                        "attachment": [
                            {"id": "5", "filename": "logs.zip", "size": len(zipped.getvalue())}
                        ],
                        "comment": {"comments": [], "total": 0},
                    },
                },
            )
        if request.url.path == "/rest/api/3/attachment/content/5":
            return httpx.Response(200, content=zipped.getvalue())
        return httpx.Response(404)

    registry.transport = httpx.MockTransport(handler)
    try:
        ticket = _fetch(client, "SUZ-7").json()
        assert ticket["summary"] == "Live ticket"
        ticket = _download_all(client, run_jobs, ticket)
    finally:
        registry.transport = None
    att = ticket["attachments"][0]
    assert att["download_status"] == "ready" and att["kind"] == "archive"
    tree = client.get(f"/api/v1/attachments/{att['id']}/tree").json()
    assert [leaf["id"] for leaf in _leaves(tree["tree"])] == ["logs/main.log"]


def test_download_failure_is_shown(client, admin_headers, project, run_jobs):
    client.put(
        f"/api/v1/admin/projects/{project['id']}/tracker",
        json={"base_url": "https://jira.example.com", "username": "u", "secret": "t"},
        headers=admin_headers,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/issue/SUZ-8"):
            return httpx.Response(
                200,
                json={
                    "key": "SUZ-8",
                    "fields": {"summary": "x", "attachment": [{"id": "9", "filename": "a.log"}]},
                },
            )
        return httpx.Response(403)

    registry.transport = httpx.MockTransport(handler)
    try:
        ticket = _fetch(client, "SUZ-8").json()
        ticket = _download_all(client, run_jobs, ticket)
    finally:
        registry.transport = None
    att = ticket["attachments"][0]
    assert att["download_status"] == "failed" and "may not see" in att["download_error"]
    tree = client.get(f"/api/v1/attachments/{att['id']}/tree").json()
    assert tree["state"] == "failed"


# --- Downloads, file trees, investigations ------------------------------------------------------


def test_from_ticket_to_prepared_investigation(client, demo_project, run_jobs, settings):
    ticket = _fetch(client).json()
    ticket = _download_all(client, run_jobs, ticket)
    ready = {a["filename"]: a for a in ticket["attachments"] if a["download_status"] == "ready"}
    assert len(ready) == 5  # all but the image and the PDF
    bugreport = next(a for name, a in ready.items() if name.startswith("bugreport"))
    assert bugreport["inventory_status"] == "ready" and bugreport["entry_count"] > 30

    tree = client.get(f"/api/v1/attachments/{bugreport['id']}/tree").json()["tree"]
    leaves = {leaf["id"]: leaf for leaf in _leaves(tree)}
    assert leaves["logcat/logcat_main.txt"]["why_text"] == "Name rule: logcat*"
    assert leaves["tombstones.tar.gz!/tombstone_00"]["ticked"] is False
    assert leaves["FS/data/system/file_00.xml"]["why"] == "excl"
    assert leaves["screenshots/screen_01.png"]["locked"] is True

    # Downloading again reuses the cached files.
    again = client.post(
        f"/api/v1/tickets/{ticket['id']}/downloads",
        json={"attachment_ids": [bugreport["id"]]},
        headers=USER,
    ).json()
    assert (
        next(a for a in again["attachments"] if a["id"] == bugreport["id"])["download_status"]
        == "ready"
    )
    assert run_jobs() == 0

    picks = _ticked_picks(client, ticket)
    picks.append(
        {"source": "attachment", "id": bugreport["id"], "member": "tombstones.tar.gz!/tombstone_00"}
    )
    comment_ids = [ticket["comments"][1]["id"]]
    r = client.post(
        "/api/v1/investigations",
        json={
            "project_key": "SUZ",
            "ticket_id": ticket["id"],
            "description": "Upload stops after ignition cycle.",
            "additional_request": "Check the scheduler first.",
            "agent": "rca_fta",
            "comment_ids": comment_ids,
            "files": picks,
        },
        headers=USER,
    )
    assert r.status_code == 201, r.text
    inv = r.json()
    assert inv["status"] == "preparing" and inv["model_name"] == "Model A"
    assert inv["started_by"] == "Test User" and inv["title"] == ticket["summary"]
    assert inv["file_count"] == len(picks)

    run_jobs()
    inv = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert inv["status"] == "queued", inv["status_detail"]
    root = settings.data_dir / "investigations" / inv["id"]
    inputs = root / "inputs"
    manifest = json.loads((inputs / "manifest.json").read_text())
    assert len(manifest) == len(picks)
    for item in manifest:
        assert (inputs / item["path"]).stat().st_size == item["size"]
    tomb = next(m for m in manifest if m["member"].endswith("tombstone_00"))
    assert tomb["path"].endswith("/tombstones.tar.gz/tombstone_00")
    assert (inputs / tomb["path"]).read_bytes().startswith(b"*** ***")
    md = (root / "inputs" / "ticket.md").read_text()
    assert "Check the scheduler first." in md
    assert ticket["comments"][1]["body"] in md and ticket["comments"][0]["body"] not in md

    # The next fetch shows the banner: investigated before.
    banner = _fetch(client).json()["investigations"]
    assert [b["id"] for b in banner] == [inv["id"]]
    listed = client.get("/api/v1/investigations?project=SUZ&active=true").json()
    assert [i["id"] for i in listed] == [inv["id"]]


def _upload(client, name: str, data: bytes, chunk: int = 1000) -> dict:
    r = client.post(
        "/api/v1/uploads",
        json={"project_key": "SUZ", "filename": name, "size": len(data)},
        headers=USER,
    )
    assert r.status_code == 201, r.text
    upload = r.json()
    for offset in range(0, len(data), chunk):
        r = client.put(
            f"/api/v1/uploads/{upload['id']}?offset={offset}",
            content=data[offset : offset + chunk],
            headers={**USER, "Content-Type": "application/octet-stream"},
        )
        assert r.status_code == 200, r.text
    return client.post(f"/api/v1/uploads/{upload['id']}/complete", headers=USER).json()


def test_resumable_upload_and_local_only_investigation(client, demo_project, run_jobs, settings):
    data = LOG * 3
    r = client.post(
        "/api/v1/uploads",
        json={"project_key": "SUZ", "filename": "C:\\logs\\bench3.log", "size": len(data)},
        headers=USER,
    ).json()
    assert r["filename"] == "bench3.log"
    first = client.put(
        f"/api/v1/uploads/{r['id']}?offset=0", content=data[:5000], headers=USER
    ).json()
    assert first["received"] == 5000
    # A chunk at the wrong offset (say, after a lost answer) is refused with where to go on.
    wrong = client.put(f"/api/v1/uploads/{r['id']}?offset=0", content=data[:10], headers=USER)
    assert wrong.status_code == 409 and "byte 5000" in wrong.json()["detail"]
    early = client.post(f"/api/v1/uploads/{r['id']}/complete", headers=USER)
    assert early.status_code == 409
    client.put(f"/api/v1/uploads/{r['id']}?offset=5000", content=data[5000:], headers=USER)
    done = client.post(f"/api/v1/uploads/{r['id']}/complete", headers=USER).json()
    assert done["status"] == "processing"
    run_jobs()
    upload = client.get(f"/api/v1/uploads/{r['id']}").json()
    assert upload["status"] == "ready" and upload["inventory_status"] == "ready"
    tree = client.get(f"/api/v1/uploads/{r['id']}/tree").json()
    assert tree["tree"]["ticked"] is True and tree["tree"]["why"] == "name"

    # The same bytes uploaded again are stored once.
    twin = _upload(client, "copy.log", data)
    run_jobs()
    assert client.get(f"/api/v1/uploads/{twin['id']}").json()["status"] == "ready"
    files = list((settings.data_dir / "files").rglob("*"))
    assert len([f for f in files if f.is_file() and len(f.name) == 64]) == 1

    inv = client.post(
        "/api/v1/investigations",
        json={
            "project_key": "SUZ",
            "description": "Local logs only.",
            "agent": "rca",
            "files": [
                {"source": "upload", "id": r["id"]},
                {"source": "upload", "id": twin["id"]},
            ],
        },
        headers=USER,
    ).json()
    assert inv["ticket_key"] is None and inv["title"] == "Local logs only."
    run_jobs()
    inv = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert inv["status"] == "queued"
    assert [f["input_path"] for f in inv["files"]] == ["uploads/bench3.log", "uploads/copy.log"]


def test_limits_and_rules_when_starting(client, demo_project, run_jobs, settings, admin_headers):
    ticket = _download_all(client, run_jobs, _fetch(client).json())
    bugreport = next(a for a in ticket["attachments"] if a["filename"].startswith("bugreport"))
    base = {"project_key": "SUZ", "ticket_id": ticket["id"], "description": "x", "agent": "rca"}

    def start(files, **extra):
        return client.post(
            "/api/v1/investigations", json={**base, **extra, "files": files}, headers=USER
        )

    main = {"source": "attachment", "id": bugreport["id"], "member": "logcat/logcat_main.txt"}
    assert "at least one log file" in start([]).json()["detail"]
    whole = start([{"source": "attachment", "id": bugreport["id"]}])
    assert whole.status_code == 422 and "not the whole archive" in whole.json()["detail"]
    image = start([{**main, "member": "screenshots/screen_01.png"}])
    assert image.status_code == 422 and "Images: later" in image.json()["detail"]
    missing = start([{**main, "member": "nope.txt"}])
    assert missing.status_code == 422
    assert start([main], agent="fmea").status_code == 422
    assert "Only the FTA agent" in start([], agent="rca_fta").json()["detail"]
    assert start([main], description=" ").status_code == 422
    assert start([main], comment_ids=["no-such"]).status_code == 422

    settings.max_file_bytes = 1000
    too_big = start([main])
    assert too_big.status_code == 422 and "limit per file" in too_big.json()["detail"]
    settings.max_file_bytes = 2 * 1024**3
    settings.max_investigation_bytes = 100_000
    picks = _ticked_picks(client, ticket)
    total = start(picks)
    assert total.status_code == 422 and "limit per investigation" in total.json()["detail"]
    settings.max_investigation_bytes = 5 * 1024**3

    client.post(
        f"/api/v1/admin/projects/{demo_project['id']}/lock",
        json={"reason": "migrating"},
        headers=admin_headers,
    )
    locked = start([main])
    assert locked.status_code == 409 and "migrating" in locked.json()["detail"]
    assert _fetch(client).status_code == 409


def test_interrupted_jobs_run_again(client, demo_project, run_jobs, db):
    ticket = _fetch(client).json()
    att = ticket["attachments"][0]
    client.post(
        f"/api/v1/tickets/{ticket['id']}/downloads",
        json={"attachment_ids": [att["id"]]},
        headers=USER,
    )
    # Pretend a stopped LUMINA process was in the middle of the download.
    job = db.scalar(select(Job))
    job.status, job.worker = JobStatus.running, "old-host:1"
    db.commit()
    assert run_jobs() == 0
    with get_sessionmaker()() as session:
        assert jobs.recover(session, live_workers={jobs.worker_name()}) == 1
    assert run_jobs() == 2  # the download, then looking inside the file
    db.expire_all()
    assert db.get(TicketAttachment, att["id"]).download_status == "ready"


def test_size_text():
    assert investigations.size_text(5 * 1024**3) == "5.00 GB"
    assert investigations.size_text(3 * 1024**2) == "3 MB"
