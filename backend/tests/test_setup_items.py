"""Skills, documents, sub-agents and scripts one by one: what an uploaded file is, saving one,
and making only that one live (F-42)."""

import io
import zipfile

import pytest
from test_agent_setup import MANIFEST, PINNED, SCRIPT, SKILL, SUB, pa_headers, put  # noqa: F401

from lumina.agentsetup import items
from lumina.errors import Invalid

URL = "/api/v1/agent-setup"


def zipped(**files: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for path, text in files.items():
            zf.writestr(path, text)
    return buf.getvalue()


def save(client, headers, scope, expect=200, **body):
    r = client.put(f"{URL}/{scope}/item", json=body, headers=headers)
    assert r.status_code == expect, r.text
    return r.json()


def found(client, headers, scope, filename, data, hint=""):
    r = client.post(
        f"{URL}/{scope}/recognize",
        params={"filename": filename, "hint": hint},
        content=data,
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return r.json()


def listed(page) -> dict:
    return {(i["kind"], i["name"]): i["state"] for i in page["items"]}


# -- what is this file? --------------------------------------------------------------------
def test_the_header_says_what_it_is():
    skill = items.recognize("whatever.md", SKILL.encode())
    assert (skill.kind, skill.sure, skill.name) == ("skill", True, "uplink-sessions")
    assert skill.description.startswith("Use when logs show UPLINK")
    assert skill.text.startswith("# Uplink sessions")
    agent = items.recognize("log-deep-dive.md", SUB.encode())
    assert (agent.kind, agent.sure, agent.name) == ("subagent", True, "log-deep-dive")


@pytest.mark.parametrize(
    ("filename", "hint", "kind", "name"),
    [
        ("Release notes 7.2.md", "", "doc", "Release notes 7.2.md"),
        ("dtc-list.csv", "", "doc", "dtc-list.csv"),
        ("My Uplink Checks.md", "skill", "skill", "my-uplink-checks"),
        ("SKILL.md", "", "skill", ""),
        ("AGENTS.md", "", "instructions", ""),
        ("CLAUDE.md", "", "instructions", ""),
    ],
)
def test_a_file_without_a_header_is_a_guess(filename, hint, kind, name):
    got = items.recognize(filename, b"Some text\n", hint)
    assert (got.kind, got.name) == (kind, name)
    assert got.sure is (kind == "instructions")
    assert got.text == "Some text\n"


def test_a_broken_header_is_said():
    got = items.recognize("a.md", b"---\nname: [x\n---\nText\n")
    assert not got.sure
    assert "can't read the lines at its top" in got.note


def test_a_script_tells_its_inputs():
    text = (
        '"""Count lines.\n\nMore."""\nimport argparse\nfrom pathlib import Path\n'
        "p = argparse.ArgumentParser()\n"
        'p.add_argument("--file", type=Path, required=True, help="The log")\n'
        'p.add_argument("-n", "--top", type=int, default=3)\n'
        'p.add_argument("--all", action="store_true")\n'
        'p.add_argument("rest")\n'
    )
    got = items.recognize("Count Lines.py", text.encode())
    assert (got.kind, got.name, got.description) == ("script", "count_lines", "Count lines.")
    assert [(a.name, a.type, a.required) for a in got.args] == [
        ("file", "path", True),
        ("top", "integer", False),
        ("all", "boolean", False),
    ]
    assert got.args[0].description == "The log"
    assert "line 1" in items.recognize("x.py", b"def (:\n").note


def test_zips():
    one = items.recognize(
        "uplink.zip", zipped(**{"uplink/SKILL.md": SKILL, "uplink/codes.csv": "1,a"})
    )
    assert (one.kind, one.name, sorted(one.files)) == (
        "skill",
        "uplink-sessions",
        ["SKILL.md", "codes.csv"],
    )
    single = items.recognize("x.zip", zipped(**{"deep.md": SUB}))
    assert (single.kind, single.name) == ("subagent", "log-deep-dive")
    script = items.recognize(
        "s.zip", zipped(**{"manifest.yaml": MANIFEST, "count_lines.py": SCRIPT})
    )
    assert (script.kind, script.sure, script.name) == ("script", True, "count_lines")
    assert [a.name for a in script.args] == ["file", "pattern"]
    many = items.recognize(
        "all.zip", zipped(**{"a/SKILL.md": SKILL, "b/skill.md": PINNED, "notes/x.txt": "hi"})
    )
    assert many.kind == "files"
    assert sorted(many.files) == [
        "docs/notes/x.txt",
        "skills/house-rules/SKILL.md",
        "skills/uplink-sessions/SKILL.md",
    ]
    setup = items.recognize("lumina.zip", zipped(**{"AGENTS.md": "Hi", "subagents/a.md": SUB}))
    assert sorted(setup.files) == ["AGENTS.md", "subagents/a.md"]
    with pytest.raises(Invalid):
        items.recognize("x.zip", b"not a zip")


# -- writing one ---------------------------------------------------------------------------
def test_an_uploaded_skill_stays_as_it_was():
    name = "skills/uplink-sessions/SKILL.md"
    got = items.recognize("a.md", SKILL.encode())
    spec = items.Spec("skill", got.name, got.description, files=got.files)
    assert items.build(spec, {}) == {name: SKILL}
    # Another line about when to use it: the rest of the header stays.
    pinned = items.build(items.Spec("skill", "house-rules", files={"SKILL.md": PINNED}), {})
    new = items.build(items.Spec("skill", "house-rules", "Rules for all."), pinned)
    [text] = new.values()
    assert "description: Rules for all." in text
    assert "pinned: true" in text
    assert text.endswith("Always name the ECU in the summary.\n")


@pytest.mark.parametrize(
    ("spec", "says"),
    [
        (items.Spec("skill", "Uplink", "Use it", "Text"), "small letters"),
        (items.Spec("skill", "", "Use it", "Text"), "a name"),
        (items.Spec("skill", "uplink", "", "Text"), "when the agent uses it"),
        (items.Spec("skill", "uplink", "Use it", " "), "no text yet"),
        (items.Spec("skill", "uplink", "Use it", files={"a.md": "x", "b.md": "y"}), "SKILL.md"),
        (items.Spec("subagent", "general-purpose", "Use it", "Text"), "taken"),
        (items.Spec("script", "a-b", "Does it", "print()"), "starts with a letter"),
        (items.Spec("doc", "../x.md", text="x"), "."),
        (items.Spec("model", "x"), "not a kind"),
    ],
)
def test_what_is_missing_is_said(spec, says):
    with pytest.raises(Invalid, match=says):
        items.build(spec, {})


# -- over the API --------------------------------------------------------------------------
def test_only_the_one_goes_live(client, admin_headers, pa_headers):  # noqa: F811
    put(client, pa_headers, "SUZ", "AGENTS.md", "Half written")
    page = save(
        client, pa_headers, "SUZ", kind="doc", name="ecus.md", text="# ECUs\nTCU", live=True
    )
    assert page["live_number"] == 1
    assert listed(page) == {("doc", "ecus.md"): "live", ("instructions", ""): "new"}
    assert page["items"][0]["description"] == "ECUs"
    [version] = page["versions"]
    assert (version["added"], version["note"]) == (["docs/ecus.md"], "Added the document ecus.md")

    got = found(client, pa_headers, "SUZ", "x.md", SKILL.encode())
    page = save(client, pa_headers, "SUZ", kind="skill", name=got["name"], files=got["files"])
    assert page["live_number"] == 1
    assert listed(page)[("skill", "uplink-sessions")] == "new"
    page = client.post(f"{URL}/SUZ/publish", json={}, headers=pa_headers).json()
    assert (page["live_number"], page["has_draft"]) == (2, False)
    assert set(listed(page).values()) == {"live"}

    # Deleting one: first not live, then live, and nothing else is touched.
    where = {"kind": "skill", "name": "uplink-sessions"}
    r = client.delete(f"{URL}/SUZ/item", params=where, headers=pa_headers)
    assert listed(r.json())[("skill", "uplink-sessions")] == "removed"
    r = client.delete(f"{URL}/SUZ/item", params={**where, "live": True}, headers=pa_headers)
    assert (r.json()["live_number"], r.json()["has_draft"]) == (3, False)
    assert ("skill", "uplink-sessions") not in listed(r.json())
    r = client.delete(f"{URL}/SUZ/item", params=where, headers=pa_headers)
    assert r.status_code == 404

    # The same again changes nothing.
    page = save(
        client, pa_headers, "SUZ", kind="doc", name="ecus.md", text="# ECUs\nTCU", live=True
    )
    assert page["live_number"] == 3
    # Emptied instructions are gone.
    page = save(client, pa_headers, "SUZ", kind="instructions", text="  ", live=True)
    assert ("instructions", "") not in listed(page)

    log = client.get("/api/v1/admin/audit?entity=agent_setup", headers=admin_headers).json()
    said = [e["summary"] for e in log["events"]]
    assert said[0].endswith("live, for SUZ: Deleted the instructions")
    assert any("live, for SUZ: Added the document ecus.md" in s for s in said)


def test_what_cannot_go_live_is_not_saved(client, pa_headers):  # noqa: F811
    bad = {"name": "deep", "kind": "subagent", "description": "Use it", "files": None}
    text = SUB.replace("log_search", "no_such_tool")
    r = save(client, pa_headers, "SUZ", 422, **{**bad, "files": {"a.md": text}, "live": True})
    assert "no_such_tool" in r["detail"]
    page = client.get(f"{URL}/SUZ", headers=pa_headers).json()
    assert (page["items"], page["has_draft"]) == ([], False)
    # Without "live" it can wait, and says that something is wrong with it.
    page = save(client, pa_headers, "SUZ", **{**bad, "files": {"a.md": text}})
    assert page["items"][0]["problems"]


def test_scripts_wait_for_the_admin(client, admin_headers, pa_headers):  # noqa: F811
    got = found(client, pa_headers, "SUZ", "count_lines.py", SCRIPT.encode())
    body = {
        "kind": "script",
        "name": got["name"],
        "description": "Count the lines of a file.",
        "files": got["files"],
        "args": got["args"],
        "live": True,
    }
    [item] = save(client, pa_headers, "SUZ", **body)["items"]
    assert (item["state"], item["approval"]) == ("live", "pending")
    assert item["files"] == [
        "scripts/count_lines/count_lines.py",
        "scripts/count_lines/manifest.yaml",
    ]
    # The LUMINA Admin's own script counts as read.
    [item] = save(client, admin_headers, "global", **body)["items"]
    assert (item["state"], item["approval"]) == ("live", "approved")


def test_a_zip_of_several(client, pa_headers):  # noqa: F811
    data = zipped(**{"a/SKILL.md": SKILL, "b/SKILL.md": PINNED})
    got = found(client, pa_headers, "SUZ", "all.zip", data)
    assert [(i["kind"], i["name"]) for i in got["items"]] == [
        ("skill", "house-rules"),
        ("skill", "uplink-sessions"),
    ]
    put(client, pa_headers, "SUZ", "docs/a.md", "waits")
    page = save(client, pa_headers, "SUZ", kind="files", files=got["files"], live=True)
    assert listed(page) == {
        ("doc", "a.md"): "new",
        ("skill", "house-rules"): "live",
        ("skill", "uplink-sessions"): "live",
    }
    assert next(i for i in page["items"] if i["name"] == "house-rules")["pinned"]


def test_a_project_sees_what_all_projects_have(client, admin_headers, pa_headers):  # noqa: F811
    save(client, admin_headers, "global", kind="skill", files={"a.md": SKILL}, live=True,
         name="uplink-sessions")  # fmt: skip
    save(client, admin_headers, "global", kind="doc", name="wait.md", text="not live")
    page = client.get(f"{URL}/SUZ", headers=pa_headers).json()
    assert [(i["name"], i["state"]) for i in page["global_items"]] == [("uplink-sessions", "live")]
    path = {"path": "skills/uplink-sessions/SKILL.md", "which": "global"}
    r = client.get(f"{URL}/SUZ/file", params=path, headers=pa_headers)
    assert r.json()["content"] == SKILL
    assert client.get(f"{URL}/global", headers=pa_headers).status_code == 403
    page = save(client, pa_headers, "SUZ", kind="skill", name="uplink-sessions",
                description="Use for our TCU.", text="Ours", live=True)  # fmt: skip
    assert page["items"][0]["overrides_global"]


def test_only_editors_upload(client, project):
    r = client.post(f"{URL}/SUZ/recognize", params={"filename": "a.md"}, content=b"x")
    assert r.status_code == 401
    r = client.put(f"{URL}/SUZ/item", json={"kind": "doc", "name": "a", "text": "x"})
    assert r.status_code == 401
