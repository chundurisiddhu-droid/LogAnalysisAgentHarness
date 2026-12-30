"""Phase 5: code graphs. Reading graph.json, log statements, the index, the checks, versions,
the Graph Manager, and which graph an investigation uses."""

import io
import json
import zipfile
from pathlib import Path

import pytest
from agent_helpers import graph_bytes, graph_data, start, upload_graph
from conftest import USER, add_person

from lumina.db import get_sessionmaker
from lumina.graphs import graphmd, index, logcalls, reader
from lumina.graphs import service as graphs
from lumina.graphs.query import GraphIndex
from lumina.models import Investigation

J = "app_src_main_java_com_example_tcu_"
ON_WAKE = J + "uplink_uplinkscheduler_uplinkscheduler_onwake"
REFRESH = J + "uplink_tokenmanager_tokenmanager_refresh"


# -- log statements ----------------------------------------------------------------------


def test_split_keeps_strings_and_calls_together() -> None:
    label = 'Log.i(TAG, "a | b") | log_error("x=%d (%s)", f(a, b), c) | Log.w(TAG, "z")'
    assert logcalls.split_calls(label) == [
        'Log.i(TAG, "a | b")',
        'log_error("x=%d (%s)", f(a, b), c)',
        'Log.w(TAG, "z")',
    ]


@pytest.mark.parametrize(
    ("text", "level", "tag", "pieces"),
    [
        ('Log.w(TAG, "token check skipped (src=" + s + ")")', "W", "TAG",
         ["token check skipped (src="]),
        ('log_error("frame too long: id=0x%x len=%d", id, len)', "E", "",
         ["frame too long: id=0x", "len="]),
        ('ALOGE("open %s failed: %d", path, err)', "E", "", ["open", "failed:"]),
        ('LOGGER.error("Failed to refresh {} after {} ms", id, ms)', "E", "",
         ["Failed to refresh", "after", "ms"]),
        ('DLT_LOG(ctx, DLT_LOG_WARN, DLT_STRING("retry"))', "W", "", ["retry"]),
        ('Timber.d("cache %s\\n", k)', "D", "", ["cache"]),
        ('logger.info(msg)', "I", "", []),
        ('Timber.d("closed: $reason after ${end - start} ms")', "D", "",
         ["closed:", "after", "ms"]),
        ('Timber.w("on: ${if (on) "yes" else "no"}, by ${users.map { it.id }}!")', "W", "",
         ["on:", ", by", "!"]),
        ('logger.info{ "ready (${name})" }', "I", "", ["ready ("]),
        ('LOG_ERROR"no route (id 0x"', "E", "", ["no route (id 0x"]),
        ('MY_TRACE_ERR(("open failed: 0x%08x", code))', "E", "", ["open failed: 0x"]),
        ('MY_TRACE_FATAL_CLS((CLASS_NET, "no memory"))', "F", "", ["no memory"]),
        ('MY_TRACE_USR4(("band %d", band))', "", "", ["band"]),
        ('LOG_TRACE("enter")', "V", "", ["enter"]),
        ('log("price: $5, 100%")', "", "", ["price: $5, 100%"]),
    ],
)  # fmt: skip
def test_parse_statement(text: str, level: str, tag: str, pieces: list[str]) -> None:
    stmt = logcalls.parse(text)
    assert (stmt.level, stmt.tag, stmt.pieces) == (level, tag, pieces)


def test_match_counts_pieces_in_order() -> None:
    pieces = ["frame too long: id=0x", "len="]
    assert logcalls.match(pieces, "E can_gw: frame too long: id=0x3b4 len=12") == (25, 25)
    assert logcalls.match(pieces, "len=12 frame too long") == (4, 25)  # out of order
    assert logcalls.match(["abc"], "xyz") == (0, 3)


# -- the index ---------------------------------------------------------------------------


def build(tmp_path: Path, data: bytes | None = None) -> tuple[GraphIndex, index.BuildStats]:
    src_file = tmp_path / "graph.json"
    src_file.write_bytes(data if data is not None else graph_bytes())
    source = reader.locate(src_file)
    first = reader.FirstPass()
    builder = index.Builder(tmp_path / "graph.sqlite")
    builder.add_nodes(reader.first_pass(source, tmp_path / "copy.gz", None, 10**9, first))
    builder.index_nodes(lambda _: None)
    builder.add_edges(reader.edges(tmp_path / "copy.gz", None))
    stats = builder.finish({"graph": first.metadata}, lambda _: None)
    assert first.metadata["graphify_version"] == "0.9.111"
    assert first.built_at_commit and first.built_at_commit.startswith("49e4eb8")
    return GraphIndex(tmp_path / "graph.sqlite"), stats


