"""The source code for the agent (docs/21): reading the folder, the copy, the comparison with the
graph, the switch, and what happens with a new graph."""

import io
import json
import os
import re
import subprocess
import time
import zipfile
from pathlib import Path

import pytest
from agent_helpers import graph_bytes, graph_data, upload_graph
from conftest import add_person
from source_helpers import JAVA, PAGE, SAMPLE, SCHEDULER
from sqlalchemy import select
from test_graphs import build as build_graph

from lumina.db import get_sessionmaker
from lumina.models import AuditEvent, Job, SourceCopy
from lumina.services import graph_updates
from lumina.source import build, extent, folder, store


# -- reading the folder ----------------------------------------------------------------------
def names(root: Path) -> dict[str, str]:
    out = {}
    for f in folder.files(root):
        folder.read(f)
        out[f.path] = f.left_out
    return out


def test_what_is_no_source_code_stays_out(tmp_path: Path) -> None:
    root = tmp_path / "code"
    for path, data in {
        "a.c": b"int a;\n",
        "Credentials.java": b"class Credentials {}\n",
        "logo.png": b"\x89PNG\0\0",
        "certs/root.pem": b"-----BEGIN CERTIFICATE-----\nMII\n",
        "certs/release.jks": b"\xfe\xed",
        "deploy/.env": b"PASSWORD=x\n",
        "notes/setup.txt": b"-----BEGIN RSA PRIVATE KEY-----\nMII\n",
        "big.json": b"x" * (folder.MAX_FILE_BYTES + 1),
        "big.bin": b"\0" * (folder.MAX_FILE_BYTES + 1),
        ".git/config": b"[core]\n",
        "old/umlaut.c": "// Gerät\r\nint b;\r\n".encode("cp1252"),
    }.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(data)
    (tmp_path / "secret.txt").write_text("outside")
    (root / "link.txt").symlink_to(tmp_path / "secret.txt")
    (root / "more").symlink_to(tmp_path)
    assert names(root) == {
        "Credentials.java": "",
        "a.c": "",
        "big.bin": "not_text",
        "big.json": "too_big",
        "certs/release.jks": "key",
        "certs/root.pem": "certificate",
        "deploy/.env": "key",
        "link.txt": "link",
        "logo.png": "not_text",
        "more": "link",
        "notes/setup.txt": "key",
        "old/umlaut.c": "",
    }
    old = next(f for f in folder.files(root) if f.path == "old/umlaut.c")
    assert folder.read(old) == "// Gerät\nint b;\n".encode()


def test_commit_of_a_repository(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    assert folder.commit_of(root) == folder.Commit()

    def git(*command: str) -> str:
        env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
        env |= {"GIT_COMMITTER_DATE": "2026-12-19T10:00:00+0000", "HOME": str(tmp_path)}
        who = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]
        done = subprocess.run(
            ["git", *who, "-C", str(root), *command], env=env, capture_output=True, check=True
        )
        return done.stdout.decode().strip()

    git("init", "-q", "-b", "main")
    (root / "a.c").write_text("int a;\n")
    git("add", ".")
    git("commit", "-q", "-m", "one")
    sha = git("rev-parse", "HEAD")
    assert folder.commit_of(root) == folder.Commit(sha, "2026-12-19")
    git("gc", "-q")  # into a pack file, and the branch into packed-refs
    assert not (root / ".git" / "refs" / "heads" / "main").exists()
    assert folder.commit_of(root) == folder.Commit(sha, "2026-12-19")
    git("checkout", "-q", sha)  # no branch
    (root / "sub").mkdir()
    assert folder.commit_of(root / "sub").id == sha


# -- where a function ends -------------------------------------------------------------------
JAVA_CODE = """\
class A {
  /** Waits. } */
  @Override
  boolean wait(int n) { // {
    String s = "}" + '}';
    if (n > 0) {
      return true;
    }
    /* } */
    return false;
  }

  abstract int only();
  int last() { return 1; }
}"""


@pytest.mark.parametrize(
    ("line", "following", "end"), [(4, 13, 11), (13, 14, 13), (14, None, 14), (1, 4, 15)]
)
def test_end_of_a_function_with_brackets(line: int, following: int | None, end: int) -> None:
    assert extent.end_of(JAVA_CODE.split("\n"), line, "java", following) == end


