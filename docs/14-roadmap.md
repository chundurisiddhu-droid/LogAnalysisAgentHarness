# 14 – Implementation plan (phases)

> **18 Dec 2026.** Replaces the first roadmap proposal. It follows the answers
> in [15-open-questions.md](15-open-questions.md): no login (a typed name), a
> password for LUMINA Admin, Podman containers, one developer, no target date.
> The harness steps H1–H10 come from [09](09-analysis-engine.md#build-order-fits-roadmap-phase-3).

## How we build

- **Each phase ends with something Siddhu can use and check** in the real app,
  not only in tests. A phase is one or more pull requests into `main`.
- **Every phase ships working code:** API, UI, tests, migrations and the
  Podman setup move together. Nothing is "UI later".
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
| Files | **Files on disk** under one data folder (`LUMINA_DATA_DIR`) | Attachments, workspaces, graph indexes, reports. No MinIO |
| Job queue | **A Postgres table** (`SELECT … FOR UPDATE SKIP LOCKED`) | No Redis. 6 turns at a time is small |
| Agent | **deepagents 0.7.53** (pinned), LangGraph | See [09](09-analysis-engine.md) |
| Log index | SQLite + FTS5, one file per investigation | Fast search without loading logs whole |
| Graph index | SQLite, one file per graph version | Built once at upload, shared by all investigations |
| Frontend | **React + TypeScript**, Vite, React Router | Siddhu's choice. Desktop only |
| Live updates | Server-Sent Events | Trace, notes, plan, cost |
| Script sandbox | A short-lived **Podman** container per script run, no network | AD-3, H5 |
| MCP | Official MCP Python SDK, Streamable HTTP | Phase 8 |
| Deployment | **Podman** containers: `lumina` (API + UI), `worker`, `postgres`; `podman-compose` for development, Quadlet (systemd) on RHEL | SV-1..SV-9 decide the details |

## Phases

| # | Phase | Main contents | Siddhu can check | Waiting on |
|---|-------|---------------|------------------|------------|
| **1** | **Foundation** | Repo layout, CI, Podman compose, database and migrations. Typed name instead of login. LUMINA Admin password. Projects: create, edit, lock, delete (keep or delete reports). Models and limits list; default model and default agent per project. Audit log of admin changes. UI shell in the prototype look, and the Admin pages for all of this. | Create "Suzuki" in Admin with a default model and agent. Type a name and see Suzuki in the sidebar. Lock it and see the sidebar say so. Every change is in the audit log. | — |
| **2** | **Ticket intake** | Tracker adapter interface, Jira and RTC adapters (all details configurable), fake tracker. Tracker connection per project in Admin, with a test button. Fetch details pop-up: summary, description, comments (off by default, pick all or some), attachments. Download and cache per ticket. Unpack archives up to 5 levels, pick files inside them. Local uploads (resumable). Limits 2 GB per file and 5 GB per investigation, counted after unpacking. "Investigated before" banner. New investigation page with the Agent (RCA / RCA + FTA) and model pickers. | Do the whole intake on the fake tracker, then on real Jira once it is configured. The investigation is saved as *queued* with its files ready. No agent yet. | Jira and RTC details: URLs, auth type, service account (S1, S2). Logcat file listing for default include rules (F-16) |
| **3** | **Agent harness core** (H1, H2, H4) | Turn queue and worker (6 at a time, one turn per investigation). Workspace per investigation. LLM proxy client. Tokens and cost after every model call. Event store and SSE. Notes and plan tools. Log index and log tools. Large outputs to a file with a preview (5,000-token cutoff, 3,000-token preview). `ask_user` with pause and resume, UI only. Investigation page: chat, tool activity by phase, question card, composer, Notes / Plan / Files / Cost panel. Cancel (starter or project admin). Tests with a scripted fake model. | On a real logcat zip, the agent finds the failure window without loading the logs whole. Trace, notes and cost update live. A question pauses the turn, frees the worker and resumes after the answer. | A sample proxy request and response (F-26) for the real model; the fake model covers everything before that |
| **4** | **Reports and dashboard** (H8) | RCA report template, `report_fill_section`, `submit_report` and its checks (citations exist, evidence labels, no confidence). Report versions v1, v2… Self-contained HTML report in LUMINA's style, report page, download, link without expiry, audit of report views. Engineer changes a label and sends it to the agent. Dashboard (filters, search, per-project stats), Investigations list, Active runs. | One investigation with report v1 and v2. The link opens for another person. The dashboard finds the investigation by ticket ID. | Siddhu's sample report (R-1), to make LUMINA's better |
| **5** | **Graphify** (H7) | Graph upload (zip up to 5 GB, only `graph.json` is kept), code date and software version, `built_at_commit`. Verification script (counts, log lines, structure, diff against the live graph); untested Graphify builds blocked; "make live if all checks pass". Versions: activate, roll back, delete. SQLite index per version, `graph.md`, graph tools, `graph_locate` from a log line to its log statement. Graph Manager role per project. "Code involved" section with copied nodes. | The agent cites the log-statement node for a log line. Rolling back a graph shows in new investigations, and old reports keep their nodes. | Siddhu runs the check on a real graph (graphs stay private). F-34 for other languages |
| **6** | **Agent setup in Admin** (H3, H5, H6) | Global and project `AGENTS.md`, skills, sub-agents and docs. Config versions, rollback and test runs. Project Admin role. Python scripts: Project Admin uploads, LUMINA Admin approves, `run_python` and project scripts in the Podman sandbox. Context compaction: limits per model, grace calls, `compact_context`, tool-call ledger, hard compaction. | A project sub-agent and an approved script are used in a run. A long replayed investigation compacts without repeating tool calls. | Sandbox limits and libraries (H-2, H-3); Podman on the server (SV-2, SV-7) |
| **7** | **RCA + FTA** (H9) | Fault-tree tools, LUMINA's own sub-agents (`scope`, `code-deep-dive`, `reviewer`) and `merge_results`, skills (`evidence-rules`, `fta-method`, `log-reading`). Two-phase method. Combined template, fault-tree JSON in the team's structure, tree viewer, engineer review back to the agent. Add FTA to an RCA investigation. | An RCA + FTA report whose tree cites real log lines, at least as good as the team's toolkit on the same bug. | Source snapshot per graph version for code deep dive (H-7) |
| **8** | **MCP server** | MCP tools over the same services, one key per user (created and revoked by the LUMINA Admin), no `ask_user` on MCP turns, no admin tools. | The whole flow from Claude through MCP. | — |
| **9** | **Golden set, hardening, go-live** (H10) | Golden set of 3–5 solved bugs per agent type; test runs before a config or model change goes live. Admin overview analytics and cost per project. RHEL install with Podman and systemd, TLS, health page, nightly backup and a restore test, load check with 6 investigations at once. All 8 projects onboarded. | Go-live. | Server answers SV-1..SV-9 |

**Later (v2):** post to ticket, restricted tickets, linked tickets, images, PDF
and video as inputs, past investigations as knowledge, notifications.

**Order can change.** If code correlation matters more than the report early
on, Graphify (5) can move before Reports (4). MCP (8) is a thin layer and can
come as soon as Phase 4 is done.

## Phase 1 in detail

| Step | Scope |
|------|-------|
| 1.1 | Monorepo: `backend/` (FastAPI app `lumina`), `frontend/` (React + Vite), `deploy/` (Containerfile, compose). CI runs backend tests on PostgreSQL 16, lint, and the frontend type check and build |
| 1.2 | Settings from environment variables (`LUMINA_DATABASE_URL`, `LUMINA_DATA_DIR`, `LUMINA_ADMIN_PASSWORD` for the first start). Alembic migrations run at start-up |
| 1.3 | **No login:** the browser asks for a name once and sends it with every request (`X-Lumina-User`). Changes without a name are refused |
| 1.4 | **LUMINA Admin password:** hashed with scrypt in the database, set on first start or with `lumina set-admin-password`. Signing in gives a token that lasts 12 hours; signing out ends it |
| 1.5 | **Projects:** key (`SUZ`), name, description, tracker type (Jira / RTC), default agent (RCA / RCA + FTA, default RCA), default model. Lock and unlock (locked: no new investigations, reports stay readable). Delete asks whether to keep the reports |
| 1.6 | **Models and limits:** display name, proxy deployment name, context window, soft and hard compaction limits (default 250k / 275k, must fit the window), enabled. A disabled model can't be a project default |
| 1.7 | **Audit log:** who, what, when, before and after, for every admin change. Admin page with filters |
| 1.8 | **UI:** name entry, app shell (sidebar, header, empty dashboard, projects with status), Admin password page, Admin Projects, Models and limits, Audit log |

Project Admin and Graph Manager sign-in comes with the phases that need them
(5 and 6). How they sign in (their own password per project, F-33 proposal)
is confirmed then.
