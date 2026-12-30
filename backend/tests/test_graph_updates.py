"""Code graphs that come in by themselves (F-41): the switch, the folder, taking a file, going live
or waiting, the same code again, staying on a version, and what a stop in the middle leaves."""

import io
import json
import os
import shutil
import time
import zipfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from agent_helpers import graph_bytes, graph_data, upload_graph
from conftest import add_person
from sqlalchemy import select, update

from lumina.db import get_sessionmaker
from lumina.graphs import arrivals
from lumina.graphs import service as graphs
from lumina.models import GraphArrival, GraphStatus, GraphVersion, Job, Project
from lumina.services import graph_updates

PAGE = "/api/v1/projects/SUZ/graphs"
ADMIN = "/api/v1/admin/graph-updates"
INFO = {"commit": "49e4eb84f02", "code_date": "2026-12-24", "software_version": "24.12.4"}


def zipped(data: dict | None = None) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("graphify-out/graph.json", graph_bytes(data))
    return out.getvalue()


def changed(n: int = 1, drop_logs: bool = False, graphify: str | None = None) -> dict:
    """The sample graph after ``n`` more commits."""
    data = graph_data()
    first = next(x for x in data["nodes"] if x.get("type") != "log")
    data["nodes"] += [{**first, "id": f"new_{i}", "label": f"New{i}"} for i in range(n)]
    if drop_logs:
        data["nodes"] = [x for x in data["nodes"] if x.get("type") != "log" or "TAG" in x["id"]]
        data["links"] = [
            e for e in data["links"] if "TAG" in e["target"] or e["relation"] != "PRINTS_LOG"
        ]
    if graphify:
        data["graph"]["graphify_version"] = graphify
    return data


def built_in(folder: str) -> dict:
    """The sample graph, built from the same code in another folder."""
    data = graph_data()
    for e in data["links"]:
        if e["relation"] == "PRINTS_LOG":
            e["metadata"]["file"] = f"{folder}/{e['source_file']}"
    return data


@pytest.fixture
def box(client, admin_headers, project, settings, run_jobs):
    """Switches it on, and plays the job that puts graphs into the project's folder."""

    class Box:
        headers = admin_headers
        folder: Path = settings.home / "new-graphs" / "SUZ"

        def put(
            self,
            data: bytes | None = None,
            info: dict | str | None = INFO,
            name: str = "graphify-out.zip",
            age: float = 120,
        ) -> Path:
            if info is not None:
                text = info if isinstance(info, str) else json.dumps(info)
                (self.folder / "graph-info.json").write_text(text)
            path = self.folder / name
            path.write_bytes(zipped() if data is None else data)
            then = time.time() - age
            os.utime(path, (then, then))
            return path

        def look(self) -> dict:
            graph_updates.look_everywhere(get_sessionmaker(), settings)
            run_jobs()
            return self.page()

        def page(self) -> dict:
            return client.get(PAGE, headers=self.headers).json()

        def came(self, *args, **kwargs) -> dict:
            self.put(*args, **kwargs)
            return self.look()

    assert client.put(ADMIN, json={"on": True}, headers=admin_headers).status_code == 200
    return Box()


def check(version: dict, name: str) -> dict:
    return next(c for c in version["checks"] if c["name"] == name)


def states(page: dict) -> list[tuple[int, str]]:
    return [(v["number"], v["status"]) for v in page["versions"]]


# -- the switch --------------------------------------------------------------------------


