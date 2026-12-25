"""Files added to an investigation that exists already: with a message, or with the answer to the
agent's question. What the agent hears of them, what happens when their turn is cancelled or fails,
and the list of what is missing."""

import io
import json
import zipfile
from pathlib import Path

import pytest
from agent_helpers import LOG, call, connect, events, last_tool_message, run_turns, start, upload
from conftest import USER
from langchain_core.messages import AIMessage
from sqlalchemy import select, update
from test_fta_only import LOG_TOOLS, start_without_logs
from test_reports import fill_and_submit, sections

from lumina.db import get_sessionmaker
from lumina.errors import Conflict
from lumina.files import archives
from lumina.harness import turns
from lumina.models import Investigation, InvestigationFile, Project, ProjectStatus, Report, Turn
from lumina.services import added_files, code_questions, investigations

API = "/api/v1/investigations"
GOOD_RUN = b"12-11 09:00:00.000  1234  1250 I UPLINK  : token renewed\n" * 3
GAP = "A log of a drive where the upload keeps going."


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def get(client, inv) -> dict:
    return client.get(f"{API}/{inv['id']}").json()


def pick(client, run_jobs, name: str, data: bytes, member: str = "", **extra) -> dict:
    up = upload(client, name, data)
    run_jobs()
    return {"source": "upload", "id": up["id"], "member": member, **extra}


def say(client, inv, text: str = "", files: list | tuple = (), user: str = "Bench tester"):
    return client.post(
        f"{API}/{inv['id']}/messages",
        json={"text": text, "files": list(files)},
        headers={"X-Lumina-User": user},
    )


def answer(client, inv, files: list, **body):
    q = get(client, inv)["question"]["id"]
    return client.post(
        f"{API}/{inv['id']}/questions/{q}/answer",
        json={"files": files, **body},
        headers={"X-Lumina-User": "Bench tester"},
    )


def retry(client, inv):
    r = client.post(f"{API}/{inv['id']}/retry", json={}, headers=USER)
    assert r.status_code == 201, r.text
    return r.json()


def heard(model) -> str:
    """The last message the agent got from a person or from LUMINA."""
    return next(str(m.content) for m in reversed(model.seen[-1]) if m.type == "human")


def root(settings, inv) -> Path:
    return investigations.workspace(settings, inv["id"])


def status_texts(client, inv) -> list[str]:
    return [e["data"].get("text", "") for e in events(client, inv["id"]) if e["kind"] == "status"]


@pytest.fixture
def begun(client, project, model, run_jobs, settings) -> dict:
    """An investigation whose first turn is over."""
    inv = start(client, run_jobs)
    model.script = [AIMessage(content="First reply.")]
    run_turns(settings)
    return inv