def test_end_of_a_function_in_other_languages() -> None:
    python = ["def a(", "    x,", "):", "    if x:", "", "        return 1", "", "def b(): pass"]
    assert extent.end_of(python, 1, "python", 8) == 6
    assert extent.end_of(python, 8, "python", None) == 8
    shell = ["a() {", "  ls", "}", "", "b() {", "  ls", "}"]
    assert extent.end_of(shell, 1, "shell", 5) == 3  # up to the next one the graph knows
    assert extent.start_of(JAVA_CODE.split("\n"), 4) == 2


# -- the copy --------------------------------------------------------------------------------
@pytest.fixture
def sample(tmp_path: Path) -> Path:
    build_graph(tmp_path)
    build.make(SAMPLE, tmp_path / "graph.sqlite", tmp_path / "copy.sqlite")
    return tmp_path / "copy.sqlite"


def test_search_finds_what_a_simple_search_finds(sample: Path) -> None:
    s = store.SourceStore(sample)
    everything = {
        str(p.relative_to(SAMPLE)): p.read_text().splitlines()
        for p in SAMPLE.rglob("*")
        if p.is_file()
    }
    for pattern in (
        r"Log\.[iwe]\(", r"token", r"\bid\b", r"^\s*return", r"(?:wake|token)s?\.", r"0x%x",
        r"len\s*>\s*\d", r"\{$", r"[A-Z]{3,}", r"\s+sendPending\(\)", "x{2,3}", r"tokens?\.refresh",
    ):  # fmt: skip
        for ignore in (False, True):
            rx = re.compile(pattern, re.IGNORECASE if ignore else 0)
            want = {
                (p, n) for p, ls in everything.items() for n, t in enumerate(ls, 1) if rx.search(t)
            }
            got = s.search(pattern, ignore_case=ignore)
            assert {(h.path, h.line) for h in got.hits} == want, pattern
            assert got.total == len(want) and got.searched == 5 and not got.stopped
    s.close()


def test_search_says_what_it_did(sample: Path) -> None:
    s = store.SourceStore(sample)
    got = s.search("refresh(")  # no regular expression
    assert got.plain and got.total == 2
    assert s.search(".*").plain  # would be every line
    got = s.search("Log", inside=JAVA + "uplink/", limit=2)
    assert len(got.hits) == 2 and got.total == 6 and got.files == 2
    assert got.per_folder == {JAVA + "uplink/TokenManager.java": 2, SCHEDULER: 4}
    assert s.search("id", inside="native/can/log.h").searched == 1
    s.close()


def test_folders_that_stay_out_can_not_be_read(sample: Path) -> None:
    out: set[str] = set()
    s = store.SourceStore(sample, lambda: frozenset(out))
    assert s.totals() == (5, 83) and s.folders() == ["app/", "native/"]
    out.add("native/")
    assert s.totals()[0] == 3 and s.folders() == ["app/"]
    assert s.text("native/can/log.h") is None and not s.has_folder("native/")
    assert s.named("log.h") == [] and s.search("rx id").total == 0
    s.close()
    digest, files, _ = store.without(sample, out)
    again = store.SourceStore(sample)
    assert files == 3 and again.meta["digest"] == digest and again.text("native/can/log.h") is None
    again.close()


# -- compared with the graph -----------------------------------------------------------------
def test_other_code_does_not_fit(tmp_path: Path) -> None:
    build_graph(tmp_path)
    code = tmp_path / "code"
    subprocess.run(["cp", "-r", str(SAMPLE), str(code)], check=True)

    def look(**more) -> build.Found:
        return build.make(code, tmp_path / "graph.sqlite", tmp_path / "c.sqlite", **more)

    same = look()
    assert same.fits and (same.on_line, same.statements) == (17, 17)
    assert same.tree["native/"][:2] == [2, 19] and same.commit == ""
    # A changed number: the same places, but another fingerprint.
    c = code / "native/can/can_gateway.c"
    c.write_text(c.read_text().replace("len > 8", "len > 64"))
    other = look()
    assert other.fits and other.digest != same.digest
    # Three new lines at the top, and nothing is where the graph says.
    for path in (code / SCHEDULER, c):
        path.write_text("//\n//\n//\n" + path.read_text())
    moved = look()
    assert not moved.fits and moved.on_line < moved.statements
    # One folder too high.
    high = build.make(tmp_path, tmp_path / "graph.sqlite", tmp_path / "c.sqlite")
    assert not high.fits and high.graph_files_here == 0 and high.hint == str(code)


