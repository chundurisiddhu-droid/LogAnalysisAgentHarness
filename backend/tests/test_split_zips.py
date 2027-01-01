"""Zips that were split into parts: found by their names, downloaded and uploaded as one."""

import io
import shutil
import subprocess
import zipfile
from pathlib import Path

import httpx
import py7zr
import pytest
from agent_helpers import connect
from conftest import USER
from split_zips import cut, named, split, zipped
from sqlalchemy import select
from test_intake import _download_all, _fetch, _leaves, _ticked_picks, project  # noqa: F401
from test_mcp import call, call_error, make_key

from lumina.files import archives, split_zip
from lumina.files.split_zip import NotSplit, Piece, SplitError, groups
from lumina.models import DownloadStatus, StoredFile, TicketAttachment, Upload
from lumina.services import tickets
from lumina.trackers import registry

LOG = b"".join(b"12-17 10:15:%02d.123  1234  1250 I Uplink: tick\n" % (i % 60) for i in range(500))
FILES = {f"logs/part {i}.log": LOG + b"%d\n" % i for i in range(4)}
WHOLE = zipped(FILES)
SIZE = 30_000  # so that there are four parts


def _join(tmp_path: Path, name: str, parts: dict[str, bytes]) -> dict[str, bytes]:
    """What is in the zip that LUMINA makes of these files, whatever their order."""
    pieces = []
    for part, data in reversed(parts.items()):
        (tmp_path / part).write_bytes(data)
        pieces.append(Piece(part, tmp_path / part, len(data)))
    out = io.BytesIO()
    split_zip.join(name, pieces, out)
    with zipfile.ZipFile(out) as zf:
        assert zf.testzip() is None
        return {n: zf.read(n) for n in zf.namelist()}


# --- Names ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        (["a.001", "a.002", "a.zip"], [("a.zip", ["a.001", "a.002", "a.zip"])]),
        (["a.zip", "a.z02", "a.z01"], [("a.zip", ["a.z01", "a.z02", "a.zip"])]),
        (["A.ZIP", "a.Z01"], [("A.ZIP", ["a.Z01", "A.ZIP"])]),
        (["a.zip.002", "a.zip.001"], [("a.zip", ["a.zip.001", "a.zip.002"])]),
        (["a.zip.001", "a.zip"], [("a.zip", ["a.zip.001", "a.zip"])]),
        (["a.7z.001", "a.7z.002"], [("a.7z", ["a.7z.001", "a.7z.002"])]),
        (["a.z01", "a.z02"], [("a.zip", ["a.z01", "a.z02"])]),  # the .zip isn't there yet
        (["a.001", "a.zip", "b.z01", "b.zip"],
         [("a.zip", ["a.001", "a.zip"]), ("b.zip", ["b.z01", "b.zip"])]),
        # Old logs are numbered too, and a zip alone is a zip.
        (["main.001", "main.002", "other.zip", "main.log.001", "core.123"], []),
        (["a.part1.rar", "a.rar.001"], []),
    ],
)  # fmt: skip
def test_parts_are_found_by_their_names(names, expected):
    found = [(g.name, [names[i] for i in g.parts]) for g in groups(names)]
    assert sorted(found) == sorted(expected)


def test_the_zip_stands_for_all_parts():
    (group,) = groups(["a.001", "a.002", "a.zip"])
    assert group.lead == 2
    (group,) = groups(["a.zip.002", "a.zip.001"])
    assert group.lead == 1


# --- Putting them together --------------------------------------------------------------------


@pytest.mark.parametrize("style", ["{stem}.{n:03d}", "{stem}.z{n:02d}"])
@pytest.mark.parametrize("make", [split, cut])
def test_parts_make_the_whole_zip(tmp_path, style, make):
    parts = named("a.zip", make(WHOLE, SIZE), style)
    assert len(parts) == 4
    assert _join(tmp_path, "a.zip", parts) == FILES


def test_a_zip_that_was_only_cut(tmp_path):
    numbered = {f"a.zip.{i:03d}": p for i, p in enumerate(cut(WHOLE, SIZE), start=1)}
    assert _join(tmp_path, "a.zip", numbered) == FILES
    first, *others = cut(WHOLE, SIZE)
    ahead = {"b.zip": first, **{f"b.{i:03d}": p for i, p in enumerate(others, start=1)}}
    assert _join(tmp_path, "b.zip", ahead) == FILES