# -- with a message --------------------------------------------------------------------------
def test_files_come_with_a_message(client, begun, model, run_jobs, settings):
    old = (root(settings, begun) / "inputs" / "uploads" / "tcu_main.log").stat()
    new = pick(client, run_jobs, "good-run.log", GOOD_RUN)
    r = say(client, begun, "Here is a good run.", [new])
    assert r.status_code == 201 and r.json()["number"] == 2, r.text

    # The page shows it at once; the agent's folder changes with its turn.
    got = get(client, begun)
    added = got["files"][1]
    assert added["input_path"] == "uploads/good-run.log" and added["waiting"]
    assert (added["added_by"], added["turn_number"], added["gap"]) == ("Bench tester", 2, None)
    assert got["files"][0]["added_by"] is None and got["files"][0]["turn_number"] is None
    assert got["input_bytes"] == len(LOG) + len(GOOD_RUN)
    assert not (root(settings, begun) / "inputs" / "uploads" / "good-run.log").exists()
    said = [e["data"] for e in events(client, begun["id"]) if e["kind"] == "message"][-1]
    assert said["files"] == [{"path": "/inputs/uploads/good-run.log", "size": len(GOOD_RUN)}]

    model.script = [
        AIMessage(content="", tool_calls=[call("log_search", {"pattern": "token renewed"})]),
        lambda messages: AIMessage(content=last_tool_message(messages)),
    ]
    run_turns(settings)
    text = heard(model)
    assert text.startswith("Bench tester wrote:\n\nHere is a good run.")
    assert "A new file in this investigation" in text and "Added by Bench tester:" in text
    assert "- /inputs/uploads/good-run.log · 3 lines · logcat" in text
    assert "didn't see the new files" in text
    assert "submit the next version" not in text  # there is no report to update yet
    reply = [e["data"]["text"] for e in events(client, begun["id"]) if e["kind"] == "message"][-1]
    assert "/inputs/uploads/good-run.log" in reply and "3: " in reply

    # Only the new file was read, and the old one is untouched.
    said = status_texts(client, begun)
    assert any("Indexed 3 lines in 1 new file (" in t and "The 1 file from" in t for t in said)
    now = (root(settings, begun) / "inputs" / "uploads" / "tcu_main.log").stat()
    assert (now.st_ino, now.st_mtime) == (old.st_ino, old.st_mtime)
    manifest = json.loads((root(settings, begun) / "inputs" / "manifest.json").read_text())
    assert [m["path"] for m in manifest] == ["uploads/tcu_main.log", "uploads/good-run.log"]
    assert not get(client, begun)["files"][1]["waiting"]
    placed = [e["data"] for e in events(client, begun["id"]) if e["kind"] == "files_added"]
    assert len(placed) == 1 and placed[0]["count"] == 1

    # The next message is only itself.
    say(client, begun, "And now?")
    model.script = [AIMessage(content="Nothing new.")]
    run_turns(settings)
    assert heard(model) == "Bench tester wrote:\n\nAnd now?"


def test_files_need_no_words_but_a_message_needs_something(
    client, begun, model, run_jobs, settings
):
    assert say(client, begun, "  ").status_code == 422
    new = pick(client, run_jobs, "good-run.log", GOOD_RUN)
    assert say(client, begun, "", [new]).status_code == 201
    model.script = [AIMessage(content="Thanks.")]
    run_turns(settings)
    assert heard(model).startswith("Bench tester added files, without a message.\n\n[LUMINA]")


def test_a_running_turn_keeps_its_files(client, project, model, run_jobs, settings):
    """People add files while the agent works: this turn doesn't see them, the next one does. Its
    report lists only what it had."""
    inv = start(client, run_jobs)
    new = pick(client, run_jobs, "good-run.log", GOOD_RUN)

    def add_now(messages):
        assert say(client, inv, "One more.", [new]).status_code == 201
        return AIMessage(content="", tool_calls=[call("log_inventory")])

    seen: list[str] = []

    first, *rest = fill_and_submit(sections())

    def look(messages):
        seen.append(last_tool_message(messages))
        return first

    model.script = [add_now, look, *rest, AIMessage(content="Looked at it.")]
    assert run_turns(settings) == 2
    assert "good-run.log" not in seen[0]
    with get_sessionmaker()() as db:
        report = db.scalar(select(Report))
        page = (root(settings, inv) / report.html_path).read_text()
    assert report.turn_number == 1
    assert "tcu_main.log" in page and "good-run.log" not in page
    assert "good-run.log" in heard(model) and "submit the next version" in heard(model)