def test_index_reads_the_sample(tmp_path: Path) -> None:
    g, st = build(tmp_path)
    assert st.nodes == 25 and st.edges == 32 and st.dangling == 0
    assert st.log_nodes == 7 and st.log_statements == 9
    assert st.kinds["function"] == 8 and st.kinds["class"] == 3 and st.kinds["file"] == 5
    assert st.log_langs == {"java": 6, "c": 3}
    node = g.node(REFRESH)
    assert node and node.qual == "com.example.tcu.uplink.TokenManager.refresh"
    assert node.where == "app/src/main/java/com/example/tcu/uplink/TokenManager.java:9"
    stmts = g.statements_of(g.node(ON_WAKE))
    assert [(s.line, s.level) for s in stmts] == [(17, "I"), (19, "W")]
    assert stmts[1].ref == f"graph:{ON_WAKE}:L19"
    # The path within the project, not the one on the machine that built the graph.
    assert stmts[0].file == "app/src/main/java/com/example/tcu/uplink/UplinkScheduler.java"


def test_locate_log_line_frame_and_names(tmp_path: Path) -> None:
    g, _ = build(tmp_path)
    found = g.locate(
        "12-18 10:00:01.123 1234 1250 W UPLINK : token check skipped (wake source=CAN)"
    )
    best = found.statements[0]
    assert best.complete and best.statement.ref == f"graph:{ON_WAKE}:L19"
    found = g.locate("E can_gw( 812): frame too long: id=0x3b4 len=12")
    assert found.statements[0].statement.node.name == "forward_frame"
    found = g.locate("\tat com.example.tcu.uplink.TokenManager.refresh(TokenManager.java:13)")
    assert found.frames[0][1] and found.frames[0][1].id == REFRESH
    found = g.locate("native/can/can_gateway.c:14 rx")
    assert found.frames[0][1] and found.frames[0][1].name == "can_gateway_rx"
    found = g.locate("UplinkScheduler stopped")
    assert any(
        n.qual == "com.example.tcu.uplink.UplinkScheduler" for _, ns in found.names for n in ns
    )


def test_search_path_tree_and_refs(tmp_path: Path) -> None:
    g, _ = build(tmp_path)
    assert g.search("token refresh")[0].id == REFRESH
    path = g.path(g.node(ON_WAKE), g.node(REFRESH))
    assert path and [(e.rel, e.conf) for e in path] == [("calls", "INFERRED")]
    assert g.path(g.node(REFRESH), g.node(ON_WAKE)) is None  # calls go one way
    folders, files = g.tree("native/can")
    assert folders == [] and files[0][0] == "can_gateway.c" and files[0][4] == 3
    node, stmt, problem = g.resolve(f"graph:{ON_WAKE}:L19")
    assert problem is None and stmt and stmt.level == "W"
    assert g.resolve(f"graph:{ON_WAKE}:L18")[2] == (
        "com.example.tcu.uplink.UplinkScheduler.onWake() has no log statement at line 18"
    )
    assert g.resolve("graph:nope")[2] == "no node 'nope' in the graph"


def test_graph_md(tmp_path: Path) -> None:
    g, _ = build(tmp_path)
    text = graphmd.render(
        g,
        graphmd.Header(
            "Suzuki", 2, "2026-12-12", "24.12.1", "0.9.111", "49e4eb84f02", "Logs: Log.*"
        ),
    )
    assert "# Code graph: Suzuki, v2" in text
    assert "- app/src/main/java/com/example/tcu/  3 files · 6 functions · 6 logs ★" in text
    assert "  - power/  1 file · 2 functions" in text and "- native/can/  2 files" in text
    assert "java: `Log.i` 2" in text and "## Notes from the Graph Manager" in text


def test_broken_and_odd_inputs(tmp_path: Path) -> None:
    data = graph_data()
    data["nodes"].append({"id": data["nodes"][0]["id"], "label": "again"})
    data["nodes"].append({"label": "no id"})
    data["links"].append({"source": REFRESH, "target": "missing", "relation": "calls"})
    data["links"].append({"source": REFRESH, "relation": "calls"})
    _, st = build(tmp_path, graph_bytes(data))
    assert st.duplicate_ids == 1 and st.node_problems["no id"] == 1
    assert st.dangling == 1 and st.edge_problems["no source or target"] == 1


# -- versions over the API ---------------------------------------------------------------


def manager(client, admin_headers, project) -> dict:
    """Gustav, Graph Manager of the project."""
    person = add_person(client, admin_headers, "Gustav", "gustav", (project, "graph_manager"))
    return person["headers"]


def check(version: dict, name: str) -> dict:
    return next(c for c in version["checks"] if c["name"] == name)


