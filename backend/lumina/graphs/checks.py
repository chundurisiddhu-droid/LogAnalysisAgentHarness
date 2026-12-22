"""The checks every uploaded graph goes through (F-6): pass, warning or fail.

A failed check blocks making the version live (only the LUMINA Admin can override, with
a reason). A warning needs a confirmation. "Info" lines describe the graph.
"""

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lumina.graphs.index import BuildStats

# Graphify builds LUMINA has tested (F-6, G-12). graph.json says only the Graphify
# version, so PR #1875's build shows as the version it is based on; its log statements
# are what tells it apart, and the logging check fails without them.
TESTED_BUILDS = {
    "0.9.111": "Graphify 0.9.111 with PR #1875's log extraction (commit e357907, 30 Oct 2026)",
}
BIG_DROP = 0.2  # 20% fewer nodes or log statements than the live graph is a warning
ORDER = {"fail": 3, "warn": 2, "pass": 1, "info": 0}


@dataclass
class Results:
    items: list[dict[str, str]] = field(default_factory=list)
    diff: dict[str, Any] | None = None

    def add(self, area: str, name: str, result: str, detail: str) -> None:
        self.items.append({"area": area, "name": name, "result": result, "detail": detail})

    @property
    def result(self) -> str:
        worst = max((ORDER[i["result"]] for i in self.items), default=1)
        return {3: "fail", 2: "warn"}.get(worst, "pass")


def _n(x: int) -> str:
    return f"{x:,}"


def _top(counter: dict[str, int], k: int = 8) -> str:
    items = sorted(counter.items(), key=lambda kv: -kv[1])[:k]
    return ", ".join(f"{name} {_n(v)}" for name, v in items) or "none"


def file_failure(message: str) -> Results:
    r = Results()
    r.add("File", "graph.json", "fail", message)
    return r


