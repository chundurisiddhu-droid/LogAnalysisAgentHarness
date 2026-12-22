"""Phase 6: agent setup bundles (rules, drafts, versions, rollback, diff), the Project Admin,
script approvals, test runs, and what a turn gets from the setup."""

import io
import zipfile

import pytest
from agent_helpers import call, events, run_turns, start
from conftest import USER
from langchain_core.messages import AIMessage

from lumina.agentsetup import bundle as bb
from lumina.errors import Invalid

SKILL = """---
name: uplink-sessions
description: Use when logs show UPLINK errors or HTTP 401.
---
# Uplink sessions
Check the token refresh after every wake.
"""

PINNED = """---
name: house-rules
description: Rules for every run.
metadata:
  pinned: true
---
Always name the ECU in the summary.
"""

SUB = """---
name: log-deep-dive
description: Deep-dive into one log file and time window.
tools: [log_search, log_lines]
skills: [uplink-sessions]
---
You read one file closely around the failure.
"""

MANIFEST = """name: count_lines
description: Count the lines of a file.
script: count_lines.py
args:
  - {name: file, type: path, required: true}
  - {name: pattern, type: string}
"""

SCRIPT = """import argparse, os
p = argparse.ArgumentParser()
p.add_argument("--file")
p.add_argument("--pattern")
a = p.parse_args()
lines = open(a.file).read().splitlines()
hits = [x for x in lines if (a.pattern or "") in x]
open(os.path.join(os.environ["LUMINA_OUT"], "count.txt"), "w").write(str(len(hits)))
print(f"{len(hits)} of {len(lines)} lines")
"""


