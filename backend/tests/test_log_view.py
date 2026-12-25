"""Reading a log from a cited line on: any line of a big file, a search, a jump to a time."""

import pytest
from agent_helpers import LOG, run_turns, start, upload
from conftest import USER
from langchain_core.messages import AIMessage

from lumina.files import lines
from lumina.reports.checks import EvidenceReader

F = "/inputs/uploads/tcu_main.log"


def log(client, inv: dict, what: str = "", **params):
    path = f"/api/v1/investigations/{inv['id']}/log{what and '/' + what}"
    return client.get(path, params={"path": F, **params}, headers=USER)


# -- the file ---------------------------------------------------------------------------------
@pytest.mark.parametrize("block", [7, 64, 1024])
@pytest.mark.parametrize("end", ["", "\n"])
def test_every_line_is_found_wherever_the_blocks_end(tmp_path, monkeypatch, block, end):
    monkeypatch.setattr(lines, "BLOCK", block)
    want = [f"line {i} {'x' * (i * 7 % 50)}" if i % 9 else "" for i in range(1, 200)]
    if not end:
        want[-1] = "the last one"
    path = tmp_path / "a.log"
    path.write_text("\n".join(want) + end)
    assert lines.count(path) == len(want)
    for first in range(1, len(want) + 1):
        got = lines.read(path, first, 3)
        assert [x.text for x in got] == want[first - 1 : first + 2]
    assert lines.read(path, len(want) + 1, 5) == []


@pytest.mark.parametrize("block", [5, 16, 1024])
def test_a_search_gives_each_line_once(tmp_path, monkeypatch, block):
    monkeypatch.setattr(lines, "BLOCK", block)
    path = tmp_path / "a.log"
    path.write_text("Token token\nnothing\n\nno TOKEN here\ntok\nen\ntoken")
    found = lines.find(path, "token")
    assert (found.lines, found.total, found.skipped, found.more) == ([1, 4, 7], 3, 0, False)
    assert lines.find(path, "missing").total == 0
    assert lines.find(path, "tok\nen").total == 0


def test_a_search_gives_what_is_near(tmp_path, monkeypatch):
    monkeypatch.setattr(lines, "BEFORE", 2)
    monkeypatch.setattr(lines, "AFTER", 3)
    path = tmp_path / "a.log"
    path.write_text("hit\nmiss\n" * 50)
    found = lines.find(path, "hit", near=41)
    assert (found.lines, found.skipped, found.total) == ([37, 39, 41, 43, 45], 18, 50)
    monkeypatch.setattr(lines, "MAX_FOUND", 10)
    found = lines.find(path, "hit", near=41)
    assert found.lines == [37, 39, 41, 43, 45] and found.more and found.total == 23


def test_a_changed_file_is_counted_again(tmp_path):
    path = tmp_path / "a.log"
    path.write_text("one\n")
    assert lines.count(path) == 1
    path.write_text("one\ntwo\n")
    assert lines.count(path) == 2
    path.write_text("")
    assert lines.count(path) == 0 and lines.read(path, 1, 5) == []


def test_a_very_long_line_is_cut_and_the_next_one_is_right(tmp_path, monkeypatch):
    monkeypatch.setattr(lines, "BLOCK", 1000)
    path = tmp_path / "a.json"
    path.write_text("ä" * 50_000 + "\nnext\n")
    first, second = lines.read(path, 1, 2)
    assert first.text == "ä" * lines.MAX_TEXT and first.cut
    assert second.text == "next" and not second.cut


def test_a_report_and_the_log_number_lines_alike(tmp_path):
    """A log saved on Windows can end its lines with \\r\\r\\n. The report used to count those twice
    and copied other lines than the agent cited."""
    folder = tmp_path / "inputs"
    folder.mkdir()
    (folder / "adb.log").write_bytes(b"one\r\r\ntwo\r\r\nthree\r\n")
    problem, shown = EvidenceReader(tmp_path).check("/inputs/adb.log:2")
    assert problem is None and shown["lines"] == ["two"]
    assert [x.text for x in lines.read(folder / "adb.log", 1, 9)] == ["one", "two", "three"]


# -- the routes -------------------------------------------------------------------------------
@pytest.fixture
def inv(client, run_jobs, project, model, settings) -> dict:
    made = start(client, run_jobs)
    model.script = [AIMessage(content="Done.")]
    run_turns(settings)
    return made


def test_the_lines_around_a_cited_one(client, inv):
    part = log(client, inv, first=302, count=3).json()
    assert (part["path"], part["total"], part["first"]) == (F, 307, 302)
    assert part["size"] == len(LOG)
    assert [x["level"] for x in part["lines"]] == ["I", "E", "E"]
    assert "HTTP 401 token expired 0xdeadbeef" in part["lines"][1]["text"]
    assert (part["starts"], part["ends"]) == ("12-10 08:02:11.402", "12-10 10:15:02.100")
    assert log(client, inv, first=9999).json()["lines"] == []