def test_off_until_the_admin_switches_it_on(client, admin_headers, project, settings) -> None:
    where = settings.home / "new-graphs"
    off = client.get(ADMIN, headers=admin_headers).json()
    assert off["on"] is False and off["projects"] == [] and off["folder"] == str(where)
    assert not where.exists()
    assert client.get(PAGE, headers=admin_headers).json()["updates"] is None
    r = client.post(f"{PAGE}/look", headers=admin_headers)
    assert r.status_code == 409 and "switched this off" in r.json()["detail"]

    # A graph that lies there stays there: nobody looks.
    (where / "SUZ").mkdir(parents=True)
    (where / "SUZ" / "graph.json").write_bytes(graph_bytes())
    watcher = graph_updates.Watcher(get_sessionmaker(), settings)
    assert watcher.tick(0) is False
    graph_updates.look_everywhere(get_sessionmaker(), settings)
    assert (where / "SUZ" / "graph.json").exists()

    on = client.put(ADMIN, json={"on": True}, headers=admin_headers).json()
    assert on["on"] is True and on["projects"][0]["folder"] == str(where / "SUZ")
    # Soon again while the graph isn't taken yet, then every ten minutes.
    assert watcher.tick(0) is True and watcher.tick(59) is False
    (where / "SUZ" / "graph.json").unlink()
    assert watcher.tick(60) is True and watcher.tick(600) is False and watcher.tick(660) is True
    audit = client.get("/api/v1/admin/audit", headers=admin_headers).json()["events"]
    assert audit[0]["action"] == "graph_updates.on"
    client.put(ADMIN, json={"on": False}, headers=admin_headers)
    assert client.get(PAGE, headers=admin_headers).json()["updates"] is None


def test_only_the_admin_has_the_switch(client, admin_headers, project) -> None:
    user = {"X-Lumina-User": "Priya"}
    priya = add_person(client, admin_headers, "Priya", "priya", (project, "graph_manager"))
    manager = priya["headers"]
    client.put(ADMIN, json={"on": True}, headers=admin_headers)
    assert client.get(ADMIN, headers=manager).status_code == 403
    assert client.put(ADMIN, json={"on": False}, headers=manager).status_code == 403
    # The Graph Manager runs the project's own side of it.
    page = client.get(PAGE, headers=manager).json()
    assert page["updates"]["state"] == "first" and page["updates"]["quiet_days"] == 3
    assert client.post(f"{PAGE}/look", headers=manager).status_code == 200
    r = client.put(f"{PAGE}/updates", json={"quiet_days": 7}, headers=manager)
    assert r.json()["quiet_days"] == 7
    assert client.put(f"{PAGE}/updates", json={"quiet_days": 5}, headers=manager).status_code == 422
    for method, path in (("put", f"{PAGE}/updates"), ("post", f"{PAGE}/look")):
        r = client.request(method, path, json={}, headers=user)
        assert r.status_code == 401, path
    assert client.get(PAGE, headers=user).json()["updates"] is None


# -- a graph comes in --------------------------------------------------------------------


def test_first_graph_goes_live_by_itself(box, client, settings, project) -> None:
    page = box.came()
    assert states(page) == [(1, "live")]
    v1 = page["versions"][0]
    assert (v1["uploaded_by"], v1["live_by"], v1["result"]) == ("LUMINA", "LUMINA", "pass")
    assert v1["label"] == "v1 · code date 2026-12-24 · software 24.12.4 · commit 49e4eb8"
    assert check(v1, "graph-info.json")["result"] == "pass"
    assert list(box.folder.iterdir()) == []  # both files are gone from there
    files = settings.data_dir / "graphs" / project["id"] / v1["id"]
    assert sorted(p.name for p in files.iterdir()) == ["graph.json.gz", "graph.md", "graph.sqlite"]
    u = page["updates"]
    assert u["state"] == "ok" and u["coming"] is None and u["looked_at"]
    assert [(a["number"], a["outcome"], a["filename"]) for a in u["arrivals"]] == [
        (1, "live", "graphify-out.zip")
    ]
    row = client.get(ADMIN, headers=box.headers).json()["projects"][0]
    assert row["state"] == "ok" and row["live"]["number"] == 1 and row["last"]["outcome"] == "live"
    actions = {
        e["action"]: e
        for e in client.get("/api/v1/admin/audit", headers=box.headers).json()["events"]
    }
    assert "came in by itself" in actions["graph.arrived"]["summary"]
    assert actions["graph.live"]["actor_role"] == "system"

    # The next one replaces it, and the old one stays to go back to.
    page = box.came(zipped(changed()), {**INFO, "code_date": "2026-12-25"})
    assert states(page) == [(2, "live"), (1, "retired")]