def put(client, headers, scope, path, content):
    r = client.put(
        f"/api/v1/agent-setup/{scope}/draft/file",
        params={"path": path},
        json={"content": content},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return r.json()


def publish(client, headers, scope, note=""):
    r = client.post(f"/api/v1/agent-setup/{scope}/publish", json={"note": note}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def pa_headers(client, admin_headers, project):
    """A Project Admin sign-in for SUZ."""
    r = client.put(
        f"/api/v1/admin/projects/{project['id']}/admin-password",
        json={"password": "project-admin-1"},
        headers=admin_headers,
    )
    assert r.status_code == 204, r.text
    r = client.post(
        "/api/v1/projects/SUZ/manage/sign-in", json={"password": "project-admin-1"}, headers=USER
    )
    assert r.status_code == 200, r.text
    return {**USER, "Authorization": f"Bearer {r.json()['access']['token']}"}


# -- bundle rules ------------------------------------------------------------------------------
def test_paths_and_text():
    assert bb.clean_path("/skills/a/SKILL.md") == "skills/a/SKILL.md"
    assert bb.clean_path("docs\\specs\\uplink spec.md") == "docs/specs/uplink spec.md"
    for bad in ("../x", "skills/SKILL.md", "other/x.md", "subagents/a/b.md", "docs/.hidden"):
        with pytest.raises(Invalid):
            bb.clean_path(bad)
    with pytest.raises(Invalid, match="text"):
        bb.decode_text(b"\x89PNG\x00\x00", "docs/x.png")
    with pytest.raises(Invalid, match="1 MB"):
        bb.decode_text(b"a" * (bb.MAX_FILE_BYTES + 1), "docs/big.md")


def test_zip_drops_a_single_top_folder():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("my-setup/AGENTS.md", "Hello")
        zf.writestr("my-setup/skills/uplink-sessions/SKILL.md", SKILL)
        zf.writestr("my-setup/.DS_Store", "x")
        zf.writestr("__MACOSX/my-setup/._AGENTS.md", "x")
    files = bb.read_zip(buf.getvalue())
    assert sorted(files) == ["AGENTS.md", "skills/uplink-sessions/SKILL.md"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("SKILL.md", SKILL)
    assert list(bb.read_zip(buf.getvalue(), "skills/uplink-sessions")) == [
        "skills/uplink-sessions/SKILL.md"
    ]


def test_headers_are_checked():
    ctx = bb.CheckContext(tools=frozenset({"log_search", "log_lines"}), models=frozenset({"A"}))
    files = {
        "skills/uplink-sessions/SKILL.md": SKILL,
        "skills/wrong/SKILL.md": SKILL,  # name doesn't match the folder
        "skills/empty/notes.md": "x",  # no SKILL.md
        "subagents/log-deep-dive.md": SUB,
        "subagents/asker.md": "---\nname: asker\ndescription: d\ntools: [ask_user]\n---\nAsk.",
        "subagents/model.md": "---\nname: model\ndescription: d\nmodel: B\n---\nGo.",
        "scripts/count_lines/manifest.yaml": MANIFEST,
        "scripts/count_lines/count_lines.py": SCRIPT,
        "scripts/log_search/manifest.yaml": MANIFEST.replace("count_lines", "log_search"),
        "scripts/log_search/log_search.py": SCRIPT,
    }
    b = bb.parse(files, ctx)
    messages = {(p.path, p.message, p.level) for p in b.problems}
    assert set(b.skills) == {"uplink-sessions"}
    assert b.subagents["log-deep-dive"].tools == ["log_search", "log_lines"]
    assert b.subagents["log-deep-dive"].skills == ["uplink-sessions"]
    assert set(b.scripts) == {"count_lines", "log_search"}
    assert b.scripts["count_lines"].args[0].type == "path"
    paths = {m[0] for m in messages}
    assert "skills/wrong/SKILL.md" in paths and "skills/empty/" in paths
    assert ("subagents/asker.md", "a sub-agent can't have the tool 'ask_user'", "error") in messages
    assert any(m[0] == "subagents/model.md" and m[2] == "warning" for m in messages)
    assert any(m[0] == "scripts/log_search/manifest.yaml" for m in messages)


# -- drafts, versions, rollback ------------------------------------------------------------
def test_global_setup_needs_the_admin(client, admin_headers, pa_headers):
    assert client.get("/api/v1/agent-setup/global", headers=USER).status_code == 401
    assert client.get("/api/v1/agent-setup/global", headers=pa_headers).status_code == 403
    page = client.get("/api/v1/agent-setup/global", headers=admin_headers).json()
    assert page["scope"] == "global" and page["live_number"] is None
    assert page["access"]["can_approve"] is True
    r = client.put(
        "/api/v1/agent-setup/global/draft/file",
        params={"path": "AGENTS.md"},
        json={"content": "x"},
        headers=pa_headers,
    )
    assert r.status_code == 403


def test_project_admin_sign_in(client, admin_headers, project):
    page = client.get("/api/v1/agent-setup/SUZ", headers=USER).json()
    assert page["password_set"] is False and page["access"] is None
    assert (
        client.post(
            "/api/v1/projects/SUZ/manage/sign-in", json={"password": "nope"}, headers=USER
        ).status_code
        == 401
    )
    client.put(
        f"/api/v1/admin/projects/{project['id']}/admin-password",
        json={"password": "project-admin-1"},
        headers=admin_headers,
    )
    r = client.post(
        "/api/v1/projects/SUZ/manage/sign-in", json={"password": "project-admin-1"}, headers=USER
    )
    assert r.status_code == 200
    token = r.json()["access"]["token"]
    headers = {**USER, "Authorization": f"Bearer {token}"}
    assert r.json()["access"]["role"] == "project_admin"
    assert r.json()["access"]["can_approve"] is False
    # The same sign-in opens the project's graph page, but not LUMINA Admin.
    graphs = client.get("/api/v1/projects/SUZ/graphs", headers=headers).json()
    assert graphs["access"]["role"] == "project_admin"
    assert client.get("/api/v1/admin/projects", headers=headers).status_code == 403
    admin_view = client.get(f"/api/v1/admin/projects/{project['id']}", headers=admin_headers)
    assert admin_view.json()["admin_password_set"] is True
    # A new password ends the sign-in.
    client.put(
        f"/api/v1/admin/projects/{project['id']}/admin-password",
        json={"password": "project-admin-2"},
        headers=admin_headers,
    )
    assert client.get("/api/v1/agent-setup/SUZ", headers=headers).json()["access"] is None
    audit = client.get("/api/v1/admin/audit", headers=admin_headers).json()["events"]
    assert any(e["action"] == "project_admin.sign_in" for e in audit)
    assert not any("project-admin-1" in str(e) for e in audit)


def test_draft_publish_rollback_diff(client, admin_headers, pa_headers):
    page = put(client, pa_headers, "SUZ", "AGENTS.md", "Use UTC times.")
    assert page["has_draft"] and page["draft_changed"] and page["live_number"] is None
    put(client, pa_headers, "SUZ", "skills/uplink-sessions/SKILL.md", SKILL)
    page = put(client, pa_headers, "SUZ", "skills/broken/SKILL.md", "no header")
    assert any(p["path"] == "skills/broken/SKILL.md" for p in page["contents"]["problems"])
    r = client.post("/api/v1/agent-setup/SUZ/publish", json={}, headers=pa_headers)
    assert r.status_code == 422 and "skills/broken/SKILL.md" in r.json()["detail"]
    r = client.delete(
        "/api/v1/agent-setup/SUZ/draft/file", params={"path": "skills/broken/"}, headers=pa_headers
    )
    assert r.status_code == 200
    page = publish(client, pa_headers, "SUZ", "First version")
    assert page["live_number"] == 1 and not page["has_draft"]
    assert page["versions"][0]["note"] == "First version"
    assert page["versions"][0]["added"] == ["AGENTS.md", "skills/uplink-sessions/SKILL.md"]
    assert {s["name"] for s in page["contents"]["skills"]} == {"uplink-sessions"}

    # v2 changes AGENTS.md; the diff shows it; rolling back makes v1 live again.
    put(client, pa_headers, "SUZ", "AGENTS.md", "Use UTC times. Name the ECU.")
    diff = client.get(
        "/api/v1/agent-setup/SUZ/diff", params={"old": "live", "new": "draft"}, headers=pa_headers
    ).json()
    assert [f["path"] for f in diff["files"]] == ["AGENTS.md"]
    assert "+Use UTC times. Name the ECU." in diff["files"][0]["diff"]
    page = publish(client, pa_headers, "SUZ")
    assert page["live_number"] == 2 and page["versions"][0]["changed"] == ["AGENTS.md"]
    r = client.post("/api/v1/agent-setup/SUZ/publish", json={}, headers=pa_headers)
    assert r.status_code == 409
    page = client.post("/api/v1/agent-setup/SUZ/versions/1/live", headers=pa_headers).json()
    assert page["live_number"] == 1
    live = client.get(
        "/api/v1/agent-setup/SUZ/file",
        params={"path": "AGENTS.md", "which": "live"},
        headers=pa_headers,
    ).json()
    assert live["content"] == "Use UTC times."

    # Start a draft from v2, then throw it away.
    page = client.post("/api/v1/agent-setup/SUZ/draft/from/2", headers=pa_headers).json()
    assert page["has_draft"] and page["draft_changed"]
    page = client.post("/api/v1/agent-setup/SUZ/draft/discard", headers=pa_headers).json()
    assert not page["has_draft"]

    # Download, as a zip.
    r = client.get("/api/v1/agent-setup/SUZ/download?which=2", headers=pa_headers)
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert sorted(names) == ["AGENTS.md", "skills/uplink-sessions/SKILL.md"]

    actions = [
        e["action"]
        for e in client.get("/api/v1/admin/audit", headers=admin_headers).json()["events"]
    ]
    for a in ("agent_setup.file_saved", "agent_setup.published", "agent_setup.made_live"):
        assert a in actions


def test_upload_a_zip_and_a_file(client, pa_headers):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("setup/AGENTS.md", "Hello")
        zf.writestr("setup/docs/spec.md", "# Spec")
    r = client.post(
        "/api/v1/agent-setup/SUZ/draft/upload", content=buf.getvalue(), headers=pa_headers
    )
    assert r.status_code == 200, r.text
    r = client.post(
        "/api/v1/agent-setup/SUZ/draft/upload",
        params={"path": "docs/notes.txt"},
        content=b"plain notes",
        headers=pa_headers,
    )
    files = [f["path"] for f in r.json()["contents"]["files"]]
    assert files == ["AGENTS.md", "docs/notes.txt", "docs/spec.md"]
    r = client.post(
        "/api/v1/agent-setup/SUZ/draft/upload",
        params={"path": "docs/pic.png"},
        content=b"\x89PNG\x00",
        headers=pa_headers,
    )
    assert r.status_code == 422


# -- script approvals --------------------------------------------------------------------------
def test_scripts_need_the_admins_approval(client, admin_headers, pa_headers):
    put(client, pa_headers, "SUZ", "scripts/count_lines/manifest.yaml", MANIFEST)
    page = put(client, pa_headers, "SUZ", "scripts/count_lines/count_lines.py", SCRIPT)
    assert page["contents"]["scripts"][0]["approval"] == "pending"
    pending = client.get("/api/v1/admin/scripts?status=pending", headers=admin_headers).json()
    assert [p["path"] for p in pending] == ["scripts/count_lines/count_lines.py"]
    assert pending[0]["project_key"] == "SUZ" and pending[0]["in_draft"]
    assert client.get("/api/v1/admin/scripts", headers=pa_headers).status_code == 403
    one = client.get(f"/api/v1/admin/scripts/{pending[0]['id']}", headers=admin_headers).json()
    assert one["content"] == SCRIPT
    r = client.post(
        f"/api/v1/admin/scripts/{pending[0]['id']}/reject", json={}, headers=admin_headers
    )
    assert r.status_code == 422  # a reason is needed
    r = client.post(
        f"/api/v1/admin/scripts/{pending[0]['id']}/approve", json={}, headers=admin_headers
    )
    assert r.json()["status"] == "approved"
    page = client.get("/api/v1/agent-setup/SUZ", headers=pa_headers).json()
    assert page["contents"]["scripts"][0]["approval"] == "approved"
    # A change needs a new approval; the LUMINA Admin's own save approves it.
    page = put(client, pa_headers, "SUZ", "scripts/count_lines/count_lines.py", SCRIPT + "\n")
    assert page["contents"]["scripts"][0]["approval"] == "pending"
    page = put(client, admin_headers, "SUZ", "scripts/count_lines/count_lines.py", SCRIPT + "#\n")
    assert page["contents"]["scripts"][0]["approval"] == "approved"


# -- what a turn gets ----------------------------------------------------------------------
def test_a_turn_gets_the_setup(client, run_jobs, admin_headers, pa_headers, model, settings):
    put(client, admin_headers, "global", "AGENTS.md", "GLOBAL-RULE: cite every line.")
    put(client, admin_headers, "global", "skills/house-rules/SKILL.md", PINNED)
    publish(client, admin_headers, "global")
    put(client, pa_headers, "SUZ", "AGENTS.md", "PROJECT-RULE: times are UTC.")
    put(client, pa_headers, "SUZ", "skills/uplink-sessions/SKILL.md", SKILL)
    put(client, pa_headers, "SUZ", "subagents/log-deep-dive.md", SUB)
    put(client, pa_headers, "SUZ", "docs/uplink-spec.md", "# The uplink spec")
    publish(client, pa_headers, "SUZ")

    inv = start(client, run_jobs)
    sub_tools: list[str] = []
    model.script = [
        AIMessage(
            content="",
            tool_calls=[
                call("read_file", {"file_path": "/skills/project/uplink-sessions/SKILL.md"})
            ],
        ),
        AIMessage(
            content="",
            tool_calls=[
                call(
                    "task",
                    {
                        "description": "Look at the 401 around 10:14 in tcu_main.log.",
                        "subagent_type": "log-deep-dive",
                    },
                    1,
                )
            ],
        ),
        lambda messages: (
            sub_tools.extend(model.tool_names)
            or AIMessage(content="Sub-agent result: Confirmed 401 at tcu_main.log:303.")
        ),
        AIMessage(content="Done."),
    ]
    run_turns(settings)
    assert "log_search" in sub_tools and not {"delete", "execute", "ask_user"} & set(sub_tools)
    assert str(model.seen[3][-1].content).startswith("[tool result #2]\nSub-agent result")
    system = str(model.seen[0][0].content)
    assert "GLOBAL-RULE" in system and "PROJECT-RULE" in system
    assert "uplink-sessions (project): Use when logs show UPLINK errors" in system
    assert "Always name the ECU in the summary." in system  # pinned: the whole skill
    assert "/docs/project/uplink-spec.md" in system
    assert "Running Python is off" in system
    sub_system = str(model.seen[2][0].content)
    assert "You are log-deep-dive" in sub_system and "You read one file closely" in sub_system
    assert "uplink-sessions" in sub_system
    evts = events(client, inv["id"])
    assert any(e["kind"] == "skill" for e in evts)
    agents = {e["data"]["agent"] for e in evts if e["kind"] == "model_call"}
    assert agents == {"main", "log-deep-dive"}
    root = settings.data_dir / "investigations" / inv["id"]
    assert (root / "config/AGENTS.global.md").read_text().startswith("GLOBAL-RULE")
    assert (root / "skills/project/uplink-sessions/SKILL.md").is_file()
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["turns"][0]["status"] == "done"


def test_sub_agent_tools_exclude_ask_and_report(model):
    from langchain_core.tools import tool

    from lumina.agentsetup.service import TurnSetup
    from lumina.harness import agent_setup

    @tool
    def log_search(pattern: str) -> str:
        """Search."""
        return ""

    @tool
    def ask_user(q: str) -> str:
        """Ask."""
        return ""

    class St:
        events: list = []

        def event(self, kind, data):
            self.events.append((kind, data))

    setup = TurnSetup()
    setup.project_bundle = bb.parse(
        {
            "subagents/a.md": "---\nname: a\ndescription: d\n---\nGo.",
            "subagents/log-deep-dive.md": SUB,
        }
    )
    specs = agent_setup.subagent_specs(
        setup, [log_search, ask_user], St(), lambda m: (None, None, ""), graph_label=None
    )
    by = {s["name"]: s for s in specs}
    assert [t.name for t in by["a"]["tools"]] == ["log_search"]
    assert "Not available in this run: log_lines" in by["log-deep-dive"]["system_prompt"]


# -- the sandbox ---------------------------------------------------------------------------
def test_run_python_and_script_tools(
    client, run_jobs, admin_headers, pa_headers, model, settings, monkeypatch
):
    monkeypatch.setenv("LUMINA_SANDBOX_ALLOW_PROCESS", "true")
    r = client.put(
        "/api/v1/admin/sandbox",
        json={
            "engine": "process",
            "timeout_seconds": 60,
            "memory_mb": 512,
            "cpus": 1,
            "pids_limit": 64,
            "tmp_mb": 64,
        },
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    assert "process" in r.json()["engines"]
    test = client.post("/api/v1/admin/sandbox/test", headers=admin_headers).json()
    assert "python 3" in test["text"] and "output folder: writable" in test["text"]

    put(client, pa_headers, "SUZ", "scripts/count_lines/manifest.yaml", MANIFEST)
    put(client, admin_headers, "SUZ", "scripts/count_lines/count_lines.py", SCRIPT)
    put(
        client,
        pa_headers,
        "SUZ",
        "scripts/unapproved/manifest.yaml",
        MANIFEST.replace("count_lines", "unapproved"),
    )
    put(client, pa_headers, "SUZ", "scripts/unapproved/unapproved.py", SCRIPT)
    publish(client, pa_headers, "SUZ")

    inv = start(client, run_jobs)
    mine = "import os\nopen(os.environ['LUMINA_OUT'] + '/n.txt', 'w').write('7')\nprint('seven')\n"
    model.script = [
        AIMessage(
            content="",
            tool_calls=[
                call("write_file", {"file_path": "/scripts/session/seven.py", "content": mine}),
            ],
        ),
        AIMessage(
            content="",
            tool_calls=[
                call("run_python", {"script": "/scripts/session/seven.py"}, 1),
                call(
                    "count_lines",
                    {
                        "file": "/inputs/uploads/tcu_main.log",
                        "pattern": "401",
                        "looking_for": "How often the 401 occurs.",  # not passed to the script
                    },
                    2,
                ),
                call("run_python", {"script": "/scripts/project/unapproved/unapproved.py"}, 3),
            ],
        ),
        AIMessage(content="Done."),
    ]
    run_turns(settings)
    assert "count_lines" in model.tool_names and "unapproved" not in model.tool_names
    results = {
        e["data"]["n"]: e["data"]["preview"]
        for e in events(client, inv["id"])
        if e["kind"] == "tool_result"
    }
    texts = list(results.values())
    assert any("Exit code 0" in t and "seven" in t and "n.txt" in t for t in texts)
    assert any("2 of 307 lines" in t for t in texts)
    assert any("isn't approved by the LUMINA Admin" in t for t in texts)
    root = settings.data_dir / "investigations" / inv["id"]
    outs = sorted(p.name for p in (root / "out").iterdir())
    assert len(outs) == 2
    system = str(model.seen[0][0].content)
    assert "run_python runs a Python script" in system and "count_lines" in system


def test_sandbox_settings_are_checked(client, admin_headers):
    got = client.get("/api/v1/admin/sandbox", headers=admin_headers).json()
    assert got["engine"] == "off" and "process" not in got["engines"]
    r = client.put(
        "/api/v1/admin/sandbox", json={**got, "engine": "process"}, headers=admin_headers
    )
    assert r.status_code == 422
    r = client.post("/api/v1/admin/sandbox/test", headers=admin_headers)
    assert r.json()["ok"] is False


def test_container_command_has_the_limits(tmp_path):
    from lumina.harness import sandbox

    (tmp_path / "inputs").mkdir()
    (tmp_path / "out" / "4").mkdir(parents=True)
    cfg = sandbox.SandboxConfig(engine="podman", image="localhost/lumina-sandbox:1")
    cmd = sandbox.container_command(cfg, tmp_path, "out/4", ["/scripts/session/a.py"], "x")
    for flag in (
        "--network=none",
        "--read-only",
        "--cap-drop=all",
        "--security-opt=no-new-privileges",
        "--memory=4096m",
        "--cpus=2",
        "--pids-limit=256",
        "--pull=never",
        "--userns=keep-id",
        f"--volume={tmp_path / 'inputs'}:/inputs:ro,z",
        f"--volume={tmp_path / 'out/4'}:/out/4:rw,z",
    ):
        assert flag in cmd
    assert cmd[-3:] == ["localhost/lumina-sandbox:1", "python3", "/scripts/session/a.py"][-3:]


# -- test runs ------------------------------------------------------------------------------
def test_test_runs_use_the_draft_and_stay_out_of_lists(
    client, run_jobs, admin_headers, pa_headers, model, settings
):
    put(client, pa_headers, "SUZ", "AGENTS.md", "LIVE-RULE")
    publish(client, pa_headers, "SUZ")
    inv = start(client, run_jobs)
    model.script = [AIMessage(content="Original done.")]
    run_turns(settings)
    put(client, pa_headers, "SUZ", "AGENTS.md", "DRAFT-RULE")
    cands = client.get("/api/v1/agent-setup/SUZ/investigations", headers=pa_headers).json()
    assert [c["id"] for c in cands] == [inv["id"]]
    r = client.post(
        "/api/v1/agent-setup/SUZ/test-runs",
        json={"investigation_id": inv["id"], "source": "draft"},
        headers=pa_headers,
    )
    assert r.status_code == 201, r.text
    test = r.json()
    assert test["source"] == "draft" and test["of_id"] == inv["id"]
    model.script = [AIMessage(content="Test done.")]
    model.seen.clear()
    run_turns(settings)
    system = str(model.seen[0][0].content)
    assert "DRAFT-RULE" in system and "LIVE-RULE" not in system
    got = client.get(f"/api/v1/investigations/{test['id']}").json()
    assert got["test_run"] is True and got["test_of_id"] == inv["id"]
    assert got["test_setup"] == "global: none, project draft (test run)"
    assert (settings.data_dir / "investigations" / test["id"] / "inputs/ticket.md").is_file()
    listed = [i["id"] for i in client.get("/api/v1/investigations").json()]
    assert listed == [inv["id"]]
    found = client.get("/api/v1/investigations/search").json()
    assert [i["id"] for i in found["items"]] == [inv["id"]]
    stats = {s["key"]: s for s in client.get("/api/v1/stats").json()}
    assert stats["SUZ"]["total"] == 1
    page = client.get("/api/v1/agent-setup/SUZ", headers=pa_headers).json()
    assert [t["id"] for t in page["test_runs"]] == [test["id"]]
    # The live version is unchanged.
    assert page["live_number"] == 1 and page["has_draft"]


def test_a_test_run_of_an_fta_without_logs(
    client, run_jobs, admin_headers, pa_headers, model, settings
):
    r = client.post(
        "/api/v1/investigations",
        json={"project_key": "SUZ", "description": "It stays idle.", "agent": "fta", "files": []},
        headers=USER,
    )
    assert r.status_code == 201, r.text
    run_jobs()
    model.script = [AIMessage(content="Original done.")]
    run_turns(settings)
    put(client, pa_headers, "SUZ", "AGENTS.md", "DRAFT-RULE")
    r = client.post(
        "/api/v1/agent-setup/SUZ/test-runs",
        json={"investigation_id": r.json()["id"], "source": "draft"},
        headers=pa_headers,
    )
    assert r.status_code == 201, r.text
    model.script = [AIMessage(content="Test done.")]
    model.seen.clear()
    run_turns(settings)
    system = str(model.seen[0][0].content)
    assert "DRAFT-RULE" in system and "# There are no logs" in system
