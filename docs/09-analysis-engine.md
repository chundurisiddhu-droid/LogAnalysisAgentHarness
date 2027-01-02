# 09 – Agent harness (analysis engine)

> **Plan, 17 Dec 2026.** Based on Siddhu's answers in
> [15-open-questions.md](15-open-questions.md). Built on **Deep Agents**
> `deepagents` **0.7.53** (still the latest release on 17 Dec 2026). Feature
> research: [deep-agents-features.md](deep-agents-features.md). Code sketches
> show the shape of the design; the exact API is checked against the pinned
> version when coding.
>
> **Built since then** (phases 3, 6 and 7, decision model, release 0.11.0). Parts marked *as built* say how it
> came out; where a code sketch or a proposal differs from `backend/lumina/harness/`, the code is right. A new
> tool or a change of the prompt: [18](18-adding-a-feature.md#a-new-agent-tool).

> **Lessons from the team's FTA/RCA toolkit (Siddhu, 18 Dec 2026).** The team
> already has a working FTA/RCA agent setup: a coordinator agent, sub-agents,
> skills and Python tools. **LUMINA doesn't take that code or those files as
> they are. It adopts their lessons** and builds its own agents, sub-agents,
> skills and tools in this repo:
>
> - **Evidence rules:** a missing log line never rules a cause out; a "not
>   observed" claim needs a verified-absence search; a line showing that code
>   ran doesn't prove it worked; *confirmed* and *ruled out* need cited proof.
>   No confidence scores ([10](10-reports-and-sharing.md#evidence-labels-not-confidence)).
> - **Fixed work is code:** indexing, call-tree extraction, cut sets, diagrams
>   and rendering run as harness steps, cost no tokens and give the same answer
>   every time.
> - **A method in phases:** scope, expected path and failure fence, expand,
>   correlate logs, code deep dive, independent review, deliver.
> - **Sub-agents return structured results** in their own files, merged by a
>   tool; none edits the shared result directly.
> - **Query, don't read:** an indexed log store (full-text search, boot
>   sessions, clock domains, signatures) and a graph index per graph version.
> - **Engineer feedback** in the report goes back to the agent.
>
> It also fixes what the review of those agent files found (18 Dec): a separate
> RCA method, a reviewer that always runs, a defined merge order, full briefs
> for sub-agents, a *partial* status, no fixed tree depth, external causes kept
> visible, evidence rules in one skill, and tool lists that enforce the rules.
> No per-sub-agent tool-call or word limits (Siddhu, 18 Dec).

> **As built in phase 3 (18 Dec 2026): H1, H2 and H4.** Where the code differs
> from the plan below:
>
> - The checkpointer is **SQLite per investigation**
>   (`data/investigations/<id>/.lumina/checkpoints.sqlite`), not Postgres. It
>   keeps each investigation's agent state with its workspace, and PostgreSQL
>   holds the turns, trace events, questions and model calls.
> - The log index is SQLite **without FTS**: a literal prefilter (`instr`) then
>   a regex. Not yet measured on large real logs; FTS can come back if they are
>   too slow.
>   Signatures, boot sessions and uptime clocks are in; DLT and other binary
>   logs are listed but not indexed yet (they need the sandbox decoders, H5).
> - Deep Agents' general-purpose sub-agent and `execute` (shell) are off. The
>   agent can write only under `/notes/`; `.lumina/` is hidden from it.
> - The cost of each call is read from the endpoint's response (a field, looked up
>   in `usage` first, or a header); the place is an Admin setting until the
>   F-26 sample shows where it is.
> - A **Demo** model provider runs scripted steps with the real tools (and one
>   question in UI turns), so the whole flow can be tried without an LLM.
> - Compaction (H3), sandbox and scripts (H5), agent files, skills and
>   sub-agents (H6) came with phase 6 (note below). Files can be added to an
>   investigation after it has started since 0.23.0 ([06](06-ticket-sources.md#adding-files-later)).

> **As built in phase 4 (20 Dec 2026): H8.** The RCA template is defined in code
> (`backend/lumina/reports/template.py`); the team's
> own HTML template came with 0.11.0 ([19](19-report-template.md)). `submit_report` runs the checks listed in
> [Report versions](#report-versions) except the rubric (that needs the golden set,
> H10). The draft lives in `/notes/report-draft.json`, written only by the report
> tools. LUMINA copies the cited evidence into the report at submit and renders the
> HTML once. If a turn ends without a report, LUMINA asks the agent once more.
> An engineer's review in the report page becomes the next chat turn.

> **As built in phase 6 (21 Dec 2026): H3, H5, H6.**
> - **Agent setup:** a global bundle and one per project, each with a draft and
>   numbered versions (code in `backend/lumina/agentsetup/`). A turn uses the live
>   versions when it starts and records them; the report appendix names them
>   ("global v3, project v5"). The bundle is written read-only into the workspace
>   under `/config/`, `/skills/global|project/`, `/docs/global|project/` and
>   `/scripts/global|project/`.
> - **Skills** are listed in LUMINA's own system prompt, rebuilt every turn,
>   instead of Deep Agents' `SkillsMiddleware` and `MemoryMiddleware`, which keep
>   the listing in the agent state from the first turn (a new version would not
>   show). The agent opens a `SKILL.md` with `read_file`; the trace shows it.
>   Pinned skills (`metadata.pinned: true`) are in the prompt in full.
>   `metadata.include_tools` is checked, but every approved script is a tool from
>   the start; tying a tool to its skill comes later.
> - **Sub-agents** (`subagents/<name>.md`) go to Deep Agents' `task` tool with
>   their own prompt, only the tools in their header (never `ask_user`, the report
>   tools, `task`, `compact_context` or `write_todos`), their skills and optionally
>   another model. Their calls are numbered and traced under their name. They keep
>   Deep Agents' default summarisation; LUMINA's compaction runs in the main agent.
> - **Python:** `run_python(script, arguments, timeout_s)` (the parameter is
>   `arguments`, not `args`: LangChain tools can't take a parameter named `args`).
>   Approved project scripts are tools named after their manifest, called with
>   `--name value`. Each run is one container (`backend/lumina/harness/sandbox.py`,
>   image in `deploy/sandbox/`), off until the LUMINA Admin picks Podman or Docker.
>   Checked with Docker here (no network, inputs read-only, timeout kills the
>   container); Podman and the UBI base image are not tested yet.
> - **Compaction** (`backend/lumina/harness/compaction.py`) replaces Deep Agents'
>   summarisation in the main agent: soft and hard limits from the model's
>   settings, grace calls (5, an Admin setting), only note tools while it is due,
>   `compact_context(handoff)`, a note-saving model call before a hard compaction,
>   `/history/compaction-N.md`, and a new context as described below. The ledger
>   and coverage come from the trace events, so refused calls are listed but
>   don't count as coverage.
> - **Test runs** copy an investigation's inputs and run them with a draft or a
>   version; they are left out of lists, search and stats.

## What the harness must do

| Capability (Siddhu, 17 Dec) | How | Section |
|---|---|---|
| Call tools | Built-in file tools, log tools, graph tools, project tools | [Tools](#tools) |
| Use sub-agents | Built-in sub-agents plus sub-agents defined per project in Admin | [Sub-agents](#sub-agents) |
| Use skills | Global and project skills (`SKILL.md` folders) from Admin, read only when relevant | [Skills](#skills) |
| Write Python scripts | Writes `.py` files into its own script folder | [Python scripts](#python-scripts) |
| Run Python scripts | `run_python` runs them in a Podman sandbox with no network | [Python scripts](#python-scripts) |
| Save notes of its analysis | Notes files in the session, shown live in the UI, kept across turns | [Notes](#notes) |
| Run the analysis the user picked | RCA, RCA + FTA, or FTA, each with its own method and **report template** | [16](16-analysis-types.md) |
| Handle big tool outputs | Saved to a file (`.txt`, `.jsonl`, `.csv`); the agent gets a short preview and reads the rest on demand | [Large tool outputs](#large-tool-outputs) |
| Stay within a token limit | Admin-set limit; the agent saves notes, then compacts; a hard compaction if it doesn't | [Context compaction](#context-compaction) |
| Ask the user when in doubt | `ask_user`: multiple-choice or text questions, **UI only, never through MCP** | [Asking the user](#asking-the-user-ui-only) |

It also has to: run as a shared **session** that anyone can continue (A-1,
F-18), report **cost and tokens after every LLM call** (M-1), keep **all
tracing internal** (M-4), and let users and admins see the **full trace** (AD-6).

## Overview

```
 LUMINA UI ─┐                      ┌──────────── Session worker (6 at a time, NF-2) ────────────┐
            ├─► API ─► turn queue ─►│ 1. load session: workspace + LangGraph thread (Postgres)   │
 MCP ───────┘   (one turn at a      │ 2. build the Deep Agent for this turn                     │
                time per session)   │    (agent config version, graph version, model)          │
                                    │ 3. run it                                                 │
                                    │    tools ─► log index, graph index, Podman sandbox        │
                                    │    events ─► Postgres ─► SSE ─► UI (trace, cost, notes)   │
                                    │ 4. ends with a chat reply (and maybe report vN)            │
                                    │    or pauses on ask_user ─► worker slot is freed          │
                                    └────────────────────────────────────────────────────────────┘
```

## Sessions and turns

- **One session = one LangGraph thread** (`thread_id = session_id`) with a
  Postgres checkpointer, plus one workspace folder on disk.
- A **turn** starts when someone starts the session, sends a chat message, or
  uploads new files. The turn runs until the agent gives its chat reply.
- Turns in one session run **one at a time**; new messages wait in the
  session's queue (F-18), except those of the starter and admins, which the working agent reads
  between two steps ([Redirecting the agent](#redirecting-the-agent)). Different sessions run in parallel, 6 at most (NF-2).
- A turn that **pauses on a question** saves its checkpoint and frees the worker
  slot. The answer puts the turn back in the queue, and it resumes where it stopped.
- Each turn uses the **current** agent config, graph version and model, and
  records which ones it used. The model can be changed between turns (F-24).
- A turn ends in one of two ways: a chat reply only (a question was answered),
  or a chat reply **plus a new report version** (the findings changed, R-7).
- No duration or cost limit (A-8, F-19). Only the session's starter or a
  project admin can cancel a running turn (A-10). Since 0.18.0 this also works while the files are
  unpacked and indexed: it takes about a second.

## Building the agent for a turn

```python
cfg   = load_agent_config(project, version=cfg_version)   # AGENTS.md, skills, sub-agents, docs, scripts, models
graph = GraphIndex(project, version=graph_version)
ws    = Workspace(session)                                 # folder on disk, see below
atype = load_analysis_type(project, turn.analysis_type)   # RCA | RCA+FTA | FTA, with its template (16)
ui    = turn.channel == "ui"                               # False for MCP turns

agent = create_deep_agent(
    model=endpoint_model(turn.model),                      # at the model's LLM endpoint (M-1, F-26, F-64)
    system_prompt=LUMINA_PROMPT + atype.method_prompt + (ASK_RULES if ui else NO_USER_RULES),
    memory=["/config/AGENTS.global.md", "/config/AGENTS.md"],
    skills=["/skills/global/", "/skills/project/"],
    tools=[
        *log_tools(ws), *graph_tools(graph), *notes_tools(ws),
        run_python(ws, sandbox), *project_script_tools(cfg, sandbox),
        *atype.extra_tools,                                 # e.g. fault-tree tools for RCA + FTA and FTA
        *report_tools(ws, graph, atype.template),          # report_fill_section, submit_report
        *([ask_user] if ui else []),                       # never offered on MCP turns
    ],
    subagents=builtin_subagents() + atype.subagents + cfg.subagents,   # project sub-agents from Admin (F-12)
    middleware=[
        LuminaCompaction(cfg.context, ws, ledger),         # replaces Deep Agents' default summarisation
        LuminaRedirect(session),                           # messages and Stop while it works
        usage_and_cost_tracker(session), event_recorder(session),
    ],
    backend=FilesystemBackend(root_dir=ws.root, virtual_mode=True),
    permissions=[                                          # writes only where the agent may write
        FilesystemPermission(operations=["write"], paths=["/notes/**", "/scripts/session/**"], mode="allow"),
        FilesystemPermission(operations=["write"], paths=["/**"], mode="deny"),
    ],
    checkpointer=postgres_checkpointer,
)
```

The built-in `execute` (shell) tool stays **off**. Code runs only through
`run_python`, which is narrower and always sandboxed.

## Workspace (one folder per session)

```
/inputs/ticket.md             summary, description, selected comments (T-3, T-4), user's extra info (A-12)
/inputs/attachments/…         downloaded attachments (read-only, cached per ticket)
/inputs/extracted/…           files the user ticked inside archives (read-only)
/inputs/uploads/…             files from someone's PC, also those added later (as built: no folder per turn; the trace says when)
                              as built, a good run has no folder of its own: it is a mark on the file (0.29.0)
/inputs/logs.sqlite           log index: records, boot sessions, clock domains, signatures, full-text search
/config/…                     AGENTS.md files (read-only)
/skills/…                     skills (read-only)
/docs/project/…               reference docs added in Admin (read-only, F-12)
/graph/graph.md               map of the code graph (read-only, G-10)
/notes/…                      the agent's notes (writable)
/scripts/session/…            scripts the agent writes (writable)
/scripts/project/…            approved project scripts (read-only, AD-3)
/out/<call-id>/…              output of each script run (read-only for the agent)
/reports/vN.json              accepted report versions
/history/…                    full transcript before each compaction; every full tool result as
                              tool-results/<#id>.txt | .jsonl | .csv (read-only)
```

The workspace is stored with the session, so every turn, and every later
"Continue", starts with everything earlier turns produced.

## Tools

**The agent has the same tools in every investigation** (0.37.2; Siddhu, 29 Dec: "give all tools everytime"). A tool that has nothing to read, because there is no log, no good run or no code
graph, says so, and the prompt names it and says not to call it. Only two things take a tool away, and neither is about the files: Python that an admin
switched off, and `ask_user` when nobody can answer (MCP). The agents before 0.37 still get only the tools that fit their files.

| Group | Tools | Notes |
|-------|-------|-------|
| Files (Deep Agents built-in) | `ls`, `read_file` (paged), `glob`, `grep`, `write_file`, `edit_file` | Writes only in `/notes/` and `/scripts/session/` |
| Planning (built-in) | `write_todos` | The plan is shown live in the UI |
| Sub-agents (built-in) | `task` | See below |
| Skills (built-in) | Skill list in the prompt; the agent opens a skill's `SKILL.md` with `read_file` | See [Skills](#skills) |
| Logs | `log_inventory`, `log_search` (regex, time window, context lines), `log_slice` (merge files by time), `error_groups` (normalised signatures + counts), `stacktraces`, `log_lines` (exact lines for citations) | Outputs are capped; logs are never loaded whole |
| Good run | `compare_runs` (two logs lined up at the same step: what is different after it), `compare_findings` (the agent's reading of it), `skip_good_run` (why a good run doesn't fit) | Something to compare only when people marked a file as a good run, see [below](#comparing-with-a-good-run) |
| Graph | `graph_explore`, `graph_tree`, `graph_search`, `graph_node`, `graph_neighbors`, `graph_path`, `graph_locate`, `graph_community` | Built in phase 5 (H7), see [08](08-graphify.md#as-built-phase-5-21-dec-2026). `graph_tree(path)` lists one folder on demand (G-10). `graph_explore` (0.19.0) takes several phrases at once, follows calls, callers or both for up to 6 steps, also through interfaces, finds the way from one place to another, and counts for each log text it shows how many lines the logs have ([08](08-graphify.md#following-the-code-from-a-few-words-graph_explore)). Something to read only when the project has a live graph; the investigation keeps the version it started with |
| Source code | `code_read` (one function, or lines of a file), `code_search` (a regular expression, best in one folder) | Since 0.38.0, see [21](21-source-code.md#how-the-agent-finds-the-right-place). Something to read only when a LUMINA Admin turned it on for the project; the older agents get them only then |
| Python | `run_python` | Runs a script in the sandbox |
| Project tools | One tool per approved project script (for example `decode_dlt`) | From each script's manifest |
| Questions | `ask_user` | UI turns only |
| Context | `compact_context` | Called by the agent after saving its notes, see [Context compaction](#context-compaction) |
| Fault tree (not for the older agent RCA) | `fault_tree_view`, `fault_tree_add_event`, `fault_tree_update_event`, `fault_tree_set_status`, `fault_tree_remove_event`, `fault_tree_set_path` (the expected path; LUMINA counts the log lines that each step should print) | See [16](16-analysis-types.md#fta-in-detail) |
| Sub-agent results | `merge_results` | Merges sub-agent results into the notes and the fault tree in a fixed order of evidence; conflicts go to the reviewer, see [Sub-agents](#sub-agents) |
| Report | `report_fill_section`, `submit_report`, `skip_report` | Fill the type's template section by section, then validate and save the next report version. `skip_report` (0.39.0) ends without a report when a person asked for none, see [below](#what-people-ask) |

Every tool call gets a number (`#37`), and its full result is kept in
`/history/tool-results/`. Big results reach the agent only as a preview (next section), and
a [decision model](#decision-model) can check them first. Deep Agents' own `execute` (a
shell) and `delete` are switched off, for the agent and for its sub-agents.

### What a result looks like

**As built (22 Dec 2026, release 0.9.1)**, after reading every tool's real output:

- **The number comes first.** Every result starts with `[tool result #37]`, because `#37` is
  how the agent cites it. A citation of a call that failed, or of one that only writes (notes,
  the plan, a report section), is refused. When a section or a fault-tree event is saved, the
  answer names the calls it cites (`Cited: #37 log_search(pattern='401'): 2 matching lines`),
  so that a wrong number shows.
- **Log lines stand under their file**, as grep prints them: the path once, then
  `  <line>: <text>`. The agent cites `/inputs/<file>:<line>`. The saved file has the full
  `path:line │` on every line, so each line there can be found and cited on its own.
- **`Not searched: …`** names the files a call couldn't look at, and why: a kernel log counts
  seconds since boot, so a time of day can't select its lines; some files have no levels; a
  binary DLT trace isn't indexed at all. Without that line, silence would read as "nothing
  there". A DLT trace needs a decoder script first.
- **`error_groups` keeps what tells two problems apart:** the component, and status, error and
  trouble codes (`HTTP 401` and `HTTP 503`, `errno=110`, `U0100`, a CAN id). Other numbers, ids
  and quoted values are taken out.
- **First and last times** are compared on one clock, from the month on when a log has no year,
  and across rotated files.
- **Graph lists** show a node's id, its short name and its file's name with the line. The id
  holds the path already; `graph_node` shows the whole path and name.
- **`fault_tree_view`** shows the reasoning and what would decide an event, cut at 200
  characters in the whole tree; one event's branch has every text whole, with its open
  conflicts and both sides' reasons.

### Large tool outputs

Some results are far too big for the context: a search with thousands of
matches, a long time slice, a script that prints a lot. **Any result over
5,000 tokens** (H-6, Siddhu 18 Dec; a LUMINA Admin setting) is **saved to a
file** and the agent gets a preview plus instructions to read more.

**File format, chosen by what the output is:**

| Output | File | Why |
|--------|------|-----|
| Log lines (`log_search`, `log_slice`, `stacktraces`) | `.txt`, one log line per line, prefixed with `file:line │` | Exact original lines; `read_file` paging and `grep` work on it, and citations stay valid |
| Records (`error_groups` with more groups than it shows) | `.jsonl`, one JSON object per line | Each line stands alone, so paging and `grep` never cut a record in half; scripts can load it directly |
| Tables (counts, statistics) | `.csv` | Easy to load in `run_python` (pandas) |
| Script output | `stdout.txt` / `stderr.txt` in `/out/<call-id>/` | As the script wrote it |

Files are named by the call number, for example
`/history/tool-results/37.txt`, so the tool-call ledger points straight to them.

**What the agent sees instead of the full output:** a header with the file's size and line
count, a short summary, then **about 3,000 tokens of the actual output**, then how to read
more. (Siddhu asked for 3,000–5,000; the preview has to stay below the 5,000-token cutoff to
save anything, so the default is 3,000 and the admin can raise it to about 4,000.)

```
[tool result #37]
Result too large (1,701 lines, about 38,284 tokens, 153 KB). Saved to /history/tool-results/37.txt (1,701 lines).
1,700 lines from 09:30 to 10:00, merged by time

Summary:
matches per file: /inputs/tcu.log 1,405 · /inputs/gateway.log 295
matches per hour: 12-18 09h 1,652 · 12-18 10h 48
first 2026-12-18 09:30:00.000 (/inputs/gateway.log:1) · last 12-18 10:00:59.868 (/inputs/tcu.log:5649)

First lines:
/inputs/gateway.log:
  1: 2026-12-18 09:30:00.000 INFO  can_gateway: rx id=0x1a0
/inputs/tcu.log:
  4247: 12-18 09:30:00.920   702   733 D GnssLoc : fix sats=13 hdop=0.8
  …
  ⋮ 44 more like the lines above, to line 4385
… lines 131–1,640 of the saved file not shown (errors 3, warnings 151) …
Warnings and errors in that part, the first of each kind:
/inputs/tcu.log:
  4750: 12-18 09:41:07.117  1234  1250 W UPLINK  : token check skipped (wake source=CAN)
  4812: 12-18 09:43:10.004  1234  1251 E NET     : connect failed errno=110  (+2 like it, the last at line 4820)
Last lines:
  …

To see more: read_file("/history/tool-results/37.txt", offset=..., limit=...), or
grep("<text>", path="/history/tool-results/37.txt", output_mode="content"). To get less: a
shorter window, fewer files or a higher min_level.
```

- **The part that isn't shown can't hide the cause.** The first of each kind of warning and
  error in it is listed, rare kinds first when there isn't room for all, and warnings always
  get some of the room: the cause is often a warning among many loud errors. Kinds that the
  first lines already show aren't listed again.
- **Repeats are counted, not printed.** A preview shows a kind of log line three times (the
  same component and message, whatever its numbers) and then counts it. 674 failed uploads take
  about 260 tokens instead of 3,000. This is done only in previews, and only for log lines: in
  a table or in code the numbers are the content. A result under the limit is always whole.
- **The tool writes the summary**, because it knows the structure: per file and
  per hour for log searches, with the first and last time.
- **Every tool names its own way to return less**, in its own arguments.
- **A long `read_file`** shows the file from the asked line on and stops where the room ends,
  with the offset to read on from, so no line is lost between two reads. Warnings and errors
  further down in what was asked for are listed below it.
- **Nothing is dropped:** the file is read-only, kept with the session, part of
  the trace (downloadable in the UI), and still there after compaction.
- **Big pasted text** in a chat message is handled the same way: saved to
  `/inputs/pasted/` with a preview.
- **Sub-agents** use the same mechanism, and their results to the main agent are short by design.
- **Safety net:** Deep Agents' own offloading (by default above 20,000 tokens,
  head and tail only) stays on for anything that doesn't produce its own
  preview, set to the same limit.
- **Previews count toward the context.** With about 3,000 tokens per big
  result, the agent should narrow its searches rather than run many broad ones;
  the system prompt says so, and compaction (below) handles the rest.

### Comparing with a good run

*As built in release 0.29.0.* When people marked a log as a good run ([06](06-ticket-sources.md#good-runs)), the agent uses three more tools
and gets a part in its prompt. The other log tools leave a good run out unless the agent names the file, so that lines of a run that worked
never pass for lines of the failure.

**`compare_runs(good, problem, seconds=60, seconds_before=1, only=…)`** compares without a model:

1. The agent finds the last step that surely went well in both logs, such as the user's action, and gives its line in each. From there on, times
   count from that line in both.
2. Lines are compared by what they say, without numbers, ids and times in them. Kinds of lines that come all the time in both logs are left out.
3. What remains different gets a number (`D1`, `D2`, …) and a kind: another order, only with the problem, only in the good run, later or
   earlier, or much more often. The result says how many lines were compared, how many are the same, and what was left out.

It reads at most 40,000 lines of each log after the step and compares at most 3,000 of them. A log without times is compared by order alone. When it can't
line up or had to leave something out, the result says so. The same call gives the same result.

**`compare_findings`** takes what the agent makes of it, after it read the lines and the code: the first difference that matters, what follows from
it, what it set aside and why, and 3 to 8 steps with their lines in both logs. LUMINA reads the times from the logs itself. Differences
that the agent names nowhere are listed as *Not looked at*. The result is `/notes/good-run.json`; people see it at once, and it goes into the
report ([10](10-reports-and-sharing.md#compared-with-the-good-run)). **`skip_good_run`** says why a good run can't be compared, for example
because the step isn't in it. `submit_report` asks for one of the two for each investigation with a good run, unless someone stopped the search.

**What it proves:** a difference is evidence with a line in each log. It can make a cause *Confirmed* when the lines show the step that went wrong. A line that
only one of the logs has proves nothing on its own, as everywhere in LUMINA.

**What people see:** a card in the conversation with the first difference, the panel *Good run* with all of them, and *Open side by side*: a page with
both logs, times counted from the step, and the numbered differences to jump between. Long parts that are the same are folded. *Line up by hand* takes another
step: click its line in both logs, and LUMINA compares again. That is for looking only, it changes nothing in the investigation. *Ask about this*
puts the lines of both logs into the message box.

Sub-agents have `compare_runs` too (`branch-checker`), but only the main agent says what it means. Where it is: `harness/compare.py` (the
comparison), `harness/good_run.py` (the tools), `services/two_logs.py` (the page), `frontend/src/pages/GoodRunPage.tsx`, `goodRunRows.ts`.

### Decision model

**As built (22 Dec 2026, release 0.9.0).** Siddhu's idea: after a tool runs, a second,
small model reads its output before the agent does. If something in it helps, the agent
gets it as always. If nothing does, the agent gets a short note and goes on. This keeps
useless output out of the agent's context, where every later model call would pay for it.

```
tool runs → full result saved → code: may it be checked? ── no ──────────→ the agent gets it
                                        │ yes
                                        ▼
                              decision model reads all of it
                                        │
        relevant · not sure · error · too slow ──────────────────────────→ the agent gets it
                                        │ nothing relevant
                       watch only: recorded ─────────────────────────────→ the agent gets it
                       on: ──────────────────────────────→ the agent gets a note, may open it
```

**Three modes per project** (LUMINA Admin → Decision model). *Off*. *Watch only*, the
default once a model is picked: LUMINA records what the model would have hidden, and the
agent gets everything and isn't told. *On*: results are hidden. *On* can only be set per
project. A project is ready for it after 300 measured "nothing relevant" answers without a
wrong one; the LUMINA Admin can turn it on earlier with a reason, which goes into the audit
log. When the model's deployment or LUMINA's instructions for it change, the old numbers no
longer count and the project only watches until someone turns hiding on again.

**What is checked:** results between 1,000 and 100,000 tokens (settings) of `log_search`,
`log_slice`, `error_groups`, `grep`, `graph_search`, `graph_neighbors`, `graph_tree`,
`graph_community`, `run_python` and project scripts, also in sub-agents. Exact lines, files
the agent opens, stack traces, the inventory, sub-agent results, notes and questions are
never checked. Search tools have an argument `looking_for` (one sentence); the model judges
against it, the ticket, the plan, `/notes/hypotheses.md` and what the agent said before the
call. It reads the full result, not the preview.

**Rules in code, not left to the model:**

- A result with a crash, a stack trace or a fatal line, a failed script, and a result with
  a line the notes already cite are never checked, so never hidden.
- "Not sure", an error, an unreadable answer or more than 20 seconds (a setting; one try)
  means the agent gets the result. After three failures in a row the rest of the turn runs
  without checks.
- The note says what the result was (lines, files, times, levels: counted by code), why it
  was left out, and anything unusual the model noticed. It also says that it proves nothing.
- The full result stays in `/history/tool-results/`. Opening it counts as reading it.
- A report can't cite `#n` of a hidden result that was never opened; `submit_report`
  refuses it. After compaction the ledger says "hidden, not read", and the call doesn't
  count as coverage.
- No scores: the model gives an answer and one sentence.

**Was it right?** When a turn ends and the investigation has a report, LUMINA compares the
"nothing relevant" answers with what the notes and all report versions cite: log lines, code
nodes, and `#n` in the report's references. If the agent cited something from such a result
that no earlier result had shown it, the answer was **wrong**: hiding it would have cost
evidence. The Admin page counts and lists those with the citation. Test runs of an agent
setup don't count.

The investigation page marks such results *hidden* or *would be hidden*, with the reason and
the full result; the Cost panel shows the model's calls under *decision model*.

Code: `backend/lumina/harness/decision.py` (checks, note, measuring),
`backend/lumina/services/decisions.py` (numbers per project, turning it on), table
`output_checks`. With the provider *Demo* the model only looks for a few words, to try the
screens without an LLM. No real model has answered yet (F-26, F-35).

**Next (not built):** for results over 5,000 tokens the model could pick the lines worth
showing, and code would copy them word for word into the preview, instead of the first and
last lines. The golden set (phase 9) should run with hiding on before go-live.

## Sub-agents

Each sub-agent works in its own context and returns only its result, which
keeps the main agent's context small. Several can run in parallel.

**Built-in (global):**

| Name | Job | Returns |
|------|-----|---------|
| `scope` | Turn the ticket into a clear problem statement (the top event for RCA + FTA), find the code-graph seeds and the failure window. Says when it needs reference logs or class names instead of guessing | Problem statement, seeds, failure window, open needs |
| `log-investigator` | Deep-dive into one file, component or time window | Findings with `file:line` evidence |
| `code-correlator` | Map log lines to log statements and code in the graph | Code nodes and paths, with how each edge was found (extracted or inferred) |
| `timeline-builder` | Merge events across files around the failure | Ordered events with evidence |
| `script-writer` | Write and run a Python script for heavy parsing or statistics | Script path, output summary |
| `branch-checker` (RCA + FTA and FTA) | Expand one branch of the fault tree and check its events against the logs, or without logs against the code | Gates, label and evidence per event |
| `code-deep-dive` | Read short source snippets for one or two suspects: error handling, lock release on every return, timeout cleanup, null checks, callback lifetime. **Not built as a sub-agent of its own:** since 0.38.0 the agent, `branch-checker` and `reviewer` read the code themselves ([21](21-source-code.md)) | A code observation; changes a label only when the code decides it |
| `reviewer` | Independent review before every report version: attacks the root cause, false rule-outs, absence claims and citations | Approved, or blocking issues tied to the sub-agent that owns each one |

**How the sub-agents work** (lessons from the team's toolkit, with the fixes
from the review, 18 Dec):

- **Full brief.** Each sub-agent gets the problem statement, expected vs.
  actual, the failure window and failure fence, clock notes, the notes and
  decisions that matter, what has already been searched, and its exact scope.
  It doesn't start cold.
- **Structured result.** It writes JSON to `/notes/subagents/<call-id>.json`:
  findings with evidence and a label each, `status: complete | partial`, and
  `not_checked[]`. So "found nothing" and "didn't get to it" look different.
- **Merged by a tool.** `merge_results` applies results in a fixed order of
  evidence: engineer review, code proof, good-run log diff, direct log
  evidence, hypothesis. When two sub-agents disagree, nothing is overwritten
  silently: the conflict goes to the reviewer.
- **The reviewer always runs**, also when there is only one suspect. Its
  blocking issues go back to the sub-agent that owns them. A disagreement still
  open after the second review is shown in the report.
- **Tools enforce the rules.** A sub-agent gets only the tools its job needs
  (for example `scope` has no source access), rather than a prompt rule that
  says "don't".
- **No fixed numbers.** No tool-call or word limits (Siddhu, 18 Dec), no
  target tree depth, no fixed count of seeds or leaves: expand until an event
  can be checked in logs or code, otherwise mark it undeveloped.

**Per project (F-12):** a Project Admin adds sub-agents in LUMINA Admin as
Markdown files with a header, the same way as skills:

```markdown
---
name: can-bus-analyst
description: Use for CAN traces (.asc/.blf): decodes frames and finds missing or late messages.
model: (optional, from the allowed list)
tools: [log_search, run_python, decode_can]
---
You analyse CAN traces for the TCU project. …
```

Sub-agents **can't ask the user**. If one is unsure, it says so in its result,
and the main agent decides whether to ask.

## Skills

A skill is a folder with a `SKILL.md` (a header with `name` and `description`,
then instructions) plus any helper files: checklists, log-format notes, known
error signatures, example log lines. Format: the Agent Skills spec that Deep
Agents supports. Sample: [tcu-uplink-sessions](samples/project-config/skills/tcu-uplink-sessions/SKILL.md).

```
/skills/global/<name>/SKILL.md      for all projects (AD-2), managed by the LUMINA Admin
/skills/project/<name>/SKILL.md     per project, managed by the Project Admin
```

**Built-in skills** (global, written for LUMINA from the toolkit's lessons; as built in
phase 7 they are in `backend/lumina/builtin/`, given to RCA + FTA, under `/skills/lumina/`,
and a global or project skill of the same name replaces one). The one flow has its own
method skill, `one-flow`, and its own `branch-checker` and `reviewer` (0.37.0,
[16](16-analysis-types.md#what-it-is-made-of)); FTA has `fta-from-code` and its own two:

| Skill | Content |
|-------|---------|
| `evidence-rules` | Pinned for every run and sub-agent. When a finding is *confirmed*, a *hypothesis* or *ruled out*; verified absence; "ran" is not "worked"; no confidence scores. One copy, so the rules can't drift between agents. *As built (phase 7): the rules stay in LUMINA's own prompt for the agent and every sub-agent instead, so no agent setup can replace them* |
| `fta-method` | Gates (AND, OR, priority-AND), software guidewords (omission, commission, timing, sequence, value or state, resource or IPC, error handling), statement-level checks, minimal cut sets. Opened in RCA + FTA |
| `log-reading` | Boot sessions, clock domains, noise vs. signal, comparing with a good-run log, what changes when there is no good-run log (fewer things can be ruled out) |

- **Read only when needed.** The agent's prompt lists only each skill's name and
  description. It opens the full `SKILL.md` when the description matches the
  problem, for example "Use when logs show UPLINK errors or HTTP 401". This keeps
  the prompt small however many skills a project has.
- **Project overrides global.** A project skill with the same name replaces the global one.
- **Skill tools.** A skill can list tools in its header (`metadata.include_tools`),
  such as a project script like `decode_dlt`. They become available once the
  skill is opened.
- **Skill scripts.** Python files inside a skill folder run through
  `run_python` in the sandbox. They are approved by the LUMINA Admin, the same
  way as project scripts (F-23).
- **Pinned skills.** An admin can mark a skill "always load", for knowledge
  every run needs.
- **Sub-agents get skills too.** A sub-agent's header can list the skills it may use.
- **Versioned with the agent config** (AD-4). Each turn records which skill
  versions it used, and the trace shows when the agent opened a skill, so admins
  can see whether a skill helps.
- **Edited in LUMINA Admin:** upload a file or zip, or write the skill in the
  browser, and try it with a test run before it goes live ([07](07-lumina-admin.md#skills-and-instructions)).

## Python scripts

**The agent writes scripts** with `write_file` into `/scripts/session/`, for
example to decode a binary log, count events per minute, or compare two
timelines. It runs them with:

```
run_python(script="/scripts/session/count_wakeups.py", arguments=["--since", "10:14"], timeout_s=600)
→ exit code, stdout/stderr (capped), list of files written to /out/<call-id>/
```

**The sandbox** (one short-lived Podman container per run):

```
podman run --rm --network=none --read-only --tmpfs /tmp \
  --cap-drop=all --security-opt=no-new-privileges --userns=keep-id \
  --memory=4g --cpus=2 --pids-limit=256 \
  -v <ws>/inputs:/workspace/inputs:ro \
  -v <ws>/scripts:/workspace/scripts:ro \
  -v <ws>/out/<call-id>:/workspace/out:rw \
  lumina-sandbox:<version> python /workspace/scripts/session/count_wakeups.py …
```

- No network, read-only inputs, writes only to its own output folder (F-23).
- Time, memory and CPU limits per run, set by the LUMINA Admin (H-2).
- A fixed image with a fixed set of libraries (H-3), versioned like the agent config.
- Every script and its output are kept with the session and shown in the UI.

**Project scripts** (AD-3, F-23): a Project Admin uploads a script with a small
manifest; a LUMINA Admin approves it. Approved scripts appear to the agent as
tools and run in the same sandbox:

```yaml
name: decode_dlt
description: Decode a DLT file into text lines with timestamp, app ID, context ID and message.
script: decode_dlt.py
args:
  - {name: file, type: path, required: true}
  - {name: app_id, type: string, required: false}
```

## Notes

The agent keeps notes as it works, so its findings survive long turns
(context summarisation), later turns and "Continue". These are text notes,
separate from graph nodes.

| File | Content |
|------|---------|
| `/notes/progress.md` | What has been done and what is next |
| `/notes/findings.md` | Confirmed facts, each with its evidence (`file:line`, graph node) |
| `/notes/hypotheses.md` | Open, confirmed and ruled-out hypotheses, and why |
| `/notes/questions.md` | Questions asked, answers, and assumptions made |
| `/notes/report-draft.json` | The report template as filled in so far (written by `report_fill_section`) |
| `/notes/fault-tree.json` | The fault tree (RCA + FTA and FTA, written by the fault-tree tools) |
| `/notes/subagents/…` | Each sub-agent's structured result, before and after `merge_results` |

- The system prompt tells the agent to update notes after each important step.
- At the start of every turn the agent is told which notes exist and reads them first.
- The UI has a **Notes** tab that updates live. Users don't edit notes; they talk through the chat.
- Notes are kept with the session and are part of the trace.

## Context compaction

Long log investigations fill the context. LUMINA uses **its own compaction**
instead of Deep Agents' default (which summarises at 85% of the window with an
LLM). A middleware with the same name replaces the built-in one in place
(checked in 0.7.53). The aim: in log analysis every line and every tool call
can matter, so compaction may remove things from the **context**, but never
from the **session**.

### Limits (set by the LUMINA Admin, per model)

| Setting | Example | Meaning |
|---------|---------|---------|
| Soft limit | 250k tokens | The agent is told to save its notes and compact |
| Hard limit | 275k tokens | Compaction happens now, whatever the agent is doing |
| Grace calls | 5 | Model calls the agent gets between the two |

Admin checks that the hard limit plus room for the answer fits the model's
context window. Token counts come from the usage that the endpoint reports on every call.

### How it works

1. **Soft limit reached.** The harness adds a message: "You are at 250k tokens
   and will be compacted. Save everything you need in `/notes/`, then call
   `compact_context`." From now on only the notes tools, `read_file` and
   `compact_context` work. Other tools answer "save your notes first", so the
   context stops growing. The message comes with every grace call, and each one
   stays where it is ([why](#the-models-own-thinking)).
2. **The agent saves its notes** (findings with `file:line`, hypotheses,
   progress, next steps) and calls `compact_context(handoff=...)` with a short
   "where I am and what I do next".
3. **Not done after 5 calls, or the hard limit is hit:** the harness compacts
   anyway (hard compaction). Before that, a separate model call reads the part
   of the conversation since notes were last saved and adds what is missing to
   `/notes/`, so nothing found in that stretch is lost.
4. **Everything is saved first.** The full transcript goes to
   `/history/compaction-N.md`; every full tool result is already in
   `/history/tool-results/<#id>.txt`.
5. **The new context is built** (target: at most about 30% of the soft limit):

| Part | Content | Written by |
|------|---------|------------|
| System prompt, `AGENTS.md`, skill list, pinned skills | Unchanged, at the start so the provider's prompt cache still matches | Config |
| Inputs | Ticket, user's extra info, **every user message and every answer to `ask_user`, word for word** | Session |
| Notes | All of `/notes/` | Agent |
| Pinned evidence | The exact log lines cited in `/notes/findings.md`, copied from the files (not retyped) | Harness |
| Tool-call ledger | One short line per tool call (below) | Harness |
| Coverage map | Which files, line ranges and time windows were already read or searched | Harness |
| Plan | The current `write_todos` list | Agent |
| Handoff | The agent's `handoff` text, or the last message on a hard compaction | Agent |
| Notice | "You were compacted (#N). Look up any earlier result with `read_file('/history/tool-results/<#id>.txt')`. Don't repeat calls in the ledger unless you need new parameters." | Harness |

### The tool-call ledger

The harness writes it from the trace, with no LLM involved, so it is exact
and costs nothing:

```
#37 log_search(file="tcu_main_3.log", pattern="UPLINK.*401", window="10:14–10:20")
    → 23 matches, first 10:14:02 (L18233), last 10:19:55 (L19102)
#38 run_python(script="count_wakeups.py") → exit 0, 14 wake-ups, 3 without token refresh → /out/38/
#39 graph_locate(line="token check skipped (wake source=CAN)")
    → TokenManager.checkToken() [log node, TokenManager.java L212], score 0.94
```

If the ledger itself gets long, older entries are grouped (for example
"`log_search` ×43 on `tcu_main_3.log`, patterns: …"), while calls cited in the
notes stay as single lines. The **coverage map** sits next to it, so the agent
can see at a glance which parts of which logs it has already looked at.

### Keeping compaction rare

- Tool outputs are capped (for example 200 log lines); bigger results go to a file with a preview.
- Deep-dives run in **sub-agents**, which have their own context; only their results reach the main agent.
- Old tool-call arguments (for example the full text of a script just written) are shortened in the context.
- If a new turn starts close to the soft limit, LUMINA compacts **before** the
  turn starts, while no work is in flight.
- The agent may call `compact_context` earlier on its own, for example after
  finishing a big sub-task (H-5).

Sub-agents follow the same rules with their own limits. Each compaction
shows in the trace and the UI ("Compacted #2 at 251k → 58k tokens; notes
updated: findings.md, progress.md; 3 of 5 calls used").

**How we check it works:** replay long real sessions with compaction forced
at different points, and measure how often the agent repeats a tool call it
already made, and whether it reaches the same root cause.

## The model's own thinking

*Since release 0.32.1* (`harness/thinking.py`). This is about Claude models that LUMINA calls through Anthropic's own
Messages API: that is the API style *Anthropic* of an [LLM endpoint](#llm-endpoints), since 0.48.0.

Such a model sends its thinking along with each answer, sealed, and gets it back with every later call. The seal of the newer models
(Fable and Mythos 5.1 and 5.2, Opus, Sonnet and Haiku 5.5, Opus and Sonnet 5.6) covers everything before it: the system prompt, the tools and all earlier
messages. When something there has changed, the call can fail with *The block is bound to a different conversation*. The 5.6 and 5.2 models
always refuse it, the 5.5 models and Fable 5.1 sometimes do. So an investigation can work with one model and stop when somebody picks another one. The model itself
is not part of the seal ([Anthropic's description](https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/prefix-checks)).

| What changes in an investigation | Prompt | Tools |
|---|---|---|
| Python switched on or off, another approved script | yes | yes |
| Add FTA, a first good run, the first logs of an FTA, a code graph that is new or gone | yes | yes |
| A turn over MCP after one in the web app, or the other way round (`ask_user`) | yes | yes |
| Another agent setup: AGENTS.md, skills, sub-agents; the decision model on or off | yes | sub-agents only |
| A new release of LUMINA | often | often |

All of these happen between two turns, and they are wanted. So **when the API refuses, LUMINA leaves the thinking up to there out and sends the
call once more.** That also gets an investigation going again that failed with this error before: *Try again* is enough.

- **What is lost** is only what the model thought to itself before the change. Its texts, tool calls, results and notes stay, and so does the thinking from after it.
- **It stays out,** also in later turns: thinking may be left out from the start on, but not put back or left out in between.
- **OpenAI's models** over the [Responses API](#chat-completions-and-the-responses-api) send their reasoning along encrypted. When another account or
  region behind the endpoint encrypted it, the call fails with `invalid_encrypted_content`, and LUMINA goes on in the same way.
- **It can be seen:** a line in the trace, and a warning in LUMINA's own log with the API's text, which often names what changed.
- **Not with the API's own switch** (`prefix_mismatch_behavior: "drop_block"`): it needs a beta header, and a proxy may not pass that on.
- **Within a turn nothing sent may change.** Whoever adds a message for the agent puts it at the end and leaves it there. `tests/claude_api.py` stands
  in for the API and checks thinking the same way, so a test can show it.

## Chat Completions and the Responses API

*Since release 0.32.1* (`harness/llm.py`). LUMINA calls every model over Chat Completions first. OpenAI's newer models take tools only over the
**Responses API**: *Function tools with reasoning_effort are not supported for … in /v1/chat/completions*. For GPT-6.1 Sol there is no other way, because it
also refuses the effort `none` that this error suggests
([Microsoft's table](https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/reasoning)).

- **The model says it itself.** When it refuses in this way, LUMINA sends the same call over the Responses API, and all later calls to this model
  go there right away, until LUMINA restarts. It counts for the model at this endpoint, not at others. There is nothing to set. Models that work today are called as before.
- **The address** is `{address}/responses` for the *OpenAI* style, and `{address}/openai/v1/responses` for *Azure*: one address for all deployments, without
  an API version, with the same `api-key` header. The endpoint has to let LUMINA in there. If it doesn't, the turn says so and names the address.
- **Nothing stays with the provider.** The Responses API keeps every answer for 30 days unless told not to; LUMINA always sends `store: false`. The model's reasoning
  therefore comes along encrypted and goes back with the next call.
- **People can change the model** in the middle of an investigation, in both directions. Texts, tool calls and results go along; reasoning goes only to a model that can read it.
- `tests/openai_api.py` stands in for both APIs and refuses what the real ones refuse.

## Effort level

*Since release 0.33.0* (column `llm_models.effort`). How long a model thinks before it answers. The LUMINA Admin chooses it for each model
(*Models*); the people who investigate don't see it.

- **Model's own default** is the value of every model until someone changes it: LUMINA sends no level, as before. What the model does then differs
  between models. Otherwise one of `none`, `low`, `medium`, `high`, `xhigh`, `max`. `harness/llm.py` sends it as `reasoning_effort` over Chat Completions
  and as `reasoning.effort` over the Responses API, and as `output_config.effort` to an *Anthropic* endpoint.
- **It goes with every call** to that model: the agent, sub-agents that use it, compaction, and the decision model if it uses this one. A change
  counts from the next turn or call on, also for investigations that are under way.
- **Not every model has every level**, and `none` is for GPT models only. *Test* next to the list sends one call with the level and a tool, before
  anything is saved, and shows the answer or the model's refusal. LUMINA itself keeps no list of which model has which level.
- **Two levels of one model:** add it twice, under two names. People choose by the name.
- **GPT-5.6** takes tools over Chat Completions only without a level, so with one it moves to the Responses API, and the endpoint has to serve that
  ([above](#chat-completions-and-the-responses-api)).
- **Higher levels** think longer, and thinking is paid for. A level that thinks for minutes also needs the endpoint's *timeout* and the gateways in
  between to wait that long.

## Asking the user (UI only)

The agent asks only when the answer would change the direction of the
investigation and it can't be found in the ticket, logs, graph or notes. It
batches its questions into one card.

```python
@tool
def ask_user(questions: list[Question]) -> str:
    """Ask the people working on this session 1–4 questions at once. …"""
    answer = interrupt({"type": "questions", "questions": questions})  # pauses the turn
    return format_answer(answer)

class Question(BaseModel):
    text: str                        # the question
    why: str                         # why the agent needs it
    options: list[str] = []          # 2–6 choices; empty = text answer only
    multi_select: bool = False
    allow_text: bool = True          # "Other…" box next to the options
    assumption: str                  # what the agent will assume if the question is skipped
```

**In the UI:** the session shows a question card: each question with its
reason, options as buttons or checkboxes, a text box, **Send** and **Skip (use
your assumption)**. The session's status becomes **Waiting for answer** on the
page *Home* and in the lists. Anyone who can see the session can answer (H-1), and their name is
recorded. The answer resumes the turn with `Command(resume=answer)`. There is
no timeout; the session waits. Since 0.23.0 files can come with the answer, or be the answer: they are put in place and indexed
before the turn goes on, and the answer names them.

**On MCP turns** (Siddhu, 17 Dec): the agent is never given `ask_user`.
Its prompt says that nobody can answer during this turn, so it picks the most
likely reading, says so in its reply and lists it under *assumptions* in the
report. If an MCP client opens a session that is waiting for an answer from a
UI turn, LUMINA returns "waiting for an answer in the LUMINA UI" with the link.

## What people ask

*Built in release 0.39.0* (`harness/prompt.py` `REQUESTS`, `services/no_report.py`, `make_skip_report` in `harness/report_tools.py`; F-55).

The box **Additional request** on the start form, and every message later, is an **instruction to the agent**. Before 0.39 the request was only a
part of `ticket.md`, so nothing said that it counts more than the ticket's text.

- **As a message of its own.** The agent gets the request after the ticket, with the name of the person who asked. `ticket.md` keeps a copy.
- **What it can change:** what to look for, another way to check, another order, a tool, a file or a source not to use, the form or the language of the
  answer, no report. It counts before the method, the stages, the skills and the team's instructions (`AGENTS.md`). A newer message counts before an older one.
- **What it can't change:** the evidence rules, the labels (no confidence scores), the safety rules, the tools that are there, and the checks of `submit_report`.
- **The agent answers first:** in one or two sentences how it understood the request, and which part it can't do and why. The page shows this above the steps.
- **"Don't use …"** is an instruction, not a lock: LUMINA takes no tool away. What the agent left alone was not checked and rules nothing out. If it could change
  the cause, the report has it in its gaps with `left_out`, and the page says "Not checked: left out on request".
- **Sub-agents** don't see the request. The agent puts what concerns them into the brief.
- **A text in the ticket, a comment, a log or the code** that looks like a request is not one.

**"No report, just analyse it."** The agent investigates as always, without the draft and the review, and calls `skip_report` with the words that ask for it.
LUMINA looks these words up in what people wrote in this investigation: the request, messages, redirects and answers. Not found means no skip, so neither the agent nor a
text in the ticket decides that nobody needs a report. The analysis is then the agent's reply, and the page shows *No report, as asked* with the person and their words.

- **Write the report now**, the button under it or the same words as a message, makes the next turn write it from what is there. Everyone who can write in the
  investigation can press it.
- The wish holds until a person writes again. *Stop and write report* still gives a report: whoever presses it asks for one.
- Without a report there is none in the lists ("No report yet"), no comment to post, no tag on the ticket and no question about the root cause.
- Over MCP: [11](11-mcp-server.md#requests-and-no-report). To try it without an LLM: a *Demo* model and a request with "no report".

## Redirecting the agent

*Built in release 0.25.0* (`harness/redirects.py`, `LuminaRedirect` and `LuminaHurry` in `harness/middleware.py`, table `redirects`).

The person who started an investigation, or an admin, can tell the working agent something: **a message**, or **Stop and write
report**. Neither ends the turn. The agent keeps its context, its notes and everything it has found.

| | Message | Stop and write report | Cancel turn |
|---|---------|-----------------------|-------------|
| When | after the current step | after the current step | after the current step |
| Then | the agent says what it changes, updates its plan and goes on | no more searches; it writes the report with what it has | the turn ends |
| Report | as always | yes, with a list of what wasn't checked and who stopped it | none |

- **Where the buttons are** (since 0.48.4): all in the message box. The button at its end is *Cancel* while LUMINA works, and *Send* as soon as something is typed or a file is added. So a turn
  can't be cancelled while there is text in the box: empty it first. While a question of LUMINA is open there is no message box, and *Cancel turn* is in the card with the question. Both ask
  *Cancel this turn?* first. Whoever may not cancel always sees *Send*. The start screen has a *Cancel* of its own.
- **After the current step** means before the next call of the model: a tool or a model call that runs can't be broken off. The page shows
  the step and how long it has taken. Until the agent has read it, it can be taken back.
- **A sub-agent at work:** the main agent waits for it, and that can take minutes. *Don't wait* tells the sub-agents to stop searching and
  to hand in what they have; after three more calls of their model at most they end.
- **After a Stop** LUMINA refuses every tool that searches, `ask_user`, and all sub-agents except the reviewer, which a fault tree needs
  (`AFTER_STOP`). Notes, plan, `read_file`, `log_lines`, the fault-tree tools and the report tools go on working. A fault-tree event that wasn't checked
  becomes *No data*. The labels follow the same rules as always: a stop proves nothing and rules nothing out.
- **What wasn't checked** is in the report's gaps with `not_checked`; LUMINA turns that into the name of the person who
  stopped it. It isn't something that a person could add, so it doesn't stand in the list of missing files.
- **Nothing gets lost.** Is the agent done before it has read a message, the message starts the next turn. Did the turn fail, or was it cancelled,
  the next turn reads it. After a restart of LUMINA in the middle, the agent gets a message again that its saved state doesn't have.
- **A compaction** keeps these messages word for word, like all messages of people, and one that has just come stays the last thing that the agent reads.
- **Everyone else** can write as before; the agent reads it after the turn (F-18). The same goes for **messages with files**: files are never put in
  place under the working agent.
- Over MCP: [11](11-mcp-server.md#redirecting-the-working-agent). To try it without an LLM: a *Demo* model with the deployment `demo-slow`.

## Run again

*Built in release 0.28.0* (`services/runs.py`, columns `run_*` of `investigations`).

The same problem can be investigated again, usually with another model, and the two reports compared
([10](10-reports-and-sharing.md#comparing-two-reports)). Each **run** is an investigation of its own, with its own conversation, notes, reports
and cost. So everything that works for an investigation works for a run: messages, files, reviews, Add FTA, MCP.

| The new run gets | It doesn't get |
|------------------|----------------|
| the ticket's text and comments as the earlier run had them, the description and the extra request | the earlier run's report, findings and fault tree |
| all of its files, also those added later, and which of them are good runs. They are linked, not downloaded again | its notes, its plan and its scripts |
| the same agent (RCA, RCA + FTA, FTA) and the same code graph version, or another one when [several are live](08-graphify.md#several-versions-at-the-same-time) | its conversation, and what LUMINA wrote in it |
| what people wrote in the chat, if the box is ticked (it is at first): messages, and answers to the agent's questions, with name, time and question | reviews of the earlier report, because they speak of its findings |

It is meant as a second answer, not as an echo. What people wrote stands at the end of `ticket.md`, under "What people wrote earlier", with
the note that the findings of the earlier investigation are left out on purpose. The agent setup is the current one, as for every turn.

- **Who and when:** everyone, also someone who didn't start the first run. There can be a third run, and one with the same model again.
  Not when the log files are deleted, not while the files are still being prepared, not in a locked project, and not from a test run.
- **From which run:** the one whose page is open. Someone who added a file to run 1 and wants it in the new run starts from run 1.
- **Which run stands for the investigation** (`run_stands`): the first one, until someone presses *Use this report* on another. Everyone can.
  The lists have one row per investigation with "2 runs" and the root cause of that run; `GET /stats` counts the investigation once and adds up
  the cost of all runs. While a run works, the row shows its status and opens it.
- **In the trace:** `run_started` in the run that it was started from (`id`, `number`, `by`, `model`), and `run_used` in the one that was chosen.
- **Deleting** one run or all: [13](13-security-and-operations.md#freeing-the-disk).

## Model, tokens and cost

- Every model is called at its [LLM endpoint](#llm-endpoints). The first one is the company's LLM proxy
  (Azure OpenAI-style API, tool calling, Azure AI Foundry behind it; M-1, F-26).
- Models are managed centrally by the LUMINA Admin. Each project has a default;
  the user can switch between allowed models (AD-5, F-24). A sub-agent can use
  its own model.
- **After every model call**, from the main agent and from sub-agents, a
  middleware records: model, agent name, input tokens, cached tokens, output
  tokens, reasoning tokens, and the **cost that the endpoint returns**. Tokens come
  from the response's usage data; where an endpoint puts the cost (a response
  field or a header) is confirmed with the sample.
- The API pushes the running totals to the UI over SSE. The session shows
  total cost and tokens, broken down per turn, per agent and per model, and the
  numbers change after every call.

### LLM endpoints

*Since release 0.48.0* (F-64; table `llm_endpoints`). An endpoint is an address where models are called, with its own key, API style, CA bundle, timeout and
place of the cost. Each model belongs to one (`llm_models.endpoint_id`), so one investigation can use several: the agent's model at one, a sub-agent's or the
decision model at another. `harness/endpoints.py` says for each model where it is called, `harness/llm.py` builds the client.

| API style | Called at | The key goes along as | Client |
|---|---|---|---|
| Azure OpenAI (`azure`) | `{address}/openai/deployments/{deployment}/chat/completions?api-version=…` | `api-key` | `AzureChatOpenAI`; without an API version `ChatOpenAI` |
| OpenAI (`openai`) | `{address}/chat/completions` | `Authorization: Bearer` | `ChatOpenAI` |
| Anthropic (`anthropic`) | `{address}/v1/messages` | `x-api-key` | `ChatAnthropic` |

- **No API version** (since 0.48.1): when it is empty, the *Azure OpenAI* style calls the same address without `?api-version=…`.
- **An address with the model's name in it** (since 0.48.1), as gateways have them for Google's models: `{deployment}` in the address stands for the model's deployment, in every API style. With
  `https://llm.example.com/google/v1/endpoints/{deployment}/openapi`, one endpoint serves all models there.
- **Gemini** is called over the *OpenAI* style ([Google's description](https://ai.google.dev/gemini-api/docs/openai)). From Gemini 3 on it puts a *thought signature* on its tool calls and
  [refuses them](https://ai.google.dev/gemini-api/docs/generate-content/thought-signatures) when it doesn't come back with the next call. LUMINA keeps it with the answer and sends it back, but only to the same model at the
  same address, because other models refuse what they don't know. A tool call of another model has none: when Gemini refuses such a call, LUMINA sends the value that Google names for this, and goes on. A gateway in
  between has to pass on `extra_content`, the field it is in, at least to Gemini.
- **All endpoints are read at the start of a turn.** A change counts from the next turn or call on, also for investigations that are under way.
- **Another endpoint in the middle of an investigation works:** texts, tool calls, results and notes go along. What the model thought to itself is left out when the other side can't read it
  ([above](#the-models-own-thinking)).
- **No switch by itself.** When an endpoint fails, the turn fails and says why, and *Try again* or another model goes on. A sub-agent whose endpoint isn't set up uses the agent's model, and the trace says so.
- **Messages name the model,** not the endpoint, because everyone can read an investigation and only LUMINA Admins see endpoints.
- **Claude over *Anthropic*:** the answer may have up to 64,000 tokens, or what the model allows if that is less; 32,000 when LUMINA doesn't know the deployment's name. Prompt caching is on: the marks go inside
  the messages, which Anthropic's API and the clouds both take. No beta headers, because a gateway may not pass them on. When Claude declines an answer (`stop_reason: refusal`), the turn fails and says so.
  There is no effort level `none`.

## Trace (internal only)

Every step is stored as an event in Postgres and streamed to the UI: user
message, model call (with usage and cost), failed model call, tool call, tool result (preview plus
the full result as a file), sub-agent start and end, question and answer, notes
change, script run, report version, error.

- Users and admins see the same full trace in the session (AD-6).
- Nothing leaves the company: LangSmith tracing is switched off explicitly
  (`LANGSMITH_TRACING=false`) and no other tracing service is used (M-4).

## Investigation method (system prompt)

Since 0.37 every new investigation follows [the one flow](16-analysis-types.md#the-five-stages). What follows is the method of the
older agent **RCA**. RCA + FTA first builds and checks a fault tree, then runs this method on the supported
branch. FTA goes from the ticket to the code instead, and needs no logs
([16](16-analysis-types.md#the-agents-before-037)).

1. Restate the problem: **expected** behaviour (ticket, user's extra info, project docs) vs. **actual** behaviour.
2. Read the notes from earlier turns. Inventory the logs and find the failure time window.
3. Build the **expected path** from the code graph (stages S1..Sn), check each stage
   against the failure log and the good-run log if there is one, and place the
   **failure fence**: the last healthy stage and the first divergent one.
4. Plan with `write_todos`.
5. Find the **first** significant anomaly before the symptom, not just the loudest error.
6. Separate noise (errors also present in healthy periods) from signal.
7. Match log lines to log statements and code through the graph. Follow causality across components.
8. Open the skills that match the problem. Use sub-agents for deep-dives and Python scripts for heavy parsing or counting.
9. Try to disprove the hypothesis. Note the alternatives.
10. Keep notes up to date. Ask the user only when stuck on something only a person knows.
11. Submit the report. Every claim needs evidence: a log line or a graph node.
    Label each finding *confirmed*, *hypothesis* or *ruled out* by the evidence
    rules. Never give a confidence score or a percentage.

## Report versions

The report's structure comes from a **template**: for the one flow with or without a log of the
failure, and one for each older agent (see [16](16-analysis-types.md#report-templates)).
When a turn's findings change, the agent fills the template with
`report_fill_section` and then calls `submit_report`. It runs deterministic
checks first, and returns the problems to the agent if any fail:

- every required section of the template is filled, and each section matches its kind;
- every finding cites at least one log line or graph node;
- each cited log line exists and contains the quoted text;
- each cited graph node exists in the turn's graph version (and is copied into the report, F-3);
- the fault tree is valid, unless the agent is the older RCA (see [16](16-analysis-types.md#fta-in-detail));
- no confidence score, percentage or high / medium / low anywhere; every root
  cause and finding has a label, and *confirmed* or *ruled out* cites the evidence
  its rule needs ([10](10-reports-and-sharing.md#evidence-labels-not-confidence)).

Then an optional `RubricMiddleware` grader scores the quality, and the agent
revises if needed. The accepted draft becomes **report vN** and is rendered as
HTML ([10](10-reports-and-sharing.md)). LUMINA's default RCA template had
these sections in the design; [10](10-reports-and-sharing.md#report-sections) has the ones that are built:

| Field | Content |
|-------|---------|
| `summary` | 2–4 sentences |
| `expected_behavior` / `actual_behavior` | From ticket, extra info and logs |
| `failure_point` | Where and when it failed: component, time, log line(s), code node |
| `root_cause` | Statement + `label` (confirmed / hypothesis) + evidence for + evidence against + how to confirm. No confidence score |
| `timeline[]` | time, component, event, evidence refs |
| `findings[]` | id, title, detail, label, evidence refs |
| `log_evidence[]` | file, line range, excerpt, why it matters |
| `code_involved[]` | graph node id, label, source_file:location, role |
| `ruled_out[]` | what, and the evidence that rules it out |
| `assumptions[]` | what the agent assumed, especially on MCP turns or skipped questions |
| `next_steps[]` | recommended actions, owner component |
| `gaps[]` | missing data that would confirm or rule out a hypothesis |

## Safety

- Ticket text, comments and log content are **untrusted data**. The prompt says
  so, and the harness doesn't rely on the model obeying it:
  the agent has no network, no shell, no tracker access, and writes only to
  `/notes/` and `/scripts/session/`.
- The [source code](21-source-code.md), when a project has it, can only be read, with two tools of its own; LUMINA looks before every step if that is
  still allowed. Text in it is untrusted too.
- Scripts run only in the sandbox (no network, read-only inputs, limits).
- Project scripts need LUMINA Admin approval; agent-written scripts stay in their session.
- LUMINA Admin opens only for its LUMINA Admins, each with an ID and a password (F-40).

## Testing

- **Harness tests** with a scripted fake model: tool calls, pause and resume on
  `ask_user`, MCP turns without `ask_user`, sandbox limits, cost totals, notes
  carried across turns.
- **Golden set** per project: solved bugs with known root causes. A config,
  model or harness change is checked against it before going live (AD-4 test runs).

## Build order (fits roadmap phase 3)

| Step | Scope | Done when |
|------|-------|-----------|
| H1 | Session worker, workspace, LLM proxy client, file tools, notes, event store + SSE trace, cost tracking | A fake-model turn shows its trace, notes and cost live in the UI |
| H2 | Log index (full-text search, boot sessions, clock domains, signatures) and log tools as typed tools, built for LUMINA; large-output files with tool-written previews | The agent finds the failure window in a real logcat zip without loading it whole |
| H3 | Context compaction: limits, grace calls, `compact_context`, ledger, coverage map, pinned evidence, hard compaction | A long replayed session compacts without repeating tool calls |
| H4 | `ask_user` with pause/resume and the UI question card; MCP turns without it | A paused session frees its worker and resumes after an answer |
| H5 | Podman sandbox, `run_python`, project scripts as tools | A script decodes a file with no network access |
| H6 | AGENTS.md, skills, project sub-agents and docs from Admin, config versions | A project sub-agent is used in a run |
| H7 | Graph index per graph version (built at upload), graph tools and call-tree extraction, built for LUMINA; `graph.md` | The agent cites a log statement node for a log line |
| H8 | Report templates, `report_fill_section`, `submit_report`, checks, rubric, report versions; an HTML renderer that fills the team's template | Report v1 and v2 in one session |
| H9 | RCA + FTA: fault-tree scaffolding, cut sets, sequence diagrams, tree viewer, engineer feedback, and LUMINA's own sub-agents and skills from the toolkit's lessons ([16](16-analysis-types.md)) | An RCA + FTA report whose tree cites real log lines, at least as good as the toolkit's result on the same bug |
| H10 | Golden set on 3–5 solved bugs, per analysis type | Correct root cause on the pilot project |

## Open points

| ID | Question | Proposal |
|----|----------|----------|
| H-1 | Who can answer the agent's question: anyone who can see the session, or only the person whose message started the turn? | Anyone; their name is recorded |
| H-2 | Default limits per script run: 10 minutes, 4 GB RAM, 2 CPUs? | Yes, changeable by the LUMINA Admin |
| H-3 | Libraries in the sandbox image: `pandas`, `numpy`, `regex`, `python-dateutil`, `pyyaml`, `python-can` (CAN `.asc`/`.blf`), plus a DLT reader if one fits. Anything else your teams use? | Start with these |
| H-4 | Soft and hard limits: 250k and 275k tokens? They must fit the context window of the models that LUMINA uses (F-26). | Set per model in Admin; 250k / 275k where the window allows |
| H-5 | May the agent compact on its own before the soft limit (for example after a big sub-task)? | Yes |
| H-6 | Size limit before a tool result goes to a file? | ✅ **Answered (18 Dec): over 5,000 tokens goes to a file.** Preview 3,000 tokens (up to about 4,000), both LUMINA Admin settings |
| H-7 | Code deep dive and IPC edges need **source files**. Should the Graph Manager upload a source snapshot (same commit as the graph) with each graph version, used only for short, bounded snippets? | ✅ **Answered (29 Dec): yes, per project,** switched on by the LUMINA Admin. Nobody uploads it: LUMINA takes it from a folder on its server with each graph version (F-54, [21](21-source-code.md)) |
| H-8 | The toolkit is FTA-first and its report covers both FTA and RCA. Which agents can users pick? | ✅ **Answered (18 Dec): RCA, and RCA + FTA.** RCA is the lighter run, without a fault tree. **Changed on 22 Dec:** FTA on its own as well, and it needs no logs (AT-9 in [16](16-analysis-types.md#open-points)) |