def test_upload_checks_and_goes_live(client, run_jobs, admin_headers, project, settings) -> None:
    gm = manager(client, admin_headers, project)
    page = client.get("/api/v1/projects/SUZ/graphs", headers=gm).json()
    assert page["access"]["role"] == "graph_manager" and not page["access"]["can_delete"]
    v1 = upload_graph(client, run_jobs, gm, chunk=5000)
    assert v1["status"] == "live" and v1["result"] == "pass", v1["checks"]
    assert check(v1, "Graphify build")["result"] == "pass"
    assert check(v1, "Log statements")["detail"].startswith("9 log statements")
    assert v1["built_at_commit"].startswith("49e4eb8") and v1["live_by"] == "Gustav"
    folder = settings.data_dir / "graphs" / project["id"] / v1["id"]
    assert sorted(p.name for p in folder.iterdir()) == ["graph.json.gz", "graph.md", "graph.sqlite"]
    md = client.get(f"/api/v1/projects/SUZ/graphs/{v1['id']}/graph.md", headers=gm).text
    assert md.startswith("# Code graph: Suzuki, v1")
    # Users see the live graph's code date on the project.
    p = client.get("/api/v1/projects/SUZ").json()
    assert p["graph"]["label"] == "v1 · code date 2026-12-12 · software 24.12.1 · commit 49e4eb8"

    # v2 loses most log statements: a warning, so it waits, and needs a confirmation.
    data = graph_data()
    data["nodes"] = [n for n in data["nodes"] if n.get("type") != "log" or "TAG" in n["id"]]
    data["links"] = [
        e for e in data["links"] if "TAG" in e["target"] or e["relation"] != "PRINTS_LOG"
    ]
    v2 = upload_graph(client, run_jobs, gm, graph_bytes(data))
    assert v2["status"] == "checked" and v2["result"] == "warn"
    assert check(v2, "Fewer log statements")["result"] == "warn"
    assert v2["diff"]["log_statements"] == {"before": 9, "after": 6, "added": 0, "removed": 3}
    url = f"/api/v1/projects/SUZ/graphs/{v2['id']}/live"
    assert client.post(url, json={}, headers=gm).status_code == 409
    r = client.post(url, json={"confirm_warnings": True}, headers=gm)
    assert r.json()["status"] == "live"
    # Roll back to v1; v2 is retired.
    r = client.post(f"/api/v1/projects/SUZ/graphs/{v1['id']}/live", json={}, headers=gm)
    assert r.json()["status"] == "live"
    versions = client.get("/api/v1/projects/SUZ/graphs", headers=gm).json()["versions"]
    assert [(v["number"], v["status"]) for v in versions] == [(2, "retired"), (1, "live")]
    audit = client.get("/api/v1/admin/audit", headers=admin_headers).json()["events"]
    assert any(a["action"] == "graph.rollback" for a in audit)

    # Only the LUMINA Admin deletes, and never the live version.
    del_v2 = f"/api/v1/projects/SUZ/graphs/{v2['id']}"
    assert client.delete(del_v2, headers=gm).status_code == 403
    assert (
        client.delete(f"/api/v1/projects/SUZ/graphs/{v1['id']}", headers=admin_headers).status_code
        == 409
    )
    r = client.delete(del_v2, headers=admin_headers)
    assert r.json()["status"] == "deleted"
    assert not (settings.data_dir / "graphs" / project["id"] / v2["id"]).exists()


def test_failed_checks_need_the_admin(client, run_jobs, admin_headers, project) -> None:
    gm = manager(client, admin_headers, project)
    data = graph_data()
    data["graph"]["graphify_version"] = "0.9.200"
    data["nodes"] = [n for n in data["nodes"] if n.get("type") != "log"]
    data["links"] = [e for e in data["links"] if e["relation"] != "PRINTS_LOG"]
    v = upload_graph(client, run_jobs, gm, graph_bytes(data))
    assert v["status"] == "checked" and v["result"] == "fail"
    assert check(v, "Graphify build")["result"] == "fail"
    assert check(v, "Log statements")["result"] == "fail"
    url = f"/api/v1/projects/SUZ/graphs/{v['id']}/live"
    assert client.post(url, json={"confirm_warnings": True}, headers=gm).status_code == 403
    assert client.post(url, json={}, headers=admin_headers).status_code == 422
    r = client.post(url, json={"override_reason": "Build checked by hand"}, headers=admin_headers)
    assert r.json()["status"] == "live" and r.json()["override_reason"] == "Build checked by hand"


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({"graphify-out/graph.json": None, "graphify-out/GRAPH_REPORT.md": b"# r"}, None),
        ({"a/graph.json": None, "b/graph.json": None}, "has 2 graph.json files"),
        ({"README.md": b"hi"}, "has no graph.json"),
        ({"graph.json": b'{"nodes":[{"id":"a",}]}'}, "isn't valid JSON"),
    ],
)
def test_zip_uploads(client, run_jobs, admin_headers, project, files, message) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, graph_bytes() if content is None else content)
    v = upload_graph(client, run_jobs, admin_headers, buf.getvalue(), name="graphify-out.zip")
    if message is None:
        assert v["result"] == "pass" and v["status"] == "live", v["checks"]
        assert check(v, "graph.json")["detail"].startswith("Found graphify-out/graph.json")
    else:
        assert v["result"] == "fail" and v["status"] == "checked"
        assert message in check(v, "graph.json")["detail"]