# -- the switch ------------------------------------------------------------------------------
def test_admin_turns_it_on(client, admin_headers, project, run_jobs, code) -> None:
    r = code.post("check", {"folder": str(code.folder)})
    assert r.status_code == 409 and "needs a code graph first" in r.json()["detail"]
    upload_graph(client, run_jobs, admin_headers)
    before = code.page()
    assert not before["on"] and before["can_change"] and before["used"] is before["check"] is None

    page = code.check()
    seen = page["check"]
    assert seen["status"] == "ready" and seen["fits"] and not page["on"]
    assert seen["found"]["files"] == 5 and seen["found"]["on_line"] == 17
    assert client.get("/api/v1/projects/SUZ").json()["graph"]["source"] is False

    r = code.post("on", {"copy_id": seen["id"], "left_out": ["native/", "native/can", "x/../y"]})
    assert r.status_code == 200, r.text
    run_jobs()
    page = code.page()
    assert page["on"] and page["check"] is None and page["left_out"] == ["native/"]
    assert page["used"]["found"]["files"] == 3 and page["used"]["left_out"] == ["native/"]
    assert page["copies"][0][0] == 1 and page["copies"][0][1] > 0
    assert client.get("/api/v1/projects/SUZ").json()["graph"]["source"] is True
    home = client.get("/api/v1/admin/home", headers=admin_headers).json()["projects"][0]
    assert home["source_on"] and home["source_lines"] == 64 and home["source_fits"]
    graph = client.get("/api/v1/projects/SUZ/graphs", headers=admin_headers).json()
    assert graph["source_on"] and graph["versions"][0]["source_state"] == "yes"
    mine = [c for c in graph["versions"][0]["checks"] if c["area"] == "Source code"]
    assert [c["result"] for c in mine] == ["pass", "pass"]

    # The folder that was left out comes back: LUMINA has to copy it again.
    r = client.put(f"{PAGE}/folders", json={"left_out": []}, headers=admin_headers)
    assert r.json()["check"]["status"] == "checking" and r.json()["used"]
    run_jobs()
    page = code.page()
    assert page["check"] is None and page["used"]["found"]["files"] == 5
    with get_sessionmaker()() as db:
        done = db.scalars(select(AuditEvent.action).order_by(AuditEvent.id)).all()
        assert [a for a in done if a.startswith("source")] == [
            "source_code.on",
            "source_code.folders",
        ]


def test_only_a_lumina_admin_changes_it(client, admin_headers, project, run_jobs, code) -> None:
    upload_graph(client, run_jobs, admin_headers)
    code.on()
    gm = add_person(client, admin_headers, "Gustav", "gustav", (project, "graph_manager"))
    page = code.page(gm["headers"])
    assert page["on"] and not page["can_change"]
    for r in (
        code.post("check", {"folder": "/data"}, gm["headers"]),
        code.post("off", {}, gm["headers"]),
        client.put(f"{PAGE}/folders", json={"left_out": []}, headers=gm["headers"]),
        code.post("on", {"copy_id": page["used"]["id"]}, gm["headers"]),
    ):
        assert r.status_code == 403, r.text
    assert client.get(PAGE).status_code == 401
    assert code.page()["on"]


@pytest.mark.parametrize(
    ("given", "says"),
    [
        ("", "Which folder?"),
        ("src/code", "It starts with /"),
        ("/data/../etc", "no path"),
        ("/", "own data"),
        ("/etc/ssl", "system of the server"),
        ("HOME", "own data"),
        ("HOME/data/graphs", "own data"),
    ],
)
def test_folders_that_are_refused(
    client, admin_headers, project, run_jobs, code, settings, given: str, says: str
) -> None:
    upload_graph(client, run_jobs, admin_headers)
    r = code.post("check", {"folder": given.replace("HOME", str(settings.home))})
    assert r.status_code == 422 and says in r.json()["detail"]


def test_folder_that_can_not_be_read(
    client, admin_headers, project, run_jobs, code, monkeypatch
) -> None:
    upload_graph(client, run_jobs, admin_headers)
    seen = code.check(code.folder / "nothing")["check"]
    assert (seen["status"], seen["error_kind"]) == ("failed", "missing")

    def no(folder_: Path) -> None:
        raise folder.CantRead("rights", f"LUMINA has no right to open {folder_}.")

    monkeypatch.setattr(folder, "look", no)  # tests may run as root, who can read everything
    seen = code.check()["check"]
    assert (seen["status"], seen["error_kind"]) == ("failed", "rights")