def test_archives_and_names(client, begun, model, run_jobs, settings):
    """Members keep their folder; a name that is taken gets another one; a second pick of the same
    archive goes next to the first."""
    up = pick(
        client,
        run_jobs,
        "more.zip",
        _zip({"a/one.log": GOOD_RUN, "a/two.log": GOOD_RUN * 2, "b.txt": b"note\n"}),
    )
    one = {**up, "member": "a/one.log"}
    same_name = pick(client, run_jobs, "tcu_main.log", GOOD_RUN * 5)
    assert say(client, begun, "Two more.", [one, one, same_name]).status_code == 201
    assert say(client, begun, "And this.", [{**up, "member": "a/two.log"}]).status_code == 201
    paths = [f["input_path"] for f in get(client, begun)["files"]]
    assert paths[:2] == ["uploads/tcu_main.log", "uploads/more.zip/a/one.log"]
    assert paths[3] == "uploads/more.zip/a/two.log"
    assert paths[2].startswith("uploads/tcu_main") and len(set(paths)) == 4
    model.script = [AIMessage(content="One."), AIMessage(content="Two.")]
    run_turns(settings)
    for path in paths:
        assert (root(settings, begun) / "inputs" / path).is_file()
    assert "two.log" in heard(model) and "one.log" not in heard(model)
    assert not (root(settings, begun) / added_files.STAGING).exists()

    again = say(client, begun, "Once more.", [one])
    assert again.status_code == 422
    assert (
        "a/one.log is already in this investigation, as /inputs/uploads/more.zip/a/one.log"
        in (again.json()["detail"])
    )


def test_what_is_refused(client, begun, run_jobs, settings, db):
    new = pick(client, run_jobs, "good-run.log", GOOD_RUN)
    settings.max_investigation_bytes = len(LOG) + 10
    r = say(client, begun, "x", [new])
    assert r.status_code == 422 and "It has" in r.json()["detail"]
    settings.max_investigation_bytes = 5 * 1024**3
    unknown = {"source": "upload", "id": begun["id"]}
    assert say(client, begun, "x", [unknown]).status_code in (404, 422)
    assert len(get(client, begun)["files"]) == 1 and len(get(client, begun)["turns"]) == 1

    db.execute(update(Project).values(status=ProjectStatus.locked))
    db.commit()
    assert say(client, begun, "x", [new]).status_code == 409
    db.execute(update(Project).values(status=ProjectStatus.active))
    db.commit()

    r = client.delete(f"{API}/{begun['id']}?mode=files", headers=USER)
    assert r.status_code == 200, r.text
    r = say(client, begun, "x", [new])
    assert r.status_code == 409 and "deleted" in r.json()["detail"]


def test_attachments_of_the_ticket(client, project, admin_headers, model, run_jobs, settings):
    connect(client, admin_headers, project)
    ticket = client.post(
        "/api/v1/projects/SUZ/tickets/fetch", json={"ref": "SUZ-4821"}, headers=USER
    ).json()
    inv = start(client, run_jobs, ticket_id=ticket["id"])
    model.script = [AIMessage(content="First reply.")]
    run_turns(settings)
    att = next(a for a in ticket["attachments"] if a["filename"].endswith((".log", ".txt")))
    client.post(
        f"/api/v1/tickets/{ticket['id']}/downloads",
        json={"attachment_ids": [att["id"]]},
        headers=USER,
    )
    run_jobs()
    r = say(client, inv, "From the ticket.", [{"source": "attachment", "id": att["id"]}])
    assert r.status_code == 201, r.text
    added = get(client, inv)["files"][1]
    assert added["input_path"] == f"ticket/{att['filename']}" and added["source_id"] == att["id"]
    model.script = [AIMessage(content="Seen.")]
    run_turns(settings)
    assert f"/inputs/ticket/{att['filename']}" in heard(model)


# -- cancelled, failed, cut off -----------------------------------------------------------------
def test_a_cancelled_message_is_not_lost(client, begun, model, run_jobs, settings):
    new = pick(client, run_jobs, "good-run.log", GOOD_RUN)
    say(client, begun, "Compare it with this run.", [new], user="Test User")
    assert client.post(f"{API}/{begun['id']}/cancel", headers=USER).status_code == 200
    assert get(client, begun)["files"][1]["waiting"]

    # Try again: the agent gets what they wrote, and the file.
    assert retry(client, begun)["kind"] == "retry"
    model.script = [AIMessage(content="Compared.")]
    run_turns(settings)
    text = heard(model)
    assert "Test User wrote:\n\nCompare it with this run." in text and "good-run.log" in text
    assert not get(client, begun)["files"][1]["waiting"]