def test_the_same_code_gets_no_version(box, settings, project) -> None:
    v1 = box.came()["versions"][0]
    page = box.came()
    assert states(page) == [(1, "live")]
    assert [(a["number"], a["outcome"]) for a in page["updates"]["arrivals"]] == [
        (1, "same"),
        (1, "live"),
    ]
    assert page["updates"]["state"] == "ok"
    assert [p.name for p in (settings.data_dir / "graphs" / project["id"]).iterdir()] == [v1["id"]]
    # Another commit and another file, but not one node, link, log statement or file differs.
    page = box.came(zipped(graph_data(built_at_commit="a" * 40)), {"code_date": "2026-12-25"})
    assert states(page) == [(1, "live")]
    # Built in another folder: Graphify writes that folder into every log edge.
    page = box.came(zipped(built_in("/other/place")))
    assert states(page) == [(1, "live")]
    # Built for another release: it is kept, because reports name the release.
    page = box.came(info={**INFO, "software_version": "24.12.5"})
    assert states(page) == [(2, "live"), (1, "retired")]


def test_a_warning_waits_for_a_person(box, client) -> None:
    box.came()
    fewer = zipped(changed(drop_logs=True))
    page = box.came(fewer)
    assert states(page) == [(2, "checked"), (1, "live")]
    v2, u = page["versions"][0], page["updates"]
    assert (u["state"], u["version_id"]) == ("waiting", v2["id"])
    assert u["arrivals"][0]["outcome"] == "waiting"
    row = client.get(ADMIN, headers=box.headers).json()["projects"][0]
    assert (row["state"], row["number"]) == ("waiting", 2)
    # The same graph again changes nothing: v2 still waits.
    page = box.came(fewer)
    assert states(page) == [(2, "checked"), (1, "live")] and page["updates"]["state"] == "waiting"
    # "Keep v1": read, and out of the way until the next one.
    r = client.put(f"{PAGE}/updates", json={"settled_number": 2}, headers=box.headers)
    assert r.json()["state"] == "ok"
    page = box.came(zipped(changed(2, drop_logs=True)))
    assert page["updates"]["state"] == "waiting" and states(page)[0] == (3, "checked")
    url = f"{PAGE}/{page['versions'][0]['id']}/live"
    assert client.post(url, json={}, headers=box.headers).status_code == 409
    assert client.post(url, json={"confirm_warnings": True}, headers=box.headers).is_success
    assert box.page()["updates"]["state"] == "ok"


def test_an_untested_graphify_is_stopped(box, client, monkeypatch) -> None:
    box.came()
    new = zipped(changed(graphify="0.9.200"))
    page = box.came(new)
    assert states(page) == [(2, "checked"), (1, "live")]
    assert page["updates"]["state"] == "stopped"
    assert page["updates"]["arrivals"][0]["outcome"] == "stopped"
    # A later LUMINA knows that Graphify: the same graph passes now, so it isn't "nothing new".
    monkeypatch.setitem(graphs.checks.TESTED_BUILDS, "0.9.200", "Graphify 0.9.200")
    page = box.came(new)
    assert states(page) == [(3, "live"), (2, "checked"), (1, "retired")]
    assert page["updates"]["state"] == "ok"


def test_a_broken_zip_is_stopped(box) -> None:
    box.came()
    half = zipped(changed())[:-200]
    # A zip without its end may still be growing, so LUMINA waits an hour for the rest.
    page = box.came(half)
    assert page["updates"]["state"] == "coming" and page["updates"]["coming"]["stage"] == "wait"
    page = box.came(half, age=4000)
    assert states(page) == [(2, "checked"), (1, "live")] and page["updates"]["state"] == "stopped"
    assert "zip" in check(page["versions"][0], "graph.json")["detail"]