def test_turn_on_although_it_does_not_fit(client, admin_headers, project, run_jobs, code) -> None:
    upload_graph(client, run_jobs, admin_headers)
    code.edit(SCHEDULER, "package com", "//\n//\npackage com")
    seen = code.check()["check"]
    assert seen["status"] == "ready" and not seen["fits"]
    body = {"copy_id": seen["id"], "left_out": []}
    r = code.post("on", body)
    assert r.status_code == 422 and "Say why" in r.json()["detail"]
    assert code.post("on", {**body, "reason": "Only  comments differ"}).status_code == 200
    page = code.page()
    assert page["on"] and page["used"]["reason"] == "Only comments differ"
    with get_sessionmaker()() as db:
        said = db.scalars(select(AuditEvent.summary).where(AuditEvent.action == "source_code.on"))
        assert "reason: Only comments differ" in said.one()


def test_turn_off_keeps_or_deletes_the_copies(
    client, admin_headers, project, run_jobs, code, settings
) -> None:
    v1 = upload_graph(client, run_jobs, admin_headers)
    page = code.on()
    where = settings.data_dir / "graphs" / project["id"] / v1["id"]
    assert len(list(where.glob("source-*"))) == 1
    assert code.post("off", {}).json()["on"] is False
    page = code.page()
    assert page["used"] and page["graph"]["source"] is False and page["folder"] == str(code.folder)
    # On again at once, without another look at the folder.
    assert code.post("on", {"copy_id": page["used"]["id"]}).json()["on"]
    assert code.post("off", {"delete_copies": True}).json()["used"] is None
    assert list(where.glob("source-*")) == [] and code.page()["copies"] == []
    graph = client.get("/api/v1/projects/SUZ/graphs", headers=admin_headers).json()
    assert not [c for c in graph["versions"][0]["checks"] if c["area"] == "Source code"]


def test_a_second_check_takes_the_place_of_the_first(
    client, admin_headers, project, run_jobs, code
) -> None:
    upload_graph(client, run_jobs, admin_headers)
    first = code.post("check", {"folder": "/data/nothing"}).json()["check"]["id"]
    page = code.check()
    assert page["check"]["id"] != first and page["check"]["status"] == "ready"
    with get_sessionmaker()() as db:
        assert db.scalars(select(SourceCopy)).one().status == "ready"
        assert not db.scalars(select(Job).where(Job.status == "failed")).all()


# -- with new graphs -------------------------------------------------------------------------
def moved(lines: int) -> dict:
    """The sample graph after a change that put new lines at the top of one file."""
    data = graph_data()
    for n in data["nodes"]:
        if n.get("source_file") == SCHEDULER and n.get("source_location"):
            n["source_location"] = f"L{int(n['source_location'][1:]) + lines}"
    for e in data["links"]:
        if e.get("source_file") == SCHEDULER and e.get("source_location"):
            e["source_location"] = f"L{int(e['source_location'][1:]) + lines}"
            if e["relation"] == "PRINTS_LOG":
                e["metadata"]["lines"] = [n + lines for n in e["metadata"]["lines"]]
    data["built_at_commit"] = "9e02b4a" + "0" * 33
    return data


def checks_of(version: dict) -> dict[str, str]:
    return {c["name"]: c["result"] for c in version["checks"] if c["area"] == "Source code"}


def test_every_graph_keeps_its_own_code(client, admin_headers, project, run_jobs, code) -> None:
    v1 = upload_graph(client, run_jobs, admin_headers)
    assert checks_of(v1) == {}
    code.on(["native/"])
    code.edit(SCHEDULER, "package com", "// new\npackage com")
    v2 = upload_graph(client, run_jobs, admin_headers, graph_bytes(moved(1)))
    assert v2["status"] == "live" and v2["source_state"] == "yes"
    assert checks_of(v2) == {"Same code as the graph": "pass", "Folder": "pass"}
    page = code.page()
    assert page["used"]["left_out"] == ["native/"] and [n for n, _ in page["copies"]] == [2, 1]
    # Back to v1: with the code of v1, although the folder has moved on.
    r = client.post(f"/api/v1/projects/SUZ/graphs/{v1['id']}/live", json={}, headers=admin_headers)
    assert r.status_code == 200 and code.page()["used"]["fits"]
    # A version that is deleted takes its copy along.
    client.delete(f"/api/v1/projects/SUZ/graphs/{v2['id']}", headers=admin_headers)
    assert [n for n, _ in code.page()["copies"]] == [1]