def test_a_new_message_brings_the_files_of_a_cancelled_one(
    client, begun, model, run_jobs, settings
):
    new = pick(client, run_jobs, "good-run.log", GOOD_RUN)
    say(client, begun, "Compare it with this run.", [new], user="Test User")
    client.post(f"{API}/{begun['id']}/cancel", headers=USER)
    say(client, begun, "Something else.")
    model.script = [AIMessage(content="Done.")]
    run_turns(settings)
    text = heard(model)
    assert "Something else." in text and "Compare it" not in text and "good-run.log" in text


def test_a_damaged_archive_is_taken_out_again(
    client, begun, model, run_jobs, settings, monkeypatch
):
    good = pick(client, run_jobs, "good-run.log", GOOD_RUN)
    bad = pick(client, run_jobs, "bad.zip", _zip({"x.log": GOOD_RUN * 9}), member="x.log")
    say(client, begun, "Both.", [good, bad])

    def broken(*args, **kwargs):
        raise archives.ArchiveError("the archive is damaged")

    monkeypatch.setattr(archives, "extract_members", broken)
    model.seen.clear()
    run_turns(settings)
    got = get(client, begun)
    assert got["status"] == "failed" and model.seen == []
    assert (
        "bad.zip can't be added: the archive is damaged. It was taken out" in (got["status_detail"])
    )
    assert [f["input_path"] for f in got["files"]] == [
        "uploads/tcu_main.log",
        "uploads/good-run.log",
    ]
    assert got["input_bytes"] == len(LOG) + len(GOOD_RUN)
    monkeypatch.undo()

    # The rest of the message is still wanted.
    monkeypatch.setattr("lumina.harness.runner.model_factory", lambda m, cfg, key: model())
    monkeypatch.setattr("lumina.harness.runner.remind_report", False)
    retry(client, begun)
    model.script = [AIMessage(content="Fine.")]
    run_turns(settings)
    assert "Both." in heard(model) and "good-run.log" in heard(model)
    assert "bad.zip" not in heard(model)