def test_find_in_the_log(client, inv):
    found = log(client, inv, "find", text="http 401").json()
    assert found == {"lines": [303, 307], "skipped": 0, "total": 2, "more": False}
    assert log(client, inv, "find", text="").status_code == 422


@pytest.mark.parametrize(
    ("at", "line"),
    [("10:14:02", 303), ("10:14:03.101", 305), ("12-10 09:00", 3), ("2026-12-10 09:00:10", 13)],
)
def test_jump_to_a_time(client, inv, at, line):
    assert log(client, inv, "time", at=at).json() == {"line": line}


def test_a_time_the_log_does_not_have(client, inv):
    late = log(client, inv, "time", at="11:00")
    assert late.status_code == 422 and "12-10 08:02:11.402 to" in late.json()["detail"]
    assert "Can't read the time" in log(client, inv, "time", at="noon").json()["detail"]
    assert "times of day" in log(client, inv, "time", at="12.5").json()["detail"]


def test_a_time_means_the_day_and_the_boot_the_reader_is_at(
    client,
    run_jobs,
    project,
    model,
    settings,
):
    days = b"".join(
        b"2026-12-%02dT%02d:00:00 INFO gateway: tick\n" % (d, h)
        for d in (10, 11)
        for h in range(24)
    )
    inv = start(client, run_jobs, data=days)
    model.script = [AIMessage(content="Done.")]
    run_turns(settings)
    assert log(client, inv, "time", at="09:00", near=5).json() == {"line": 10}
    assert log(client, inv, "time", at="09:00", near=30).json() == {"line": 34}
    assert log(client, inv, "time", at="12-11 09:00", near=5).json() == {"line": 34}

    boot = b"[    0.000000] Booting Linux\n[   12.500000] usb\n[   30.000000] end\n"
    inv = start(client, run_jobs, data=boot * 2, name="tcu_main.log")
    model.script = [AIMessage(content="Done.")]
    run_turns(settings)
    assert log(client, inv, "time", at="12.5", near=1).json() == {"line": 2}
    assert log(client, inv, "time", at="12.5s", near=4).json() == {"line": 5}
    assert "seconds since boot" in log(client, inv, "time", at="09:00").json()["detail"]


def test_without_the_index_lines_still_open(client, inv, settings):
    (settings.data_dir / "investigations" / inv["id"] / ".lumina" / "logs.sqlite").unlink()
    part = log(client, inv, first=303, count=1).json()
    assert "HTTP 401" in part["lines"][0]["text"] and part["starts"] == ""
    assert log(client, inv, "find", text="HTTP 401").json()["total"] == 2
    assert "Type a line number" in log(client, inv, "time", at="10:14").json()["detail"]


def test_the_ticket_opens_too_and_nothing_outside(client, inv):
    ticket = log(client, inv, path="/inputs/ticket.md").json()
    assert ticket["total"] > 1 and ticket["lines"][0]["text"].startswith("#")
    for path in ("/../../x", "/.lumina/logs.sqlite", "/inputs", "/inputs/none.log"):
        assert log(client, inv, path=path).status_code == 404


def test_a_file_that_is_not_text(client, run_jobs, project):
    inv = start(client, run_jobs, data=b"DLT\x01" + b"\x00\x02" * 200)
    r = log(client, inv)
    assert r.status_code == 422 and "isn't text" in r.json()["detail"]


def test_deleted_log_files(client, inv):
    client.delete(f"/api/v1/investigations/{inv['id']}?mode=files", headers=USER)
    gone = log(client, inv, first=303)
    assert gone.status_code == 404
    assert "deleted on" in gone.json()["detail"] and "keeps a copy" in gone.json()["detail"]
    assert log(client, inv, path="/inputs/ticket.md").status_code == 200


def test_a_file_that_was_added_later_opens_once_its_turn_has_started(
    client, project, model, run_jobs, settings
):
    inv = start(client, run_jobs)
    model.script = [AIMessage(content="Done.")] * 2
    run_turns(settings)
    up = upload(client, "good_run.log", b"12-11 09:00:00.000  1  2 I UPLINK  : renewed\nlast\n")
    run_jobs()
    sent = client.post(
        f"/api/v1/investigations/{inv['id']}/messages",
        json={"text": "A good run", "files": [{"source": "upload", "id": up["id"], "member": ""}]},
        headers=USER,
    )
    assert sent.status_code == 201, sent.text
    added = "/inputs/uploads/good_run.log"
    early = log(client, inv, path=added)
    assert early.status_code == 404 and "the agent hasn't got it yet" in early.json()["detail"]
    assert log(client, inv, path="/inputs/uploads/other.log").json()["detail"] == "No such file."
    run_turns(settings)
    got = log(client, inv, path=added).json()
    assert got["total"] == 2 and got["starts"] == "12-11 09:00:00.000"
    assert log(client, inv, "time", path=added, at="09:00").json() == {"line": 1}
    assert log(client, inv).json()["starts"]  # the first file is still known too
