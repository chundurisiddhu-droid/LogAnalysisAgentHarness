"""The skill builder with the demo model, and with one that answers from a script: from the code
graph to an approved skill."""

import io
import re
import uuid
from types import SimpleNamespace

import pytest
import skill_data
from agent_helpers import LOG, call, run_turns, upload_graph
from alembic import command
from conftest import USER
from langchain_core.messages import AIMessage, ToolMessage
from sqlalchemy import select

from lumina import jobs, migrate
from lumina.agentsetup import service as setup
from lumina.db import get_engine, get_sessionmaker
from lumina.graphs.query import GraphIndex
from lumina.harness import skill_builder
from lumina.models import Investigation, SkillChat, SkillUsage
from lumina.services import investigations, projects, skill_chats

API = "/api/v1"
BEN = {"X-Lumina-User": "Ben"}


@pytest.fixture
def camera(client, admin_headers, run_jobs) -> dict:
    """A project with a code graph and the demo model."""
    m = client.post(
        f"{API}/admin/models",
        json={"name": "Demo", "deployment": "demo", "provider": "demo", "context_window": 200_000},
        headers=admin_headers,
    )
    assert m.status_code == 201, m.text
    p = client.post(
        f"{API}/admin/projects",
        json={
            "key": "CAM",
            "name": "Camera",
            "tracker_type": "jira",
            "default_model_id": m.json()["id"],
        },
        headers=admin_headers,
    )
    assert p.status_code == 201, p.text
    upload_graph(client, run_jobs, admin_headers, skill_data.graph_bytes(), key="CAM")
    return p.json()


ASK = "Create the detection skill"


