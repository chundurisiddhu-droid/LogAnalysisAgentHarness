# 09 – Agent harness (analysis engine)

> **Plan, 17 Dec 2026.** Based on Siddhu's answers in
> [15-open-questions.md](15-open-questions.md). Built on **Deep Agents**
> `deepagents` **0.7.53** (still the latest release on 17 Dec 2026). Feature
> research: [deep-agents-features.md](deep-agents-features.md). Code sketches
> show the shape of the design; the exact API is checked against the pinned
> version when coding.

## What the harness must do

| Capability (Siddhu, 17 Dec) | How | Section |
|---|---|---|
| Call tools | Built-in file tools, log tools, graph tools, project tools | [Tools](#tools) |
| Use sub-agents | Built-in sub-agents plus sub-agents defined per project in Admin | [Sub-agents](#sub-agents) |
| Use skills | Global and project skills (`SKILL.md` folders) from Admin, read only when relevant | [Skills](#skills) |
| Write Python scripts | Writes `.py` files into its own script folder | [Python scripts](#python-scripts) |
| Run Python scripts | `run_python` runs them in a Podman sandbox with no network | [Python scripts](#python-scripts) |
| Save notes of its analysis | Notes files in the session, shown live in the UI, kept across turns | [Notes](#notes) |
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
  session's queue (F-18). Different sessions run in parallel, 6 at most (NF-2).
- A turn that **pauses on a question** saves its checkpoint and frees the worker
  slot. The answer puts the turn back in the queue, and it resumes where it stopped.
- Each turn uses the **current** agent config, graph version and model, and
  records which ones it used. The model can be changed between turns (F-24).
- A turn ends in one of two ways: a chat reply only (a question was answered),
  or a chat reply **plus a new report version** (the findings changed, R-7).
- No duration or cost limit (A-8, F-19). Only the session's starter or a
  project admin can cancel a running turn (A-10).

## Building the agent for a turn

```python
cfg   = load_agent_config(project, version=cfg_version)   # AGENTS.md, skills, sub-agents, docs, scripts, models
graph = GraphIndex(project, version=graph_version)
ws    = Workspace(session)                                 # folder on disk, see below
ui    = turn.channel == "ui"                               # False for MCP turns

agent = create_deep_agent(
    model=proxy_model(turn.model),                         # Azure OpenAI-style proxy (M-1, F-26)
    system_prompt=LUMINA_PROMPT + (ASK_RULES if ui else NO_USER_RULES),
    memory=["/config/AGENTS.global.md", "/config/AGENTS.md"],
    skills=["/skills/global/", "/skills/project/"],
    tools=[
        *log_tools(ws), *graph_tools(graph), *notes_tools(ws),
        run_python(ws, sandbox), *project_script_tools(cfg, sandbox),
        submit_report(ws, graph),
        *([ask_user] if ui else []),                       # never offered on MCP turns
    ],
    subagents=builtin_subagents() + cfg.subagents,         # project sub-agents from Admin (F-12)
    middleware=[usage_and_cost_tracker(session), event_recorder(session)],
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
/inputs/uploads/turn-N/…      files uploaded in a turn (read-only)
/inputs/log_index.json        inventory: files, formats, sizes, time ranges, error groups
/config/…                     AGENTS.md files (read-only)
/skills/…                     skills (read-only)
/docs/project/…               reference docs added in Admin (read-only, F-12)
/graph/graph.md               map of the code graph (read-only, G-10)
/notes/…                      the agent's notes (writable)
/scripts/session/…            scripts the agent writes (writable)
/scripts/project/…            approved project scripts (read-only, AD-3)
/out/<call-id>/…              output of each script run (read-only for the agent)
/reports/vN.json              accepted report versions
```

The workspace is stored with the session, so every turn, and every later
"Continue", starts with everything earlier turns produced.

## Tools

| Group | Tools | Notes |
|-------|-------|-------|
| Files (Deep Agents built-in) | `ls`, `read_file` (paged), `glob`, `grep`, `write_file`, `edit_file` | Writes only in `/notes/` and `/scripts/session/` |
| Planning (built-in) | `write_todos` | The plan is shown live in the UI |
| Sub-agents (built-in) | `task` | See below |
| Skills (built-in) | Skill list in the prompt; the agent opens a skill's `SKILL.md` with `read_file` | See [Skills](#skills) |
| Logs | `log_inventory`, `log_search` (regex, time window, context lines), `log_slice` (merge files by time), `error_groups` (normalised signatures + counts), `stacktraces`, `log_lines` (exact lines for citations) | Outputs are capped; logs are never loaded whole |
| Graph | `graph_tree`, `graph_search`, `graph_node`, `graph_neighbors`, `graph_path`, `graph_locate`, `graph_community` | See [08](08-graphify.md#agent-graph-tools). `graph_tree(path)` lists one folder on demand (G-10) |
| Python | `run_python` | Runs a script in the sandbox |
| Project tools | One tool per approved project script (for example `decode_dlt`) | From each script's manifest |
| Questions | `ask_user` | UI turns only |
| Report | `submit_report` | Validates and saves the next report version |

Large tool results are written to a file automatically, and the agent sees a
preview plus the path (Deep Agents offloading).

## Sub-agents

Each sub-agent works in its own context and returns only its result, which
keeps the main agent's context small. Several can run in parallel.

**Built-in (global):**

| Name | Job | Returns |
|------|-----|---------|
| `log-investigator` | Deep-dive into one file, component or time window | Findings with `file:line` evidence |
| `code-correlator` | Map log lines to log statements and code in the graph | Code nodes, paths, confidence |
| `timeline-builder` | Merge events across files around the failure | Ordered events with evidence |
| `script-writer` | Write and run a Python script for heavy parsing or statistics | Script path, output summary |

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
- **Edited in LUMINA Admin:** upload a folder or zip, edit `SKILL.md` in the
  browser, and try it with a test run before publishing.

## Python scripts

**The agent writes scripts** with `write_file` into `/scripts/session/`, for
example to decode a binary log, count events per minute, or compare two
timelines. It runs them with:

```
run_python(script="/scripts/session/count_wakeups.py", args=["--since", "10:14"], timeout_s=600)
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

- The system prompt tells the agent to update notes after each important step.
- At the start of every turn the agent is told which notes exist and reads them first.
- The UI has a **Notes** tab that updates live. Users don't edit notes; they talk through the chat.
- Notes are kept with the session and are part of the trace.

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
dashboard. Anyone who can see the session can answer (H-1), and their name is
recorded. The answer resumes the turn with `Command(resume=answer)`. There is
no timeout; the session waits.

**On MCP turns** (Siddhu, 17 Dec): the agent is never given `ask_user`.
Its prompt says that nobody can answer during this turn, so it picks the most
likely reading, says so in its reply and lists it under *assumptions* in the
report. If an MCP client opens a session that is waiting for an answer from a
UI turn, LUMINA returns "waiting for an answer in the LUMINA UI" with the link.

## Model, tokens and cost

- All model calls go through the company's **LLM proxy** (Azure OpenAI-style
  API, streaming and tool calling, Azure AI Foundry behind it; M-1, F-26). The
  client is `AzureChatOpenAI` or `ChatOpenAI` with the proxy's URL, depending
  on the sample request (⏳ F-26).
- Models are managed centrally by the LUMINA Admin. Each project has a default;
  the user can switch between allowed models (AD-5, F-24). A sub-agent can use
  its own model.
- **After every model call**, from the main agent and from sub-agents, a
  middleware records: model, agent name, input tokens, cached tokens, output
  tokens, reasoning tokens, and the **cost returned by the proxy**. Tokens come
  from the response's usage data; where the proxy puts the cost (a response
  field or a header) is confirmed with the sample.
- The API pushes the running totals to the UI over SSE. The session shows
  total cost and tokens, broken down per turn, per agent and per model, and the
  numbers change after every call.

## Trace (internal only)

Every step is stored as an event in Postgres and streamed to the UI: user
message, model call (with usage and cost), tool call, tool result (preview plus
the full result as a file), sub-agent start and end, question and answer, notes
change, script run, report version, error.

- Users and admins see the same full trace in the session (AD-6).
- Nothing leaves the company: LangSmith tracing is switched off explicitly
  (`LANGSMITH_TRACING=false`) and no other tracing service is used (M-4).

## Investigation method (system prompt)

1. Restate the problem: **expected** behaviour (ticket, user's extra info, project docs) vs. **actual** behaviour.
2. Read the notes from earlier turns. Inventory the logs and find the failure time window.
3. Plan with `write_todos`.
4. Find the **first** significant anomaly before the symptom, not just the loudest error.
5. Separate noise (errors also present in healthy periods) from signal.
6. Match log lines to log statements and code through the graph. Follow causality across components.
7. Open the skills that match the problem. Use sub-agents for deep-dives and Python scripts for heavy parsing or counting.
8. Try to disprove the hypothesis. Note the alternatives.
9. Keep notes up to date. Ask the user only when stuck on something only a person knows.
10. Submit the report. Every claim needs evidence: a log line or a graph node.

## Report versions

`submit_report(result: AnalysisResult)` is called when a turn's findings
change. It runs deterministic checks first, and returns the problems to the
agent if any fail:

- every finding cites at least one log line or graph node;
- each cited log line exists and contains the quoted text;
- each cited graph node exists in the turn's graph version (and is copied into the report, F-3);
- expected vs. actual, failure point and root cause are filled in.

Then an optional `RubricMiddleware` grader scores the quality, and the agent
revises if needed. The accepted result becomes **report vN** and is rendered as
HTML ([10](10-reports-and-sharing.md)). The schema is unchanged:

| Field | Content |
|-------|---------|
| `summary` | 2–4 sentences |
| `expected_behavior` / `actual_behavior` | From ticket, extra info and logs |
| `failure_point` | Where and when it failed: component, time, log line(s), code node |
| `root_cause` | Statement + `confidence` (high/medium/low) + reasoning |
| `timeline[]` | time, component, event, evidence refs |
| `findings[]` | id, title, detail, severity, evidence refs |
| `log_evidence[]` | file, line range, excerpt, why it matters |
| `code_involved[]` | graph node id, label, source_file:location, role |
| `ruled_out[]` | what and why |
| `assumptions[]` | what the agent assumed, especially on MCP turns or skipped questions |
| `next_steps[]` | recommended actions, owner component |
| `gaps[]` | missing data that would raise confidence |

## Safety

- Ticket text, comments and log content are **untrusted data**. The prompt says
  so, and the harness doesn't rely on the model obeying it:
  the agent has no network, no shell, no tracker access, and writes only to
  `/notes/` and `/scripts/session/`.
- Scripts run only in the sandbox (no network, read-only inputs, limits).
- Project scripts need LUMINA Admin approval; agent-written scripts stay in their session.
- LUMINA Admin is protected by a password (F-33).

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
| H2 | Log index and log tools | The agent finds the failure window in a real logcat zip |
| H3 | `ask_user` with pause/resume and the UI question card; MCP turns without it | A paused session frees its worker and resumes after an answer |
| H4 | Podman sandbox, `run_python`, project scripts as tools | A script decodes a file with no network access |
| H5 | AGENTS.md, skills, project sub-agents and docs from Admin, config versions | A project sub-agent is used in a run |
| H6 | Graph tools and `graph.md` | The agent cites a log statement node for a log line |
| H7 | `submit_report`, checks, rubric, report versions | Report v1 and v2 in one session |
| H8 | Golden set on 3–5 solved bugs | Correct root cause on the pilot project |

## Open points

| ID | Question | Proposal |
|----|----------|----------|
| H-1 | Who can answer the agent's question: anyone who can see the session, or only the person whose message started the turn? | Anyone; their name is recorded |
| H-2 | Default limits per script run: 10 minutes, 4 GB RAM, 2 CPUs? | Yes, changeable by the LUMINA Admin |
| H-3 | Libraries in the sandbox image: `pandas`, `numpy`, `regex`, `python-dateutil`, `pyyaml`, `python-can` (CAN `.asc`/`.blf`), plus a DLT reader if one fits. Anything else your teams use? | Start with these |