def run(
    stats: BuildStats,
    *,
    found_in: str,
    json_size: int,
    graphify_version: str,
    schema_version: Any,
    built_at_commit: str | None,
    new_index: Path,
    live_index: Path | None,
    live_number: int | None,
) -> Results:
    r = Results()
    r.add("File", "graph.json", "pass", f"Found {found_in} ({json_size / 1024**2:,.1f} MB).")
    r.add("File", "JSON", "pass", "graph.json reads as valid JSON.")

    if not graphify_version:
        r.add("Build", "Graphify build", "fail", "graph.json doesn't say which Graphify wrote it.")
    elif graphify_version in TESTED_BUILDS:
        r.add("Build", "Graphify build", "pass", TESTED_BUILDS[graphify_version])
    else:
        tested = ", ".join(TESTED_BUILDS)
        r.add(
            "Build",
            "Graphify build",
            "fail",
            f"Graphify {graphify_version} isn't tested with LUMINA yet (tested: {tested}).",
        )
    if schema_version not in (None, 1):
        r.add("Build", "Schema", "warn", f"graph.json schema version {schema_version}, not 1.")

    # -- structure
    missing = sum(stats.node_problems.values())
    no_id = stats.node_problems.get("no id", 0)
    if stats.nodes == 0:
        r.add("Structure", "Nodes", "fail", "The graph has no nodes.")
    elif no_id:
        r.add("Structure", "Nodes", "fail", f"{_n(no_id)} nodes have no id.")
    else:
        detail = f"{_n(stats.nodes)} nodes, all with an id."
        if missing:
            detail += f" {_n(missing)} have no label (the id is used)."
        r.add("Structure", "Nodes", "pass", detail)
    edge_missing = sum(stats.edge_problems.values())
    if edge_missing:
        r.add(
            "Structure",
            "Edges",
            "fail",
            f"{_n(edge_missing)} edges lack a source, target or relation: "
            + _top(dict(stats.edge_problems)),
        )
    else:
        r.add("Structure", "Edges", "pass", f"{_n(stats.edges)} edges with source and target.")
    if stats.duplicate_ids:
        r.add(
            "Structure",
            "Duplicate IDs",
            "warn",
            f"{_n(stats.duplicate_ids)} node IDs appear more than once; the first is kept.",
        )
    else:
        r.add("Structure", "Duplicate IDs", "pass", "Every node ID is unique.")
    if stats.dangling:
        share = stats.dangling / max(stats.edges, 1)
        r.add(
            "Structure",
            "Edges to missing nodes",
            "warn",
            f"{_n(stats.dangling)} edges ({share:.1%}) point to a node that isn't in the graph; "
            "they are left out.",
        )
    else:
        r.add("Structure", "Edges to missing nodes", "pass", "Every edge joins two nodes.")
    if stats.self_loops:
        r.add(
            "Structure",
            "Self-loops",
            "info",
            f"{_n(stats.self_loops)} edges join a node to itself.",
        )

    # -- content
    r.add("Content", "Node kinds", "info", _top(dict(stats.kinds)))
    r.add("Content", "Relations", "info", _top(dict(stats.relations), 10))
    r.add(
        "Content",
        "Files",
        "info",
        f"{_n(stats.files)} source files; {_n(stats.functions)} functions.",
    )
    r.add("Content", "Languages", "info", _top(dict(stats.langs)))
    r.add("Content", "Edge confidence", "info", _top(dict(stats.confidence)))
    if built_at_commit:
        r.add("Content", "Commit", "pass", f"Built at commit {built_at_commit[:12]}.")
    else:
        r.add("Content", "Commit", "warn", "graph.json has no built_at_commit.")
    if stats.optional:
        r.add("Content", "Optional fields", "info", _top(dict(stats.optional)))
    else:
        r.add(
            "Content",
            "Optional fields",
            "info",
            "No signatures, return types, line ranges or log templates.",
        )

    # -- logging
    if stats.log_statements == 0:
        r.add(
            "Logging",
            "Log statements",
            "fail",
            "No log statements (PRINTS_LOG edges). Build the graph with --enable-logging.",
        )
    else:
        share = stats.functions_logging / max(stats.functions, 1)
        r.add(
            "Logging",
            "Log statements",
            "pass",
            f"{_n(stats.log_statements)} log statements in {_n(stats.log_nodes)} log nodes; "
            f"{share:.0%} of functions log.",
        )
        r.add("Logging", "Per language", "info", _top(dict(stats.log_langs)))
        r.add("Logging", "Levels", "info", _top(dict(stats.log_levels)))
    if stats.logs_on_files:
        share = stats.logs_on_files / max(stats.log_statements, 1)
        r.add(
            "Logging",
            "Outside functions",
            "warn" if share > 0.1 else "info",
            f"{_n(stats.logs_on_files)} log statements ({share:.0%}) are attached to a file, "
            "not a function: Graphify found no enclosing function.",
        )
    if stats.log_statements_no_text:
        r.add(
            "Logging",
            "Without text",
            "info",
            f"{_n(stats.log_statements_no_text)} log statements have no literal text, so "
            "runtime lines can't be matched to them.",
        )
    if stats.log_nodes_unlinked:
        r.add(
            "Logging",
            "Unlinked log nodes",
            "warn",
            f"{_n(stats.log_nodes_unlinked)} log nodes have no PRINTS_LOG edge.",
        )
    if stats.log_edges_not_to_log:
        r.add(
            "Logging",
            "PRINTS_LOG targets",
            "warn",
            f"{_n(stats.log_edges_not_to_log)} PRINTS_LOG edges point to a node that isn't a log.",
        )

    # -- compared with the live graph
    if live_index is None or not live_index.is_file():
        r.add("Compared with live", "Live graph", "info", "The project has no live graph yet.")
    else:
        r.diff = compare(new_index, live_index)
        r.diff["compared_to"] = live_number
        d = r.diff
        for what in ("files", "nodes", "edges", "log_statements"):
            x = d[what]
            r.add(
                "Compared with live",
                what.replace("_", " ").capitalize(),
                "info",
                f"v{live_number}: {_n(x['before'])} → {_n(x['after'])}; added {_n(x['added'])}, "
                f"removed {_n(x['removed'])}"
                + (f", changed {_n(x['changed'])}" if "changed" in x else ""),
            )
        for what, label in (("nodes", "nodes"), ("log_statements", "log statements")):
            before, after = d[what]["before"], d[what]["after"]
            if before and after < before * (1 - BIG_DROP):
                r.add(
                    "Compared with live",
                    f"Fewer {label}",
                    "warn",
                    f"{(before - after) / before:.0%} fewer {label} than live v{live_number}. "
                    "Check that the whole code base was graphed.",
                )
    return r


