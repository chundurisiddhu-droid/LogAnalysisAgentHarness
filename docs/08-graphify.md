# 08 – Graphify integration

## What Graphify is (as we understand it, Q G-1)

[Graphify](https://github.com/Graphify-Labs/graphify) (PyPI `graphifyy`) turns
a codebase and its docs into a **knowledge graph**. It writes a
`graphify-out/` folder with:

| File | Content |
|------|---------|
| `graph.json` | The graph: nodes, edges (`links`), hyperedges. NetworkX node-link format. |
| `GRAPH_REPORT.md` | Human/agent-readable summary: key ("god") nodes, communities, surprising links |
| `graph.html` | Interactive visualisation |
| others | cache, manifest, cost files (not needed by LUMINA) |

Fields in `graph.json` (from Graphify's schema):

| Element | Fields |
|---------|--------|
| Node | `id`, `label`, `file_type` (`code`, `document`, `paper`, `image`, `rationale`, `concept`), `source_file`, `source_location`, `community`, extra attributes |
| Edge | `source`, `target`, `relation` (e.g. calls, imports, defines), `confidence` (`EXTRACTED` / `INFERRED` / `AMBIGUOUS`), `confidence_score`, `source_file`, `weight` |
| Top level | `nodes`, `links` (or `edges`), `hyperedges`, metadata such as `built_at_commit` |

**Why it matters:** logs say *what happened* (class names, logger names, error
messages, stack frames). The graph says *where that is in the code and what
it is connected to*. Combining them gives "the failure starts in
`TokenManager.refresh()`, which is called by `UplinkScheduler.onWake()`…".

## Upload → index → activate

```
Admin uploads graphify-out.zip
      │
      ▼
1. Store zip (object storage), create GraphVersion(status=uploaded)
2. Extract safely; find graph.json (root or graphify-out/); also GRAPH_REPORT.md
3. Validate: JSON parses, required node/edge fields, size limits, no dangling edges (warn)
4. Index (background job, progress %):
     • GraphNode / GraphEdge tables (bulk COPY)
     • text search on label, norm_label, source_file (+ trigram for fuzzy names)
     • lookup keys for log correlation (see below)
     • degree / community stats, top nodes
5. Diff with the active version → change summary
6. status=ready → Admin reviews → Activate (previous → archived)
```

Indexing makes agent lookups fast (milliseconds) instead of loading and
parsing a large JSON file for every run (AD-5).

### Index details (proposal)

| Index | Used for |
|-------|----------|
| B-tree on `(graph_version_id, node_id)` | Get node by ID |
| Full-text + trigram on `label`, `norm_label` | `graph_search("token refresh")`, fuzzy class names |
| `source_file` (+ path suffix) | Map a file name from a stack frame (`TokenManager.java:212`) to nodes |
| **Symbol keys**: qualified name, simple name, `Class.method` | Map stack frames / logger names (`com.suzuki.tcu.uplink.TokenManager`) to nodes |
| Edges by `(source)` and `(target)` with relation | Neighbours, callers/callees, paths |
| Embeddings (later, `pgvector`) | Match free-text error messages to code/docs semantically |

### Delta updates (Q G-2)

The requirement "whenever there is a delta update in Graphify, update the
graph" can mean two things:

| Option | How | Proposal |
|--------|-----|----------|
| **A. Full upload, automatic diff** | Admin uploads the new full `graphify-out.zip`. LUMINA indexes it as a new version and computes the delta itself. | ✅ Start here: simple and safe |
| **B. Delta upload** | Upload only changed parts and merge into the active version | Later, only if graphs are too large to re-upload |
| **C. CI push** | Pipeline runs `graphify --update` and calls the LUMINA API to upload | Later (FR-76) |

The change summary shows nodes and edges added, removed and changed, the files
affected, and the commit before and after.

### Versions and analyses

- One **active** version per project (or per repo if a project has several repos, Q G-4).
- A run pins the graph version at start. The report shows "Graph v7 (commit a1b2c3d)".
- Older versions are kept (Q G-5 for how many). Rollback means activating an older version.
- Bug on an older software release (Q G-3): the user may choose the graph version that matches the software version in the ticket.

## Agent graph tools

| Tool | Input | Returns |
|------|-------|---------|
| `graph_overview` | — | Stats, top nodes, communities, excerpt of `GRAPH_REPORT.md` |
| `graph_search` | text, optional `file_type`, limit | Ranked nodes with label, file and location |
| `graph_node` | node id | Node details plus a few top neighbours |
| `graph_neighbors` | node id, relation filter, direction, depth (≤ 2) | Connected nodes and edges, with confidence |
| `graph_path` | from, to | Shortest path(s) with relations and confidence |
| `graph_locate` | stack frame, logger name, file:line, or error text | Best-matching nodes with a match score and reason |
| `graph_community` | community id | Members (capped) |

All outputs are **capped** (e.g. 50 nodes) and always include the node ID and
`source_file:location`, so the report can cite them.

## How correlation works (analysis side)

1. Extract **anchors** from logs: stack frames, logger/class names, thread
   names, component tags, distinctive error strings.
2. `graph_locate` each anchor → candidate code nodes.
3. Expand with `graph_neighbors` / `graph_path` to see how failing components connect (caller chains, shared dependencies).
4. Check the hypothesis against the logs (do the connected components log errors in the right order?).
5. The report shows a **"Code involved"** section and a small path diagram.

Edges marked `INFERRED` or `AMBIGUOUS` are shown as such and are never used as
the only evidence for a conclusion.

## Open points

Q G-1 … G-8 in [15-open-questions.md](15-open-questions.md): which Graphify,
graph sizes, delta meaning, one graph or several per project, versions per
software release, who can upload, retention, `graph.html` display.