def test_a_full_disk_leaves_the_files_for_the_next_try(
    client, begun, model, run_jobs, settings, monkeypatch
):
    say(client, begun, "x", [pick(client, run_jobs, "good-run.log", GOOD_RUN)])
    real = archives.link_or_copy

    def full(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(archives, "link_or_copy", full)
    run_turns(settings)
    got = get(client, begun)
    assert got["status"] == "failed" and "disk is full" in got["status_detail"]
    assert got["files"][1]["waiting"]
    monkeypatch.setattr(archives, "link_or_copy", real)
    retry(client, begun)
    model.script = [AIMessage(content="Fine.")]
    run_turns(settings)
    assert "good-run.log" in heard(model)


def test_a_cancel_while_the_files_are_unpacked(
    client, begun, model, run_jobs, settings, monkeypatch
):
    say(client, begun, "x", [pick(client, run_jobs, "good-run.log", GOOD_RUN)])
    real = archives.link_or_copy

    def and_cancel(*args, **kwargs):
        real(*args, **kwargs)
        with get_sessionmaker()() as s:
            s.execute(update(Turn).values(cancel_requested_by="Test User"))
            s.commit()

    monkeypatch.setattr(archives, "link_or_copy", and_cancel)
    model.seen.clear()
    run_turns(settings)
    got = get(client, begun)
    assert got["status"] == "cancelled" and model.seen == [] and got["files"][1]["waiting"]
    assert not (root(settings, begun) / "inputs" / "uploads" / "good-run.log").exists()
    assert not (root(settings, begun) / added_files.STAGING).exists()


def test_a_failed_model_call_goes_on_without_telling_twice(
    client, begun, model, run_jobs, settings
):
    say(client, begun, "Look.", [pick(client, run_jobs, "good-run.log", GOOD_RUN)])
    model.script = [RuntimeError("proxy said 503")]
    run_turns(settings)
    assert not get(client, begun)["files"][1]["waiting"]
    retry(client, begun)
    model.script = [AIMessage(content="Fine.")]
    run_turns(settings)
    told = [m for m in model.seen[-1] if m.type == "human" and "good-run.log" in str(m.content)]
    assert len(told) == 1


def test_a_start_that_never_reached_the_agent(
    client, project, model, run_jobs, settings, monkeypatch
):
    """The first turn failed before the agent began. Whatever comes next begins with the ticket."""
    from lumina.harness import runner

    inv = start(client, run_jobs)
    real = runner._index_logs

    def full(*args):
        raise runner.DiskFull

    monkeypatch.setattr(runner, "_index_logs", full)
    run_turns(settings)
    assert get(client, inv)["status"] == "failed"
    monkeypatch.setattr(runner, "_index_logs", real)
    say(client, inv, "Try with this.", [pick(client, run_jobs, "good-run.log", GOOD_RUN)])
    model.script = [AIMessage(content="Fine.")]
    run_turns(settings)
    first, second = (str(m.content) for m in model.seen[-1] if m.type == "human")
    assert first.startswith("Start the investigation.") and "Upload stops after" in first
    assert "Try with this." in second and "good-run.log" in second


# -- with an answer ----------------------------------------------------------------------------
QUESTION = {
    "text": "Is there a log of a good run?",
    "why": "It shows what is normal.",
    "options": [],
    "assumption": "No.",
}


@pytest.fixture
def asked(client, project, model, run_jobs, settings) -> dict:
    inv = start(client, run_jobs)
    model.script = [AIMessage(content="", tool_calls=[call("ask_user", {"questions": [QUESTION]})])]
    run_turns(settings)
    assert get(client, inv)["status"] == "waiting"
    return inv


def test_a_file_is_the_answer(client, asked, model, run_jobs, settings):
    assert answer(client, asked, []).status_code == 422
    new = pick(client, run_jobs, "good-run.log", GOOD_RUN)
    r = answer(client, asked, [new])
    assert r.status_code == 200, r.text
    model.script = [lambda messages: AIMessage(content=last_tool_message(messages))]
    run_turns(settings)
    evts = events(client, asked["id"])
    reply = [e["data"]["text"] for e in evts if e["kind"] == "message"][-1]
    assert "\nBench tester answered and added files:\n" in reply
    assert "look in the new files" in reply and "/inputs/uploads/good-run.log · 3 lines" in reply
    said = next(e["data"] for e in evts if e["kind"] == "answer")
    assert said["files"] == [{"path": "/inputs/uploads/good-run.log", "size": len(GOOD_RUN)}]
    got = get(client, asked)
    assert got["status"] == "completed" and len(got["turns"]) == 1
    assert got["files"][1]["turn_number"] == 1 and not got["files"][1]["waiting"]
    assert [e["kind"] for e in evts].count("tool_call") == 1


def test_a_skip_takes_no_files(client, asked, run_jobs):
    new = pick(client, run_jobs, "good-run.log", GOOD_RUN)
    assert answer(client, asked, [new], skipped=True).status_code == 200
    assert len(get(client, asked)["files"]) == 1


def test_an_answer_the_agent_never_read_is_given_on_try_again(
    client, asked, model, run_jobs, settings
):
    new = pick(client, run_jobs, "good-run.log", GOOD_RUN)
    assert answer(client, asked, [new], answers=[{"text": "Yes, from Friday."}]).status_code == 200
    client.post(f"{API}/{asked['id']}/cancel", headers=USER)
    retry(client, asked)
    model.script = [lambda messages: AIMessage(content=last_tool_message(messages))]
    run_turns(settings)
    got = get(client, asked)
    assert got["status"] == "completed" and got["question"] is None
    reply = [e["data"]["text"] for e in events(client, asked["id"]) if e["kind"] == "message"][-1]
    assert "Yes, from Friday." in reply and "good-run.log" in reply


# -- a fault tree without logs -------------------------------------------------------------------
def test_an_fta_without_logs_gets_its_first_ones(client, project, model, run_jobs, settings):
    inv = start_without_logs(client, run_jobs)
    model.script = [AIMessage(content="Nothing yet.")]
    run_turns(settings)
    assert not set(model.tool_names) & LOG_TOOLS
    say(client, inv, "Now I have a log.", [pick(client, run_jobs, "tcu_main.log", LOG)])

    model.script = [AIMessage(content="Looking.")]
    run_turns(settings)
    assert set(model.tool_names) >= LOG_TOOLS
    system = str(model.seen[-1][0].content)
    assert "# There are no logs" not in system and "log_inventory" in system
    assert "had no log files until now" in heard(model)
    got = get(client, inv)
    assert got["start"]["file_count"] == 0 and len(got["files"]) == 1


def test_files_in_place(client, project, model, run_jobs, settings, db):
    inv = start_without_logs(client, run_jobs)
    model.script = [AIMessage(content="Nothing yet.")]
    run_turns(settings)
    say(client, inv, "Now I have a log.", [pick(client, run_jobs, "tcu_main.log", LOG)])
    row = db.get(Investigation, inv["id"])
    assert row.files and not added_files.in_place(settings, row)
    with pytest.raises(Conflict, match="next turn has begun"):
        code_questions._with_logs(db, settings, row.project, row.id)
    assert not added_files.has_logs(db, row.id, 1) and added_files.has_logs(db, row.id, 2)
    model.script = [AIMessage(content="Looking.")]
    run_turns(settings)
    assert added_files.in_place(settings, row)
    assert code_questions._with_logs(db, settings, row.project, row.id) is row


# -- what is missing -------------------------------------------------------------------------------
def test_the_list_of_what_is_missing(client, project, model, run_jobs, settings):
    inv = start(client, run_jobs)
    assert get(client, inv)["missing"] == []
    gaps = [
        {"missing": GAP, "would_decide": "Whether the token is renewed there."},
        {"missing": "The server's log.", "would_decide": "Who closed the connection."},
    ]
    model.script = fill_and_submit({**sections(), "gaps": gaps})
    run_turns(settings)
    got = get(client, inv)
    assert [(m["missing"], m["would_decide"], m["files"]) for m in got["missing"]] == [
        (GAP, "Whether the token is renewed there.", []),
        ("The server's log.", "Who closed the connection.", []),
    ]
    new = pick(client, run_jobs, "good-run.log", GOOD_RUN, gap=GAP)
    say(client, inv, "", [new])
    got = get(client, inv)
    assert got["missing"][0]["files"] == ["uploads/good-run.log"] and got["files"][1]["gap"] == GAP
    model.script = [AIMessage(content="Compared.")]
    run_turns(settings)
    assert f'Added by Bench tester for this gap of the report: "{GAP}":' in heard(model)
    assert "gaps among them" in heard(model)
    # The agent took the item out: it isn't missing any more.
    say(client, inv, "Update the report.")
    model.script = fill_and_submit({"gaps": gaps[1:]})
    run_turns(settings)
    assert [m["missing"] for m in get(client, inv)["missing"]] == ["The server's log."]


def test_a_test_run_copies_only_files_that_are_there(
    client, begun, admin_headers, run_jobs, settings, db
):
    say(client, begun, "x", [pick(client, run_jobs, "good-run.log", GOOD_RUN)])
    r = client.post(
        "/api/v1/agent-setup/SUZ/test-runs",
        json={"investigation_id": begun["id"], "source": "draft"},
        headers=admin_headers,
    )
    assert r.status_code == 201, r.text
    copy = db.scalar(select(Investigation).where(Investigation.test_run.is_(True)))
    rows = db.scalars(
        select(InvestigationFile).where(InvestigationFile.investigation_id == copy.id)
    ).all()
    assert [f.input_path for f in rows] == ["uploads/tcu_main.log"]
    assert copy.input_bytes == len(LOG)


def test_turns_wait_for_each_other(client, begun, run_jobs, db):
    say(client, begun, "x", [pick(client, run_jobs, "good-run.log", GOOD_RUN)])
    with get_sessionmaker()() as s:
        turn_id = turns.claim(s, "w1")
    assert db.get(Turn, turn_id).number == 2