def upload(client, name: str, data: bytes, key="CAM", headers=USER) -> str:
    r = client.post(
        f"{API}/projects/{key}/documents?filename={name}", content=data, headers=headers
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


class Chat:
    """A chat, as the web app uses it."""

    def __init__(self, client, run_jobs, headers=USER, text=ASK, key="CAM", **body) -> None:
        self.client, self.run_jobs, self.headers, self.key = client, run_jobs, headers, key
        body = {"text": text, **body}
        r = client.post(f"{API}/projects/{key}/skill-chats", json=body, headers=headers)
        assert r.status_code == 201, r.text
        self.url = f"{API}/projects/{key}/skill-chats/{r.json()['id']}"
        self.id = r.json()["id"]
        run_jobs()

    def page(self) -> dict:
        r = self.client.get(self.url, headers=self.headers)
        assert r.status_code == 200, r.text
        return r.json()

    def do(self, what: str, status: int = 200, **body) -> dict:
        r = self.client.post(f"{self.url}/{what}", json=body, headers=self.headers)
        assert r.status_code == status, r.text
        self.run_jobs()
        return self.page() if status == 200 else r.json()

    def say(self, text: str) -> dict:
        return self.do("messages", text=text)

    def add(self, *files: tuple[str, bytes], text: str = "") -> dict:
        ids = [upload(self.client, n, d, self.key, self.headers) for n, d in files]
        return self.do("messages", text=text, documents=ids)

    def answer(self, *picks: str | None) -> dict:
        item = [i for i in self.page()["items"] if i["kind"] == "ask"][-1]
        return self.do("messages", answers={"item": item["id"], "picks": list(picks)})


def said(page: dict) -> list[str]:
    return [i["data"].get("text", "") for i in page["items"] if i["kind"] in ("say", "error")]


def lines(skill: dict) -> dict[str, list[str]]:
    return {s["title"]: [x["text"] for x in s["lines"]] for s in skill["sections"]}


SWAD = ("Camera_SWAD.docx", skill_data.swad_bytes())


def built(client, run_jobs, **more) -> Chat:
    """A chat with the skill for Detection."""
    chat = Chat(client, run_jobs, documents=[upload(client, *SWAD)], **more)
    page = chat.page()
    assert page["skill_name"] == "detection", said(page)
    return chat


def admin(client, headers, what="", method="get", key="CAM", name="detection", status=200, **body):
    url = f"{API}/projects/{key}/skills/{name}{what}"
    r = client.request(method, url, json=body or None, headers=headers)
    assert r.status_code == status, r.text
    return r.json() if r.content else None


def approve(client, headers, number=1, on=True):
    return admin(client, headers, "/approve", "post", number=number, on=on)


def live(db, key="CAM") -> dict[str, str]:
    db.rollback()
    project = projects.get_live_project_by_key(db, key)
    cfg = setup.find_config(db, project.id)
    return setup.live_files(db, cfg) if cfg else {}


# -- the chat ------------------------------------------------------------------------------
def project_page(client, key="CAM") -> dict:
    r = client.get(f"{API}/projects/{key}/skill-builder", headers=USER)
    assert r.status_code == 200, r.text
    return r.json()


def test_the_start_page_shows_the_components_without_a_model(client, run_jobs, camera):
    page = project_page(client)
    assert [c["name"] for c in page["components"]] == [
        "Detect", "Framebuf", "Isp", "Sensor", "Timesync", "Track",
    ]  # fmt: skip
    detect = page["components"][0]
    assert (detect["folders"], detect["tags"]) == (["perception/detect/"], ["DETECT", "NPU"])
    assert (page["model"]["name"], page["documents"], page["why_not"]) == ("Demo", [], "")

    # The document gives the component its name and its chapter.
    built(client, run_jobs)
    page = project_page(client)
    by_name = {c["name"]: c for c in page["components"]}
    assert (by_name["Detection"]["also"], by_name["Detection"]["skill"]) == (
        ["Detect"],
        "detection",
    )
    assert by_name["Detection"]["chapters"] == [{"ref": "doc:D1/3.4", "label": "SWAD 3.4"}]
    assert by_name["Timesync"]["skill"] == ""
    assert "Detect" not in by_name


def test_one_message_builds_the_skill_with_several_files(client, run_jobs, camera):
    more = skill_data.swad_bytes()
    files = [upload(client, *SWAD), upload(client, "Limits.docx", more)]
    page = Chat(client, run_jobs, documents=files).page()
    asked = page["items"][0]["data"]
    assert [f["name"] for f in asked["files"]] == ["Camera_SWAD.docx", "Limits.docx"]
    steps = next(i for i in page["items"] if i["kind"] == "steps")["data"]
    read = [(x["text"], x["detail"]) for x in steps["steps"][:2]]
    assert read == [
        ("Reads Camera_SWAD.docx", "10 chapters, 1 picture"),
        ("Reads Limits.docx", "10 chapters, 1 picture"),
    ]
    assert steps["done"] is True
    assert (page["skill_name"], page["component"]) == ("detection", "Detection")
    assert [d["label"] for d in page["documents"]] == ["SWAD", "Limits"]
    questions = page["items"][-1]["data"]["questions"]
    assert [q["several"] for q in questions] == [True, False]


def test_more_files_later(client, run_jobs, camera):
    chat = Chat(client, run_jobs)
    assert "Limits" not in lines(chat.page()["skill"])  # the code says none
    page = chat.add(SWAD)
    asked = [i for i in page["items"] if i["kind"] == "user"][-1]
    assert asked["data"]["text"] == "Use this file too."
    assert "Processing one image takes at most 33 ms." in lines(page["skill"])["Limits"]
    page = chat.add(("a.docx", SWAD[1]), ("b.docx", SWAD[1]))
    asked = [i for i in page["items"] if i["kind"] == "user"][-1]
    assert asked["data"]["text"] == "Use these files too."


def test_one_line_of_the_skill_is_changed(client, run_jobs, camera):
    chat = built(client, run_jobs)
    line = "Processing one image takes at most 33 ms."
    page = chat.do("messages", text="It takes at most 40 ms since May.", about=line)
    assert page["items"][-3]["data"]["about"] == line
    fresh = [x["text"] for s in page["skill"]["sections"] for x in s["lines"] if x["fresh"]]
    assert fresh == ["It takes at most 40 ms since May."]


def test_every_line_has_its_source(client, run_jobs, camera):
    page = built(client, run_jobs).page()
    skill = page["skill"]
    text = lines(skill)
    assert "`NPU: infer timeout after <value> ms` is an error." in text["What to check"]
    assert text["Harmless at a normal start"] == ["Not known yet."]
    found = {x["text"]: x["sources"] for s in skill["sections"] for x in s["lines"]}
    timeout = found["`NPU: infer timeout after <value> ms` is an error."][0]
    assert (timeout["kind"], timeout["label"]) == ("code", "infer_engine.cpp:173")
    limit = found["Processing one image takes at most 33 ms."][0]
    assert (limit["kind"], limit["label"]) == ("doc", "SWAD 3.4.1")
    assert limit["text"] == "Processing one image takes at most 33 ms."
    # The agent gets the skill without the sources.
    assert skill["text"].startswith("---\nname: detection\n")
    assert "SWAD 3.4" not in skill["text"]
    assert skill["status"] == "draft"
    assert page["skill_status"] == "draft"

    # The picture of the SWAD can be shown.
    doc = page["documents"][0]
    r = client.get(f"{API}/projects/CAM/documents/{doc['id']}/pictures/p1")
    assert (r.status_code, r.headers["content-type"]) == (200, "image/png")
    assert client.get(f"{API}/projects/CAM/documents/{doc['id']}/pictures/p2").status_code == 404


def test_answers_and_changes_mark_what_is_new(client, run_jobs, camera):
    chat = built(client, run_jobs)
    page = chat.answer("`DETECT: model warmup slow`", None)
    harmless = page["skill"]["sections"][-1]["lines"][0]
    assert harmless["text"] == "`DETECT: model warmup slow`, at a normal start."
    assert (harmless["fresh"], harmless["sources"][0]["label"]) == (True, "Test User")
    assert page["items"][-3]["data"]["answers"][0]["answer"] == "`DETECT: model warmup slow`"
    page = chat.say("After a restart, look at Frame buffer first.")
    marked = [x["text"] for s in page["skill"]["sections"] for x in s["lines"] if x["fresh"]]
    assert marked == ["After a restart, look at Frame buffer first."]
    assert page["skill"]["number"] == 1  # nobody has approved it: still the first version


def test_nobody_knows_the_answers(client, run_jobs, camera):
    chat = built(client, run_jobs)
    calls = chat.page()["usage"]["total"]["calls"]
    page = chat.answer(None, None)
    assert (page["status"], page["items"][-1]["data"]["what"]) == ("idle", "skipped")
    assert page["usage"]["total"]["calls"] == calls  # the model has nothing to do
    assert "Not known yet." in lines(page["skill"])["Harmless at a normal start"]


def test_the_admin_sees_once_what_only_a_person_said(client, admin_headers, run_jobs, camera):
    chat = built(client, run_jobs)
    chat.answer("`DETECT: model warmup slow`")
    chat.do("send")
    look = [(x["kind"], x["names"]) for x in admin(client, admin_headers)["look"]]
    assert look == [("person", ["Test User"])]  # the line, and not its answer once more


def test_text_changed_by_hand_has_the_person_as_its_source(client, run_jobs, camera):
    chat = built(client, run_jobs)
    skill = chat.page()["skill"]
    body = skill["body"].replace("is an error.", "is an error: look at the heat first.")
    r = client.put(
        f"{chat.url}/skill", json={"use_when": skill["use_when"], "text": body}, headers=BEN
    )
    assert r.status_code == 200, r.text
    page = r.json()
    changed = [x for s in page["skill"]["sections"] for x in s["lines"] if x["fresh"]]
    assert [x["text"] for x in changed] == [
        "`NPU: infer timeout after <value> ms` is an error: look at the heat first."
    ]
    assert changed[0]["sources"][0]["label"] == "Ben"
    assert page["items"][-1]["data"]["what"] == "edited"


# -- an admin decides ----------------------------------------------------------------------
def test_an_admin_approves_it_and_the_agent_gets_it(client, admin_headers, run_jobs, camera, db):
    chat = built(client, run_jobs)
    page = chat.do("send", note="It would have helped with CAM-1.")
    assert (page["skill_status"], page["skill"]["note"]) == (
        "waiting",
        "It would have helped with CAM-1.",
    )
    r = client.post(f"{chat.url}/messages", json={"text": "Wait"}, headers=USER)
    assert (r.status_code, "Take it back" in r.json()["detail"]) == (409, True)
    needs = client.get(f"{API}/admin/home", headers=admin_headers).json()["needs"]
    need = next(n for n in needs if n["kind"] == "skill_waiting")
    assert (need["project_key"], need["name"], need["by"]) == ("CAM", "detection", "Test User")

    # Nobody else than an admin of the project sees the check page or decides.
    assert client.get(f"{API}/projects/CAM/skills/detection", headers=USER).status_code == 401
    page = admin(client, admin_headers)
    kinds = [x["kind"] for x in page["look"]]
    assert "no_graph" not in kinds and "no_document" not in kinds
    assert page["sources"] == ["SWAD", "code"]
    assert live(db) == {}

    page = approve(client, admin_headers)
    assert (page["row"]["status"], page["in_use"]) == ("approved", 1)
    assert "infer timeout after <value> ms" in live(db)["skills/detection/SKILL.md"]
    page = chat.page()
    assert (page["skill_status"], page["news"]) == ("approved", True)
    assert client.get(f"{API}/skill-builder/news", headers=USER).json()["news"] == 1
    assert client.get(f"{API}/skill-builder/news", headers=BEN).json()["news"] == 0
    client.post(f"{chat.url}/seen", headers=USER)
    assert client.get(f"{API}/skill-builder/news", headers=USER).json()["news"] == 0
    row = client.get(f"{API}/skill-builder", headers=USER).json()["skills"][0]
    assert (row["name"], row["status"], row["started_by"]) == ("detection", "approved", "Test User")


def test_a_skill_that_is_off_does_not_reach_the_agent(client, admin_headers, run_jobs, camera, db):
    built(client, run_jobs).do("send")
    approve(client, admin_headers, on=False)
    inv = SimpleNamespace(
        agent="rca", test_run=False, project_id=uuid.UUID(camera["id"]), test_config_version_id=None
    )
    got = setup.for_turn(db, inv, True)
    assert got.project_bundle.skills == {}
    assert got.label() == "global: none, project v1 without detection"
    db.rollback()
    rows = client.get(f"{API}/admin/skills", headers=admin_headers).json()["skills"]
    assert [(r["name"], r["status"], r["on"]) for r in rows] == [("detection", "off", False)]
    admin(client, admin_headers, "/on", "put", status=204, on=True)
    got = setup.for_turn(db, inv, True)
    assert list(got.project_bundle.skills) == ["detection"]
    assert got.label() == "global: none, project v1"
    db.rollback()
    admin(client, admin_headers, "/on", "put", name="other", status=404, on=True)


def test_an_admin_rejects_it_with_a_reason(client, admin_headers, run_jobs, camera, db):
    chat = built(client, run_jobs)
    chat.do("send")
    admin(client, admin_headers, "/reject", "post", status=422, number=1, reason=" ")
    admin(client, admin_headers, "/reject", "post", number=1, reason="Add the heat message.")
    page = chat.page()
    assert (page["skill_status"], page["skill"]["reason"]) == ("rejected", "Add the heat message.")
    assert (page["items"][-1]["data"]["what"], page["news"]) == ("rejected", True)
    page = chat.say("When it gets too hot, the log says so in PWR.")
    assert (page["skill"]["number"], page["skill_status"]) == (1, "draft")
    chat.do("send")
    # Someone else can't decide on a version that went back in the meantime.
    chat.do("take-back")
    admin(client, admin_headers, "/approve", "post", status=409, number=1)
    assert live(db) == {}


def test_a_change_is_a_new_version_and_the_old_one_stays_in_use(
    client, admin_headers, run_jobs, camera, db
):
    chat = built(client, run_jobs)
    chat.do("send")
    approve(client, admin_headers)
    first = live(db)["skills/detection/SKILL.md"]
    client.post(f"{chat.url}/send", json={}, headers=USER)
    page = chat.say("It restarts when no image comes for 2 seconds.")
    assert (page["skill"]["number"], page["in_use"]) == (2, 1)
    assert (page["skill_status"], page["change"]) == ("approved", "draft")
    chat.do("send")
    assert live(db)["skills/detection/SKILL.md"] == first
    page = admin(client, admin_headers)
    assert [x["text"] for x in page["look"] if x["kind"] == "person"] == [
        "It restarts when no image comes for 2 seconds."
    ]
    fresh = [x["text"] for s in page["skill"]["sections"] for x in s["lines"] if x["fresh"]]
    assert fresh == ["It restarts when no image comes for 2 seconds."]
    page = approve(client, admin_headers, number=2)
    assert page["in_use"] == 2
    assert "restarts when no image" in live(db)["skills/detection/SKILL.md"]
    page = admin(client, admin_headers, "/use/1", "post")
    assert page["in_use"] == 1
    assert live(db)["skills/detection/SKILL.md"] == first
    # The next change starts from the version in use.
    page = chat.say("Look at the heat.")
    assert page["skill"]["number"] == 3
    assert "restarts when no image" not in page["skill"]["text"]
    # It can be thrown away, and the skill stays.
    r = client.delete(chat.url, headers=USER)
    assert (r.status_code, r.json()["skill"]["number"]) == (200, 1)


def test_other_changes_of_the_setup_go_on_waiting(client, admin_headers, run_jobs, camera, db):
    r = client.put(
        f"{API}/agent-setup/CAM/item",
        json={"kind": "instructions", "text": "Always look at the heat."},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    built(client, run_jobs).do("send")
    approve(client, admin_headers)
    assert list(live(db)) == ["skills/detection/SKILL.md"]
    page = client.get(f"{API}/agent-setup/CAM", headers=admin_headers).json()
    assert {(i["kind"], i["state"]) for i in page["items"]} == {
        ("instructions", "new"),
        ("skill", "live"),
    }


def test_the_admin_changes_what_waits(client, admin_headers, run_jobs, camera, db):
    chat = built(client, run_jobs)
    chat.do("send")
    skill = admin(client, admin_headers)["skill"]
    text = skill["body"] + "\n- Ask the team Power about heat."
    page = admin(
        client, admin_headers, "/text", "put", number=1, use_when=skill["use_when"], text=text
    )
    assert page["skill"]["status"] == "waiting"
    approve(client, admin_headers)
    assert "Ask the team Power about heat." in live(db)["skills/detection/SKILL.md"]


def test_an_admin_approves_only_the_text_they_read(client, admin_headers, run_jobs, camera, db):
    chat = built(client, run_jobs)
    chat.do("send")
    read = admin(client, admin_headers)["skill"]
    chat.do("take-back")  # the same version comes back with another text
    chat.say("After a restart, look at Frame buffer first.")
    chat.do("send")
    old = {"number": 1, "read": read["changed_at"]}
    said = admin(client, admin_headers, "/approve", "post", status=409, **old)
    assert "Read it again" in said["detail"]
    assert live(db) == {}
    new = {"number": 1, "read": admin(client, admin_headers)["skill"]["changed_at"]}
    assert admin(client, admin_headers, "/approve", "post", **new)["in_use"] == 1


def test_names_are_looked_up_in_one_go(client, admin_headers, run_jobs, camera, monkeypatch):
    """An admin waits for this page, and a graph can have a million log messages."""
    chat = built(client, run_jobs)
    chat.do("send")
    skill = admin(client, admin_headers)["skill"]
    known = ["NPU: infer timeout after <value> ms", "INFER DONE in %d ms", "TrackTask::update()"]
    known += ["NPU", "object list", "perception/detect/", "ring.cpp", "overflow, dropped {id}"]
    lost = ["NPU: infer gave up after <value> ms", "kNoSuchLimit", "track_taks.cpp", "<value> ms"]
    lost += [f"kNotThere{i}" for i in range(20)]
    text = skill["body"] + "".join(f"\n- Look at `{w}`." for w in [*known, *lost])
    reads, rows = [], GraphIndex.rows

    def counted(self, sql, args=()):
        reads.append(sql)
        return rows(self, sql, args)

    monkeypatch.setattr(GraphIndex, "rows", counted)
    page = admin(
        client, admin_headers, "/text", "put", number=1, use_when=skill["use_when"], text=text
    )
    look = next(x for x in page["look"] if x["kind"] == "unknown")
    assert (look["names"], look["count"]) == (lost[:12], len(lost))
    assert len([sql for sql in reads if "FROM logs" in sql]) < 6


def test_a_skill_opens_when_the_graph_cannot_be_read(
    client, admin_headers, run_jobs, camera, settings
):
    chat = built(client, run_jobs)
    chat.do("send")
    (index,) = settings.home.rglob("graph.sqlite")
    index.write_bytes(b"not a database" * 100)
    page = admin(client, admin_headers)
    assert page["skill"]["status"] == "waiting"
    assert [x["kind"] for x in page["look"]] == ["not_compared"]
    assert approve(client, admin_headers)["in_use"] == 1


def test_a_change_in_the_setup_is_seen_in_the_chat(client, admin_headers, run_jobs, camera, db):
    chat = built(client, run_jobs)
    chat.do("send")
    approve(client, admin_headers)
    client.put(
        f"{API}/agent-setup/CAM/item",
        json={"kind": "skill", "name": "detection", "text": "Look at the heat.", "live": True},
        headers=admin_headers,
    )
    chat.say("It restarts when no image comes.")
    chat.do("send")
    page = admin(client, admin_headers)
    assert "by_hand" in [x["kind"] for x in page["look"]]


def test_try_it_first(client, admin_headers, run_jobs, camera, settings, db):
    up = client.post(
        f"{API}/uploads",
        json={"project_key": "CAM", "filename": "cam.log", "size": len(LOG)},
        headers=USER,
    ).json()
    client.put(f"{API}/uploads/{up['id']}?offset=0", content=LOG, headers=USER)
    client.post(f"{API}/uploads/{up['id']}/complete", headers=USER)
    run_jobs()
    inv = client.post(
        f"{API}/investigations",
        json={
            "project_key": "CAM",
            "description": "No objects",
            "agent": "rca",
            "files": [{"source": "upload", "id": up["id"]}],
        },
        headers=USER,
    ).json()
    run_jobs()
    run_turns(settings)
    built(client, run_jobs).do("send")
    made = admin(client, admin_headers, "/try", "post", status=201, investigation_id=inv["id"])
    copy = db.get(Investigation, uuid.UUID(made["id"]))
    assert copy.test_run
    got = setup.for_turn(db, copy, True)
    assert list(got.project_bundle.skills) == ["detection"]
    assert live(db) == {}


# -- who, where and when -------------------------------------------------------------------
def test_only_whoever_started_it_throws_it_away(client, admin_headers, run_jobs, camera):
    chat = built(client, run_jobs)
    assert client.delete(chat.url, headers=BEN).status_code == 403
    r = client.delete(chat.url, headers=USER)
    assert (r.status_code, r.json()) == (200, None)
    assert client.get(chat.url, headers=USER).status_code == 404
    chat = built(client, run_jobs)
    assert client.delete(chat.url, headers={**BEN, **admin_headers}).status_code == 200


def test_two_chats_do_not_write_the_same_skill(client, run_jobs, camera):
    built(client, run_jobs)
    page = Chat(client, run_jobs, BEN).page()
    assert page["skill"] is None
    assert "There is a skill detection already, from a chat of Test User" in said(page)[-1]


def test_a_locked_project_and_a_builder_that_is_off(client, admin_headers, run_jobs, camera):
    chat = built(client, run_jobs)
    off = client.put(f"{API}/admin/skill-builder", json={"on": False}, headers=admin_headers)
    assert (off.status_code, off.json()["on"]) == (200, False)
    r = client.post(f"{chat.url}/messages", json={"text": "More"}, headers=USER)
    assert (r.status_code, r.json()["detail"]) == (409, "An admin turned the skill builder off.")
    home = client.get(f"{API}/skill-builder", headers=USER).json()
    assert not home["on"] and home["projects"][0]["why_not"]
    client.put(f"{API}/admin/skill-builder", json={"on": True}, headers=admin_headers)
    r = client.post(
        f"{API}/admin/projects/{camera['id']}/lock",
        json={"reason": "Moved"},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    r = client.post(f"{API}/projects/CAM/skill-chats", json={"text": ASK}, headers=USER)
    assert (r.status_code, "Moved" in r.json()["detail"]) == (409, True)


def test_a_project_without_a_graph_says_so(client, admin_headers, run_jobs, camera):
    models = client.get(f"{API}/admin/models", headers=admin_headers).json()
    client.post(
        f"{API}/admin/projects",
        json={
            "key": "HUD",
            "name": "Display",
            "tracker_type": "jira",
            "default_model_id": models[0]["id"],
        },
        headers=admin_headers,
    )
    page = project_page(client, "HUD")
    assert (page["graph"], page["components"], page["why_not"]) == (None, [], "")
    chat = Chat(client, run_jobs, key="HUD", documents=[upload(client, *SWAD, key="HUD")])
    page = chat.page()
    assert page["skill_name"] == "detection"  # from the document alone
    assert "Messages of a run that works" not in lines(page["skill"])


def test_a_file_that_nobody_can_read(client, run_jobs, camera):
    url = f"{API}/projects/CAM/documents"
    r = client.post(f"{url}?filename=old.doc", content=b"x", headers=USER)
    assert (r.status_code, ".docx" in r.json()["detail"]) == (422, True)
    broken = upload(client, "broken.docx", b"not a zip")
    # The chat begins before LUMINA has read it: the other file and the skill go on.
    page = Chat(client, run_jobs, documents=[broken, upload(client, *SWAD)]).page()
    assert [d["status"] for d in page["documents"]] == ["failed", "ready"]
    assert page["skill_name"] == "detection"
    unread = [i["data"]["text"] for i in page["items"] if i["data"].get("what") == "unread"]
    assert [x.partition(": ")[0] for x in unread] == ["broken.docx"]
    # With a later message, LUMINA knows it already, and says it again.
    page = Chat(client, run_jobs, BEN, text="Hello", documents=[broken]).page()
    assert page["items"][0]["data"]["files"] == []
    assert page["items"][1]["data"]["text"].startswith("broken.docx: ")
    # Everyone may remove what they added.
    assert client.delete(f"{url}/{broken}", headers=BEN).status_code == 403
    assert client.delete(f"{url}/{broken}", headers=USER).status_code == 204
    assert [d["filename"] for d in project_page(client)["documents"]] == [SWAD[0]]


def test_a_chat_does_not_wait_for_the_job_that_reads(client, camera, settings):
    files = [upload(client, "broken.docx", b"not a zip"), upload(client, *SWAD)]
    body = {"text": ASK, "documents": files}
    made = client.post(f"{API}/projects/CAM/skill-chats", json=body, headers=USER).json()
    assert jobs.run_one(get_sessionmaker(), settings, only=[skill_chats.JOB])
    page = client.get(f"{API}/projects/CAM/skill-chats/{made['id']}", headers=USER).json()
    assert [d["status"] for d in page["documents"]] == ["failed", "ready"]
    unread = [i["data"]["text"] for i in page["items"] if i["data"].get("what") == "unread"]
    assert [x.partition(": ")[0] for x in unread] == ["broken.docx"]
    assert page["skill_name"] == "detection"


def test_stop(client, run_jobs, camera, monkeypatch):
    chat = Chat(client, run_jobs, text="Hello")
    r = client.post(f"{chat.url}/messages", json={"text": ASK}, headers=USER)
    assert r.json()["status"] == "working"
    r = client.post(f"{chat.url}/messages", json={"text": "And more"}, headers=USER)
    assert (r.status_code, "still working" in r.json()["detail"]) == (409, True)
    client.post(f"{chat.url}/stop", headers=USER)
    run_jobs()
    page = chat.page()
    assert (page["status"], page["skill"]) == ("idle", None)
    assert page["items"][-1]["data"]["what"] == "stopped"


def test_an_answer_that_a_stop_of_lumina_cut_off(client, run_jobs, camera, db):
    chat = Chat(client, run_jobs)
    row = db.get(SkillChat, uuid.UUID(chat.id))
    row.status, row.job_id = "working", 999_999
    db.commit()
    assert skill_chats.recover(db) == 1
    page = chat.page()
    assert (page["status"], page["items"][-1]["kind"]) == ("idle", "error")


# -- the model -----------------------------------------------------------------------------
@pytest.fixture
def scripted(model, camera, client, admin_headers, endpoint, monkeypatch):
    """The project uses a model that answers from a script."""
    made = client.post(
        f"{API}/admin/models",
        json={"name": "Real", "deployment": "gpt-x", "context_window": 200_000},
        headers=admin_headers,
    ).json()
    r = client.patch(
        f"{API}/admin/projects/{camera['id']}",
        json={"default_model_id": made["id"]},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    monkeypatch.setattr(skill_chats, "model_factory", lambda m, cfg, key: model())
    monkeypatch.setattr(skill_builder, "_blind", set())
    return model


def section(text: str, *sources: dict) -> dict:
    return {"title": "What it does", "lines": [{"text": text, "sources": list(sources)}]}


def write(*sections: dict, i: int = 0, **more) -> AIMessage:
    args = {
        "name": "detection",
        "component": "Detection",
        "use_when": "Objects are missing.",
        "sections": list(sections),
        **more,
    }
    return AIMessage("", tool_calls=[call("write_skill", args, i)])


def last_result(messages) -> str:
    return str([m for m in messages if isinstance(m, ToolMessage)][-1].content)


def test_what_has_no_source_is_not_saved(client, run_jobs, scripted):
    seen = []

    def again(messages):
        seen.append(last_result(messages))
        return write(section("It finds things.", {"ref": "said:999999"}), i=1)

    def right(messages):
        seen.append(last_result(messages))
        number = re.search(r"\[said:(\d+)\]", str(messages[1].content))[1]
        return write(section("It finds objects in `DETECT`.", {"ref": f"said:{number}"}), i=2)

    scripted.script = [
        write(
            section("It is 90% sure to find things."),
            section("It waits 40 ms.", {"ref": "doc:D1/9", "quote": "40 ms"}),
        ),
        again,
        right,
        AIMessage("Done."),
    ]
    page = Chat(client, run_jobs, text="It finds objects. Write the skill.").page()
    assert "line 1 has no source" in seen[0]
    assert "says how sure it is" in seen[0]
    assert "there is no document D1" in seen[0] or "D1" in seen[0]
    assert "said:999999" in seen[1]
    assert lines(page["skill"]) == {"What it does": ["It finds objects in `DETECT`."]}
    assert said(page) == ["Done."]
    assert scripted.script == []


def test_a_model_that_fails_here_shows_on_the_health_page(
    client, admin_headers, run_jobs, scripted
):
    class Refused(RuntimeError):
        status_code = 503

    def state() -> tuple[str, bool, str]:
        page = client.get(f"{API}/admin/health", headers=admin_headers).json()
        [found] = [p for p in page["parts"] if p["name"] == "Real"]
        return found["state"], found["used"], found["facts"]["problem"]

    assert state() == ("ok", False, "")
    scripted.script = [Refused("proxy said 503")]
    chat = Chat(client, run_jobs, text="Write the skill.")
    assert "proxy said 503" in str(chat.page())
    assert state() == ("fail", True, "503")
    scripted.script = [AIMessage("What does it do?")]
    chat.say("Hello?")
    assert state() == ("ok", True, "")


def test_the_model_looks_at_a_diagram(client, run_jobs, scripted):
    def look(messages):
        assert "[picture p1]" in last_result(messages)
        return AIMessage("", tool_calls=[call("look_at", {"pictures": ["D1/p1"]}, 1)])

    def use(messages):
        picture = messages[-1].content[1]
        assert picture["image_url"]["url"].startswith("data:image/png;base64,")
        source = {"ref": "doc:D1/p1", "quote": "An arrow goes from Detection to Tracking."}
        return write(section("It gives its objects to Tracking.", source))

    chat = Chat(client, run_jobs, text="Hello")
    scripted.script = [
        AIMessage("", tool_calls=[call("read_chapter", {"chapter": "D1/2"})]),
        look,
        use,
        AIMessage("Done."),
    ]
    page = chat.add(SWAD)
    assert said(page)[-1] == "Done.", said(page)
    source = page["skill"]["sections"][0]["lines"][0]["sources"][0]
    assert (source["kind"], source["ref"]) == ("picture", "doc:D1/p1")


def test_a_model_that_takes_no_pictures_goes_on_with_the_text(client, run_jobs, scripted):
    class Refused(Exception):
        status_code = 400

    def go_on(messages):
        assert messages[-1].content == skill_builder.CANT_SEE
        return AIMessage("I couldn't look at the diagram.")

    chat = Chat(client, run_jobs, text="Hello")
    scripted.script = [
        AIMessage("", tool_calls=[call("look_at", {"pictures": ["D1/p1"]})]),
        Refused("image_url is not supported"),
        go_on,
    ]
    page = chat.add(SWAD)
    assert said(page)[-1] == "I couldn't look at the diagram."
    scripted.script = [AIMessage("Yes.")]
    chat.say("Go on")
    assert "look_at" not in scripted.tool_names  # it isn't offered any more


def test_a_scanned_pdf_is_read_by_the_model(client, run_jobs, scripted):
    from PIL import Image  # noqa: PLC0415

    page_picture = Image.open(io.BytesIO(skill_data.diagram()))
    out = io.BytesIO()
    page_picture.save(out, "PDF")
    chat = Chat(client, run_jobs, text="Hello")
    scripted.script = [
        AIMessage("1 Detection\nDetection finds objects within 33 ms."),
        AIMessage("I read it."),
    ]
    page = chat.add(("scan.pdf", out.getvalue()))
    assert said(page)[-1] == "I read it.", said(page)
    assert page["documents"][0]["facts"]["from_pictures"] == 1
    scripted.script = [
        AIMessage("", tool_calls=[call("search_documents", {"text": "33 ms"})]),
        lambda messages: AIMessage(last_result(messages)),
    ]
    assert "Detection finds objects within 33 ms." in said(chat.say("Limit?"))[-1]


def test_a_proxy_that_fails_is_said_in_the_chat(client, run_jobs, scripted):
    scripted.script = [RuntimeError("The proxy said no")]
    page = Chat(client, run_jobs, text="Hello").page()
    assert (page["status"], page["items"][-1]["kind"]) == ("idle", "error")
    assert "The proxy said no" in page["items"][-1]["data"]["text"]


# -- calls, tokens and cost ----------------------------------------------------------------
def test_each_answer_shows_what_it_used(client, admin_headers, run_jobs, scripted, camera, db):
    def writes(messages):
        number = re.search(r"\[said:(\d+)\]", str(messages[1].content))[1]
        return write(section("It finds objects.", {"ref": f"said:{number}"}))

    scripted.script = [
        AIMessage("", tool_calls=[call("code_folders", {})]),
        writes,
        AIMessage("Done."),
    ]
    chat = Chat(client, run_jobs, text="It finds objects. Write the skill.")
    used = chat.page()["usage"]
    assert (used["total"]["calls"], used["total"]["cost"]) == (3, pytest.approx(0.03))
    assert [(x["step"], x["model_name"], x["calls"]) for x in used["steps"]] == [
        ("build", "Real", 3)
    ]

    # Another model goes on, from the next answer on.
    demo = next(m for m in client.get(f"{API}/models").json() if m["name"] == "Demo")
    r = client.put(f"{chat.url}/model", json={"model_id": demo["id"]}, headers=BEN)
    assert (r.status_code, r.json()["model"]["name"]) == (200, "Demo")
    note = r.json()["items"][-1]
    assert (note["by"], note["data"]["what"], note["data"]["text"]) == ("Ben", "model", "Demo")
    page = chat.say("  Look at   the heat.")
    used = page["usage"]
    assert [(x["step"], x["said"], x["model_name"]) for x in used["steps"]] == [
        ("build", "", "Real"),
        ("message", "Look at the heat.", "Demo"),
    ]
    assert [x["model_name"] for x in used["models"]] == ["Real", "Demo"]
    assert used["total"]["calls"] == sum(x["calls"] for x in used["steps"])
    # The first model stays the one of the project.
    assert project_page(client)["model"]["name"] == "Real"

    # What it cost stays in the numbers when the skill is thrown away.
    calls = used["total"]["calls"]
    assert client.delete(chat.url, headers=USER).status_code == 200
    page = numbers(client, admin_headers)
    assert page["total"]["calls"] == calls
    [row] = page["skills"]
    assert (row["name"], row["started_by"], row["status"], row["models"]) == (
        "detection",
        "Test User",
        "thrown_away",
        ["Real", "Demo"],
    )
    stats = {r["key"]: r["cost"] for r in investigations.stats(db)}
    assert stats["CAM"] == pytest.approx(used["total"]["cost"])


def numbers(client, headers, **params) -> dict:
    r = client.get(f"{API}/admin/skills/usage", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_the_model_chosen_twice_leaves_one_note(client, admin_headers, run_jobs, scripted):
    scripted.script = [AIMessage("Hello.")]
    chat = Chat(client, run_jobs, text="Hello")
    models = {m["name"]: m["id"] for m in client.get(f"{API}/models").json()}
    for name in ("Demo", "Demo", "Real", "Demo"):
        client.put(f"{chat.url}/model", json={"model_id": models[name]}, headers=USER)
    notes = [i["data"]["text"] for i in chat.page()["items"] if i["data"].get("what") == "model"]
    assert notes == ["Demo"]
    # A model that an admin turned off can't be chosen, and the project's one takes over.
    url = f"{API}/admin/models/{models['Demo']}"
    r = client.patch(url, json={"enabled": False}, headers=admin_headers)
    assert r.status_code == 200, r.text
    assert chat.page()["model"]["name"] == "Real"
    r = client.put(f"{chat.url}/model", json={"model_id": models["Demo"]}, headers=USER)
    assert (r.status_code, "Choose another one" in r.json()["detail"]) == (422, True)


def test_an_admin_sees_the_numbers_and_chooses_the_first_model(
    client, admin_headers, run_jobs, scripted, camera
):
    models = {m["name"]: m["id"] for m in client.get(f"{API}/models").json()}
    url = f"{API}/admin/projects/CAM/skill-model"
    assert client.put(url, json={"model_id": models["Demo"]}).status_code == 401
    assert client.get(f"{API}/admin/skills/usage").status_code == 401
    r = client.put(url, json={"model_id": models["Demo"]}, headers=admin_headers)
    assert r.status_code == 204, r.text
    assert project_page(client)["model"]["name"] == "Demo"

    chat = built(client, run_jobs)
    scripted.script = [AIMessage("Hello.")]
    body = {"text": "Hello", "model_id": models["Real"]}
    Chat(client, run_jobs, BEN, **body)
    page = numbers(client, admin_headers, days=7, project="cam")
    assert {(x["name"], x["status"], *x["models"]) for x in page["skills"]} == {
        ("", "none", "Real"),
        ("detection", "draft", "Demo"),
    }
    assert page["skills"][0]["cost"] >= page["skills"][1]["cost"]
    assert {x["model_name"]: x["skills"] for x in page["models"]} == {"Demo": 1, "Real": 1}
    [project] = page["projects"]
    assert (project["key"], project["skills"]) == ("CAM", 2)
    assert (project["skill_model"]["name"], project["default_model"]["name"]) == ("Demo", "Real")
    assert project["calls"] == chat.page()["usage"]["total"]["calls"] + 1
    assert numbers(client, admin_headers, project="HUD")["skills"] == []

    client.put(url, json={"model_id": None}, headers=admin_headers)
    assert project_page(client)["model"]["name"] == "Real"
    log = client.get(f"{API}/admin/audit", headers=admin_headers).json()
    assert "New skills of CAM start with the project's default model" in str(log)


def test_its_cost_counts_for_the_project(client, admin_headers, run_jobs, scripted, db):
    scripted.script = [AIMessage("Hello.")]
    Chat(client, run_jobs, text="Hello")
    stats = {r["key"]: r["cost"] for r in investigations.stats(db)}
    assert stats["CAM"] == pytest.approx(0.01)


def test_an_upgrade_keeps_what_the_chats_had_used(client, run_jobs, camera, db):
    """Until 0.35 only the chat itself had its numbers. The migration makes one step of them."""
    talked, silent = [
        SkillChat(
            project_id=uuid.UUID(camera["id"]),
            started_by="Asha",
            model_name=model,
            model_calls=calls,
            input_tokens=calls * 1000,
            output_tokens=calls * 100,
            cost=calls * 0.01,
            cost_missing=calls > 0,
        )
        for model, calls in (("Model A", 11), ("", 0))
    ]
    db.add_all([talked, silent])
    db.commit()
    chat_id = talked.id
    db.close()
    script = migrate.alembic_config(get_engine().url.render_as_string(hide_password=False))
    command.downgrade(script, "0029")
    command.upgrade(script, "head")
    with get_sessionmaker()() as new:
        (row,) = new.scalars(select(SkillUsage)).all()
        assert (row.chat_id, row.step, row.model_name) == (chat_id, "earlier", "Model A")
        assert (row.calls, row.input_tokens, row.output_tokens) == (11, 11_000, 1100)
        assert (float(row.cost), row.cost_missing) == (0.11, True)