# -- graph-info.json ---------------------------------------------------------------------


def test_without_the_info_file_it_still_goes_live(box) -> None:
    page = box.came(info=None)
    v1 = page["versions"][0]
    assert v1["status"] == "live" and v1["software_version"] == ""
    assert v1["code_date"] == datetime.fromtimestamp(time.time() - 120).date().isoformat()
    assert v1["label"].count("·") == 2
    detail = check(v1, "graph-info.json")
    assert detail["result"] == "info" and "The code date is the day of the file" in detail["detail"]


def test_the_info_file_may_leave_out_the_software_version(box) -> None:
    info = {k: v for k, v in INFO.items() if k != "software_version"}
    v1 = box.came(info=info)["versions"][0]
    assert (v1["status"], v1["software_version"]) == ("live", "")
    found = check(v1, "graph-info.json")
    assert (found["result"], found["detail"]) == ("pass", "It has the commit's date.")


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("{", "couldn't be read"),
        ("[]", "has to be like"),
        ('{"code_date": "24.12.2026"}', "isn't like 2026-12-24"),
        ('{"code_date": "2999-01-01"}', "in the future"),
        ('{"commit": "main; rm -rf /"}', "isn't a commit id"),
        (" " * 70_000, "too big"),
    ],
)
def test_a_wrong_info_file_is_said(tmp_path, text, says) -> None:
    (tmp_path / "graph-info.json").write_text(text)
    info = arrivals.read_info(tmp_path)
    assert (info.commit, info.code_date) == ("", "")
    assert says in " ".join(info.notes)


def test_info_file_is_read_kindly(tmp_path) -> None:
    text = '{"commit":"49E4EB84F02","code_date":"2026-12-24T10:00:00Z","software_version":24.12}'
    (tmp_path / "graph-info.json").write_bytes(b"\xef\xbb\xbf" + text.encode())
    info = arrivals.read_info(tmp_path)
    assert (info.commit, info.code_date, info.software_version, info.notes) == (
        "49e4eb84f02",
        "2026-12-24",
        "24.12",
        [],
    )


def test_info_and_graph_must_fit(box) -> None:
    box.came()
    # The file says another commit than graph.json, and a day before the live graph's.
    page = box.came(zipped(changed()), {**INFO, "commit": "ffffffff", "code_date": "2026-12-01"})
    v2 = page["versions"][0]
    assert v2["status"] == "checked" and v2["result"] == "warn"
    assert "ffffffff" in check(v2, "Another commit")["detail"]
    assert "older than the live graph's (v1, 24 Dec 2026)" in check(v2, "Older code")["detail"]


def test_info_gives_the_commit_graph_json_lacks(box) -> None:
    data = graph_data()
    del data["built_at_commit"]
    v1 = box.came(zipped(data))["versions"][0]
    assert v1["status"] == "live" and v1["built_at_commit"] == "49e4eb84f02"


# -- what lies in the folder -------------------------------------------------------------


def test_only_finished_files_are_taken(box) -> None:
    part = box.put(name="graphify-out.zip.part")
    page = box.look()
    assert page["versions"] == [] and part.exists()
    assert page["updates"]["state"] == "coming"
    assert page["updates"]["coming"] == {
        "stage": "wait",
        "filename": "graphify-out.zip.part",
        "size": part.stat().st_size,
    }
    # Renamed, but it changed a moment ago: someone may have written it in place.
    whole = part.rename(box.folder / "graphify-out.zip")
    os.utime(whole)
    assert box.look()["versions"] == []
    then = time.time() - 61
    os.utime(whole, (then, then))
    assert states(box.look()) == [(1, "live")]