def compare(new: Path, live: Path) -> dict[str, Any]:
    db = sqlite3.connect(f"file:{new}?mode=ro", uri=True)
    try:
        db.execute("ATTACH DATABASE ? AS live", (f"file:{live}?mode=ro",))
    except sqlite3.OperationalError:
        db.close()
        db = sqlite3.connect(f"file:{new}?mode=ro", uri=True)
        db.execute("ATTACH DATABASE ? AS live", (str(live),))

    def one(sql: str) -> int:
        return int(db.execute(sql).fetchone()[0] or 0)

    try:
        out: dict[str, Any] = {}
        out["nodes"] = {
            "before": one("SELECT count(*) FROM live.nodes"),
            "after": one("SELECT count(*) FROM main.nodes"),
            "added": one(
                "SELECT count(*) FROM main.nodes m WHERE NOT EXISTS "
                "(SELECT 1 FROM live.nodes l WHERE l.id = m.id)"
            ),
            "removed": one(
                "SELECT count(*) FROM live.nodes l WHERE NOT EXISTS "
                "(SELECT 1 FROM main.nodes m WHERE m.id = l.id)"
            ),
            "changed": one(
                "SELECT count(*) FROM main.nodes m JOIN live.nodes l ON l.id = m.id "
                "WHERE l.sig != m.sig"
            ),
        }
        out["edges"] = {
            "before": one("SELECT count(*) FROM live.edges"),
            "after": one("SELECT count(*) FROM main.edges"),
            "added": one(
                "SELECT count(*) FROM main.edges m WHERE NOT EXISTS "
                "(SELECT 1 FROM live.edges l WHERE l.k = m.k)"
            ),
            "removed": one(
                "SELECT count(*) FROM live.edges l WHERE NOT EXISTS "
                "(SELECT 1 FROM main.edges m WHERE m.k = l.k)"
            ),
        }
        out["log_statements"] = {
            "before": one("SELECT count(*) FROM live.logs"),
            "after": one("SELECT count(*) FROM main.logs"),
            "added": one(
                "SELECT count(*) FROM main.logs m WHERE NOT EXISTS "
                "(SELECT 1 FROM live.logs l WHERE l.k = m.k)"
            ),
            "removed": one(
                "SELECT count(*) FROM live.logs l WHERE NOT EXISTS "
                "(SELECT 1 FROM main.logs m WHERE m.k = l.k)"
            ),
        }
        out["files"] = {
            "before": one("SELECT count(*) FROM live.files"),
            "after": one("SELECT count(*) FROM main.files"),
            "added": one(
                "SELECT count(*) FROM main.files m WHERE NOT EXISTS "
                "(SELECT 1 FROM live.files l WHERE l.path = m.path)"
            ),
            "removed": one(
                "SELECT count(*) FROM live.files l WHERE NOT EXISTS "
                "(SELECT 1 FROM main.files m WHERE m.path = l.path)"
            ),
            "changed": one(
                "SELECT count(*) FROM main.files m JOIN live.files l ON l.path = m.path "
                "WHERE l.checksum != m.checksum"
            ),
        }
        out["changed_files"] = [
            {"path": p, "change": c}
            for p, c in db.execute(
                "SELECT path, 'added' FROM main.files m WHERE NOT EXISTS "
                "(SELECT 1 FROM live.files l WHERE l.path = m.path) "
                "UNION ALL SELECT path, 'removed' FROM live.files l WHERE NOT EXISTS "
                "(SELECT 1 FROM main.files m WHERE m.path = l.path) "
                "UNION ALL SELECT m.path, 'changed' FROM main.files m JOIN live.files l "
                "ON l.path = m.path WHERE l.checksum != m.checksum ORDER BY 1 LIMIT 200"
            ).fetchall()
        ]
        return out
    finally:
        db.close()