def test_parts_from_a_real_zip_program(tmp_path):
    if not shutil.which("zip"):
        pytest.skip("needs the program zip")
    src = tmp_path / "src"
    src.mkdir()
    for i in range(3):
        (src / f"{i}.log").write_bytes(LOG * 3 + b"%d" % i)
    run = ["zip", "-q", "-0", "-s", "64k", "-r", "real.zip", "src"]
    subprocess.run(run, cwd=tmp_path, check=True)
    parts = {p.name.replace(".z0", ".00"): p.read_bytes() for p in tmp_path.glob("real.z*")}
    assert len(parts) > 2
    (tmp_path / "out").mkdir()
    found = _join(tmp_path / "out", "real.zip", parts)
    assert found["src/2.log"] == LOG * 3 + b"2"


def test_a_7z_that_was_cut(tmp_path):
    buf = io.BytesIO()
    with py7zr.SevenZipFile(buf, "w") as archive:
        archive.writestr(LOG, "main.log")
    pieces = []
    for i, data in enumerate(cut(buf.getvalue(), 100), start=1):
        path = tmp_path / f"a.7z.{i:03d}"
        path.write_bytes(data)
        pieces.append(Piece(path.name, path, len(data)))
    out = io.BytesIO()
    split_zip.join("a.7z", pieces, out)
    assert out.getvalue() == buf.getvalue()


@pytest.mark.parametrize(
    ("gone", "said"),
    [
        (["a.002"], "a.002 is missing."),
        (["a.001", "a.003"], "a.001 and a.003 are missing."),
        (["a.zip"], "The last part is missing."),
        (["a.001", "a.002", "a.003"], "part 1, part 2 and part 3 are missing."),
    ],
)
def test_a_missing_part_is_named(tmp_path, gone, said):
    parts = named("a.zip", split(WHOLE, SIZE))
    with pytest.raises(SplitError, match=f"^{said}"):
        _join(tmp_path, "a.zip", {n: p for n, p in parts.items() if n not in gone})


def test_parts_that_are_cut_and_incomplete(tmp_path):
    parts = named("a.zip", cut(WHOLE, SIZE))
    del parts["a.003"]  # the numbers don't show it
    with pytest.raises(SplitError, match="missing or damaged"):
        _join(tmp_path, "a.zip", parts)


def test_the_end_of_a_zip_inside_is_not_the_end(tmp_path):
    inner = zipped({"in.log": LOG})
    data = zipped({"inner.zip": inner, "after.log": LOG})
    size = data.index(b"after.log") + 50  # the first part stops shortly after the inner zip
    first, *others = cut(data, size)
    with pytest.raises(SplitError, match="The last part is missing"):
        _join(tmp_path, "a.zip", {"a.zip.001": first})
    assert set(_join(tmp_path, "b.zip", {"b.zip": first, "b.001": b"".join(others)})) == {
        "inner.zip",
        "after.log",
    }


def test_numbered_logs_next_to_a_complete_zip(tmp_path):
    with pytest.raises(NotSplit, match="trace.zip is complete without the other files"):
        _join(tmp_path, "trace.zip", {"trace.001": LOG, "trace.zip": WHOLE})


def test_a_part_alone_says_what_it_is(tmp_path):
    for name, data in named("a.zip", split(WHOLE, SIZE)).items():
        (tmp_path / name).write_bytes(data)
    limits = archives.Limits()

    def look(name):
        return archives.inventory(tmp_path / name, name, tmp_path / "cache", limits)

    assert look("a.zip")["error"].startswith("The last of 4 parts of a split zip.")
    assert look("a.001")["error"].startswith("Part 1 of a split zip.")
    # A complete zip with a number as its ending still opens.
    (tmp_path / "b.zip.001").write_bytes(WHOLE)
    assert look("b.zip.001")["entry_count"] == 4


# --- On a ticket -------------------------------------------------------------------------------