def test_links_and_other_files_stay(box, settings) -> None:
    secret = settings.home / "config" / "secret.zip"
    secret.write_bytes(zipped())
    (box.folder / "graphify-out.zip").symlink_to(secret)
    (box.folder / "graphify-out.tar.gz").write_bytes(b"x")
    (box.folder / "folder.zip").mkdir()
    (box.folder / ".hidden.zip").write_bytes(zipped())
    page = box.look()
    assert page["versions"] == [] and secret.exists()
    left = ["folder.zip", "graphify-out.tar.gz", "graphify-out.zip"]
    assert sorted(page["updates"]["left"]) == left
    # The project's folder itself can't lead elsewhere either.
    shutil.rmtree(box.folder)
    box.folder.symlink_to(settings.home / "config")
    page = box.look()
    assert page["updates"]["state"] == "problem" and "is a link" in page["updates"]["problem"]
    assert secret.exists()


def test_a_link_to_the_info_file_is_not_followed(tmp_path) -> None:
    (tmp_path / "secret").write_text(json.dumps(INFO))
    (tmp_path / "graph-info.json").symlink_to(tmp_path / "secret")
    info = arrivals.read_info(tmp_path)
    assert info.commit == "" and "couldn't be read" in info.notes[0]


def test_too_big_stays_and_is_said(box, settings, monkeypatch) -> None:
    monkeypatch.setattr(settings, "max_graph_upload_bytes", 100)
    path = box.put()
    page = box.look()
    assert page["versions"] == [] and path.exists()
    assert page["updates"]["state"] == "problem"
    assert "is bigger than" in page["updates"]["problem"]


def test_no_right_to_the_folder_is_said(box, monkeypatch) -> None:
    path = box.put()
    real = os.access
    monkeypatch.setattr(os, "access", lambda p, m: m == os.R_OK and real(p, m))
    page = box.look()
    assert path.exists() and "but not take files out" in page["updates"]["problem"]
    monkeypatch.setattr(os, "access", lambda p, m: m != os.R_OK and real(p, m))
    page = box.look()
    assert path.exists() and "LUMINA may not read" in page["updates"]["problem"]
    monkeypatch.undo()
    assert states(box.look()) == [(1, "live")] and box.page()["updates"]["problem"] == ""


def test_several_files_are_taken_oldest_first(box) -> None:
    box.put(zipped(changed(2)), None, "monday.zip", age=300)
    box.put(zipped(changed(1)), None, "sunday.zip", age=600)
    page = box.look()  # the check of the first makes LUMINA take the second
    assert [(v["number"], v["filename"], v["status"]) for v in page["versions"]] == [
        (2, "monday.zip", "live"),
        (1, "sunday.zip", "retired"),
    ]


# -- a person and the folder -------------------------------------------------------------


def test_uploads_by_hand_still_work(box, client, run_jobs) -> None:
    v1 = upload_graph(client, run_jobs, box.headers)
    page = box.page()
    assert v1["status"] == "live" and page["updates"]["state"] == "hand"
    # An upload that a person hasn't finished doesn't hold up the folder.
    client.post(
        PAGE,
        json={
            "filename": "graph.json",
            "size": 10,
            "code_date": "2026-12-01",
            "software_version": "1",
        },
        headers=box.headers,
    )
    assert states(box.came(zipped(changed()))) == [(3, "live"), (2, "receiving"), (1, "retired")]


def test_staying_on_a_version(box, client) -> None:
    v1 = box.came()["versions"][0]
    box.came(zipped(changed(1)))
    r = client.post(f"{PAGE}/{v1['id']}/live", json={"hold": True}, headers=box.headers)
    assert r.json()["status"] == "live"
    assert box.page()["updates"]["state"] == "hold"
    page = box.came(zipped(changed(2)))
    assert states(page) == [(3, "checked"), (2, "retired"), (1, "live")]
    u = page["updates"]
    assert u["state"] == "hold" and u["hold_by"] == "Test User" and u["hold_at"]
    assert u["version_id"] == page["versions"][0]["id"] and u["arrivals"][0]["outcome"] == "kept"
    # Let new graphs go live again: the one that came meanwhile waits for a person.
    u = client.put(f"{PAGE}/updates", json={"hold": False}, headers=box.headers).json()
    assert u["state"] == "waiting" and u["hold_by"] == "" and u["hold_at"] is None
    assert states(box.came(zipped(changed(3))))[0] == (4, "live")
    audit = client.get("/api/v1/admin/audit", headers=box.headers).json()["events"]
    said = [e["summary"] for e in audit if e["action"] == "graph_updates.changed"]
    assert said == [
        "New code graphs of SUZ: new graphs go live by themselves again",
        "New code graphs of SUZ: new graphs don't go live by themselves for now",
    ]


