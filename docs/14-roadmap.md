# 14 – Implementation plan (phases)

> **18 Dec 2026.** Replaces the first roadmap proposal. It follows the answers
> in [15-open-questions.md](15-open-questions.md): no login (a typed name), a
> password for LUMINA Admin, one developer, no target date. **Deployment (Siddhu,
> 18 Dec):** no pipeline; each release is a zip copied to the server by hand,
> unpacked into its own folder and run by systemd (RHEL now, Windows later), and
> all data lives in one central folder that every release uses. See
> [Releases and the central folder](#releases-and-the-central-folder).
> The harness steps H1–H10 come from [09](09-analysis-engine.md#build-order-fits-roadmap-phase-3).
> Three short names for things only the real systems can answer: **S1** Jira (can the service account read tickets
> and attachments?), **S2** RTC (which login and OSLC addresses work?), **S3** a real code graph (size, speed).

## How we build

- **Each phase ends with something Siddhu can use and check** in the real app,
  not only in tests. A phase is one or more pull requests into `main`.
- **Every phase ships working code:** API, UI, tests, migrations and the
  release packaging move together. Nothing is "UI later".
- **Fake first, real when the details arrive.** Where we still wait for a
  detail (tracker URLs, the LLM proxy sample, the server), the phase builds
  against a fake (a fake tracker, a scripted model) behind the same interface,
  and the real one is a small swap.
- **Company material stays out of the repo** (the team's toolkit, the combined
  template, real graphs, real logs). Tests use made-up data.

## Build stack

Small enough for one developer to run, back up and fix
([F-27](15-open-questions.md), proposal there accepted unless Siddhu says otherwise).

| Concern | Choice | Why |
|---------|--------|-----|
| Backend | Python 3.12, **FastAPI**, SQLAlchemy 2, Alembic | One language with the agent (Deep Agents is Python) |
| Database | **PostgreSQL 16** | Projects, investigations, events, audit, LangGraph checkpoints |
| Files | **Files on disk** in the central folder (`LUMINA_HOME`) | Attachments, workspaces, graph indexes, reports. No MinIO |
| Job queue | **A Postgres table** (`SELECT … FOR UPDATE SKIP LOCKED`) | No Redis. 6 turns at a time is small |
| Agent | **deepagents 0.7.53** (pinned), LangGraph | See [09](09-analysis-engine.md) |
| Log index | SQLite + FTS5, one file per investigation | Fast search without loading logs whole |
| Graph index | SQLite, one file per graph version | Built once at upload, shared by all investigations |
| Frontend | **React + TypeScript**, Vite, React Router | Siddhu's choice. Desktop only |
| Live updates | Server-Sent Events | Trace, notes, plan, cost |
| Script sandbox | A short-lived **Podman** container per script run, no network (Linux) | AD-3, H5. Windows needs its own answer later |
| MCP | Official MCP Python SDK, Streamable HTTP | Phase 8 |
| Deployment | **Release zip + systemd**: code only, installed offline into its own folder (Python venv from bundled wheels); data in the central folder `LUMINA_HOME` | Siddhu's way of running servers (18 Dec). Windows service in phase 9 |

## Releases and the central folder

Siddhu's process (18 Dec): no CI/CD to the server. A new version (v1, v2, v3…) is
a zip, copied to the server, unpacked and run with systemd. **Code and data are
kept apart:**

```
/opt/lumina/releases/lumina-0.1.0/   release = code only (+ its own venv)
/opt/lumina/releases/lumina-0.2.0/
/opt/lumina/current -> releases/lumina-0.2.0       what systemd runs
/srv/lumina/                         central folder (LUMINA_HOME), shared by all releases
  config/lumina.env   data/   backups/   logs/   postgres/ (PostgreSQL's data, optional)
```

Upgrade = unpack, `install.sh`, stop, `lumina migrate`, point `current` at the new
folder, start. Rollback = point `current` back (and restore the backup if the
schema changed). Steps: [deploy/release/INSTALL.md](../deploy/release/INSTALL.md).
CI builds the zip on every push (download it from the run's artifacts).

**What this means and how LUMINA handles it:**

| Topic | Risk | What LUMINA does |
|-------|------|------------------|
| Schema changes between releases | v2 changes the database; going back to v1 then finds tables it doesn't know | Every schema change is a numbered migration. **Before migrating, LUMINA backs up the database** into `backups/`. A release **refuses to start on a schema a newer release made**, and says which backup to restore. Migrations are written to only add (new tables, new nullable columns) where possible; such a release can let the older one run with `LUMINA_ALLOW_NEWER_SCHEMA=true` |
| Two releases at once | v1 and v2 writing the same database and folders, or migrating under a running release | Every process writes a heartbeat. A release **refuses to start, and `lumina migrate` refuses to run, while a different release is alive**. A crashed one stops counting after 90 s. Processes of the same release (API, later workers) run side by side. Migrations hold a database lock |
| Database: PostgreSQL vs. a file | Siddhu wants "all databases" in the central folder | **PostgreSQL (recommended)**: installed once, its data folder inside the central folder, shared by all releases; handles 6 parallel investigations and live updates; backups with `pg_dump`. **SQLite**: just a file in the central folder, nothing to install, easy on Windows, but one writer at a time, which is weak for 6 parallel investigations streaming events |
| Releases on disk | Each release has its own venv (~100 MB) | Keep the last two or three, delete older ones by hand |
| Files in the central folder | A newer release may change how it stores files | Same rule as the schema: only add, never rewrite in place without a backup |
| Windows later | Paths, services, sandbox | Paths come from `LUMINA_HOME` only; no Linux-only calls in the app. Windows service, PostgreSQL install and the script sandbox are planned in phase 9 |

## Phases

**Status (22 Dec 2026):** Phases 1 to 8 are built and tested (release 0.8.0), and so are the
decision model for tool results (0.9.0), clearer tool outputs (0.9.1), the MCP tool for
past investigations (0.9.2), deleting investigations (0.10.0), LUMINA's own log
(0.10.1), the team's report template (0.11.0), fixes for lists and names that were cut off or
squeezed in the web app (0.11.1, 0.11.3), a fix for downloading attachments from RTC (0.11.4) and
FTA as an agent of its own that needs no logs (0.12.0). Since 0.12.1 a report opens in a browser tab, since
0.12.2 the logo in LUMINA Admin stays in Admin, and since 0.12.3 the conversation has more room on the
investigation page. 0.13.0 is the first of three steps to company sign-in, which stays
switched off. Since 0.14.0 LUMINA has an opening animation, and since 0.15.0 a guide for
using it over MCP and its release number in the web app. 0.16.0 is the second step to company sign-in: it
can be switched on. 0.17.0 is the third: people have roles by name then, instead of shared passwords. Since 0.18.0 a
start screen shows what LUMINA does until the agent works. 0.19.0 brought questions in plain English about a project's
code, which 0.31.0 took out again for now. Since 0.20.0 each Jira or RTC login is entered once, and projects choose from them, and since
0.20.1 investigations and reports open faster over a slow connection; 0.21.0 an ID and a password for each LUMINA
Admin, Project Admin and Graph Manager. Since 0.22.0 LUMINA can take new code graphs from a folder by itself, which stays
switched off for now, since 0.23.0 people can add files to an investigation that exists, since 0.24.0 a click on a
cited line opens the log at that line, and since 0.25.0 people can redirect the agent while it works, or stop it and get a report. 0.26.0 has a new
LUMINA Admin: a menu in groups, one page for each project, and one button to upload a skill. Since 0.27.0 people can post a report's
summary to its Jira or RTC ticket, once a LUMINA Admin has switched that on.
Since 0.28.0 an investigation can be run again with another model, and the two reports compared.
Since 0.29.0 people can mark a log as a good run, and LUMINA compares the log with the problem with it.
Since 0.30.0 LUMINA asks people if the root cause was right, once they can know it.
Since 0.30.1 the button that downloads a report is in plain view (Siddhu, 26 Dec: "There is no download button for the report"; it was only behind *Review*).
Since 0.30.2 each investigation in the sidebar has a button that deletes it (Siddhu, 26 Dec: "add a delete session button in the left side bar"). Proposed
here, not confirmed by Siddhu yet: people see it only on their own investigations, a LUMINA Admin on all.
0.31.0 takes out *Ask the code* for now (Siddhu, 26 Dec: "remove this feature for now"); the agent keeps its tool `graph_explore`.
Since 0.32.0 a ticket whose analysis is done gets a tag in Jira or RTC, once its project has one.
Since 0.32.1 an investigation goes on when a Claude model refuses its earlier thinking, for example after a change of the model (Siddhu, 26 Dec: "When I
change the model in middle of the investigation i got this message"; [09](09-analysis-engine.md#the-models-own-thinking)). Not tried with a real Claude model.
The same release calls OpenAI's models that take tools only over the Responses API there (Siddhu's error with GPT-6.1 Sol, 26 Dec;
[09](09-analysis-engine.md#chat-completions-and-the-responses-api)). Not tried with a real one, nor through the company's proxy.
Since 0.33.0 the LUMINA Admin sets each model's effort level (Siddhu, 26 Dec: "set effort level in admin for these models").
Since 0.33.1 the graph tools say when a list was cut or a search stopped, and *Add FTA* gives the agent its full instruction (Siddhu, 27 Dec: "Okay fix
them", after asking about the limits; [08](08-graphify.md#agent-graph-tools)). Not tried with a real model.
Since 0.34.0 people build skills for their project in a chat, from the code graph and the SWAD, and an admin approves them ([20](20-skill-builder.md)).
Since 0.35.0 LUMINA Admin has a [Health page](#the-health-page-between-phases-8-and-9).
Since 0.36.0 the skill builder takes several files at once, works in fewer steps, and shows calls, tokens and cost ([below](#the-skill-builder-again-between-phases-8-and-9)).
Since 0.37.0 there is one flow in place of RCA, RCA + FTA and FTA ([below](#one-flow-between-phases-8-and-9)).
Since 0.37.2 the agent has the same tools, skills and sub-agents in every investigation (Siddhu, 29 Dec: "no need to divide inside, give all tools everytime";
[16](16-analysis-types.md#what-it-is-made-of)). Not tried with a real model: look if it calls tools that have nothing to read.
Since 0.38.0 the agent can get a project's source code, when a LUMINA Admin turns it on, and reports name implementation gaps ([below](#source-code-for-the-agent-between-phases-8-and-9)).
Since 0.38.1 the line under the message box names the model while LUMINA works (Siddhu, 29 Dec: "when the agent is running we cant see the llm model name").
Since 0.39.0 the agent follows what people write into *Additional request*, also "no report" ([below](#what-people-ask-between-phases-8-and-9)).
Since 0.39.1 a code graph can be added without a software version (Siddhu, 30 Dec: "dont make Software version mandatory while updating or adding graphs").
The code date stays mandatory. Graphs from the folder never needed one; now their check doesn't mention it either.
Since 0.40.0 people can ask for access to a project, and its Project Admins decide. It is switched off, with a switch of its own beside company sign-in ([below](#project-access-switched-off-between-phases-8-and-9)).
Since 0.41.0 several versions of a project's code graph can be live, and people choose one for an investigation; switched off for now ([below](#several-software-versions-between-phases-8-and-9)).
Since 0.42.0 the guides for users, Graph Managers and Project Admins are inside LUMINA ([below](#the-guides-between-phases-8-and-9)).
Since 0.43.0 there is one page *Admin login* for everybody who looks after something, and a button to one's own project, with and without company sign-in ([below](#admin-login-between-phases-8-and-9)).
Since 0.44.0 everyone can make their own key for an AI assistant once company sign-in is on, and the MCP tools are tidied up ([below](#mcp-for-everyone-between-phases-8-and-9)).
Since 0.45.0 the dashboard shows the projects as buttons with only their names, without numbers and states (Siddhu, 31 Dec: "in projects dont show numbers just give project names as buttons").
The dashboard, *Investigations* and *Active runs* have no line under the title any more, and their lists no root cause, agent and inputs, and no filters for agent and root cause. Since 0.46.1 a project's page is the same.
*Contact* at the bottom of the sidebar shows whom to ask about LUMINA. LUMINA Admins enter the names and a text on the page *Contact* (F-60, no migration), because this repository is public. Until then the window says that there are no contacts yet.
Since 0.46.0 the page *Home* takes the place of the dashboard, and *Active runs* is a status on the page *Investigations* ([below](#home-between-phases-8-and-9)).
Since 0.46.1 a project's page has the short list of *Investigations* too (Siddhu, 1 Jan: "go to any project page you will still see the old format"), without the lines with the key, the tracker, the model and the code graph under its name.
The line about the code graph is on *New investigation*, below the project. What an admin wrote as the project's description stays. *Delete* is in the list on the left and in the investigation.
*New investigation* shows only the number and the date of the code graph, not what was typed as its software version (Siddhu, 1 Jan: "comments of that graph version, which is not required").
Since 0.46.2 the agent's questions keep their height below a long conversation (Siddhu, 1 Jan: "lumina is asking me questions but unable to view them"). Before, the longer the conversation, the less of them could be seen, down to nothing, and the buttons were covered.

**Next is the setup on the company server**, done by an AI model inside the company from the
[setup guide](17-setup-guide.md): env file, LLM key, hosting. It is also the first try of
everything that needed the real systems (S1 to S3, F-26, SV-1 to SV-9), so expect findings.
Whoever adds a feature starts with [18](18-adding-a-feature.md).

The agent has run only with a scripted test model
and the demo model; the real model waits for the company's LLM proxy
(F-26). The graph checks have run on Graphify 0.9.111 output for made-up code, not
yet on a graph from the pinned build. The Python sandbox ran in Docker here, not yet
in Podman on RHEL (SV-2, SV-7). The fault-tree download was checked against the
team's format locally, not yet in the team's viewer. The MCP server was used with the
official MCP Python client, not yet from Claude Code on the company network. After the
setup comes phase 9 (golden set, hardening, go-live).

| # | Phase | Main contents | Siddhu can check | Waiting on |
|---|-------|---------------|------------------|------------|
| **1** | **Foundation** | Repo layout, CI, database and migrations. Release zip, install script and systemd unit; central folder; one release at a time; backup before every schema change. Typed name instead of login. LUMINA Admin password. Projects: create, edit, lock, delete (keep or delete reports). Models and limits list; default model and default agent per project. Audit log of admin changes. UI shell in the prototype look, and the Admin pages for all of this. | Install the zip on RHEL by [INSTALL.md](../deploy/release/INSTALL.md). Create "Suzuki" in Admin with a default model and agent. Type a name and see Suzuki in the sidebar. Lock it and see the sidebar say so. Every change is in the audit log. | — |
| **2** | **Ticket intake** | Tracker adapter interface, Jira and RTC adapters (all details configurable), fake tracker. Tracker connection per project in Admin, with a test button. Fetch details pop-up: summary, description, comments (off by default, pick all or some), attachments. Download and cache per ticket. Unpack archives up to 5 levels, pick files inside them. Local uploads (resumable). Limits 2 GB per file and 5 GB per investigation, counted after unpacking. "Investigated before" banner. New investigation page with the Agent (RCA / RCA + FTA) and model pickers. | Do the whole intake on the fake tracker, then on real Jira once it is configured. The investigation is saved as *queued* with its files ready. No agent yet. | Jira and RTC details: URLs, auth type, service account (S1, S2). Logcat file listing for default include rules (F-16) |
| **3** | **Agent harness core** (H1, H2, H4) | Turn queue and worker (6 at a time, one turn per investigation). Workspace per investigation. LLM proxy client. Tokens and cost after every model call. Event store and SSE. Notes and plan tools. Log index and log tools. Large outputs to a file with a preview (5,000-token cutoff, 3,000-token preview). `ask_user` with pause and resume, UI only. Investigation page: chat, tool activity by phase, question card, composer, Notes / Plan / Files / Cost panel. Cancel (starter or project admin). Tests with a scripted fake model. | On a real logcat zip, the agent finds the failure window without loading the logs whole. Trace, notes and cost update live. A question pauses the turn, frees the worker and resumes after the answer. | A sample proxy request and response (F-26) for the real model; the fake model covers everything before that |
| **4** | **Reports and dashboard** (H8) | RCA report template, `report_fill_section`, `submit_report` and its checks (citations exist, evidence labels, no confidence). Report versions v1, v2… Self-contained HTML report in LUMINA's style, report page, download, link without expiry, audit of report views. Engineer changes a label and sends it to the agent. Dashboard (filters, search, per-project stats), Investigations list, Active runs. | One investigation with report v1 and v2. The link opens for another person. The dashboard finds the investigation by ticket ID. | Siddhu's sample report (R-1), to make LUMINA's better |
| **5** | **Graphify** (H7) | Graph upload (zip up to 5 GB, only `graph.json` is kept), code date and software version, `built_at_commit`. Verification script (counts, log lines, structure, diff against the live graph); untested Graphify builds blocked; "make live if all checks pass". Versions: activate, roll back, delete. SQLite index per version, `graph.md`, graph tools, `graph_locate` from a log line to its log statement. Graph Manager role per project. "Code involved" section with copied nodes. | The agent cites the log-statement node for a log line. Rolling back a graph shows in new investigations, and old reports keep their nodes. | Siddhu runs the check on a real graph (graphs stay private). F-34 for other languages |
| **6** | **Agent setup in Admin** (H3, H5, H6) | Global and project `AGENTS.md`, skills, sub-agents and docs. Config versions, rollback and test runs. Project Admin role. Python scripts: Project Admin uploads, LUMINA Admin approves, `run_python` and project scripts in the Podman sandbox. Context compaction: limits per model, grace calls, `compact_context`, tool-call ledger, hard compaction. | A project sub-agent and an approved script are used in a run. A long replayed investigation compacts without repeating tool calls. | Sandbox limits and libraries (H-2, H-3); Podman on the server (SV-2, SV-7) |
| **7** | **RCA + FTA** (H9) | Fault-tree tools, LUMINA's own sub-agents (`scope`, `branch-checker`, `reviewer`) and `merge_results`, skills (`fta-method`, `log-reading`). Two-phase method. Combined template, fault-tree JSON in the team's structure, tree viewer, engineer review back to the agent. Add FTA to an RCA investigation. | An RCA + FTA report whose tree cites real log lines, at least as good as the team's toolkit on the same bug. | Source snapshot per graph version for code deep dive (H-7) |
| **8** | **MCP server** | MCP server at `/mcp` (official SDK, Streamable HTTP) with 14 tools over the same services: projects, ticket, files and uploads, start (with the duplicate check), status, report, message, review, cancel, Add FTA, search, and the details of a past investigation (added in 0.9.2). One key per person (made and revoked by the LUMINA Admin), no `ask_user` on MCP turns, no admin tools. *Via MCP* on the investigation page. | The whole flow from Claude Code through MCP. | — |
| **9** | **Golden set, hardening, go-live** (H10) | Golden set of 3–5 solved bugs per agent type; test runs before a config or model change goes live. Admin overview analytics and cost per project. Windows install (service, PostgreSQL, sandbox), TLS, health page, nightly backup of the central folder and a restore test, load check with 6 investigations at once. All 8 projects onboarded. | Go-live. | Server answers SV-1..SV-9 |

**Later (v2):** restricted tickets, linked tickets, images, PDF
and video as inputs, past investigations as knowledge, notifications.

**Order can change.** If code correlation matters more than the report early
on, Graphify (5) can move before Reports (4). MCP (8) is a thin layer and can
come as soon as Phase 4 is done.

## Phase 1 in detail

| Step | Scope |
|------|-------|
| 1.1 | Monorepo: `backend/` (FastAPI app `lumina`), `frontend/` (React + Vite), `deploy/release/` (zip builder, install script, systemd unit, INSTALL.md). CI runs backend tests on PostgreSQL 16, lint, the frontend type check and build, and builds and test-installs the release zip |
| 1.2 | Central folder `LUMINA_HOME` with `config/lumina.env` (database address, first admin password), `data/`, `backups/`, `logs/`; `lumina init-home` creates it. Environment variables win over the file |
| 1.2b | Releases: schema guard (no start on a newer schema), backup with `pg_dump` before every migration, migration lock, heartbeats (one release at a time), release history and switches in the audit log. Commands: `lumina status`, `migrate`, `backup` |
| 1.3 | **No login:** the browser asks for a name once and sends it with every request (`X-Lumina-User`). Changes without a name are refused |
| 1.4 | **LUMINA Admin password:** hashed with scrypt in the database, set on first start or with `lumina set-admin-password`. Signing in gives a token that lasts 12 hours; signing out ends it |
| 1.5 | **Projects:** key (`SUZ`), name, description, tracker type (Jira / RTC), default agent (RCA / RCA + FTA, default RCA), default model. Lock and unlock (locked: no new investigations, reports stay readable). Delete asks whether to keep the reports |
| 1.6 | **Models and limits:** display name, proxy deployment name, context window, soft and hard compaction limits (default 250k / 275k, must fit the window), enabled. A disabled model can't be a project default |
| 1.7 | **Audit log:** who, what, when, before and after, for every admin change. Admin page with filters |
| 1.8 | **UI:** name entry, app shell (sidebar, header, empty dashboard, projects with status), Admin password page, Admin Projects, Models and limits, Audit log |

Project Admin and Graph Manager sign-in comes with the phases that need them
(5 and 6). The Graph Manager now signs in with a password per project (5.5);
the Project Admin follows the same pattern in phase 6 unless F-33 says otherwise.
Since 0.21.0 each of them has an ID and a password of their own (F-40).

## Phase 2 in detail

| Step | Scope |
|------|-------|
| 2.1 | **Tracker adapters** behind one interface (`fetch`, `download`, `test`): **Jira** (Cloud REST API v3 with e-mail + API token, or Data Center v2 with a bearer token), **RTC / EWM** (OSLC JSON; form login, basic or bearer; property names configurable because EWM setups differ) and a **demo tracker** (made-up tickets with generated logs and archives, so the whole flow can be tried before real details arrive). Ticket IDs and links are both accepted |
| 2.2 | **Tracker connection per project** in Admin (since 0.20.0 [kept once for all projects](#jira-and-rtc-connections-kept-once-between-phases-8-and-9)): live or demo, address, login type, user, secret, API version, ticket prefixes, TLS (company CA bundle), timeout, and a **Test connection** button. The secret is write-only: encrypted with a key in the central folder (`config/secret.key`), never sent back, never in the audit log |
| 2.3 | **Fetch details** pop-up, step 1: summary, description, status, comments (none ticked by default; tick all, none or some), attachments with a tag that says why they are suggested. "Investigated before" banner with the last result and anything still running. Ticket details are cached for 5 minutes; Refresh fetches again |
| 2.4 | **Download and unpack** in the background (job table in PostgreSQL, 3 worker threads, interrupted jobs resume after a restart). Files are stored once by SHA-256 in `data/files/`, so the same attachment in two tickets or a re-upload costs nothing. Archives: zip, tar, tar.gz/bz2/xz, gz, 7z, nested up to 5 levels; RAR is reported as not supported yet. Safe unpacking: no paths outside the folder, no links, size and file-count limits |
| 2.5 | **File rules per project** (step 2 of the pop-up ticks files for you): include and exclude patterns (name, folder or path), extra log-line patterns, and "looks like a log" from the first lines (logcat, syslog, kernel, DLT, CAN and more). Exclude wins. Images, video and PDFs are shown but locked ("later"). The defaults are a first guess until F-16 is answered; the Admin can change or reset them |
| 2.6 | **Files to use**, step 2: a tree of every attachment and archive with tri-state ticks and the reason for each tick, size after unpacking and the limit (2 GB per file, 5 GB per investigation) |
| 2.7 | **Local uploads**: drag and drop, sent in 8 MB pieces and resumed after a dropped connection; archives are unpacked and picked the same way. An investigation can use only local files, but always inside a project |
| 2.8 | **Start an investigation**: description, additional request, agent (RCA / RCA + FTA, project default), model (project default). The picked files are copied into the investigation's workspace (`data/investigations/<id>/inputs/`, with `manifest.json` and `ticket.md`) and the investigation waits as **queued** until the agent arrives in phase 3 |
| 2.9 | **Lists**: dashboard and project page show investigations, Investigations and Active runs pages, the sidebar shows recent ones and counts per project |

Not in phase 2: the real Jira and RTC are untested until their details arrive
(S1, S2, F-13); RTC especially needs a check against the company's EWM.

## Phase 3 in detail

| Step | Scope |
|------|-------|
| 3.1 | **Turns.** Every run of the agent is a turn: the start, each chat message, a retry. Turns wait in a PostgreSQL table; 6 agent threads take them (`LUMINA_AGENT_WORKERS`), one turn per investigation at a time. A turn waiting for an answer holds no thread. After a restart, turns that were running are queued again (at most 3 tries) and continue from the agent's last saved step |
| 3.2 | **Agent.** Deep Agents 0.7.53 on LangGraph. Its conversation is saved after every step in the investigation's own SQLite file (`.lumina/checkpoints.sqlite`), so a turn can pause, resume and survive a restart. Its general-purpose sub-agent and shell are off until phase 6. Plan (`write_todos`), file tools on the workspace: it reads everything and writes only under `/notes/` |
| 3.3 | **Log index and tools.** On the first turn the inputs are indexed into SQLite (`.lumina/logs.sqlite`): logcat (with and without year), ISO, syslog, kernel, candump and more; one time line across files, boot sessions, uptime clocks. Tools: `log_inventory`, `log_search` (regex, files, time window, level), `log_slice` (all files merged by time), `error_groups`, `stacktraces`, `log_lines`. Every answer cites `file:line` |
| 3.4 | **Big results.** The full result of every tool call is saved in `/history/tool-results/<n>.txt`. Results over 5,000 tokens reach the agent as a summary plus a 3,000-token preview; it reads the rest when it needs to. Both numbers are in Admin, Models and limits |
| 3.5 | **Questions.** `ask_user` (one to four questions, options and/or own words, an assumption for each) pauses the turn and shows a question card. Anyone can answer or skip; the agent continues with the answer. Not offered on MCP turns |
| 3.6 | **LLM proxy** in Admin: Azure OpenAI or OpenAI style, address, write-only key (encrypted), API version, company CA bundle, timeout, where the cost is in each response (a field or a header), and a Test button. Models have a provider: the proxy, or **Demo** (scripted steps with the real tools, no LLM) to try LUMINA before the proxy is set up |
| 3.7 | **Trace and cost.** Every model call and tool call is stored and streamed to the page (server-sent events). Tokens (in, cached, out, reasoning) and cost are added up after every model call, per turn, model and agent |
| 3.8 | **Investigation page.** The conversation (ticket, messages, replies), each turn's activity (tool calls with arguments, size, time and a preview; open the full result), the question card, and a composer with a model switch. Panels: Plan, Notes, Files (the workspace), Cost. Cancel (the starter or an admin) and Try again |

Not in phase 3: compaction, sub-agents, skills and the Python sandbox come in
phase 6; reports in phase 4; graph tools in phase 5. The real model is untested
until the proxy sample arrives (F-26).

## Phase 4 in detail

| Step | Scope |
|------|-------|
| 4.1 | **RCA template** (`lumina-rca`, version 1), defined in code: summary, expected vs actual, failure point, root cause (Confirmed or Hypothesis, evidence for and against, how to confirm), findings (Confirmed, Hypothesis or Ruled out, each with references), timeline, log evidence, ruled out, next steps, gaps, assumptions. Admin-editable HTML templates come in phase 6, "Code involved" in phase 5, the FTA sections in phase 7 |
| 4.2 | **Report tools.** `report_fill_section`, `report_clear_section` and `submit_report`. The draft is `/notes/report-draft.json`; the agent can't write it with its file tools. A reference is `/inputs/<file>:<line>` or `:<first>-<last>` (at most 200 lines), `#<n>` for a tool result, or `engineer: <who said what>` |
| 4.3 | **Checks at submit:** every section has the right shape; every reference exists; no confidence words (percent, likely, high/medium/low and similar); a finding can't be ruled out only because a line is missing; a hypothesis says how to confirm it; log evidence cites log lines. Problems go back to the agent to fix. If a turn ends with no report, LUMINA asks the agent once more |
| 4.4 | **Versions.** Each turn that submits makes the next version (v1, v2…); submitting again in the same turn replaces that turn's version. LUMINA copies the cited log lines and tool output into the report when it is made, so a report never changes afterwards |
| 4.5 | **HTML report.** One self-contained file in LUMINA's own style: no scripts, no outside links, everything escaped, citations jump to the copied evidence, and an appendix lists the input files with their SHA-256 |
| 4.6 | **Report page** `/investigations/<id>/report/<n>`: version picker, copy link, download, and the list of who viewed or downloaded it (by the typed name, as there is no login yet). **Review:** the engineer changes labels (with a reason) and adds a comment; "Send to agent" starts the next turn, which makes the next version |
| 4.7 | **Dashboard.** Per-project tiles (running, investigations, Confirmed and Hypothesis root causes, no report yet, cost, last activity; since 0.45.0 a button with the name only) and one search for the Dashboard, Investigations and project pages: ticket, title or root cause text, project, agent, status (including Active), root cause label, period, started by. The "Investigated before" banner shows the last root cause with its report |

The link is the report page in LUMINA, not a separate `/r/<token>` address: with
no login yet (F-33), anyone who can open LUMINA can open the report, and the link
never expires. The template follows LUMINA's own style until Siddhu's sample report
arrives (R-1).

## Phase 5 in detail

| Step | Scope |
|------|-------|
| 5.1 | **Graph versions** per project (v1, v2…) in the central folder, `data/graphs/<project>/<version>/`: `graph.json` (kept gzip-compressed, so a later LUMINA can index it again), the SQLite index, `graph.md` and the check results. Each version has its code date and software version (typed at upload), Graphify version and `built_at_commit` (read from the graph), who uploaded it and when |
| 5.2 | **Upload** of `graphify-out.zip` (or a bare `graph.json`) up to 5 GB, resumable like ticket uploads. Only `graph.json` is read from the zip, as a stream, so a 40 GB file never sits in memory. Option "Make it live if all checks pass" |
| 5.3 | **Checks** (F-6), each pass, warning or fail: file, build (Graphify build on LUMINA's tested list), structure (required fields, duplicate IDs, edges to missing nodes), content (counts by kind, relation, language, `built_at_commit`, optional fields), logging (log statements per language and folder; none is a fail), compared with the live version (files, nodes, edges and log statements added, removed, changed; a drop of 20% or more is a warning) |
| 5.4 | **Versions:** make live, roll back (make an older one live), delete (LUMINA Admin only, never the live one). A failed check blocks going live; only the LUMINA Admin can override it, with a reason in the audit log. Warnings need a confirmation |
| 5.5 | **Graph Manager** per project: the LUMINA Admin sets a Graph Manager password for the project (no login yet, F-33). It opens that project's graph page only: upload, checks, notes, make live, roll back |
| 5.6 | **Index and `graph.md`:** nodes, edges, log statements (merged log nodes split, level, tag and literal text parsed), name and file lookups, folder counts, communities. `graph.md` is the map from G-10: header, folder tree with counts, main components, logging calls found, and the Graph Manager's notes |
| 5.7 | **Agent:** an investigation keeps the graph version that was live when it started. Tools `graph_locate` (log line, stack frame, `file:line` or name → the log statements that print it and their functions), `graph_search`, `graph_node`, `graph_neighbors`, `graph_path`, `graph_tree`, `graph_community`; `/graph/graph.md` in the workspace. If its graph is deleted, the next turn uses the live one and says so |
| 5.8 | **Report:** "Code involved" section: the functions and log statements cited as `graph:<node>` with their role, and a call path whose every step must be an edge in the graph. LUMINA copies the cited nodes into the report (F-3). The report says which graph it used, and the report page says when that graph was later deleted |
| 5.9 | **UI:** graph page `/graphs/<project key>` in the Admin look (versions, upload with progress and resume, checks by area, changes against the live version, `graph.md`, notes, make live, roll back, delete), Graph Manager password in Admin (project setup), the live graph on the project page and when starting an investigation, the investigation's graph in its header, the report's graph and a note when it was deleted |

Built as planned, with these choices made while building (not yet confirmed by
Siddhu): the Graph Manager password is set by the LUMINA Admin per project and
changing it ends every Graph Manager sign-in of that project; a Graph Manager can't
delete a version or override a failed check; the live version can't be deleted
(make another one live first); a deleted version keeps its row (who, when, checks)
but its files are removed. Search in the index uses word tables, not SQLite FTS5,
because the SQLite on RHEL may not have FTS5. Measured here: a 430 MB `graph.json`
(300,000 functions, 1 million edges, 200,000 log statements) is checked and indexed
in about 25 seconds; the index is about as big as the JSON.

The graph format follows Graphify 0.9.111 (a sample built here from made-up code)
and the log nodes of PR #1875 as described in [08](08-graphify.md). LUMINA has not
seen a graph from the pinned build yet: the checks are the way to try one safely.


## Phase 6 in detail

| Step | Scope |
|------|-------|
| 6.1 | **Agent setup bundles:** one global (LUMINA Admin) and one per project (Project Admin or LUMINA Admin). Files: `AGENTS.md`, `skills/<name>/SKILL.md` plus helper files, `subagents/<name>.md`, `docs/…` (specs and notes the agent reads when needed), `scripts/<name>/` (a Python script and its `manifest.yaml`). Text files only, up to 1 MB each and 20 MB per bundle. Edit in the browser, or upload files or a zip |
| 6.2 | **Draft, publish, versions:** every edit goes into the bundle's draft; publishing makes the next version (v1, v2…) live with a note; rolling back makes an older version live again; a diff between any two. Checked on save and publish: skill and sub-agent headers (`name`, `description`), tool names that exist, script manifests, sizes. Everything in the audit log |
| 6.3 | **What the agent gets:** each turn uses the live global and project versions and records them (the report's appendix names them). Both `AGENTS.md` files are always in the prompt (the project adds to the global one). Skills: name and description in the prompt, the agent opens `SKILL.md` when it fits (Deep Agents skills); a project skill replaces a global one of the same name. Docs under `/docs/`. Sub-agents through the `task` tool, each with its own context, only the tools its header lists (never `ask_user` or the report tools) and its skills; their calls show in the trace under their name |
| 6.4 | **Project Admin:** a password per project, set by the LUMINA Admin. Their page `/manage/<key>`: the project's agent setup, scripts and their approval, test runs; the same sign-in opens the project's code graph page. The tracker connection and file rules stay with the LUMINA Admin for now (they hold the service account) |
| 6.5 | **Scripts:** a project script becomes a tool named after it once the LUMINA Admin approves that exact content (SHA-256); a changed script needs a new approval. Python files in skills are approved the same way and run with `run_python`. Script approvals page for the LUMINA Admin |
| 6.6 | **Sandbox:** `run_python(script, args)` runs scripts the agent writes in `/scripts/session/` and approved ones, one short-lived Podman container per run: no network, read-only root and inputs, writes only to `/out/<call>/`, no capabilities, time, memory, CPU and process limits (H-2: 10 minutes, 4 GB, 2 CPUs), a fixed image with the H-3 libraries (`deploy/sandbox/`). Off until the LUMINA Admin turns it on (Podman on the server, SV-2 and SV-7) |
| 6.7 | **Context compaction** as designed in [09](09-analysis-engine.md#context-compaction): soft and hard limits per model, grace calls (5), `compact_context`, only note tools while compaction is due, hard compaction with a note-saving call first, the full transcript kept in `/history/`, a new context with every user message and answer word for word, the notes, the cited log lines, the tool-call ledger, the coverage map, the plan and the hand-off. Shown in the trace. A turn that starts over the soft limit compacts first |
| 6.8 | **Test runs:** run the draft (or any version) on a copy of an existing investigation's inputs. Test runs are left out of lists, the dashboard and stats, and say so on their page. The agent setup page lists them next to the original's root cause |
| 6.9 | **UI:** Admin pages for the global agent setup, script approvals, sandbox and compaction settings, the Project Admin password; the Project Admin's page; the investigation page shows compactions, sub-agent calls and script runs |

Not in phase 6: LUMINA's own method sub-agents and skills (`scope`, `reviewer`,
`fta-method`…) come with phase 7; editing report templates per analysis type
later; source snapshots for code deep dive (H-7) were built later ([0.38.0](#source-code-for-the-agent-between-phases-8-and-9)).

## Phase 7 in detail

| Step | Scope |
|------|-------|
| 7.1 | **Fault tree in the notes:** `/notes/fault-tree.json`, written only by the fault-tree tools (like the report draft): `fault_tree_view`, `fault_tree_add_event`, `fault_tree_update_event`, `fault_tree_set_status`, `fault_tree_remove_event`, and `fault_tree_set_path` for the expected path (stages S1..Sn from the code graph, each checked against the logs) and the failure fence. Events: top, intermediate, basic, undeveloped; gates AND, OR and priority-AND; a software category (omission, commission, timing, sequence, value or state, resource or IPC, error handling, external); a label (confirmed, hypothesis, ruled out, no data) with its source (log line, good-run log diff, code, engineer, derived from the children) and evidence. Every change is checked, keeps event ids stable and shows live on the investigation page |
| 7.2 | **Fixed work is code:** minimal cut sets (AND, OR and priority-AND, with undeveloped events as leaves), each cut set's status (confirmed, suspect, eliminated), the suspect path, what the children's labels say about each gate, and the tree checks of [16](16-analysis-types.md#fta-in-detail): one top event, no cycles, a gate on every event with children, evidence for confirmed and ruled out, no rule-out on a missing line, every no-data event says what would decide it |
| 7.3 | **LUMINA's own sub-agents:** `scope` (problem statement, top event, seeds, failure window), `branch-checker` (expands and checks one branch, RCA + FTA only) and `reviewer` (always before an RCA + FTA report). They don't edit the tree: each writes a structured result to `/notes/subagents/`, with `complete` or `partial` and what it didn't check; `merge_results` applies them in a fixed order of evidence (engineer, code, good-run diff, log, derived) and lists conflicts instead of overwriting. A global or project sub-agent with the same name replaces LUMINA's |
| 7.4 | **LUMINA's own skills:** `fta-method` and `log-reading`, written new for LUMINA. A global or project skill with the same name replaces LUMINA's. The evidence rules stay in LUMINA's own prompt (one copy, for the agent and every sub-agent), not in a skill, so no agent setup can replace them |
| 7.5 | **Two-phase method** for RCA + FTA: the FTA phase builds and checks the tree, the RCA phase digs into the confirmed and hypothesis branches. The root cause is a basic event on the suspect path |
| 7.6 | **Combined report template** `lumina-rca-fta` v1: the RCA sections plus the expected path and failure fence, the fault tree, the events, the minimal cut sets, undecided events and the reviewer's open points, taken from the tree when the report is submitted. Extra checks: the root cause names its event, the event is on the suspect path, and is labelled the same |
| 7.7 | **Report:** the tree as inline SVG (gate symbols, events coloured by label, ruled-out events struck through, the suspect path highlighted, each event linked to its row and evidence), the events table and the cut sets. No scripts, still one offline file. The tree also downloads as JSON in the team's fault-tree structure, for the team's own viewer |
| 7.8 | **Engineer review of the tree:** on the report page an engineer can relabel any event (a what-if), set a disposition (no defect, fix needed, more logs needed) and add a note; *Send to agent* starts the next turn with it |
| 7.9 | **Add FTA to an RCA investigation:** one way; the next turn runs the FTA phase on what the RCA found, and the next report uses the combined template |
| 7.10 | **UI:** a *Fault tree* panel on the investigation page (live), the review of events, *Add FTA*; the demo model runs RCA + FTA with the real tools and sub-agents |

**As built (21 Dec 2026, release 0.7.0):**

- Code: `backend/lumina/fta/` (`tree.py` the tree, its checks, cut sets and view;
  `results.py` sub-agent results and `merge`; `report.py` the checks at submit and
  the copy into the report; `svg.py` the picture; `export.py` the team's format;
  `service.py` Add FTA and the download), `harness/fta_tools.py`,
  `lumina/builtin/` (the skills and sub-agents), `api/fta.py`. No migration: the tree
  lives in the workspace and the report's content.
- LUMINA's skills and sub-agents are given to RCA + FTA only. RCA runs as before.
- The tree's own JSON (`lumina-fault-tree/1`) is LUMINA's; the team's format is a
  download from the report page (*Fault tree JSON*). The team's format has no
  "hypothesis": a hypothesis, no data or not-checked event is *inconclusive* there,
  and each node carries `luminaLabel` so nothing is lost.
- Event ids (E1, E2…) are kept for the life of the tree; a removed event's id is not
  reused.
- `submit_report` for RCA + FTA refuses: an event not checked, confirmed or ruled out
  without proof, a no-data event without what would decide it, a gate whose causes
  contradict it, a root cause that isn't a leaf of an active cut set with the same
  label and shared evidence, and a report without a review from this turn (when the
  reviewer can run). A reviewer that doesn't approve doesn't block: its open points
  are in the report.
- Engineers' dispositions of events are kept in the tree, so the next report and the
  download carry them.
- The demo model builds a small tree from the error groups, hands one branch to
  `branch-checker`, merges, labels, asks the `reviewer` (which never approves the
  demo) and submits; after Add FTA it does the same on the next turn.

Not in phase 7: `code-deep-dive` (needs a source snapshot per graph version, H-7; built differently later, [0.38.0](#source-code-for-the-agent-between-phases-8-and-9));
marking good-run logs at intake (built later, [0.29.0](#compare-with-a-good-run-between-phases-8-and-9)); admin-editable analysis types; HTML report templates (built later, [19](19-report-template.md)); the rubric (with the
golden set, phase 9).

### Phase 8 in detail: MCP server

**As built (21 Dec 2026, release 0.8.0):** see [11](11-mcp-server.md).

- Code: `backend/lumina/mcp/` (`keys.py` the keys, `server.py` the tools and the
  `/mcp` endpoint), the admin routes `/api/v1/admin/mcp-keys`, the *MCP keys* page.
  Migration `0008` adds the keys table and `investigations.started_via`.
- The MCP SDK runs inside the LUMINA process: `/mcp` is a route of the same app, and
  the app's start runs the SDK's session manager. Stateless JSON answers.
- A key is checked on every request (only its SHA-256 is stored; "last used" is
  updated at most once a minute). A revoked key stops working at once.
- MCP turns (the first turn of an investigation started over MCP, and every message,
  review or Add FTA sent over MCP) run without `ask_user`.
- Tools wait for news in the server (up to 60 s) instead of making the assistant
  poll fast; a tool that waits uses one of the server's worker threads.
- Tested with the official MCP Python client against a running LUMINA (2026-07-28
  protocol) and with JSON-RPC calls of the earlier protocol in the tests.

Not in phase 8: OAuth or SSO for MCP (M-3: keys for now); MCP progress notifications
and tasks; MCP resources (`lumina://reports/{id}`); answering a web app question
over MCP.

### Decision model for tool results (between phases 8 and 9)

**As built (22 Dec 2026, release 0.9.0):** see
[09, Decision model](09-analysis-engine.md#decision-model). Siddhu's idea; he chose to
start with watching only (22 Dec).

- Code: `backend/lumina/harness/decision.py`, `backend/lumina/services/decisions.py`, the
  admin routes `/api/v1/admin/decision-model`, the *Decision model* page. Migration `0009`
  adds the table `output_checks` and two nullable columns on `projects`.
- Nothing is checked until the LUMINA Admin picks a model. From then on every project
  watches unless it is set to off or on.
- Proposed here, not confirmed by Siddhu yet: 1,000 to 100,000 tokens, 20 seconds, the list
  of tools, 300 right answers per project before hiding, and that a changed model puts a
  project back to watching.
- Tested with scripted models and the demo; the real numbers need the LLM proxy (F-26) and
  a small model behind it (F-35).

Not built yet: the model picking the lines of a big preview; a run of the golden set with
hiding on (phase 9).

### Clearer tool outputs (between phases 8 and 9)

**As built (22 Dec 2026, release 0.9.1):** see
[09, What a result looks like](09-analysis-engine.md#what-a-result-looks-like). Siddhu asked
for real examples of every tool's output, as the agent sees it, and then to fix the 13 issues
found in them ("fix all", 22 Dec).

- Code: `backend/lumina/harness/output.py` (previews, `read_file`), `harness/logindex.py`
  (what makes two lines the same, clocks, files left out), `harness/tools.py`,
  `harness/graph_tools.py`, `fta/tree.py` (the view), `reports/checks.py` (citations of `#n`).
  Tests: `backend/tests/test_tool_output.py`. No migration.
- Proposed here, not confirmed by Siddhu yet: three lines of a kind before a preview counts
  them, 35% of a preview for the warnings and errors in the middle, and which codes
  `error_groups` keeps.
- Not built: a DLT decoder. LUMINA says that a binary trace needs one; a project script can be
  that decoder.
- Tested with made-up logs and the scripted model. Whether a real model reads the new form
  better needs the LLM proxy (F-26) and the golden set (phase 9).

### Deleting investigations (between phases 8 and 9)

**As built (22 Dec 2026, release 0.10.0):** see
[13, Freeing the disk](13-security-and-operations.md#freeing-the-disk). Tickets can be several
GB and nothing was ever cleaned up. Siddhu asked for a bulk delete in LUMINA Admin and a
Delete button for users (22 Dec).

- Code: `backend/lumina/services/deletion.py`, `backend/lumina/api/storage.py`, the *Storage*
  page in LUMINA Admin, `frontend/src/components/DeleteInvestigation.tsx`. Migration `0010`
  adds two nullable columns to `investigations` and the indexes that keep a delete fast.
  Tests: `backend/tests/test_deletion.py`, `frontend/src/storage.test.tsx`.
- Proposed here, not confirmed by Siddhu yet: the choice between the log files and
  everything, that only the person who started it or the LUMINA Admin may delete, that
  nothing is deleted automatically, and the 24 hours for a file someone else just fetched.
- Not built: an automatic cleanup after some days, an undo, and removing the data of a
  deleted project in one step.

### LUMINA's own log (between phases 8 and 9)

**As built (22 Dec 2026, release 0.10.1):** see
[13, Finding out what went wrong](13-security-and-operations.md#finding-out-what-went-wrong).
Siddhu asked how LUMINA logs for later debugging, then to fix the gaps (22 Dec).

- Code: `backend/lumina/logs.py`, the trace event `model_call_failed`. Tests:
  `backend/tests/test_logs.py`. No migration.
- Proposed here, not confirmed by Siddhu yet: 20 MB per file and 20 older files, level
  `INFO`, and that the same crash is written at most once a minute.
- Not built: OpenTelemetry. It becomes useful with several servers, or if the company has a
  collector.

### The team's report template (between phases 8 and 9)

**As built (22 Dec 2026, release 0.11.0):** see [19](19-report-template.md). Siddhu shared the team's combined RCA + FTA
report and asked why reports didn't use it, then: *Open report* should open a new window that looks like it (22 Dec).
Since release 0.12.1 it opens in a new browser tab instead, as he asked on 23 Dec.

- Code: `backend/lumina/reports/layout.py` (fields, filters, the check), `reports/diagrams.py` (sequence diagrams and
  the failure fence), `reports/sample.py` (the made-up reports), `services/report_layouts.py`, `api/report_layouts.py`,
  the *Report template* page, `frontend/src/pages/ReportPage.tsx` (the report's page). Migration `0011` adds the table
  `report_layouts` and three columns to `reports`. Tests: `backend/tests/test_report_layouts.py`,
  `frontend/src/report.test.tsx`.
- New sections, because the team's report has them: use case, sequences, call chain and failure fence (also in RCA),
  component map, alternatives (with *Ruled out* in it), verification plan. Every report version of earlier releases still
  opens as it was made.
- New library: Jinja2, in its sandbox and with escaping that can't be switched off.
- Proposed here, not confirmed by Siddhu yet: RCA uses the same template without its fault-tree parts, one template per
  agent for all projects, scripts in a template (closed off from LUMINA).
- Not built: a template per project, old reports made again in a new template. The template itself is company material
  and isn't in this repository.
- Tested with the scripted and the demo model. Whether a real model fills the new sections well needs the LLM proxy
  (F-26).

### FTA on its own, without logs (between phases 8 and 9)

**As built (22 Dec 2026, release 0.12.0):** see [16](16-analysis-types.md#the-agents-before-037). Siddhu asked for a third
agent, FTA, that doesn't need log files; RCA and RCA + FTA still do (22 Dec). It replaces "no FTA on its own" (18 Dec).

- Code: `AgentType.fta`, `harness/prompt.py` (the FTA texts and what changes without logs), `builtin/fta/`
  (the skill `fta-from-code`, `branch-checker`, `reviewer`), the template `lumina-fta` in `reports/template.py`,
  `reports/sample_fta.py`, `harness/demo_fta_only.py` for the demo model. No migration. Tests:
  `backend/tests/test_fta_only.py`, `frontend/src/start.test.tsx`.
- Without files the agent has no log tools, no log skill and no log index, and its prompt doesn't speak of them. The
  prompts of RCA and RCA + FTA are the same as before, to the letter.
- The evidence source `ticket` is new in the fault tree, for what the ticket confirms. It is weaker than a log line.
- Proposed here, not confirmed by Siddhu yet: the report says *Leading cause* and not *Root cause*; without logs only the
  ticket or an engineer can confirm a cause; the reviewer is required; an FTA can't get logs later or become RCA + FTA.
- Not built: adding log files to an FTA that has run.
- Tested with the scripted and the demo model. How good the trees of a real model are, from a real ticket and a real code
  graph, needs the LLM proxy (F-26).

### More room for the conversation (between phases 8 and 9)

**As built (23 Dec 2026, release 0.12.3).** Siddhu saw in the sample UI that the top and bottom of the investigation page
took more space than the conversation, and that the buttons to hide the side panels did nothing. The real page had the
same problem: in a window of 1536 x 743 its top and bottom took 364 of the 743 pixels. Now they take 136.

- One row on top instead of two: title, ticket, status, report and the buttons that fit the status. *Delete* and the start
  details (model, input files, code graph) are in the "…" menu; the name, *Documentation* and *LUMINA Admin* are behind
  the round button with the first letter of the name. The other pages keep their header.
- One row to write in, which grows with the text. Under it, one thin line with the files, the cost and the tokens. It
  stays when LUMINA asks a question. *Files* and *Details* open the side panel at that place.
  Since 0.38.1 it also names the model of the turn at work: the list to pick a model gives way to *Stop and write report* then.
- ☰ hides the sidebar on every page, *Hide panel* hides plan, notes, files and cost. The browser remembers both.
- Code: `frontend/src/components/InvestigationHeader.tsx`, `ShellHeader.tsx`, `Menu.tsx`, `frontend/src/useStoredFlag.ts`.
  No change in the backend. Tests: `frontend/src/investigation.test.tsx`; the layout was looked at in six window sizes.
- Proposed here, not confirmed by Siddhu yet: *Delete* and the start details in the menu, *Cancel* is now called
  *Cancel turn*, and lines in the conversation are at most 960 px wide when the side panel is hidden.

### Company sign-in (SSO), switched off (between phases 8 and 9)

Siddhu asked for SSO on 24 Dec: not used now, but later, and without company details in this repository. It is built
against OpenID Connect, which nearly every company sign-in service speaks, in three pull requests.

| Step | What | State |
|------|------|-------|
| 1 | One check of who is calling in front of every API route, a table of people, one rule for "who started it" | **Built**, release 0.13.0 |
| 2 | Signing in and out with OpenID Connect, the page *Company sign-in* in LUMINA Admin (Off, Test, On), a command that switches it off | **Built**, release 0.16.0 |
| 3 | A *People* page: roles by person instead of passwords per project, blocking someone, linking an old typed name to a person, MCP keys that belong to people | **Built**, release 0.17.0 |

**As built, step 1 (24 Dec 2026, release 0.13.0).** Nothing changes for people: they type a name as before.

- Code: `identity.caller` (who is calling), `services/people.py` (`Caller`, `started`), the routers in `main.py`.
  Migration `0012` adds the table `people` and five nullable columns. Tests: `backend/tests/test_identity.py`.
- 28 of the 121 API routes asked nobody for a name: reading investigations, reports, live steps and files. They still work without
  one, but now go through the check, which closes them once sign-in is on. Only `/health` and `/admin/status` stay open.
- Cancel and Delete compare people when one of the two is known, and typed names only when neither is. The web app no
  longer compares names itself; the API tells it (`mine`).
- `/mcp` keeps its own check, the MCP keys. They get their person in step 3.
- Proposed here, not confirmed by Siddhu yet: everyone the company sign-in accepts may enter; admins are picked by name in
  LUMINA Admin; the LUMINA Admin password stays for emergencies; a sign-in lasts 12 hours.
- Not planned unless needed: SAML, roles from company groups, OAuth for MCP.

**As built, step 2 (24 Dec 2026, release 0.16.0).** Still nothing changes for people until the LUMINA Admin sets it to *On*. How it
works, what it protects and what to do when nobody can get in: [13](13-security-and-operations.md#company-sign-in-sso).
Switching it on: [17](17-setup-guide.md#16-company-sign-in-optional).

- Siddhu, 24 Dec: with SSO the name comes from the company account, not from what someone typed. So nobody types or changes a
  name while it is on, and a name in `X-Lumina-User` is ignored.
- Code: `oidc.py` (the protocol: settings of the service, code for ID token, its checks), `services/sign_in.py` (settings,
  positions, sessions), `api/sign_in.py`, `identity.py` (who is calling), `lumina sign-in off` in `cli.py`. In the web app
  `companySignIn.ts`, `pages/CompanySignIn.tsx`, `components/SignInAgain.tsx`, `pages/admin/AdminSignIn.tsx`. Migration
  `0013` adds the table `sign_ins`. No new package: PyJWT and cryptography were there.
- Tests: `test_sign_in.py` with a made-up sign-in service (`oidc_service.py`), also one that sends wrong tokens, and
  `companySignIn.test.tsx`. Tried in a browser against a real Keycloak 26.6 with a client secret and with a certificate.
- **Not tried:** a company's real service (Entra ID, Okta, AD FS), its CA, and a web proxy in between.
- Proposed here, not confirmed by Siddhu yet: signing out ends only LUMINA's own sign-in and offers a link for the company's;
  a certificate can be used instead of a secret; people already working are asked to sign in when it goes on; investigations
  from before keep the typed name, so only the LUMINA Admin can cancel or delete them until step 3.

**As built, step 3 (24 Dec 2026, release 0.17.0).** With company sign-in off, only the new page *People* is there and nothing else
changes. With it on: [07](07-lumina-admin.md#people) and [13](13-security-and-operations.md#company-sign-in-sso).

- Code: `services/people.py` (what a caller may do), `services/people_admin.py` and `api/people.py` (the page), `identity.py`
  (`require_admin`, `optional_sign_in`: role first, then password), `mcp/keys.py` (`Standing`: does a key work, and why not).
  In the web app `pages/admin/AdminPeople.tsx`, `components/NoRole.tsx`, `components/PersonSelect.tsx`, `useIsAdmin` in `identity.ts`. Migration
  `0014` adds the tables `person_roles` and `typed_names` and the column `mcp_keys.person_id`.
- The live steps of an investigation ask every 15 seconds whether the person may still read them.
- Tests: `test_people.py` and `people.test.tsx`. Tried in a browser against a real Keycloak 26.6, on a database that came
  from 0.16.0: trying the sign-in, the first LUMINA Admin, *On*, a role in a project, an old name, a key, blocking someone
  with an investigation open.
- **Not tried:** a company's real service, and hundreds of people in the list.
- Proposed here, not confirmed by Siddhu yet: project passwords open nothing while it is on; the LUMINA Admin password stays for
  emergencies; *On* needs one LUMINA Admin by name; an MCP key stops after 90 days without a sign-in; old names are given to
  people by hand; blocking someone also ends every other sign-in with the LUMINA Admin password.

### The opening animation (between phases 8 and 9)

**As built (24 Dec 2026, release 0.14.0).** Siddhu asked for an animation when LUMINA opens, saw three samples, and chose the
first and the third joined into one (24 Dec): a magnifier finds the red line in a wall of log lines, the line becomes the
first point of the code graph, the magnifier follows the signal from the error to the root cause, and the wall becomes the
logo while the points write the name. Then the logo goes to its place on the page. It takes 5.3 seconds.

| Someone opens | What plays |
|---------------|------------|
| the start page for the first time in this browser | the full opening, once (also people who had a name before 0.14.0) |
| the start page for the first time on a later day | a small one, 1.4 seconds: only the logo on the page moves |
| the start page again on the same day, or any other address | nothing. A shared link doesn't use up the first time |
| anything, on a computer set to show less motion | nothing |

- A click or any key ends it, and the key still does its work: a letter lands in the name box. Since 0.19.1 not a key that
  was pressed before and is still held down (Enter in the address bar), and not Alt, Ctrl, Shift or the Windows key alone.
- Code: `frontend/src/opening/` (`when.ts` the rules, `full.ts` what moves when, `codeGraph.ts` the graph and the letters,
  `LogoDrawing.tsx` the logo as shapes). It draws itself, with no video, no package and nothing from the internet. If anything in it fails,
  LUMINA opens without it. Test: `frontend/src/opening.test.tsx`. Nothing changes on the server.
- It lies over whatever page comes first and finds the logo there (`.welcome-brand`, `.ps-brand`), so a sign-in page
  only needs one of these classes around its logo.
- The day is remembered in the browser (`localStorage`, `lumina.opening`), since 0.19.1 when it is on the screen: before, a
  page that the browser loaded ahead and nobody saw used it up. To see the full opening again, delete that entry.
- The red line in the logo said "ERRON". It says "ERROR" now, in every size of the picture.
- Proposed here, not confirmed by Siddhu yet: when it plays, and the small one.
- Not tried: a slow office computer or a remote desktop. If it isn't smooth there, it takes longer rather than skipping.

### The MCP guide and the release number in the web app (between phases 8 and 9)

**As built (24 Dec 2026, release 0.15.0).** Siddhu asked for documentation on using LUMINA over MCP, in the web app, and
for the version number to be shown somewhere.

- **MCP guide** at `/guide/mcp`, linked in the header, in the name menu of the investigation page and on the *MCP keys*
  page. For the people who use an assistant: get a key, connect (Claude Code, VS Code, others) with this server's address
  filled in, what to say, how an investigation runs, the 14 tools in plain words, what to know, and what to do when it
  fails. The technical side stays in [11](11-mcp-server.md).
- **Release number**, as "LUMINA release 0.15.0": at the bottom of the sidebar, in the name menu, on the name page, in the
  guide's help and, as before, in LUMINA Admin. It is the server's, from `/api/v1/health`.
- The command for Claude Code has `--scope user` now. Before, LUMINA was known only in the folder where it ran.
- *Copy* on a page opened over `http://`, where browsers don't allow it, selects the text instead of doing nothing.
- Code: `pages/McpGuide.tsx`, `mcpClients.ts` (connection), `mcpTools.ts` (the tools; a backend test compares them with
  the server's), `components/Snippet.tsx`, `components/Release.tsx`. No change to the database or the API.
- Proposed here, not confirmed by Siddhu yet: where the link and the number are, and that the guide names Claude Code first.
- Not tried: VS Code and Cursor, and any assistant on the company network. Not in it: screenshots, other languages.

### The start screen of an investigation (between phases 8 and 9)

**As built (24 Dec 2026, release 0.18.0).** Siddhu asked for an animation after *Start investigation* (creating the space,
adding the logs, building the agent) that people can close while everything goes on, and the main screen once the agent
works. Out of three demos Siddhu chose the one where the logo comes together from the real steps, then: the sidebar stays,
all places taken needs an animation of its own, and it is a white card in LUMINA's own colours with the animation on top.

| Step | What LUMINA does | In the animation |
|------|------------------|------------------|
| Space | The investigation exists, its files wait for a worker | the ring |
| Logs (or Ticket, for an FTA without logs) | Unpacks the picked files | files fly into the window |
| Search index | Reads every line; first waits if all places are taken | the magnifier goes over the lines |
| Code graph | Opens the project's graph (left out without one) | the points behind are joined |
| Agent | Skills, tools, helpers | the head fills up, then the star |

- **It shows what really happens**, with the bytes read, the file and about how long it still takes. Nothing is played on a
  clock of its own. Only for who has just pressed the button, a step that takes no time is shown for a moment: about
  8 seconds in all with small logs. *Show the investigation* skips the rest as soon as the agent works.
- **Everyone else sees where it is now**: who comes back, opens a shared link or looks at a start from an AI assistant.
- **Leaving is fine.** The work never needed the page. *Continue in the background* goes to the dashboard, where a small
  card follows the investigation. It has a row of its own below the page, so it never lies over a button, and isn't shown
  on the page of another investigation: there the conversation gets the height. It goes 30 seconds after the agent begins.
  The browser remembers which ones to show (`localStorage`, `lumina.starting`).
- **All places taken:** how many run, how many wait before this one, and since when. They move up in the picture.
- **When it fails or is cancelled**, the card says why, with *Try again* and *New investigation*.
- With less motion set on the computer, only the steps change.

Three faults were fixed on the way:

- *Cancel* was refused while the files were unpacked, and heard only at the end of the indexing. Now it takes about a second.
- *Try again* after the unpacking had failed started the agent without any log files. Now the files are prepared again.
- A big log without any time stamps was kept in memory as a whole while it was indexed. Now it is written in parts.

Where it is: `services/starting.py` (the steps), `investigations.start_progress` (migration `0015`, one new column that may be
empty; 0.17.0 still runs on it), `GET /investigations/{id}/start`, and `frontend/src/starting/`: `flow.ts` what is shown and when,
`Stage.tsx` and `Scene.ts` the picture and what moves it, `StartScreen.tsx`, `StartCards.tsx`, `watch.ts` the questions to the
server. Tests: `backend/tests/test_start.py`, `frontend/src/starting.test.tsx`.

- Proposed here, not confirmed by Siddhu yet: that everyone sees the start screen and not only who started it, the small card
  below the page, the 8 seconds, and *Show the investigation*.
- Not tried: a real model, more than 240 MB of logs, a slow office computer or a remote desktop.

### Ask the code (between phases 8 and 9)

**Taken out for now in 0.31.0 (26 Dec 2026).** The page, its API and the MCP tools are gone; the questions stay in the database, and the agent keeps
`graph_explore`. Siddhu had wanted a tool for the LUMINA agent, not a page of its own, and didn't find the page. How to bring it back:
[08](08-graphify.md#ask-the-code). What follows is how it was.

**As built (24 Dec 2026, release 0.19.0, migration `0016`).** Siddhu saw Graphify's `graphify query` and asked for the same in
LUMINA, saw the input and output first, and added: filter the log files by the log texts of the code that was found. How it works:
[08](08-graphify.md#ask-the-code).

- **Page** *Ask the code* per project, from the project's page and from the "…" menu of an investigation (then with that
  investigation's log files). **MCP:** `ask_code`, `get_code_answer`. **Agent:** `graph_explore`, for the main agent and the
  sub-agent that checks branches.
- **Tried:** the whole way in a browser with a made-up graph of 424,000 nodes and 1.6 million links, 900,000 made-up log
  lines, and a stand-in for the LLM proxy that answers from a script. A look-up takes 0.15 to 1.1 seconds, filtering 500,000 lines 3 to 10.
- **Not tried:** a real model, a real code graph, real logs. How good the answers are depends on the model, so the first questions
  on a real graph are the test.
- Proposed here, not confirmed by Siddhu yet: questions and answers are kept, and everyone can open them; each question
  stands alone, there is no conversation; the project's live graph and default model answer; logs come only from an
  investigation, not from a file picked for the question; every line that fits is kept until that investigation's log files are
  deleted; only who asked or the LUMINA Admin deletes a question; the cost of questions counts in the project's cost on the
  dashboard; at most 20 look-ups per question, as a guard against a model that never stops.

### Jira and RTC connections, kept once (between phases 8 and 9)

**As built (24 Dec 2026, release 0.20.0, migration `0017`).** Siddhu: LUMINA asks for ID, password and key in every project;
keep them in one place, and let the admin choose from them when adding a project. How it works: [07](07-lumina-admin.md#jira-and-rtc).

- **Page** *Jira and RTC* in LUMINA Admin: name, address, login, secret, a test, and which projects use it. A **project** chooses
  one when it is created, and on its page *Tickets and files*, where its ticket keys (Jira) stay its own.
- **The update carries the logins over.** Projects with the same settings and the same password get one connection together;
  passwords are compared decrypted, because each is stored as another text. One that can't be read is carried over as it is.
- **Going back to 0.19 works:** the old table `tracker_connections` stays, with what each project had. When a login changes or is
  removed, its old copies go, so that a removed password is gone and an old one can't lock the service account.
- **The API changed:** `/admin/trackers` is new, `/admin/projects/{id}/tracker` is gone ([12](12-api.md#lumina-admin)).
- Where it is: `services/trackers.py`, table `trackers`, `projects.tracker_id` and `ticket_prefixes`,
  `frontend/src/pages/admin/AdminTrackers.tsx`, `components/TrackerSelect.tsx`. Tests: `backend/tests/test_tracker_connections.py`,
  `test_releases.py` (the update), `frontend/src/trackers.test.tsx`.
- **Tried:** an update from 0.19.1 with seven projects, against a made-up RTC with the Jazz login.
- **Not tried:** a real Jira or RTC, and the update on Siddhu's server.
- Proposed here, not confirmed by Siddhu yet: only the LUMINA Admin adds connections and chooses them, not a Project Admin; the names
  that the update gives; a connection that is in use can't be deleted; saving a connection tests it at once.

### Opening investigations and reports faster (between phases 8 and 9)

**As built (24 Dec 2026, release 0.20.1).** Siddhu reported that an investigation needs 5 to 8 seconds to open: the first
message shows at once, everything else later. All the steps come in one answer (`GET /investigations/{id}/events`), which
was sent uncompressed: 0.9 MB for 300 tool calls, 5.9 MB for 2,000. LUMINA itself needs 0.04 to 0.2 seconds for it.

- **Text is sent compressed** (gzip, `main.py`): answers of the API, reports and the web app's own files. Not the live steps,
  which must come at once, and not files that someone saves.
- **A tab in the background holds no live connection** (`frontend/src/useTrace.ts`). A browser keeps six connections to
  LUMINA for all its tabs, and every open investigation held one, finished or not. With six of them open, nothing more
  loaded. A tab now catches up when someone looks at it.
- Tests: `backend/tests/test_compression.py`, `frontend/src/useTrace.test.tsx`.
- Not measured yet: Siddhu's server, and how much of the time there is the connection.

### An ID and a password for each admin (between phases 8 and 9)

**As built (25 Dec 2026, release 0.21.0, migration `0018`).** Siddhu: create an ID and a password for all roles, because there can be
several people per project and several admins (F-40). Before, there was one password for all LUMINA Admins and two for each project. How it
works: [07](07-lumina-admin.md#people); how it is protected: [13](13-security-and-operations.md#who-can-do-what).

- *Changed in 0.43.0:* one page *Admin login*, a link that works once, and no page names the shared IDs any more ([below](#admin-login-between-phases-8-and-9)).
- **Page *People*:** a LUMINA Admin adds someone with an ID, a first password and what they look after. The same roles are on the
  page of each project. **One sign-in** opens everything that the person's roles allow, in all their projects.
- **People who only run investigations** still type a name and need no ID.
- **The update locks nobody out.** The passwords that existed go on working, now with the IDs `admin`, `<key>-admin` and
  `<key>-graph`, which the sign-in pages name. They are marked *Shared* until a LUMINA Admin removes them. Everyone signs in once more.
- **For the day company sign-in is switched on:** logins and company accounts are the same kind of person with the same roles
  (`people`, `person_roles`), so nothing has to be built again. Then only the IDs of LUMINA Admins still open something.
- **The API changed:** `/auth/login`, `/auth/logout` and `/auth/password` take the place of the three sign-in routes and
  their passwords ([12](12-api.md#signing-in-with-an-id-and-a-password)).
- Where it is: `services/logins.py`, `api/logins.py`, table `logins`, `admin_sessions.person_id`, `services/people_admin.py`;
  `frontend/src/components/LoginForm.tsx` (gone since 0.43.0), `AddPerson.tsx`, `ProjectAccess.tsx`. Tests: `backend/tests/test_logins.py`, `test_people.py`,
  `test_releases.py` (the update), `frontend/src/login.test.tsx`.
- **Tried:** an update from 0.20.1 with five projects and their passwords, then the whole way in a browser: the shared ID, IDs for
  ten people, their first sign-in, removing the shared one. Going back to 0.20.1 afterwards, where the passwords from before count.
- **Not tried:** the update on Siddhu's server, and an ID and password together with a company's real sign-in service.
- Proposed here, not confirmed by Siddhu yet: only a LUMINA Admin adds people, not a Project Admin; the first password, which the person has to
  replace; 10 characters at least and no other rules; the names of the shared IDs; people who only run investigations have no ID;
  with company sign-in on, only LUMINA Admins keep a working ID.

### New code graphs by themselves, switched off (between phases 8 and 9)

**As built (25 Dec 2026, release 0.22.0, migration `0019`).** Siddhu: a Jenkins job will build the graphs, so LUMINA should fetch
them; then "implement this, but we will not use this immediately". How it works: [08](08-graphify.md#new-graphs-by-themselves).
His answers: F-41 in [15](15-open-questions.md).

- **Switched off** until the LUMINA Admin turns it on. While it is off, no folder is made or read and the graph pages look as before.
- **To start using it:** switch it on, give the job's user the right to write into the folders ([17, step 11](17-setup-guide.md#new-code-graphs-by-themselves)),
  and send the Graphify team the text from the page.
- Where it is: `services/graph_updates.py` (the switch, the folder, taking a file, how a project stands), `graphs/arrivals.py`
  (`graph-info.json`, what differs after the checks), tables `graph_inboxes` and `graph_arrivals`, `frontend/src/graphUpdates.ts`,
  `components/GraphUpdates.tsx`, `pages/admin/AdminGraphUpdates.tsx`. Tests: `backend/tests/test_graph_updates.py`,
  `frontend/src/graphUpdates.test.tsx`.
- **Going back to 0.21 works:** the migration only adds two tables, and a graph that came in by itself is an ordinary version there.
- **Tried:** two users on one Linux machine, one running LUMINA and one playing the job, with the rights from the setup guide:
  eight projects, a made-up graph of 400,000 nodes, a stop of LUMINA in the middle of its check, a file LUMINA may not read.
- **Not tried:** the team's real job, a real graph, RHEL with SELinux.
- Proposed here, not confirmed by Siddhu yet: every graph with other code is kept until the LUMINA Admin deletes it, and the same
  code is skipped; LUMINA looks every 10 minutes; it says so after 3 days without a graph; going back to an older graph suggests staying
  on it; the folder is `new-graphs` in the central folder.

### Adding files to an investigation (between phases 8 and 9)

**As built (25 Dec 2026, release 0.23.0, migration `0020`).** Siddhu's answer C-1 of 17 December: people can upload new data in the
session. Until now a missing log meant starting again. Siddhu chose it from the list of ideas (numbers 10 and 27). How it works:
[06](06-ticket-sources.md#adding-files-later).

- **"+" in the message box**, dropping files on the conversation, the ticket's attachments since the start, and files as the
  answer to a question. The latest report's list of **what is missing** has a button for each item.
- **Only the new files are indexed.** Everything from before stays where it is, so that old reports still open their lines.
- **Over MCP** `send_message` takes files too ([11](11-mcp-server.md#adding-files-to-an-investigation)).
- **A turn that is tried again** now also gets the messages of the turns that were cancelled or failed before the agent read them. Before,
  such a message was lost for the agent.
- Where it is: `services/added_files.py`, `harness/logindex.py` (`grow`), `harness/runner.py`, six columns in
  `investigation_files`; `frontend/src/useAddFiles.tsx`, `useUploads.ts`, `components/AddedFiles.tsx`, `ChooseFiles.tsx`. Tests:
  `backend/tests/test_added_files.py`, `test_logindex.py`, `test_mcp.py`, `frontend/src/addFiles.test.tsx`.
- **Going back to 0.22 works:** the migration only adds empty columns, and files that were added are ordinary ones there.
- **Tried:** an update from 0.22.0 with a finished investigation, then the whole way in a browser with a demo ticket and the demo
  model: a file for a missing item, archives, attachments, an answer with files, an FTA that started without logs.
- **Not tried:** a real model, whose use of the new files matters most; real Jira and RTC; files of gigabytes.
- Proposed here, not confirmed by Siddhu yet: everyone may add files; the agent gets them after the turn it is working on, not in the
  middle; a file can't be taken out again; a damaged file stops the turn, and *Try again* goes on without it; the list of what is
  missing comes from the latest report only. Marking a file as the good run (idea 12) came with
  [0.29.0](#compare-with-a-good-run-between-phases-8-and-9).

### From a cited line to the log (between phases 8 and 9)

**As built (25 Dec 2026, release 0.24.0, no migration).** Siddhu: "Open a cited log line. Click a line in the report and see it in the
full log." How it works: [10](10-reports-and-sharing.md#from-a-cited-line-to-the-log).

- **Every report has the links**, also those from earlier releases and those in the team's template, which doesn't have to be uploaded
  again. The report runs closed off from LUMINA, so LUMINA adds a small script when it shows one; the script tells the page
  which line was clicked. The stored file stays as it is ([19](19-report-template.md#links-to-the-log)).
- **Big logs:** the first time, LUMINA counts the lines of a file (0.5 seconds for 0.7 GB with 6 million lines). After that any part takes
  milliseconds, and a search of the whole file 1 to 2 seconds. This needs no log index, only the jump to a time does.
- **A fix with it:** in logs with the line ends `\r\r\n` (some files saved with `adb` on Windows), new reports copied the wrong lines
  as evidence, because the report counted them differently from the agent's tools.
- Where it is: `services/log_view.py`, `api/log_view.py`, `files/lines.py`; `frontend/src/reportLinks.ts`, `logPlace.ts`,
  `components/LogView.tsx`, `LogPanel.tsx`, `LogLink.tsx`, `pages/LogPage.tsx`. Tests: `backend/tests/test_log_view.py`,
  `frontend/src/log.test.tsx`.
- **Tried** in a browser with made-up logs of up to 800,000 lines: LUMINA's own layout, the team's template, a report as releases before
  0.11.0 made them, an FTA, deleted log files, windows of 1536 x 730 and 1280 x 580.
- **Not tried:** a report by a real model, a real log, and Firefox or Safari.
- Not built: several logs side by side, links from the team's interactive tree viewer, which is code of the template, and an MCP
  tool for it.
- Proposed here, not confirmed by Siddhu yet: the log opens *below* the report, which keeps its width, and from the investigation page
  in a new tab; the search doesn't tell capital from small letters (A to Z); a line is cut after 4,000 characters.

### Redirecting the agent while it works (between phases 8 and 9)

**As built (25 Dec 2026, release 0.25.0, migration `0021`).** Siddhu saw it as a clickable design first ("Show me"), then: "implement it".
It is number 11 of the ideas. How it works: [09](09-analysis-engine.md#redirecting-the-agent).

- **A message reaches the working agent** after its current step. Until then the page shows what LUMINA does right now, and the message can be
  taken back. After it, LUMINA says what it changes, and the plan shows what it dropped and what is new.
- **Stop and write report** beside *Send*: no more searches, and a report with what is there. It lists what wasn't checked, and who stopped it.
- **Cancel turn** still gives no report. It asks first now, and offers the report instead. Since 0.48.4 it is [in the message box](#one-button-to-send-and-to-cancel-between-phases-8-and-9).
- **A sub-agent at work** doesn't hold it up: *Don't wait*.
- **Over MCP:** `send_message` with `now=true`, and `stop_and_report` ([11](11-mcp-server.md#redirecting-the-working-agent)).
- Where it is: `harness/redirects.py`, `harness/middleware.py` (`LuminaRedirect`, `LuminaHurry`), `harness/prompt.py`, `reports/service.py`
  (`_with_stop`), table `redirects`; `frontend/src/trace.ts`, `components/Redirect.tsx`. Tests: `backend/tests/test_redirects.py`,
  `frontend/src/redirect.test.tsx`, `trace.test.ts`.
- **Going back to 0.24 works:** the migration only adds a table. There the conversation doesn't show these messages.
- **Tried:** an update from 0.24.0 with investigations that were done and that waited for an answer, then the whole way in a browser with the slow
  demo model: messages, taking back, Stop from the box and from the cancel question, a sub-agent, a second person, cancel and *Try again*
  with a message that wasn't read, a message with files; windows of 1536 x 730 and 1280 x 580.
- **Not tried:** a real model. How well it changes direction, and how good a report is that it has to write early, matters most and is
  the first thing to look at.
- Proposed here, not confirmed by Siddhu yet: Stop also works in a locked project, because it only ends something; messages with files
  wait for the next turn; after a Stop the reviewer still looks at a fault tree; a message that a cancelled or failed turn didn't read is for
  the next turn; over MCP nothing can be taken back.

### A new LUMINA Admin (between phases 8 and 9)

**As built (25 Dec 2026, release 0.26.0, no migration).** Siddhu looked for the place where a project's skills go and how to upload one,
didn't find it, and wrote: "I think you have to redesign ux of LUMINA Admin" (24 Dec). He got a clickable design, and expected it in the
next version (25 Dec), so it was built. How it works: [07](07-lumina-admin.md).

- **A menu in groups** in place of 15 entries in a row, with a box that finds a page or a setting, also by its old name.
- **Home** says what needs a LUMINA Admin, has the usual jobs, and shows how much each project is used.
- **One page for each project** with tabs: overview, tickets and files, code graph, skills and instructions, people, settings. Before, they
  were in four places. A Project Admin and a Graph Manager see their part of it, in the same look, with a menu of their projects.
- **Upload a skill** with one button: LUMINA finds out what the file is, asks for one project or all, and it is live at once unless someone
  unticks that. Only that one goes live, also when other changes wait.
- **Words:** *not live yet*, *Make live*, *Throw away* in place of draft, publish, discard. *Skills and instructions* in place of agent setup.
- **Jira and RTC** says whether the last sign-in worked, and since when it doesn't.
- Where it is: `services/admin_home.py`, `agentsetup/items.py`, `services/trackers.py` (`states`, kept in `app_settings`); `frontend/src/adminPages.ts`,
  `adminNeeds.ts`, `components/AdminShell.tsx`, `components/setup/`, `pages/admin/`. Tests: `backend/tests/test_admin_home.py`,
  `test_setup_items.py`, `frontend/src/admin.test.tsx`, `setup.test.tsx`.
- **Going back to 0.25 works** without a backup: the database is the same.
- **Tried:** in a browser with eight made-up projects, 700 investigations and long names, as LUMINA Admin with an ID and with the shared
  one, as Project Admin and as Graph Manager: every page, adding a project and what follows, uploading, making live, going back, locking,
  deleting; windows of 1536 x 730, 1440 x 900, 1366 x 650 and 1280 x 580.
- **Not tried:** real skills, a real Jira or RTC that stops working, and the pages with company sign-in on (only in the tests).
- Not built: an order or folders for many skills, and rights for a Project Admin beyond skills and the code graph.
- Proposed here, not confirmed by Siddhu yet: the groups and names in the menu; that LUMINA Admin opens with *Home* and not with the list of
  projects; that an uploaded skill is live at once; the new words; that the models, the proxy, the limits and the decision model are tabs of
  one page, and script approvals and the sandbox of another.

### Posting the summary to the ticket (between phases 8 and 9)

**As built (25 Dec 2026, release 0.27.0, migration `0022`).** Siddhu: "Post the summary to the Jira or RTC ticket with one click", and "first show in UI". He
saw two ways as a clickable design, and chose to see the comment first and then post it: two clicks. How it works:
[06](06-ticket-sources.md#comments-that-lumina-writes), [10](10-reports-and-sharing.md#posting-the-summary-to-the-ticket).

- **Post to Jira** and **Post to RTC** on the card of the latest report and next to *Review*. The dialog shows the comment as the ticket will
  have it; a note, the next steps and the question for missing logs are the person's choice.
- **LUMINA Admin**, *Jira and RTC*: a switch for each connection, off after the update. The test asks Jira for the right to add comments.
- **Going back to 0.26 works:** the migration only adds a column and a table.
- Where it is: `services/ticket_posts.py`, `trackers/comments.py`, `trackers/jira.py`, `trackers/rtc.py`, `links.py`;
  `frontend/src/components/PostToTicket.tsx`. Tests: `backend/tests/test_ticket_posts.py`, `frontend/src/postToTicket.test.tsx`.
- **Tried** in a browser with a made-up Jira and a made-up RTC: posting, a note with markup in it, a refusal and *Try again*, a server that
  answers too late, a second report that replaces the first, a long name; windows of 1536 x 730 and 1280 x 580. A
  database of the schema before with data in it, and release 0.25.0 on the new one.
- **Not tried:** a real Jira or RTC. For RTC the way comes from the library `rtcclient`; whether the server shows bold text and links in
  a comment that comes in this way is the first thing to look at.
- Proposed here, not confirmed by Siddhu yet: anyone who can open the investigation can post; once per report version, and *Post again* only
  from the dialog; LUMINA never changes or deletes a comment; not over MCP; not in a locked project.

Since 0.34.1 each comment names the logs and files that were taken for the analysis (Siddhu, 27 Dec: "we have to tell in comments what files and logs we have
taken to analyze, this is for all comments"). It can't be left out. No migration. Comments that are in a ticket already stay as they are.

### Run again with another model, and compare (between phases 8 and 9)

**As built (25 Dec 2026, release 0.28.0, migration `0023`).** Siddhu asked for it ("Run again with another model"), wanted to see it first, and then chose
"Build it as shown". It is number 13 of the ideas. How it works: [09](09-analysis-engine.md#run-again) and
[10](10-reports-and-sharing.md#comparing-two-reports).

- **Run again** in the top row of an investigation: choose a model, see what the new run gets, start. It begins from zero with the same ticket, files,
  agent and code graph, and doesn't see what the earlier run found. What people wrote in the chat goes along, unless someone unticks it.
- **Run 2 of 2** is a menu with all runs, *Compare runs* and *Run again*.
- **Compare runs:** point by point, with *Only differences*, or both whole reports. What belongs together is found by the log lines and the code that the reports
  cite, without a model. LUMINA doesn't say which one is right.
- **Use this report** chooses the run that lists and the dashboard show. One row per investigation, counted once, the cost of all runs added up.
- Where it is: `services/runs.py`, `services/comparison.py`, `reports/compare.py`, `api/runs.py`; `frontend/src/runs.ts`, `components/Runs.tsx`,
  `pages/ComparePage.tsx`. Tests: `backend/tests/test_runs.py`, `frontend/src/runs.test.tsx`.
- **Going back to 0.25 works:** the migration only adds columns. There every run is an investigation of its own, in a row of its own.
- **Tried:** an update from 0.25.0 with investigations that were done (RCA, and RCA + FTA), then a second run of each; the whole way in a browser with the
  demo model, also while a run works; made-up reports that differ; windows of 1536 x 730, 1280 x 580 and 1100 x 700.
- **Not tried:** two real models on a real bug. How many findings are paired depends on whether both cite the same lines, so that is the first thing to look at. Also
  not: logs of gigabytes (a new run builds its own search index), and a report template of the team next to it (whole reports use LUMINA's own layout).
- **Left out:** comparing three runs at once; starting a run with another agent (RCA or FTA) or changed files; starting runs over MCP; a summary of the differences
  written by a model.
- Proposed here, not confirmed by Siddhu yet: everyone may start a run and choose the one that is used, not only who started the investigation;
  reviews of the earlier report don't go along; rows are sorted by the newest run but show who started the first one; deleting asks *Only run 2* or *All 2 runs*, and all of them
  only when one person started them all, or the LUMINA Admin deletes; a ticket named over MCP means the run that is used; whole reports side by side use LUMINA's own layout.

### Compare with a good run (between phases 8 and 9)

**As built (25 Dec 2026, release 0.29.0, migration `0024`).** Siddhu asked for it ("Compare with a good run"), wanted to see it first, and then said
"Yes do it". It is number 12 of the ideas. How it works: [06](06-ticket-sources.md#good-runs), [09](09-analysis-engine.md#comparing-with-a-good-run)
and [10](10-reports-and-sharing.md#compared-with-the-good-run).

- **Mark a log as the good run** when an investigation starts, or later from the message box, the *Files* panel or the list of what is missing.
- **LUMINA compares without a model**, the agent says what it means: the first difference, what follows from it, what has nothing to do with it. What it
  didn't look at is listed too.
- **In the web app:** a card in the conversation, a panel with all differences, and both logs side by side, which people can also line up by hand.
- **In the report:** a section of its own in all three kinds.
- **When the logs don't fit together** LUMINA says why, goes on without the good run, and offers to add another one.
- **Over MCP** `start_investigation` and `send_message` take `good_runs` ([11](11-mcp-server.md#a-good-run)).
- Where it is: `harness/compare.py`, `harness/good_run.py`, `services/good_runs.py`, `services/two_logs.py`, `reports/good_run.py`, two columns in
  `investigation_files`; `frontend/src/components/GoodRun.tsx`, `pages/GoodRunPage.tsx`, `goodRunRows.ts`. Tests: `backend/tests/test_compare.py`,
  `test_good_run.py`, `frontend/src/goodRun.test.tsx`.
- **Going back to 0.28 works:** the migration only adds two columns. There a good run is an ordinary log again, and the agent takes its lines for lines of the
  failure. Don't go on with such an investigation there. Its reports open as they were made.
- **Tried:** an update from 0.25.0 with a finished investigation, which then got a good run and was run again; going back to 0.28.0 with it; the whole way in a browser with the demo model and two made-up logs of 19,000
  and 36,000 lines, with a log that doesn't fit, long file names, all three window sizes 1536 x 960, 1536 x 730 and 1280 x 580.
- **Not tried:** a real model and real logs. How many differences are left in real logs, and whether the model finds the right one among them, matters most and is the
  first thing to look at. Also not: logs of gigabytes, Firefox and Safari, and the section in the team's own template, which needs a few lines for it
  ([19](19-report-template.md#the-good-run)).
- Not built: good runs that a project keeps for all its investigations.
- Proposed here, not confirmed by Siddhu yet: everyone may set and take away the mark; a difference to the good run can make a cause Confirmed, a line that only one
  log has never does; the agent has to compare, or say why not, before its report; its searches leave a good run out unless it names the file; 60 seconds after the step
  are compared at first.

### Was the root cause right? (between phases 8 and 9)

**As built (25 Dec 2026, release 0.30.0, migration `0025`).** Siddhu: "We have to ask users for feedback but not immediately, we can ask before the
start a new investigation. We will show the results only to the admins in the admin dashboard and the cumulative results." First as a clickable
design, then built as shown. How it works: [07](07-lumina-admin.md#root-cause-feedback).

- **A question over *New investigation*** about the person's last one, answered with one click, or two and a sentence.
- ***Was this right?* in the report,** next to *Review*, for everyone at any time.
- **Results** for LUMINA Admins, and for Project Admins about their own project: numbers, months, a comparison by project, model, label and agent, and
  the list of what was wrong with what it really was. No percentages.
- Where it is: `services/feedback.py`, `api/feedback.py`, tables `feedback_questions` and `feedback_answers`; `frontend/src/feedback.ts`,
  `components/Feedback.tsx`, `components/FeedbackResults.tsx`, `pages/FeedbackPage.tsx`, the tab in `pages/admin/AdminProject.tsx`. Tests:
  `backend/tests/test_feedback.py`, `frontend/src/feedback.test.tsx`.
- **Going back to the release before works:** the migration only adds two tables.
- **Tried:** an update from 0.25.0 with finished investigations, then the whole way in a browser: the question, both ways to answer, the button in the
  report, the results of 182 reports as LUMINA Admin and as Project Admin; long names and texts; windows of 1536 x 730 and 1280 x 580.
- **Not tried:** with real people, which matters most here: if they answer, and if 3 days is the right time. Company sign-in only in the tests.
- **For phase 9:** an investigation with the real cause written down is a known bug to measure a setup with.
- Proposed here, not confirmed by Siddhu one by one: at the earliest 3 days after the report, once a day, a week after *Don't know yet*, at most three times;
  everyone can answer in the report, and the last answer counts; nobody is asked again once someone has answered; results without percentages;
  Graph Managers don't see them.

### A tag on analysed tickets (between phases 8 and 9)

**As built (26 Dec 2026, release 0.32.0, migration `0026`).** Siddhu: "When the investigation completed we have to add a tag to rtc or jira so users will
know that the analysis is done." The tag, and whether LUMINA adds it by itself, are set in LUMINA Admin; otherwise people press *Add tag*. Each project
has its own, and a stopped or failed analysis gives none. First as a clickable design, then built as shown. How it works:
[06](06-ticket-sources.md#the-tag-on-analysed-tickets), [07](07-lumina-admin.md#the-tag-on-analysed-tickets), [10](10-reports-and-sharing.md#the-tag-on-the-ticket).

- Where it is: `services/ticket_tags.py`, `add_tag` and `tag_check` in `trackers/`, `api/reports.py`, `api/admin.py`;
  `frontend/src/components/TicketTag.tsx`, `pages/admin/project/Tickets.tsx`. Tests: `backend/tests/test_ticket_tags.py`,
  `frontend/src/ticketTag.test.tsx`.
- **After the update nothing changes:** no project has a tag until an admin types one.
- **Going back to the release before works:** the migration only adds two columns with a default and a table.
- **Tried:** an update from 0.31.0 with a finished investigation, then the whole way in a browser with a made-up Jira and RTC: by itself, by hand,
  v2 when the tag is there, a refusal and *Try again*, a stopped analysis; windows of 1536 x 730 and 1280 x 580.
- **Not tried:** a real Jira and a real RTC. RTC matters most: LUMINA writes the tags of a work item back as one text, the way IBM describes it.
- Proposed here, not confirmed by Siddhu one by one: everyone who can open the investigation can press *Add tag*, without a dialog; also after *Stop* with a
  report there is neither tag nor button; LUMINA never takes a tag away; no spaces and no comma in a tag, in RTC too.

### Effort level per model (between phases 8 and 9)

**As built (26 Dec 2026, release 0.33.0, migration `0027`).** Siddhu, after asking what effort level the models had: "set effort level in admin for
these models". First as a clickable design, which also showed the level to engineers. Siddhu: "Users no need to see the effort, remove it and implement
the rest". So only LUMINA Admin shows it. How it works: [09](09-analysis-engine.md#effort-level).

- Where it is: the migration, `models.py`, `schemas.py`, `harness/llm.py`, `api/admin.py`; `frontend/src/pages/admin/AdminModels.tsx`. Tests:
  `backend/tests/test_responses_api.py`, `frontend/src/admin.test.tsx`.
- **After the update nothing changes:** every model keeps the model's own default until an admin chooses a level.
- **Going back to the release before works:** the migration only adds a column with a default.
- **Tried:** the *Models* page in a browser with a made-up proxy, windows of 1536 x 730; the migration on a database with a model in it.
- **Not tried:** a real model, at any level, and the company's proxy.
- Proposed here, not confirmed by Siddhu one by one: the list of levels, the *Test* button, the column *Effort* in the table of models, and that the
  same level counts for sub-agents, compaction and the decision model that use the model.

### Skill builder (between phases 8 and 9)

**As built (27 Dec 2026, release 0.34.0, migration `0028`).** Siddhu, 26 Dec: "first we have to create skill builder [...] its like a chat interface", which lays out all
components from the graph, takes the SWAD from the user, creates only the skill that was asked for, and asks for review. 27 Dec: "Can we make this in user platform only rather than admin,
first give a drop down to for project selection, and then say that after creating skill, admin will verify and add into all skills, see these are project specific skills, and turning it off or on
through admin." First as a clickable design, twice, then: "implement it", and "we can send images also to our llm so think about it as well". How it works: [20](20-skill-builder.md).

- Where it is: [20](20-skill-builder.md#where-it-is). New packages: `pypdf`, `pypdfium2` and `pillow`; the release zip has them.
- **After the update** everyone has *Skill builder* in the menu. A LUMINA Admin can switch it off in *All skills*. No skill changes by itself.
- **Going back to the release before works:** the migration only adds tables and a column. A skill that was turned off is on again there, because 0.33 doesn't know the switch.
- **Tried:** the whole way in a browser with a made-up camera project, a Word and a PDF file and the demo model: building, answering, editing, sending, rejecting, approving, a second version, going
  back, turning off, *Try it first*, as LUMINA Admin and as Project Admin; long names; windows of 1536 x 730 and 1280 x 580. Pictures, a scanned PDF and a model that refuses pictures only in the tests, with a
  scripted model.
- **Not tried:** a real model, which matters most: how good its components and skills are. A real SWAD, a real code graph, and pictures through the company's proxy.
- **Limits that come from the code graph:** it has no source text, so a time limit comes only from the SWAD or a person. It knows a log tag only when it is written in the call, not as a constant (`TAG`) or a DLT
  context.
- Proposed here, not confirmed by Siddhu one by one: *Approved* as the name of the status (Siddhu: "not Added, give another name"), and *Not sent yet*, *Turned off*, *Taken out by an admin*; that SWAD means the software
  architecture document; a change of an approved skill needs approval again and the old version stays in use until then; a Project Admin may approve too; everyone may go on with a chat that someone else
  started; Enter sends in this chat; the project's default model writes the skills; documents belong to the project, not to one chat.

### The skill builder again (between phases 8 and 9)

**As built (28 Dec 2026, release 0.36.0, migration `0030`).** Siddhu, after the first version: "in skill builder give option to add multiple files, ux feels wrong think again". Then, to the new clickable
design: "good in admin or in users or both we have to see the numbers, calls, token, cost, model selection. plan for those as well". How it works now: [20](20-skill-builder.md).

- **What is different for people:** one box for the wish and several files, in place of a chat that first asks about all components. LUMINA reads and builds in one go, the skill opens beside
  the chat on two thirds of the page, questions come one at a time and their answers go off by themselves, and a click on a line shows its source or changes it. The files are the project's and are used for
  every skill. The start page lists the components with their skills.
- **Taken out:** the tabs *Components* and *Sources* of the chat, and changing the list of components by hand. LUMINA keeps that list itself; when something in it is wrong, people say so in the chat.
- **Calls, tokens and cost** of each skill for everyone, per step and model; of all projects for the LUMINA Admin in *All skills*, *Models and cost*. **The model** is chosen for each skill, and the LUMINA Admin
  sets the one that a project's new skills start with.
- **After the update** the chats of 0.34 and 0.35 go on as they are. What they have used is copied as one step.
- **Going back to the release before works:** the migration only adds a table and two columns. 0.35 doesn't show the numbers of the time after the update, and works with the project's default model again.
  A scanned PDF that no model has read yet has to be added again there.
- **Tried:** the whole way in a browser with a made-up camera project and the demo model: several files with two broken ones among them, dropping files, answers, changing a line, files later on, another model in the middle,
  sending, rejecting, approving, all numbers on both sides; a project without a code graph; a long project name; windows of 1440 x 900 and 1280 x 580. The update from 0.35.0 with a chat in it.
- **Not tried:** a real model, a real SWAD, a real code graph, scanned pages and pictures through the company's proxy, and if the proxy reports the cost of these calls.
- Proposed here, not confirmed by Siddhu one by one: everyone sees the cost of a skill; everyone may choose among all models that are turned on; *Models and cost* is only for LUMINA Admins, not for Project Admins; its numbers
  are only those of the skill builder; skills that were thrown away count; the files that someone adds are used for all skills of the project.
- **0.48.2 (2 Jan 2027, no migration).** Siddhu: "when creating skills through that and sending to admin for approval, i think there is a bug, the skill is not opening in admin for review". The page for the admin stayed
  empty while LUMINA looked up the names in the skill one by one, each in all documents and all log messages of the code graph. Now it goes through them once for all names, and the page says *Opening the skill…*
  meanwhile. Measured with a made-up graph of 155,000 nodes and 90,000 log messages, a made-up document of 1 MB and a skill with 150 names: 10 seconds before, 1 second now, and the same names found. When the graph or a
  document can't be read, the skill opens all the same and says so. C++ functions with their class in front, such as `DetectTask::onFrame()`, are found now too. **Not known:** if that was all of it on Siddhu's server; the line of the request in the log says how long it took
  ([13](13-security-and-operations.md#finding-out-what-went-wrong)).

### The Health page (between phases 8 and 9)

**As built (27 Dec 2026, release 0.35.0, migration `0029`).** Siddhu: "We have to add open telemetry or something like that, think about it and tell me."
Advice: a page in LUMINA first, because OpenTelemetry only collects and needs a second program to look at it. Then: "design Health page", "include p99 and p95 and
other stuff as well", and after the clickable design "Implement it", as an answer to "like this, or add emails for warnings too?". So warnings stay inside LUMINA. How it works: [07](07-lumina-admin.md#health).

- Where it is: `services/health.py` (parts, limits, the check), `services/health_numbers.py` (percentiles, failures, the timeline), `services/work_times.py` (where the time
  of a turn went), `services/request_times.py`, `meter.py`, `load.py`, `api/health.py`; `frontend/src/health.ts` (all words), `pages/admin/AdminHealth.tsx`, `AdminHealthWork.tsx`,
  `components/health/`. Tests: `backend/tests/test_health.py`, `frontend/src/health.test.tsx`.
- **After the update** the page has numbers for the last 61 days at once, counted from the trace of older investigations. Requests, CPU, memory and the 24 hours of
  each part begin with the update.
- **Going back to the release before works:** the migration only adds four tables and an index.
- **The skill builder** (0.34.0) came into `main` while this was built. A model that gives it no answer shows on the page too, and an answer says that it is over. Its calls aren't in the numbers
  of *How long it takes* and *All numbers*, which are about investigations.
- **Tried:** 1,331 made-up investigations of 60 days with 48,000 model and tool calls and 2 months of requests: every answer of the page took at most a third of a second.
  All tabs, dialogs and *Try again* in a browser, windows of 1536 x 730 and 1280 x 580. The updates from 0.33.0 and 0.34.0 with investigations in it, and back.
- **Not tried:** a real model, Jira or RTC, Podman on RHEL, and a server under real load. Look first if the limits of *When to warn* fit: too many warnings are
  worse than none.
- Proposed here, not confirmed by Siddhu one by one: the eight limits and their first values; the badge only at *Health*, no longer also at *Jira and RTC* and *Storage*;
  no sign-in by LUMINA itself after a refused login; *Switch it off* for a model that doesn't answer, if there is another one; *Try all again* only when somebody presses it;
  a day begins at midnight where the admin is.

### One flow (between phases 8 and 9)

**As built (28 Dec 2026, release 0.37.0, migration `0031`).** The question was why RCA, RCA + FTA and FTA, with and without logs, are separate at all, and why people have to choose.
After an opinion with pros and cons, Siddhu: "okay plan and implement". How it works: [16](16-analysis-types.md).

- **What is different for people:** no agent on the form. The *Plan* tab shows the five stages, and which of them run with the files that are there (0.37.0 showed them on the form
  too; Siddhu, 29 Dec: no need for that, so 0.37.1 doesn't). An investigation can start with only the ticket, or with only a
  good run; the first log of the failure brings the other stages into the same investigation. One report, always with a fault tree.
- **What is different for the agent:** one method, one skill (`one-flow`), and only the stages that run in its instructions. Each step of the expected path has the log lines that it should print, and LUMINA counts them
  in the logs and in the good run.
- Where it is: `services/flow.py` (which stages run), `harness/path_lines.py` (the lines of a step), `harness/prompt.py` (`FLOW_*`), `builtin/flow/`, `reports/template.py` (`FLOW`, `FLOW_NO_LOGS`);
  `frontend/src/components/Stages.tsx`. Tests: `backend/tests/test_flow.py`, `frontend/src/start.test.tsx`, `fta.test.tsx`.
- **After the update** investigations of the older agents keep them, also when they go on. *Run again* on one of them uses the one flow. The team's report template goes on working without a change; it doesn't show the new
  stages and lines until somebody adds them ([19](19-report-template.md#the-stages-and-the-lines-of-a-step)).
- **Going back to the release before works,** see `deploy/release/INSTALL.md`.
- **Not tried:** a real model, which matters most: if one method is as good as the three were. A real code graph, real logs and a real good run. To find out: 5 to 10 solved tickets, each with the one flow and with the older agent, side by side.
- Proposed here, not confirmed by Siddhu one by one: see [16](16-analysis-types.md#chosen-while-building-not-confirmed-by-siddhu).

### Source code for the agent (between phases 8 and 9)

**As built (29 Dec 2026, release 0.38.0, migration `0032`).** The code graph has names, calls and log statements, but not what a function does inside. Siddhu, 29 Dec: "we need to add a feature to give codebase to
agent", then, after a plan with five questions: "first lets design ui, codebase should be given or not to be configured through admin". Shown as a clickable design, then: "implement it". How it works: [21](21-source-code.md).

- **For admins:** a tab *Source code* on the project's page: only the graph, or the graph and the source code; the folder, a check that it is the code of the graph, folders that stay out. The list of projects and the
  versions of a graph show it too.
- **For people:** a tab *Code* in the investigation: the way from the log line to the code, and what was read. The section *Implementation gap* in the report.
- **For the agent:** two tools, `code_read` and `code_search`, and a rule: find the place with the log and the graph first, then read only that.
- **After the update** nothing changes until a LUMINA Admin turns it on for a project. Investigations and reports of earlier releases open as before. The team's report template shows no gaps until somebody adds
  them ([19](19-report-template.md#implementation-gaps)); lines of code show in it as before a node of the graph.
- **Tried:** all of it in a browser with made-up code, a made-up graph and the demo model; the copy and the search with the source of Linux (35 million lines). **Not tried:** a real model, which matters most: if it reads the right functions
  and if its gaps are real. A real code graph with its source code, and the command for the rights on RHEL.
- Proposed here, not confirmed by Siddhu one by one: only LUMINA Admins turn it on; the limits for "the same code"; a new graph waits when the folder has other code; turning off counts at once, also for running investigations; a gap is
  Confirmed by the code alone, a root cause never is; files with keys and files of more than 2 MB stay out; no page to browse the source code; the tab *Code* doesn't open by itself.

### What people ask (between phases 8 and 9)

**As built (29 Dec 2026, release 0.39.0, no migration).** Siddhu, 29 Dec: "what if, user in the additional request box ask something like a new way to check or dont use or something like that. what happens then?", "or say
dont give the report just analyse it." Until then the request was a part of the ticket's text, and LUMINA reminded an agent that wrote no report. After a proposal in four points, Siddhu: "Yes build it". How it works:
[09](09-analysis-engine.md#what-people-ask).

- **For people:** LUMINA first says how it understood the request. "No report" gives the analysis as an answer, with a button to have the report after all. A report names what was left out on request.
- **For the agent:** the request as a message of its own, a section in its instructions about what a request can change and what not, and the tool `skip_report`. All agents have it, also those from before 0.37.
- Where it is: `services/no_report.py`, `harness/prompt.py` (`REQUESTS`, `REQUEST`, `WRITE_NOW`), `harness/report_tools.py`, `harness/runner.py` (`_start_messages`); `frontend/src/trace.ts` and `NoReportCard` in
  `frontend/src/pages/InvestigationPage.tsx`. Tests: `backend/tests/test_requests.py`, `frontend/src/trace.test.ts`, `redirect.test.tsx`.
- **After the update** nothing has to be set. Investigations that exist go on as before; their next turn has the new instructions.
- **Tried:** in a browser with the demo model: a request, "no report", the report later, an investigation without logs. **Not tried:** a real model, which matters most: if it follows a request, says how it
  understood it, and quotes the right words for `skip_report`. A real good run or code graph together with "don't use".
- Proposed here, not confirmed by Siddhu one by one: a request counts before the team's instructions and the skills; the agent must quote the person's words, else there is a report; no draft and no review without a report; *Stop and
  write report* still gives one; everyone can press *Write the report now*; the words "left out on request" in the report; the lists go on saying "No report yet".

### Project access, switched off (between phases 8 and 9)

**As built (30 Dec 2026, release 0.40.0, migration `0033`).** Siddhu, 30 Dec: after signing in with the company account, people have no access at first; they ask for it in LUMINA, and the Project Admin
grants it. Asked what a yes opens: only that project. Shown as a clickable design, then: company sign-in first, project access some days later, both not soon, "so implement accordingly". How it works:
[07](07-lumina-admin.md#project-access), what it protects: [13](13-security-and-operations.md#project-access).

- **Two switches on one page.** Company sign-in is the first. Project access is the second and can't be switched on before it. In the days between, everybody who signs in opens everything, and the
  LUMINA Admins see on that page who would decide for each project.
- **For people:** a page to choose projects, a page for a link to a project they can't open, *Ask for another project*. **For Project Admins:** *Access requests* in the menu and the page `/people/<KEY>`.
  **For LUMINA Admins:** the tab *Access requests* on *People*, the tab *People* of a project, two new points on Home.
- Where it is: `services/access.py` (asking and answering), `services/people.py` (`check_open`, `opens`), `api/access.py`; `frontend/src/access.tsx`, `denied.ts`, `pages/AskForAccess.tsx`, `components/ProjectPeople.tsx`,
  `pages/admin/ProjectAccess.tsx`. Tests: `backend/tests/test_access.py`, which walks through all routes and MCP tools with somebody who has no access; `frontend/src/access.test.tsx`.
- **After the update** nothing changes for anyone: both switches keep their position, and project access is off.
- **Going back to 0.39 works,** see `deploy/release/INSTALL.md`: the role *User* has to be taken away first.
- **Tried:** the update of a 0.39.0 database with projects, investigations and company sign-in on, and back; everything in a browser with a made-up sign-in service: asking, yes, no, undo, removing while a page is
  open, 35 projects, 40 requests, 60 people, windows of 1536 x 730 and 1280 x 580, both switches on and off again. **Not tried:** a company's real sign-in service, and an AI assistant with a key of a person who
  has only some projects (only in the tests).
- Proposed here, not confirmed by Siddhu one by one: the role *User*; a Project Admin gives and removes only this role; everyone who signed in sees the names of all projects and of their Project Admins; yes with one click, also for
  all at once, with *Undo*; a no may have a reason and the person can ask again; requests don't expire; no mails, a number in the menu; LUMINA Admins decide where there is no Project Admin and see
  what waits for more than 3 days; removing counts at once and what the person started stays; on the day it is switched on, everybody without a role asks once.
### Several software versions (between phases 8 and 9)

**As built (31 Dec 2026, release 0.41.0, migration `0034`), switched off.** Siddhu, 30 Dec: "same project can have multiple graphs or sub component level graphs - still deciding on this". The first design had a graph for each part of
the software. Siddhu: "it's not like that. What I mean here is that user can start any version of graph for an analysis, like 1.2.2 can be available and 1.2.3 will be available, and user will select which version". After new screens:
"implement it, turn it off for now. this feature will be used next month." How it works: [08](08-graphify.md#several-versions-at-the-same-time).

- **For people:** a field *Software version* when they start an investigation or run it again, with the ticket's version chosen already. The investigation, the report and the comparison of two runs name the version.
- **For Graph Managers and Project Admins:** which versions are in the list, which one is the default, *Take out*, and what making a graph live replaces.
- **For LUMINA Admins:** the switch, on the page *New code graphs*, and the ticket's field with the version, in *Jira and RTC*.
- **For the agent:** when the problem was seen in other software than that of its code, what follows from that. MCP and API can name the version.
- Where it is: `graphs/choice.py` (all rules), `graphs/service.py` (`make_live`, `take_out`), `services/tickets.py` and `trackers/` (`fetch_versions`), `harness/prompt.py` (`OTHER_SOFTWARE`); `frontend/src/software.ts`,
  `components/SoftwarePicker.tsx`, `components/CodeGraph.tsx`, `pages/admin/AdminGraphUpdates.tsx`. Tests: `backend/tests/test_graph_choice.py`, `frontend/src/software.test.tsx`.
- **After the update** nothing has to be set, and nothing changes: one version is live, the page looks as before, and Jira and RTC get no other request. **To use it:** switch it on, then make the second version live
  on the project's *Code graph*.
- **Tried:** in a browser with the demo tracker, the demo model and made-up graphs, switched off and on; an update of a 0.39.0 database that had projects, graphs and an investigation.
  **Not tried:** the version field of a real Jira or RTC, which may not be the one the team uses; a real code graph; a real model with the code of another version. Look at the first one before switching it on.
- Proposed here, not confirmed by Siddhu one by one: each software version once; a new one becomes the default, but not a newer graph of software that was live before; versions stay until someone takes them out;
  people must choose when the ticket's version has no graph, while MCP goes on with the default and says so; one switch for all projects; Graph Managers may take a version out.

### The guides (between phases 8 and 9)

**As built (31 Dec 2026, release 0.42.0, no migration).** Siddhu, 27 Dec: "Create HTML documentation with images for users, graph and project managers". These were three HTML files outside of LUMINA. Siddhu, 31 Dec: "did you attach it to
the user web ui? also attach graph manager documentation in the lumina admin graph manager web ui same with project admin". How it works: [22](22-guides.md).

- **For users:** *User guide* at the top of every page. **For Graph Managers and Project Admins:** a tab *Guide* on their project's page; a Project Admin can switch between both. **For LUMINA Admins:** *Guides* in the menu, with both.
- **The texts are new for this release:** the one flow, starting without logs, what people ask, the skill builder and its approval. Source code, several software versions, new graphs by themselves and project access are marked as
  switched off by default. All 60 pictures were taken again, with made-up projects, tickets and names.
- **The tone is formal.** Siddhu, 31 Dec, on the first version: "please dont say, your job or you teach. keep it formal". So no "you" in the three guides, and a test for it.
- **After the update** nothing has to be set.
- **Tried:** all pages in a browser as a user, Graph Manager, Project Admin and LUMINA Admin, in windows of 1536 x 730 and 1280 x 580. **Not tried:** with company sign-in on (the pages use the same check as the pages next to them), and with people who
  don't know LUMINA yet. Whether a guide helps is best seen when someone new uses it.
- Proposed here, not confirmed by Siddhu one by one: the places of the links; the guides belong to the release, so nobody can edit them in LUMINA; the two guides for a project need a sign-in; *Documentation* and *MCP guide* in the header stay.

### Admin login (between phases 8 and 9)

**As built (31 Dec 2026, release 0.43.0, no migration).** Siddhu, 31 Dec, as a Project Admin on the server: "I just logged in as a project admin, logging in very difficult and confusing, check the flow once". The first design had a list
of the shared IDs: "this is not a good idea". Then: "it should work with and with out sso", "dont say sign in, say admin login" and "make a central admin login page, based on role it will login". How it works: [07](07-lumina-admin.md#people).

- **Without company sign-in:** *Admin login* at the top of every page leads to `/login`, for LUMINA Admins, Project Admins and Graph Managers. The role decides what opens. The login counts in all tabs for 12 hours, and
  the name comes from the ID. Someone new gets a link that works once and chooses a password there, in place of a first password that was typed and then replaced.
- **With company sign-in:** nobody but a LUMINA Admin needs an ID, and only while the company's page doesn't answer. *People* lists the roles from before, and gives each to the company account with one click. The person reads who gave it.
- **Both:** *Manage my project* at the top of every page, only for people with a role; *LUMINA Admin* only for LUMINA Admins; *Manage project* on the project's page in place of *Code graph*; a page for another role says whose it is, leads
  to one's own and names whom to ask.
- Where it is: `frontend/src/pages/AdminLogin.tsx`, `roles.ts`, `identity.ts`, `components/ShellHeader.tsx`, `NotYours.tsx`, `EarlierRoles.tsx`, `AddPerson.tsx`; `api/sign_in.py`, `api/logins.py`, `services/people_admin.py` (`earlier`,
  `give_earlier`). Tests: `login.test.tsx`, `companySignIn.test.tsx`, `people.test.tsx`; `backend/tests/test_logins.py`, `test_people.py`, `test_identity.py`.
- **After the update** everybody with an ID logs in once more. Whoever uses a shared ID has to know it.
- **Tried:** in a browser with made-up people and projects, without company sign-in and with a made-up session of it, in four window sizes. **Not tried:** the company's own sign-in service, the server, people who use it for the first time.
- Proposed here, not confirmed by Siddhu one by one: the login is kept in the browser for all tabs until its 12 hours are over; the ID's name replaces the typed one, and what was started under the typed one stays theirs; LUMINA proposes
  company accounts by comparing names, and a LUMINA Admin decides; the names of the LUMINA Admins are shown to people who are signed in; while company sign-in is on, new IDs are only for LUMINA Admins.

### MCP for everyone (between phases 8 and 9)

**As built (31 Dec 2026, release 0.44.0, no migration).** Siddhu, 31 Dec: "after sso login is implemented in prod, MCP should be available for all users. plan for this", and "I think we also have to change the tools in MCP". First a
plan and clickable screens, then their choice: "Build it now, hidden until sign-in". How it works: [11](11-mcp-server.md), [07](07-lumina-admin.md#mcp-keys).

- **For people,** once company sign-in is on: *Your key* on the page *MCP guide*. Make one, copy the command that has it in it already, and see *It works* when the assistant has used it. Several keys, with a name, and *Remove*. The page opens
  also for someone who has no project yet.
- **For LUMINA Admins:** all keys in one list, with a search; *Who makes the keys*. While company sign-in is off, both pages are as before.
- **The tools,** at once for everyone: shorter instructions, so that no assistant cuts them; titles and hints; *mine* in the search; commands for Windows, and uploads that don't fill the memory; the way to ask for a project in the
  answer; the new tool `rate_root_cause`. `add_fta` and the choice of an older agent went out.
- Where it is: `mcp/keys.py`, `api/mcp_keys.py`, `mcp/server.py`, `services/investigations.py` (`Filters.mine`); `frontend/src/components/OwnMcpKeys.tsx`, `pages/McpGuide.tsx`, `pages/admin/AdminMcpKeys.tsx`. Tests: `backend/tests/test_mcp.py`,
  `test_people.py`, `test_access.py`, `frontend/src/mcp.test.tsx`.
- **Going back to an older release works:** nothing in the database changed. Keys that people made themselves go on working there, and a LUMINA Admin can revoke them.
- **Tried:** in a browser with made-up people, both switches off and on, a very long name, windows of 1536 x 730 and 1280 x 580; Claude Code 2.1.358 connected with a key that a person made; over MCP on a running LUMINA: an upload with the
  new command, an investigation with the demo model, the answer about its root cause.
  **Not tried:** a real model with the changed tools, which matters most: if it asks the person about the root cause instead of answering itself. VS Code, Cursor, the commands on Windows, the company's network and its sign-in service.
- Proposed here, not confirmed by Siddhu one by one: several keys for a person, without a limit; nobody approves a key; 90 days as before; people can remove their keys also when only admins make them; keys instead of OAuth; what stays only
  in the web app: running again, posting to the ticket, deleting, the skill builder, everything of LUMINA Admin.

### Home (between phases 8 and 9)

**As built (31 Dec 2026, release 0.46.0, no migration).** Siddhu, 31 Dec: "why do we need same info in both dashboard and investigations? [...] can we remove dashboard and put something else?" After two drawings: "home page contains guides, new
investigation button only, and some other details", "my investigations are good one" (F-61).

- **Home** (`/`) has the button *New investigation*, *My investigations* (the newest 20, each with *Report*, *Answer* or its status), *Waiting for an answer* and *Guides*. *Waiting for an answer* is only there while the agent asked something in an
  investigation of someone else. While project access is on, *Requested projects* shows what became of a request, and the news about access and roles is at the top, as it was on the dashboard.
- **Investigations** is the only list of all. It begins with the filters in its address, `?status=active` or `?started_by=Name`. `/active` leads there. The menu has *Home*, *Investigations* and *Skill builder*.
- **The user guide shows a report in the template that is live** (F-62): `GET /report-example` draws a made-up one, and the template's `data-guide` says what gets a numbered box ([19](19-report-template.md#boxes-in-the-user-guide)).
- Where it is: `frontend/src/pages/Home.tsx`, `InvestigationsPage.tsx`, `guides/ExampleReport.tsx`, `guides/reportMarks.ts`; `services/report_layouts.py` (`example`), `mine` in `GET /investigations/search`. Tests: `home.test.tsx`,
  `guide.test.tsx`, `access.test.tsx`; `test_reports.py`, `test_people.py`, `test_report_layouts.py`.
- **Going back to an older release works:** nothing in the database changed. A template with `data-guide` works there too.
- Proposed here, not confirmed by Siddhu one by one: an investigation stands only once on the page, so one's own that waits is in *My investigations* with *Answer*; the six parts of the guides; the newest 20, and *Show all* for more.

### Split zips (between phases 8 and 9)

**As built (1 Jan 2027, release 0.47.0, migration `0035`).** Siddhu, 1 Jan: "if there are zip files with extension .001, 0.002, ...0.00N, its because a zip file is split in to 20MB sizes, all the zip files have to be
downloaded and only file with .zip extension needs to be extracted" (F-63). How it works: [06](06-ticket-sources.md#split-zips).

- **On a ticket** the parts are one attachment with the name of the zip. One tick downloads all of them, and LUMINA makes one zip of them. If a part isn't on the ticket, the message names it, before the others are downloaded.
- **From the PC** the parts are chosen together and go up as one file. **Over MCP** too, with `parts` of `create_upload`.
- Where it is: `files/split_zip.py` (names, order, one zip out of the parts), `services/tickets.py` (`shown`, `_download_parts`), `services/uploads.py` (`_join`); `frontend/src/splitZip.ts`. Tests: `test_split_zips.py`, `splitZip.test.tsx`.
- **After the update** nothing has to be set. A ticket whose split zip was downloaded before is fetched and downloaded once more.
- **Going back to an older release works** with `LUMINA_ALLOW_NEWER_SCHEMA=true`: it shows each part as a file of its own again, and zips that were put together stay usable.
- **Tried:** in a browser with a demo ticket and with parts from the PC, also with one missing; parts made by the program Info-ZIP, also a zip of 4.4 GB. **Not tried:** a real ticket with a split zip, the zip program that the team uses.
- Proposed here, not confirmed by Siddhu: one line for all parts; the endings `.z01` and `.zip.001`; only the whole zip is kept; three tries for a part. Left out: a split zip inside another archive, split RAR files.

### Several LLM endpoints (between phases 8 and 9)

**As built (1 Jan 2027, release 0.48.0, migration `0036`).** Siddhu, 1 Jan: "currently we can add only one endpoint for llm models right. can we change that?", and after clickable screens "okay implement it" (F-64).
How it works: [09](09-analysis-engine.md#llm-endpoints); the page: [07](07-lumina-admin.md#llm-endpoints).

- **LUMINA Admin, *Models*** has the tab *Endpoints* in place of *LLM proxy*. Each model has an endpoint, and a third API style, *Anthropic*, calls Claude over the Messages API.
- Where it is: table `llm_endpoints`, `llm_models.endpoint_id`; `harness/endpoints.py` (which endpoint and key a model has), `harness/llm.py` (`endpoint_model`, `ProxyChatAnthropic`), `services/llm_endpoints.py`;
  `frontend/src/pages/admin/AdminEndpoints.tsx`. Tests: `test_llm_endpoints.py`, `admin.test.tsx`; `tests/claude_api.py` (`MessagesApi`) stands in for Anthropic's API.
- **After the update** nothing has to be set: the proxy from before is the first endpoint, *Company LLM proxy*, with its key, and all models belong to it. **Scripts** that used `/admin/llm-proxy` need the new addresses ([12](12-api.md)).
- **Fixed on the way:** *New investigation* took the first model of the list in place of the project's own when the list came first. With models at several endpoints that can be one at another endpoint.
- **Going back to an older release works** with `LUMINA_ALLOW_NEWER_SCHEMA=true`: it uses the one proxy with the settings from before the update. If its key was replaced meanwhile, it has to be entered there again. Models of other endpoints don't work there.
- **Not tried:** a real second gateway, the company's proxy, a real Claude model over the *Anthropic* style, where a gateway for Claude puts the cost.
- **0.48.1 (2 Jan 2027, no migration).** Siddhu: "some endpoints dont need api version and some are like this", with the address of a Gemini model whose name is in the middle. The API version may be empty, `{deployment}` may stand in
  the address, the form shows the address that LUMINA calls, and Gemini gets the signatures of its tool calls back ([09](09-analysis-engine.md#llm-endpoints)): without them, *Test* passes and every investigation
  fails at the second call. Not tried: a real Gemini model, and whether a gateway passes the signatures on and takes the key as `Authorization: Bearer`.
- Proposed here, not confirmed by Siddhu one by one: no switch to another endpoint by itself; an endpoint can be deleted only once no model belongs to it; only LUMINA Admins see endpoints; the longest answer of a Claude model
  (64,000 tokens, 32,000 when LUMINA doesn't know the deployment's name); without a choice of the admin, a model belongs to the only endpoint.

### A search for faults (between phases 8 and 9)

**As built (2 Jan 2027, release 0.48.3, no migration).** Siddhu, after the skill that did not open: "check for any other bugs like this", "any kind of bugs". Claude opened every page with slow and failing answers, had several
people do the same thing at the same moment, stopped LUMINA in the middle of its work, and read the code. 53 faults, all fixed; pull request #68 lists each. Those that count most:

- **The agent missed what was in the log.** `log_search` said "No line matches" for some patterns although lines did match, such as `0x[0-9a-f]+` or `(modem )?reset`: the piece of text that it looks for first was not always
  in every match. `stacktraces` stopped after the first thousands of lines with "error:" and missed a crash behind them. Logs in UTF-16, which Windows PowerShell writes with `>`, were "not text" for the agent
  ([06](06-ticket-sources.md)). Files with the same name as a folder, very long names and old encodings in a tar were left out or stopped the start.
- **The code graph tools** put other functions in front of the one with exactly that name, and could open a file of the same name in another folder.
- **Slow transfers stopped everybody.** Measured with made-up data: while 16 slow uploads or downloads were running, every other request waited 23 to 27 seconds, now 0.01. With 60 open investigations 2 to 4 seconds, now 0.01.
- **Steps were missing in an open investigation** until the page was loaded again, when two parts of the agent wrote at the same moment (11 of 1,200 in a test, now none).
- **After a stop or a restart** some investigations, uploads, downloads and skills stayed "running" or "checking" for ever. They now end as failed and can be tried again.
- **Two people at the same moment:** fetching a ticket or opening a file could end with an error 500. A Jira issue that was moved to another project did so every time.
- **The web app:** pages stayed empty while LUMINA was slow, or after an error; now they say *Still loading…* or what is wrong. Going from one project or investigation to another could show things of the one before. An upload stopped for good when
  LUMINA was away for a moment; now it goes on. A removed upload came back. Searches with `_` or `%`, such as `can_gateway`, found nothing. The tag *Not matched* was far too large.
- Where it is: `harness/logindex.py` (`literal_hint`), `harness/trace.py` (`Follower`), `identity.py` (`Db`), `jobs.py` and `harness/turns.py` (`recover`), `files/archives.py` (`to_utf8`); `frontend/src/waiting.ts`, `components/StillLoading.tsx`,
  `components/PageProblem.tsx`, `uploader.ts`. Tests: `test_same_moment.py`, `test_investigation_files.py`, `slowServer.test.tsx`. Rules that came out of it: [18](18-adding-a-feature.md#something-that-can-break-or-be-slow).
- **After the update** nothing has to be set. Investigations from before keep their files as they are: one with a UTF-16 log has to be started again to get it as text. **Going back works:** nothing in the database changed.
- **Tried:** in a browser with made-up projects and the demo model. **Not tried:** a real model, real Jira or RTC, Siddhu's server, company sign-in with a real sign-in service.

### One button to send and to cancel (between phases 8 and 9)

**As built (2 Jan 2027, release 0.48.4, no migration).** *Cancel turn* was at the top of the page, far from the message box with *Stop and write report*. Siddhu: "user may not see cancel turn", "one button 2 type of actions",
"if running it show as cancel, if user typing then send button", "remove the cancel button on the top".

- **The button at the end of the message box** is a black *Cancel* while LUMINA works, waits for a free slot or prepares the files. As soon as something is typed, or a file is added, it is the red *Send*. Both
  have a word now, not only a picture, and the same width, so nothing moves.
- **The button at the top is gone**, also from the "…" menu.
- **The start screen** keeps its own *Cancel*.
- **Smaller text** in and under the message box, on the same day: "can reduce the font size". Claude read it as the message box, not all of LUMINA. What is typed has 13 px (14 before), the buttons 12.5 (13.5), the line below 12 (12.5), and the
  box is 4 px lower.
- **It always asks first**, because it is where *Send* was a moment ago. The second click of a double click on *Send* does nothing. *Stop and write report* is offered only while there is something to stop.
- **While a question of LUMINA is open** there is no message box. *Cancel turn* is then at the top right of the card with the question.
- **Whoever may not cancel** sees *Send* as before. Until now they had the button, and got an error when they pressed it.
- Where it is: `useCancel` in `frontend/src/components/Redirect.tsx`, `Composer` in `pages/InvestigationPage.tsx`, `components/QuestionForm.tsx`. No change in the backend. Tests: `redirect.test.tsx`, `investigation.test.tsx`.
- **Tried:** in a browser with made-up data and a scripted model. Cancel while it works, and while it waits for an answer up to the question, a message with the same button, a double click on *Send*, a second person,
  and windows from 1024 x 600 to 1920 x 950. In a conversation narrower than about 560 px the button shows only its picture.
- Proposed here, not confirmed by Siddhu yet: the colour, the words on the button, and the place in the card with the question.
