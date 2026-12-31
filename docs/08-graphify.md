# 08 – Graphify integration

## What Graphify is

> **Decision (17 Dec 2026):** all LUMINA projects build their graphs with
> Graphify **including Ajith KSR's log-statement extraction** (PR #1875,
> `--enable-logging`). LUMINA's indexer, agent tools and reports are designed
> around graphs that contain `PRINTS_LOG` log nodes.
>
> **Pinned build (17 Dec 2026):** the **30 Oct 2026** commit of PR #1875,
> `e35790762179df6e89222b31e93d6dafff2e4a8d` ("feat(logging): generic
> configuration-driven AST logging extraction"). It is based on Graphify
> **0.9.111** (parent `480b61e`). Install it, for example, with:
> `pip install "git+https://github.com/Graphify-Labs/graphify@e35790762179df6e89222b31e93d6dafff2e4a8d"`.
> LUMINA validates and indexes the `graph.json` format produced by this build.
> Moving to a newer build (or the official release once merged) is a deliberate,
> tested change.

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
| Log node (PR #1875) | `type: "log"`, `label` = log call source text; edge `relation: "PRINTS_LOG"` from the enclosing function, `metadata.lines` |

**Why it matters:** logs say *what happened* (class names, logger names, error
messages, stack frames). The graph says *where that is in the code and what
it is connected to*. Combining them gives "the failure starts in
`TokenManager.refresh()`, which is called by `UplinkScheduler.onWake()`…".

## Log statements in the graph (Ajith KSR's extension, PR #1875)

Ajith KSR (`ajithksr`) added **log-statement extraction** to Graphify in
[PR #1875](https://github.com/Graphify-Labs/graphify/pull/1875),
*"feat: make AST logging extraction opt-in via CLI toggle"*.

| | |
|---|---|
| Opened | 14 Jul 2026 |
| Latest commit | 30 Oct 2026 (rebased onto Graphify 0.9.111/0.9.112) |
| Last activity | 17 Nov 2026 (5 comments) |
| Status | **Open, not merged.** Not in the latest release (`graphifyy` 0.9.130). |
| Size | +1,301 / −16 lines, new module `graphify/generic_logger.py`, 696 lines of tests |

**What it does**

- New flags: `graphify extract . --enable-logging [--logging-config logging_config.yaml]` (also for `update`). Off by default.
- Uses Tree-sitter queries to find logging calls in **Java, Kotlin, C, C++**.
  Defaults: objects named `log`, `logger` or `timber` (Java/Kotlin), and functions named `log_*` (C/C++). Rules can be changed per language in a YAML file, e.g. to add `ALOGE`, `DLT_LOG` or company macros.
- Finds the enclosing function/method (and class) of each log call, and links it in the graph:

```
function/method node ──PRINTS_LOG──▶ log node
```

- **Log node**: `type: "log"`, `label`/`id` = the log call's source text, e.g.
  `Log.w(TAG, "token check skipped (wake source=" + src + ")")`. All log calls
  in one function are merged into one node, joined by ` | `.
- **Edge**: `relation: "PRINTS_LOG"`, `confidence: "EXTRACTED"`,
  `source_location: "L<first line>"`, `metadata: {file, lang, lines: [all line numbers]}`.
  `metadata.file` is the whole path on the machine that built the graph, so LUMINA takes the edge's `source_file`, which is the
  path within the project.
- `PRINTS_LOG` edges are left out of community clustering and "god node" ranking, so log calls don't distort the graph's structure.

**Why this matters for LUMINA**

This is exactly the missing link between runtime logs and code. Instead of
guessing from class or logger names, LUMINA can match a **runtime log line**
to the **log statement in the code that printed it**, then to its function
and its callers:

```
"WARN [UPLINK] token check skipped (wake source=CAN)"        (runtime log line)
   └─ matches log node  Log.w(TAG, "token check skipped (wake source=" + src + ")")
        └─ PRINTS_LOG ◀─ UplinkScheduler.onWake  (UplinkScheduler.java:88)
             └─ callers / callees via normal graph edges
```

**What LUMINA's indexer must do with it**

1. **Split** merged log nodes (` | `) into one row per log statement, with its own line number from `metadata.lines`.
2. **Parse** each statement into level (`w`, `error`…), tag/logger, and the
   **literal text fragments** (`"token check skipped (wake source="`), dropping variables, `+`, `%s`, `{}`, `$name`, `${…}`.
3. **Index** the fragments (full-text + trigram) so `graph_locate` can match a
   runtime line by its fixed text, even though variables differ.
4. Return matches with a score. Several functions can print the same text,
   so the agent must check the candidates with the timeline and call paths.

**Risks / limitations**

- **Not merged.** We use the pinned 30 Oct commit above. If the PR changes or is merged with a different format, we re-test before switching. A PR branch can be force-pushed, so keep our own copy (fork or wheel) of that commit.
- Only Java, Kotlin, C and C++. Python, JS and Go code produce no log nodes.
- Log text built at runtime (string builders, message IDs, translated
  resources, macros that wrap other macros) may not match well.
- The node ID is the raw source text, so identical log calls in two different
  functions can collapse into one node. The `lines`/`file` metadata on the edges
  is needed to tell them apart.
- Graphs built **without** `--enable-logging` have no log nodes. Since all
  projects use the feature, LUMINA's upload check **blocks activation** of a graph
  with zero `PRINTS_LOG` edges, unless a LUMINA Admin overrides it. The upload
  screen shows how many log statements were found per language.

## Upload → index → activate

```
Admin uploads graphify-out.zip
      │
      ▼
1. Store zip (object storage), create GraphVersion(status=uploaded)
2. Extract safely; find graph.json (root or graphify-out/); also GRAPH_REPORT.md
3. Validate: JSON parses, required node/edge fields, size limits, no dangling edges (warn),
   log nodes present (`type: "log"` + `PRINTS_LOG` edges; none → blocked, see below)
4. Index (background job, progress %):
     • GraphNode / GraphEdge tables (bulk COPY)
     • text search on label, norm_label, source_file (+ trigram for fuzzy names)
     • lookup keys for log correlation (see below)
     • log statements from PRINTS_LOG log nodes, split + text fragments indexed
     • degree / community stats, top nodes
5. Diff with the active version → change summary
6. status=ready → Admin reviews → Activate (previous → archived)
```

Indexing makes agent lookups fast (milliseconds) instead of loading and
parsing a large JSON file for every run (AD-5).

> **18 Dec 2026:** following a lesson from the team's existing FTA toolkit,
> LUMINA streams `graph.json` once into its own **SQLite index per graph
> version** (nodes, edges, log templates, call and IPC paths). LUMINA builds
> that index at upload and stores it with the graph version; workers open it
> read-only. This replaces the Postgres graph
> tables proposed below. The upload checks (F-6) also report which optional
> fields a graph has (log templates, success templates, signatures, return
> types, line ranges, IPC and callback edges), because LUMINA's tools use them
> when present.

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
| **C. CI push** | Pipeline runs `graphify --update` and calls the LUMINA API to upload | Later, not built |

The change summary shows nodes and edges added, removed and changed, the files
affected, and the commit before and after.

### Versions and analyses

- One **active** version per project (or per repo if a project has several repos, Q G-4).
- A run pins the graph version at start. The report shows "Graph v7 (commit a1b2c3d)".
- Older versions are kept (Q G-5 for how many). Rollback means activating an older version.
- Bug on an older software release (Q G-3): with [several versions live](#several-versions-at-the-same-time), people choose the graph of the software
  that the ticket names. Until that is switched on, every new investigation uses the live one.

## Agent graph tools

| Tool | Input | Returns |
|------|-------|---------|
| `graph_overview` | — | Stats, top nodes, communities, excerpt of `GRAPH_REPORT.md` |
| `graph_search` | text, optional `file_type`, limit | Ranked nodes with label, file and location |
| `graph_node` | node id | Node details plus a few top neighbours |
| `graph_neighbors` | node id, relation filter, direction, depth (≤ 2), limit (≤ 200) | Connected nodes and edges, with confidence. With both directions, callers and callees share the limit. When it was too low, the answer says how many edges there are of each |
| `graph_path` | from, to, steps (≤ 10) | A shortest path with relations and confidence. "No path" only when the search looked at everything within the steps; it says so when it stopped before, because one step led to more than 20,000 nodes from both sides |
| `graph_locate` | runtime log line, stack frame, logger name, file:line, or error text | Best-matching **log statements** (via `PRINTS_LOG`) and code nodes, with a match score and reason |
| `graph_community` | community id | Members (capped) |

All outputs are **capped** (e.g. 50 nodes) and always include the node ID and
`source_file:location`, so the report can cite them. A tool that left something out, or stopped
looking, says so: a missing edge or path must not look like a proof.

## How correlation works (analysis side)

1. Extract **anchors** from logs: the log message text itself (matched to `PRINTS_LOG` log nodes), stack frames, logger/class names, thread
   names, component tags, distinctive error strings.
2. `graph_locate` each anchor → candidate code nodes.
3. Expand with `graph_neighbors` / `graph_path` to see how failing components connect (caller chains, shared dependencies).
4. Check the hypothesis against the logs (do the connected components log errors in the right order?).
5. The report shows a **"Code involved"** section and a small path diagram.

Edges marked `INFERRED` or `AMBIGUOUS` are shown as such and are never used as
the only evidence for a conclusion.

## As built (phase 5, 21 Dec 2026)

Where the build differs from, or settles, the proposals above:

- **Storage.** Each version lives in `data/graphs/<project>/<version>/` in the
  central folder: `graph.json.gz` (the graph, kept compressed so a later LUMINA
  can index it again), `index.sqlite` and `graph.md`. Only `graph.json` is read
  from the zip, as a stream; nothing else in the zip is kept. No object storage,
  no Postgres graph tables.
- **Index.** One SQLite file per version: nodes, edges, log statements (merged log
  nodes split at ` | `, level, tag and literal text parsed from the call), word
  tables for search, folder and file counts, communities, degree. Search uses word
  tables instead of FTS5 or trigrams, because the SQLite on RHEL may lack FTS5.
  Measured here: a 430 MB `graph.json` with 300,000 functions, 1 million edges and
  200,000 log statements is read, checked and indexed in about 25 seconds.
- **Checks.** File, Build, Structure, Content, Logging and "Compared with live",
  each pass, warning, fail or info. Tested builds are a list in the code
  (`lumina/graphs/checks.py`): today Graphify 0.9.111 with PR #1875 at e357907.
  A failed check blocks going live; only the LUMINA Admin can override it, with a
  reason in the audit log. Warnings need a confirmation. "Make it live if every
  check passes" does it without a click when nothing warns.
- **Who.** The project's Graph Managers and Project Admins, as many as it needs
  ([07](07-lumina-admin.md#people)). The page is `/graphs/<key>`, and for a
  LUMINA Admin the tab *Code graph* of the project: upload, checks, notes, make live, roll back. Delete and override stay with the LUMINA Admin.
- **Versions.** Make live (one, or [several](#several-versions-at-the-same-time)), roll back (make an older one live), delete (never the
  live one; the files go, the row stays). An investigation keeps the version that
  was live when it started; if that version is deleted, its next turn uses the
  live one and the agent is told.
- **Tools.** `graph_locate`, `graph_search`, `graph_node`, `graph_neighbors`,
  `graph_path`, `graph_tree`, `graph_community` (no `graph_overview`: the agent
  reads `/graph/graph.md` instead). A code reference is `graph:<node id>`, a log
  statement `graph:<node id>:L<line>`.
- **Report.** "Code involved" (from template version 2 on): cited code with its role, and
  a call path whose every step must be an edge in the graph; inferred edges are
  marked. Cited nodes are copied into the report (F-3).
- **The source code** isn't in the graph, only names, calls and log statements. Since 0.38.0 the agent can get it too
  ([21](21-source-code.md)).
- **Not yet tried on a real graph.** The format follows Graphify 0.9.111 output
  for made-up code and PR #1875's log nodes as described above. Run the checks on
  a real graph before relying on it; graphs stay on the company server.

## New graphs by themselves

**Built in 0.22.0, switched off** until the LUMINA Admin turns it on (*New code graphs*). Siddhu's answers: F-41 in
[15](15-open-questions.md). The team that builds the graphs has one job per project, on LUMINA's own server. At its end
the job puts the graph into the project's folder, and LUMINA does the rest. Uploading by hand goes on working.

**What the job does.** The folder is `new-graphs/<KEY>` in the central folder (or in `LUMINA_NEW_GRAPHS_DIR`):

1. Write `graph-info.json`: `{ "commit": "4f1c9ab", "code_date": "2026-12-24", "software_version": "1.9.0" }`. `software_version` is optional (since 0.39.1).
2. Copy `graphify-out.zip` next to it under the name `graphify-out.zip.part`, readable for LUMINA.
3. Rename it to `graphify-out.zip` when it is complete. `graph.json` on its own works too.

**What LUMINA does.**

- **Looks** every 10 minutes, and every minute while a file is still being copied or waits for its turn. A file is complete when it
  has its final name, hasn't changed for a minute, and (a zip) has its end. Only ordinary `.zip` and `.json` files are taken; links
  are never followed, because another program writes there.
- **Takes** the file: moves it into `data/graphs/` as the next version, uploaded by "LUMINA". One at a time per project, the
  oldest first. If LUMINA stops in the middle, it goes on at the next look.
- **Checks** it like every upload, and two things more: the commit in `graph-info.json` must be the one in `graph.json`, and the
  code must not be older than the live graph's. Both give a warning. A missing or wrong `graph-info.json` doesn't stop the graph:
  then the code date is the day of the file and no software version is shown. A file without `software_version` is fine.
- **Skips the same code.** When no node, link, log statement or file differs from the newest version, the graph isn't kept. The
  list *What came in* still shows that it came. It is kept when it is for another software version, or passes checks that the
  earlier one didn't pass, or when the project's [source code](21-source-code.md#with-every-new-code-graph) is not the same any more.
- **Makes it live** when every check passes. With a warning it waits for a person; with a failed check it is stopped. The old
  graph stays live in both cases. A graph never replaces a newer one that a person made live in the meantime.

- **Takes the source code with it** when the project has that switched on, and compares the two. Other code than the graph's is a
  warning, so the graph waits. The job must therefore put the graph into its folder while the source code on the server is still the one it was built from
  ([21](21-source-code.md#with-every-new-code-graph)).

**What people do**, on the project's graph page: read what is wrong and make the new graph live or keep the old one, copy a text for
the team that built it, look for a new graph now, and choose after how many days without one LUMINA says so (3). Going back
to an older graph asks whether to **stay** on it: new graphs are then kept and checked, but none goes live by itself until someone
allows it again. LUMINA Admin lists every project with its state, and counts those that need someone.

A locked project takes no graph; the files stay in its folder. Rights for the job's user: [17, step 11](17-setup-guide.md#new-code-graphs-by-themselves).

## Several versions at the same time

**Built in 0.41.0, switched off** until a LUMINA Admin turns it on (*New code graphs*, *Several versions at the same time*), for all projects at once.
Siddhu's answer: F-57 in [15](15-open-questions.md). Code: `graphs/choice.py`; tests: `tests/test_graph_choice.py`.

Software 1.2.2 is in the cars and 1.2.3 is being tested, and tickets come in for both. So both graphs are live, and whoever starts an investigation
picks the one that fits.

**In a project**

- **Each software version is in the list once.** A newer graph of 1.2.3 takes the place of the older one. Capitals and spaces make no difference.
- **One of them is the default.** It is chosen at first, and everything without a choice uses it: the skill builder, the check of the source code, the home page of
  LUMINA Admin.
- **A new software version joins the others and becomes the default.** Whoever makes it live can say *only offer it*. A graph of software that was live before, such as
  a correction for an older release, only joins.
- **Graphs that come in by themselves** follow the same rules, and are compared with the graph whose place they take. The question whether to stay on an older graph isn't
  asked, because the older one stays in the list anyway.
- **A version stays in the list** until a Graph Manager, Project Admin or LUMINA Admin takes it out. The default can't be taken out; make another one the default
  first. One that is in the list can't be deleted. Investigations keep their version in any case.
- **A graph without a software version** (it is optional since 0.39.1) is named by its code date. All of them count as one software, so only one is in the list. The pages say so.

**In an investigation**

| Where | What people see |
|-------|-----------------|
| Start form | *Software version*, only in a project with more than one. The one that the ticket names is chosen already ([06](06-ticket-sources.md#the-software-version)), else the default |
| The ticket names software without a graph | Nothing is chosen, and the investigation can't start until the person picks one |
| [Run again](09-analysis-engine.md#run-again) | The version of the earlier run; another one can be chosen |
| Investigation and report | Which version it is, and a line when the problem was seen in other software than that of the graph |
| [MCP](11-mcp-server.md#the-software-version) and the API | The version can be named. Left out, it is the ticket's, else the default, and the answer says so |

**When the software of the problem and that of the code differ**, the agent is told both (`OTHER_SOFTWARE` in `harness/prompt.py`), and its sub-agents too. A log line that
the code doesn't have is no finding then, code alone rules nothing out, and the report's summary says which code it was.

**Switched off again,** the default goes on as the one live version. The others keep their files and their mark, and are in the list again when it is switched on.
In the database the default has the status `live` as before, and the others are `retired` with `offered`. So an older release works with this database too.

## Following the code from a few words: `graph_explore`

*Added in release 0.19.0.* The agent's tool for "what happens in the code when", "how does A reach B" and "what does a change of X
affect". It has no model inside: the agent chooses the words, `graphs/explore.py` looks them up and follows the links.

**Why not Graphify's own `query`:** it compares the words of the question with names. "Which code handles login?" finds nothing
when the code says `authenticate`. It follows 2 steps and cuts its answer at about 2,000 tokens.

| | |
|--|--|
| Finds | names, log texts and `WHY`/`NOTE` comments that have the words of a phrase, several phrases in one call |
| Follows calls, callers, both, or what a change can affect | 1 to 6 steps for each look-up, 2 without a number, and it can go on from any function found |
| The way from one place to another | up to 10 steps; also tried the other way round. "No way" is said, with why that proves nothing |
| Functions in one answer | 40, up to 100, the nearest first. The answer says how many more were found |

**Links that LUMINA adds.** For Java and C++ Graphify stops at the interface: `Uplink` calls `Sender.send()`, and nothing leads on to
`LteSender.send()`. `explore` adds that step (`dispatches_to`) when a class implements or extends the other and has a method of the same
name. It is marked as inferred, as are the links Graphify guessed. Callbacks (C function pointers, Java
`this::onWake`) are still missing: Graphify has no link for them.

**The log lines are counted.** For each log text of the code found, the answer says how many lines of the investigation's logs fit it, and the first
and the last of them, in one pass over the log index (`harness/codelines.py`). A line fits when it has all fixed parts of the text in
their order. A text with fewer than 4 fixed characters can't be searched, and the answer says so. A text without a line proves nothing: the
log level can be off, or the files can miss that time.

## Ask the code

**Taken out for now in release 0.31.0** (Siddhu, 26 Dec 2026). From 0.19.0 to 0.30.2 people could ask a question in plain English about a
project's code, on a page of its own or over MCP (`ask_code`, `get_code_answer`), without an investigation. The project's default model
turned the question into words, looked them up as above, and answered in a few sentences that point at the code. The agent's
`graph_explore` is still there.

- **What people asked is kept** in the table `code_questions`, but nothing shows it. Its cost still counts in the project's cost. The log lines found for a
  question go with the investigation's log files, as before.
- **To bring it back,** undo the change that took it out (release 0.31.0 in the history): pages, API, MCP tools and tests come with it, and the
  old questions show again. No migration is needed.

## Open points

Q G-1 … G-8 in [15-open-questions.md](15-open-questions.md): which Graphify,
graph sizes, delta meaning, one graph or several per project, versions per
software release, who can upload, retention, `graph.html` display.