def test_going_back_without_staying(box, client) -> None:
    v1 = box.came()["versions"][0]
    bad = zipped(changed(1))
    box.came(bad)
    client.post(f"{PAGE}/{v1['id']}/live", json={"hold": False}, headers=box.headers)
    page = box.came(bad)  # the graph someone just went back from doesn't sneak in again
    assert states(page) == [(2, "retired"), (1, "live")] and page["updates"]["state"] == "ok"
    assert states(box.came(zipped(changed(2))))[0] == (3, "live")


def test_a_newer_one_made_live_meanwhile_stays(box, client, settings, run_jobs) -> None:
    """A person makes v3 live while v2, which came in by itself, is still checked."""
    box.came()
    box.put(zipped(changed(1)))
    graph_updates.look_everywhere(get_sessionmaker(), settings)
    with get_sessionmaker()() as db:
        job = db.scalar(select(Job).where(Job.kind == "graph_take", Job.status == "queued"))
        project = db.scalar(select(Project))
        payload = dict(job.payload)
        job.status = "done"
        db.commit()
        ctx = graph_updates.jobs.JobContext(settings, get_sessionmaker(), job.id)
        graph_updates.take(ctx, payload)
        db.expire_all()
        v2 = db.scalar(select(GraphVersion).where(GraphVersion.number == 2))
        assert v2.status == GraphStatus.checking
        assert box.page()["updates"]["coming"]["stage"] == "check"
        db.execute(
            update(GraphVersion).where(GraphVersion.number == 1).values(number=3)
        )  # stands for a newer live one
        db.commit()
        assert project.key == "SUZ"
    run_jobs()
    page = box.page()
    assert states(page) == [(3, "live"), (2, "checked")]
    assert page["updates"]["arrivals"][0]["outcome"] == "kept" and page["updates"]["state"] == "ok"


def test_a_locked_project_takes_nothing(box, client, project) -> None:
    path = box.put()
    url = f"/api/v1/admin/projects/{project['id']}"
    client.post(f"{url}/lock", json={"reason": "moved"}, headers=box.headers)
    page = box.look()
    assert path.exists() and page["versions"] == [] and page["updates"]["state"] == "locked"
    r = client.post(f"{PAGE}/look", headers=box.headers)
    assert r.status_code == 409 and "locked" in r.json()["detail"]


def test_nothing_new_for_some_days(box) -> None:
    box.came()
    with get_sessionmaker()() as db:
        db.execute(update(GraphArrival).values(arrived_at=datetime.now(UTC) - timedelta(days=4)))
        db.commit()
    assert box.page()["updates"]["state"] == "quiet"
    assert box.came()["updates"]["state"] == "ok"  # the same code counts: the job still runs


# -- when something goes wrong in the middle ---------------------------------------------


def test_one_bad_project_does_not_stop_the_others(box, client, settings, monkeypatch) -> None:
    client.post(
        "/api/v1/admin/projects",
        json={"key": "ABC", "name": "ABC", "tracker_type": "rtc"},
        headers=box.headers,
    )
    real = graph_updates.scan

    def scan(settings, project):
        if project.key == "ABC":
            raise RuntimeError("boom")
        return real(settings, project)

    monkeypatch.setattr(graph_updates, "scan", scan)
    assert states(box.came()) == [(1, "live")]