class Jira:
    """A ticket whose attachments the test can change."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = {str(i): f for i, f in enumerate(files.items(), start=1)}
        self.asked: list[str] = []
        self.breaks = 0  # so many downloads break off

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/rest/api/3/attachment/content/"):
            name, data = self.files[path.rsplit("/", 1)[-1]]
            self.asked.append(name)
            if self.breaks:
                self.breaks -= 1
                raise httpx.ReadError("connection reset")
            return httpx.Response(200, content=data)
        attachments = [{"id": i, "filename": n, "size": len(d)} for i, (n, d) in self.files.items()]
        fields = {"summary": "Split", "description": "x", "attachment": attachments}
        return httpx.Response(200, json={"key": "SUZ-7", "fields": fields})


@pytest.fixture
def jira(client, admin_headers, project, monkeypatch):  # noqa: F811
    live = {"base_url": "https://jira.example.com", "username": "bot@example.com"}
    connect(client, admin_headers, project, secret="token", **live)
    monkeypatch.setattr(tickets, "PART_WAIT_SECONDS", 0)

    def start(files: dict[str, bytes]) -> Jira:
        registry.transport = None
        server = Jira(files)
        registry.transport = httpx.MockTransport(server)
        return server

    yield start
    registry.transport = None


def _only(ticket, name):
    (att,) = [a for a in ticket["attachments"] if a["filename"] == name]
    return att


def test_a_split_zip_on_a_ticket_is_one_attachment(client, jira, run_jobs, settings):
    parts = named("logs.zip", split(WHOLE, SIZE))
    server = jira({"note.txt": b"hello\n", **parts})
    ticket = _fetch(client, "SUZ-7").json()
    assert [a["filename"] for a in ticket["attachments"]] == ["note.txt", "logs.zip"]
    att = _only(ticket, "logs.zip")
    assert att["parts"] == ["logs.001", "logs.002", "logs.003", "logs.zip"]
    assert att["size"] == sum(map(len, parts.values()))
    assert (att["tag"], att["suggested"]) == ("Archive", True)
    assert _only(ticket, "note.txt")["parts"] == []

    server.breaks = 2  # one part breaks off twice, and the download goes on
    ticket = _download_all(client, run_jobs, ticket)
    att = _only(ticket, "logs.zip")
    assert (att["download_status"], att["kind"], att["entry_count"]) == ("ready", "archive", 4)
    assert set(server.asked) == {"note.txt", *parts}
    tree = client.get(f"/api/v1/attachments/{att['id']}/tree").json()
    assert sorted(leaf["id"] for leaf in _leaves(tree["tree"])) == sorted(FILES)
    assert list((settings.data_dir / "files" / "tmp").iterdir()) == []

    # The files in it go to the agent like those of any zip.
    started = client.post(
        "/api/v1/investigations",
        json={
            "project_key": "SUZ",
            "ticket_id": ticket["id"],
            "description": "x",
            "files": _ticked_picks(client, ticket),
        },
        headers=USER,
    ).json()
    run_jobs()
    inputs = settings.data_dir / "investigations" / started["id"] / "inputs" / "ticket"
    for name, data in FILES.items():
        assert (inputs / "logs.zip" / name).read_bytes() == data

    # Fetched again, nothing has changed: no second download.
    server.asked.clear()
    again = _fetch(client, "SUZ-7", refresh=True).json()
    assert _only(again, "logs.zip")["download_status"] == "ready"
    _request(client, again, att["id"])
    run_jobs()
    assert server.asked == []


def _request(client, ticket, *ids):
    return client.post(
        f"/api/v1/tickets/{ticket['id']}/downloads",
        json={"attachment_ids": list(ids)},
        headers=USER,
    )


def test_a_missing_part_stops_the_download_at_once(client, jira, run_jobs, settings):
    parts = named("logs.zip", split(WHOLE, SIZE))
    gone = parts.pop("logs.003")
    server = jira(parts)
    ticket = _download_all(client, run_jobs, _fetch(client, "SUZ-7").json())
    att = _only(ticket, "logs.zip")
    assert att["download_status"] == "failed"
    assert att["download_error"].startswith("logs.003 is missing.")
    assert server.asked == ["logs.zip"]  # which says how many there are
    assert list((settings.data_dir / "files" / "tmp").iterdir()) == []

    # Somebody attaches it.
    server.files["9"] = ("logs.003", gone)
    ticket = _download_all(client, run_jobs, _fetch(client, "SUZ-7", refresh=True).json())
    assert _only(ticket, "logs.zip")["download_status"] == "ready"


def test_new_parts_are_downloaded_again(client, jira, run_jobs, db):
    old, new = named("logs.zip", split(WHOLE, SIZE)), {"logs/new.log": LOG * 4}
    server = jira(old)
    ticket = _download_all(client, run_jobs, _fetch(client, "SUZ-7").json())
    # Every part is replaced. The .zip keeps its name and stays one attachment.
    replaced = named("logs.zip", split(zipped(new), SIZE))
    server.files = {str(i): f for i, f in enumerate(replaced.items(), start=20)}
    ticket = _fetch(client, "SUZ-7", refresh=True).json()
    assert _only(ticket, "logs.zip")["download_status"] == "none"
    ticket = _download_all(client, run_jobs, ticket)
    att = _only(ticket, "logs.zip")
    tree = client.get(f"/api/v1/attachments/{att['id']}/tree").json()
    assert [leaf["id"] for leaf in _leaves(tree["tree"])] == ["logs/new.log"]


def test_a_zip_that_an_earlier_release_took_for_the_whole_file(client, jira, run_jobs, db):
    parts = named("logs.zip", split(WHOLE, SIZE))
    jira(parts)
    ticket = _fetch(client, "SUZ-7").json()
    lead = db.scalar(select(TicketAttachment).where(TicketAttachment.filename == "logs.zip"))
    db.add(StoredFile(sha256="0" * 64, size=5, rel_path="files/00/" + "0" * 64))
    db.flush()
    lead.sha256, lead.download_status = "0" * 64, DownloadStatus.ready
    db.commit()
    assert _only(_fetch(client, "SUZ-7").json(), "logs.zip")["download_status"] == "none"
    ticket = _download_all(client, run_jobs, ticket)
    assert _only(ticket, "logs.zip")["entry_count"] == 4


def test_numbered_logs_next_to_a_zip_become_files_of_their_own(client, jira, run_jobs):
    server = jira({"trace.zip": WHOLE, "trace.001": LOG, "trace.002": LOG})
    ticket = _fetch(client, "SUZ-7").json()
    assert [a["filename"] for a in ticket["attachments"]] == ["trace.zip"]
    ticket = _download_all(client, run_jobs, ticket)
    assert server.asked == ["trace.zip"]
    shown = {a["filename"]: a["download_status"] for a in ticket["attachments"]}
    assert shown == {"trace.zip": "ready", "trace.001": "none", "trace.002": "none"}
    assert _only(ticket, "trace.zip")["entry_count"] == 4
    # It stays like that.
    again = _fetch(client, "SUZ-7", refresh=True).json()
    assert _only(again, "trace.zip")["download_status"] == "ready"
    assert len(again["attachments"]) == 3


def test_a_part_stands_for_the_whole_zip(client, jira, run_jobs, db):
    jira(named("logs.zip", split(WHOLE, SIZE)))
    ticket = _fetch(client, "SUZ-7").json()
    part = db.scalar(select(TicketAttachment).where(TicketAttachment.filename == "logs.002"))
    _request(client, ticket, str(part.id))
    run_jobs()
    ticket = client.get(f"/api/v1/tickets/{ticket['id']}").json()
    assert _only(ticket, "logs.zip")["download_status"] == "ready"
    r = client.post(
        "/api/v1/investigations",
        json={
            "project_key": "SUZ",
            "ticket_id": ticket["id"],
            "description": "x",
            "files": [{"source": "attachment", "id": str(part.id), "member": ""}],
        },
        headers=USER,
    )
    assert r.status_code == 422 and "logs.002 is a part of logs.zip" in r.json()["detail"]


def test_the_demo_tracker_has_a_ticket_with_a_split_zip(client, admin_headers, project, run_jobs):  # noqa: F811
    connect(client, admin_headers, project)
    ticket = _fetch(client, "SUZ-9").json()
    att = _only(ticket, "uplink_debug.zip")
    assert len(att["parts"]) > 2
    ticket = _download_all(client, run_jobs, ticket)
    assert _only(ticket, "uplink_debug.zip")["entry_count"] == 8


# --- Uploads -------------------------------------------------------------------------------------


def _create(client, name, parts, **changes):
    body = {
        "project_key": "SUZ",
        "filename": name,
        "size": sum(map(len, parts.values())),
        "parts": [{"name": n, "size": len(d)} for n, d in parts.items()],
    }
    return client.post("/api/v1/uploads", json={**body, **changes}, headers=USER)


def _send(client, run_jobs, name, parts):
    up = _create(client, name, parts).json()
    url = f"/api/v1/uploads/{up['id']}"
    client.put(f"{url}?offset=0", content=b"".join(parts.values()), headers=USER)
    client.post(f"{url}/complete", headers=USER)
    run_jobs()
    return client.get(url).json()


def test_a_split_zip_is_one_upload(client, project, run_jobs, settings):  # noqa: F811
    up = _send(client, run_jobs, "logs.zip", named("logs.zip", split(WHOLE, SIZE)))
    assert (up["filename"], up["status"], up["kind"]) == ("logs.zip", "ready", "archive")
    tree = client.get(f"/api/v1/uploads/{up['id']}/tree").json()
    assert sorted(leaf["id"] for leaf in _leaves(tree["tree"])) == sorted(FILES)
    assert list((settings.data_dir / "uploads").iterdir()) == []


def test_an_upload_with_a_missing_part_says_which(client, project, run_jobs, settings):  # noqa: F811
    parts = named("logs.zip", split(WHOLE, SIZE))
    del parts["logs.002"]
    up = _send(client, run_jobs, "logs.zip", parts)
    assert up["status"] == "failed" and up["error"].startswith("logs.002 is missing.")
    tree = client.get(f"/api/v1/uploads/{up['id']}/tree").json()
    assert tree["error"] == up["error"]
    assert list((settings.data_dir / "uploads").iterdir()) == []
    assert list((settings.data_dir / "files" / "tmp").iterdir()) == []


def test_files_that_are_not_one_split_zip(client, project):  # noqa: F811
    parts = {"a.001": b"x", "b.zip": b"y"}
    r = _create(client, "b.zip", parts)
    assert r.status_code == 422 and "not the parts of one split zip" in r.json()["detail"]
    r = _create(client, "a.zip", {"a.001": b"x", "a.zip": b"y"}, size=5)
    assert r.status_code == 422 and "add up" in r.json()["detail"]


def test_a_part_uploaded_alone_cannot_be_used(client, project, run_jobs):  # noqa: F811
    last = named("logs.zip", split(WHOLE, SIZE))["logs.zip"]
    up = client.post(
        "/api/v1/uploads",
        json={"project_key": "SUZ", "filename": "logs.zip", "size": len(last)},
        headers=USER,
    ).json()
    client.put(f"/api/v1/uploads/{up['id']}?offset=0", content=last, headers=USER)
    client.post(f"/api/v1/uploads/{up['id']}/complete", headers=USER)
    run_jobs()
    tree = client.get(f"/api/v1/uploads/{up['id']}/tree").json()["tree"]
    assert tree["locked"] and tree["why_text"].startswith("The last of 4 parts")
    r = client.post(
        "/api/v1/investigations",
        json={
            "project_key": "SUZ",
            "description": "x",
            "files": [{"source": "upload", "id": up["id"], "member": ""}],
        },
        headers=USER,
    )
    assert r.status_code == 422 and "The last of 4 parts" in r.json()["detail"]


# --- MCP ---------------------------------------------------------------------------------------


def test_split_zips_over_mcp(client, admin_headers, jira, run_jobs, db):
    parts = named("logs.zip", split(WHOLE, SIZE))
    jira(parts)
    key = make_key(client, admin_headers)["key"]
    (att,) = call(client, key, "fetch_ticket", project="SUZ", ticket="SUZ-7")["attachments"]
    assert att["filename"] == "logs.zip" and att["split_into"] == list(parts)
    args = {"project": "SUZ", "ticket": "SUZ-7", "attachments": ["logs.002"]}
    call(client, key, "list_files", wait_seconds=0, **args)
    run_jobs()
    (source,) = call(client, key, "list_files", **args)["sources"]
    assert source["name"] == "logs.zip" and len(source["files"]) == 4

    sizes = {n: len(d) for n, d in reversed(parts.items())}
    args = {"project": "SUZ", "filename": "logs.zip", "size": sum(sizes.values())}
    up = call(client, key, "create_upload", parts=sizes, **args)
    *puts, done = up["commands"]
    assert [p.split('"')[1] for p in puts] == [f"<path to {n}>" for n in parts]
    offset = 0
    for command, data in zip(puts, parts.values(), strict=True):
        assert command.endswith(f'?offset={offset}"')
        client.put(f"/api/v1/uploads/{up['upload_id']}?offset={offset}", content=data)
        offset += len(data)
    assert done.endswith('/complete"')
    client.post(f"/api/v1/uploads/{up['upload_id']}/complete")
    run_jobs()
    assert db.get(Upload, up["upload_id"]).status == "ready"
    wrong = {**sizes, "other.log": 5}
    assert "not parts" in call_error(client, key, "create_upload", parts=wrong, **args)