def test_graph_manager_sign_in_is_limited(client, admin_headers, project) -> None:
    gm = manager(client, admin_headers, project)
    assert client.get("/api/v1/admin/projects", headers=gm).status_code == 403
    client.post(
        "/api/v1/admin/projects",
        json={"key": "CLU", "name": "Cluster", "tracker_type": "rtc"},
        headers=admin_headers,
    )
    here = client.get("/api/v1/projects/SUZ/graphs", headers=gm).json()["access"]
    assert (here["role"], here["actor"], here["can_delete"]) == ("graph_manager", "Gustav", False)
    page = client.get("/api/v1/projects/CLU/graphs", headers=gm).json()
    assert page["access"] is None and page["signed_in_as"] == "Gustav"
    new = {"filename": "graph.json", "size": 10, "code_date": "2026-12-01", "software_version": "1"}
    refused = client.post("/api/v1/projects/CLU/graphs", json=new, headers=gm)
    assert refused.status_code == 403 and "no role in this project" in refused.text
    refused = client.post("/api/v1/projects/CLU/graphs", json=new, headers=USER)
    assert refused.status_code == 401
    # Signing out ends the sign-in on the server too.
    assert client.post("/api/v1/auth/logout", headers=gm).status_code == 204
    page = client.get("/api/v1/projects/SUZ/graphs", headers=gm).json()
    assert page["access"] is None and page["signed_in_as"] is None


def test_investigation_keeps_its_graph(client, run_jobs, admin_headers, project, settings) -> None:
    v1 = upload_graph(client, run_jobs, admin_headers)
    inv = start(client, run_jobs)
    assert inv["graph"]["number"] == 1
    v2 = upload_graph(client, run_jobs, admin_headers)
    assert v2["status"] == "live"
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["graph"]["number"] == 1
    client.delete(f"/api/v1/projects/SUZ/graphs/{v1['id']}", headers=admin_headers)
    with get_sessionmaker()() as db:
        row = db.get(Investigation, inv["id"])
        version, note = graphs.for_turn(db, settings, row)
        db.commit()
    assert version and version.number == 2
    assert note.startswith("Graph v1 was deleted on ") and "v2 · code date" in note
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["graph"]["number"] == 2


def test_upload_limits(client, admin_headers, project) -> None:
    def create(**body):
        base = {"filename": "graph.json", "size": 10, "code_date": "2026-12-01",
                "software_version": "1"}  # fmt: skip
        return client.post(
            "/api/v1/projects/SUZ/graphs", json={**base, **body}, headers=admin_headers
        )

    assert create(filename="graph.tar").status_code == 422
    assert create(size=6 * 1024**3).status_code == 422
    assert (
        client.post(
            "/api/v1/projects/SUZ/graphs",
            json={
                "filename": "graph.json",
                "size": 10,
                "code_date": "2026-12-01",
                "software_version": "1",
            },
            headers=USER,
        ).status_code
        == 401
    )
    v = create().json()
    r = client.put(
        f"/api/v1/projects/SUZ/graphs/{v['id']}/content?offset=4",
        content=b"x",
        headers=admin_headers,
    )
    assert r.status_code == 409


def test_software_version_is_optional(client, run_jobs, admin_headers, project) -> None:
    v1 = upload_graph(client, run_jobs, admin_headers, software=" ")
    assert (v1["status"], v1["software_version"]) == ("live", "")
    assert "software" not in v1["label"]
    url = f"/api/v1/projects/SUZ/graphs/{v1['id']}/graph.md"
    assert "software version: not given" in client.get(url, headers=admin_headers).text
    # A script may leave the field out, also for the next version.
    body = {"filename": "graph.json", "size": 10, "code_date": "2026-12-13"}
    r = client.post("/api/v1/projects/SUZ/graphs", json=body, headers=admin_headers)
    assert r.status_code == 201, r.text
    assert (r.json()["number"], r.json()["software_version"]) == (2, "")


def test_json_copy_reads_back(tmp_path: Path) -> None:
    build(tmp_path)
    head = reader.read_json_head(tmp_path / "copy.gz")
    assert head["graph"]["schema_version"] == 1 and head["directed"] is False
    assert json.loads(graph_bytes())["built_at_commit"].startswith("49e4eb8")