def test_graph_with_older_code_in_the_folder_waits(
    client, admin_headers, project, run_jobs, code
) -> None:
    upload_graph(client, run_jobs, admin_headers)
    code.on()
    v2 = upload_graph(client, run_jobs, admin_headers, graph_bytes(moved(4)))
    assert v2["status"] == "checked" and v2["result"] == "warn" and v2["source_state"] == "waits"
    assert checks_of(v2)["Same code as the graph"] == "warn"
    live = f"/api/v1/projects/SUZ/graphs/{v2['id']}/live"
    gm = add_person(client, admin_headers, "Gustav", "gustav", (project, "graph_manager"))
    body = {"confirm_warnings": True, "source": "with"}
    assert client.post(live, json=body, headers=gm["headers"]).status_code == 403
    r = client.post(live, json={**body, "source": "without"}, headers=gm["headers"])
    assert r.json()["status"] == "live" and r.json()["source_state"] == ""
    page = code.page()
    assert page["on"] and page["used"] is None and page["graph"]["source"] is False

    # The folder gets the right code, and the live version its copy.
    code.edit(SCHEDULER, "package com", "//\n//\n//\n//\npackage com")
    again = f"/api/v1/projects/SUZ/graphs/{v2['id']}/source"
    assert client.post(again, headers=gm["headers"]).json()["source_state"] == "checking"
    run_jobs()
    v2 = client.get(f"/api/v1/projects/SUZ/graphs/{v2['id']}", headers=admin_headers).json()
    assert v2["source_state"] == "yes" and v2["result"] == "pass"


def test_the_code_goes_live_although_it_does_not_fit(
    client, admin_headers, project, run_jobs, code
) -> None:
    upload_graph(client, run_jobs, admin_headers)
    code.on()
    v2 = upload_graph(client, run_jobs, admin_headers, graph_bytes(moved(4)))
    r = client.post(
        f"/api/v1/projects/SUZ/graphs/{v2['id']}/live",
        json={"confirm_warnings": True, "source": "with"},
        headers=admin_headers,
    )
    assert r.json()["source_state"] == "other"
    with get_sessionmaker()() as db:
        said = db.scalars(select(AuditEvent.summary).where(AuditEvent.action == "graph.live")).all()
        assert said[-1].endswith("with source code that doesn't fit the graph")


def zipped(data: dict) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("graphify-out/graph.json", graph_bytes(data))
    return out.getvalue()


def test_graphs_that_come_in_by_themselves(
    client, admin_headers, project, run_jobs, code, settings
) -> None:
    upload_graph(client, run_jobs, admin_headers)
    code.on()
    client.put("/api/v1/admin/graph-updates", json={"on": True}, headers=admin_headers)
    box = settings.home / "new-graphs" / "SUZ"

    def comes(data: dict) -> dict:
        path = box / "graphify-out.zip"
        path.write_bytes(zipped(data))
        os.utime(path, (time.time() - 120,) * 2)
        info = {"commit": data["built_at_commit"], "code_date": "2026-12-24"}
        (box / "graph-info.json").write_text(json.dumps({**info, "software_version": "24.12.1"}))
        graph_updates.look_everywhere(get_sessionmaker(), settings)
        run_jobs()
        return client.get("/api/v1/projects/SUZ/graphs", headers=admin_headers).json()

    # The same graph, and nothing changed in the code: no new version.
    page = comes(graph_data())
    assert len(page["versions"]) == 1 and page["updates"]["arrivals"][0]["outcome"] == "same"
    # The same graph, but a number changed that the graph doesn't know: v2.
    code.edit("native/can/can_gateway.c", "len > 8", "len > 64")
    page = comes(graph_data())
    assert [(v["number"], v["status"]) for v in page["versions"]] == [(2, "live"), (1, "retired")]
    # A newer graph than the folder: it waits, and goes live when the folder has its code.
    page = comes(moved(2))
    assert page["updates"]["state"] == "waiting" and page["versions"][0]["status"] == "checked"
    again = f"/api/v1/projects/SUZ/graphs/{page['versions'][0]['id']}/source"
    client.post(again, headers=admin_headers)
    run_jobs()
    assert code.page()["graph"]["number"] == 2  # still the old code there
    code.edit(SCHEDULER, "package com", "//\n//\npackage com")
    client.post(again, headers=admin_headers)
    run_jobs()
    page = client.get("/api/v1/projects/SUZ/graphs", headers=admin_headers).json()
    assert page["versions"][0]["status"] == "live" and page["versions"][0]["source_state"] == "yes"
    assert page["updates"]["state"] == "ok" and page["updates"]["arrivals"][0]["outcome"] == "live"