def test_moving_fails_and_works_later(box, monkeypatch) -> None:
    def full(source, target):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(graph_updates, "_move", full)
    path = box.put()
    page = box.look()
    assert path.exists() and page["versions"] == [] and page["updates"]["arrivals"] == []
    assert page["updates"]["state"] == "problem" and "No space left" in page["updates"]["problem"]
    monkeypatch.undo()
    page = box.look()
    assert states(page) == [(1, "live")] and page["updates"]["state"] == "ok"


@pytest.mark.parametrize("moved", [False, True])
def test_a_stop_in_the_middle(box, settings, moved) -> None:
    """LUMINA stopped after the version was written down, before or after the file moved."""
    path = box.put()
    with get_sessionmaker()() as db:
        project = db.scalar(select(Project))
        version = graphs.create(
            db, settings, project, filename=path.name, size=path.stat().st_size,
            code_date=date(2026, 12, 24), software_version="", notes="", make_live_if_pass=True,
            actor="LUMINA", role="system",
        )  # fmt: skip
        db.add(
            GraphArrival(
                project_id=project.id, version_id=version.id, number=1, filename=path.name,
                size=1, info={},
            )
        )  # fmt: skip
        db.commit()
        if moved:
            graph_updates._move(path, graphs.folder(settings, version) / graphs.PART)
    page = box.look()
    assert states(page) == [(1, "live")] and not path.exists()
    assert [a["outcome"] for a in page["updates"]["arrivals"]] == ["live"]
    assert len(list((settings.data_dir / "graphs" / str(project.id)).iterdir())) == 1


def test_from_another_file_system_it_is_copied(box, monkeypatch) -> None:
    real, tried = os.replace, []

    def replace(a, b):
        if str(box.folder) in str(a):
            tried.append(a)
            raise OSError(18, "Invalid cross-device link")
        real(a, b)

    monkeypatch.setattr(os, "replace", replace)
    page = box.came()
    assert states(page) == [(1, "live")] and tried and list(box.folder.iterdir()) == []


def test_the_next_info_file_stays(box, monkeypatch) -> None:
    """The job writes the next graph-info.json while LUMINA still moves this graph."""
    real = graph_updates._move

    def slow(source, target):
        real(source, target)
        (box.folder / "graph-info.json").write_text(json.dumps({**INFO, "software_version": "2"}))

    monkeypatch.setattr(graph_updates, "_move", slow)
    page = box.came()
    assert page["versions"][0]["software_version"] == "24.12.4"
    assert [p.name for p in box.folder.iterdir()] == ["graph-info.json"]


def test_two_jobs_do_not_take_at_once(box, settings, project) -> None:
    box.put()
    payload = {"project_id": project["id"]}
    ctx = graph_updates.jobs.JobContext(settings, get_sessionmaker(), 0)
    real, second = graph_updates._move, []

    def meanwhile(source, target):
        graph_updates.take(ctx, payload)  # sees a version that has no file yet
        second.append(source.exists())
        real(source, target)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(graph_updates, "_move", meanwhile)
        graph_updates.take(ctx, payload)
    assert second == [True]
    assert states(box.look()) == [(1, "live")]


def test_the_folder_can_be_elsewhere(
    client, admin_headers, project, settings, tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "new_graphs_dir", tmp_path / "hand-over")
    on = client.put(ADMIN, json={"on": True}, headers=admin_headers).json()
    assert on["projects"][0]["folder"] == str(tmp_path / "hand-over" / "SUZ")
    assert (tmp_path / "hand-over" / "SUZ").is_dir()


def test_a_check_that_breaks_is_said(box, monkeypatch) -> None:
    def broken(*_args, **_kwargs):
        raise RuntimeError("the disk went away")

    monkeypatch.setattr(graphs.checks, "run", broken)
    page = box.came()
    assert states(page) == [(1, "failed")]
    assert page["updates"]["state"] == "stopped"
    assert page["updates"]["arrivals"][0]["outcome"] == "stopped"
