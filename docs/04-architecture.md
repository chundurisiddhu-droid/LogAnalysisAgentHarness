# 04 – Architecture

**As built, release 0.11.0.** The first proposal (SSO, Redis, object storage, Kubernetes, separate
workers) was dropped on 18 Dec 2026; why is in [14](14-roadmap.md#build-stack).

## Words

| Word | Meaning |
|------|---------|
| **Investigation** | One look into a bug: a ticket (or only files), its inputs, a conversation with the agent, and its reports |
| **Turn** | One run of the agent in it, from a message to the reply. Older docs say *run*, and *session* for the investigation |
| **Report version** | v1, v2, …; a turn that changes the findings makes the next one |
| **RCA, FTA** | Root cause analysis; fault tree analysis. Until 0.36 two methods to choose from, since 0.37 one flow ([16](16-analysis-types.md)) |
| **The one flow, stage** | How every investigation runs: up to five stages, which LUMINA picks from what there is ([16](16-analysis-types.md#the-five-stages)) |
| **Agent setup** | A project's `AGENTS.md`, skills, sub-agents, docs and scripts, in versions |
| **Code graph** | What [Graphify](08-graphify.md) makes of the source code: functions, calls, and the log statements in them |
| **Copy of the source code** | LUMINA's own copy of a project's source code, one for each version of the code graph, when an admin turned it on ([21](21-source-code.md)) |
| **LUMINA Admin, Project Admin, Graph Manager** | The three roles of people who look after something. Any number of people can have each; they sign in with an ID and a password of their own, or with their company account when company sign-in is on ([07](07-lumina-admin.md#permissions)) |
| **Project access, User** | With its switch on, people open only the projects they were given access to. **User** is the role of someone who may open a project and has no other role in it ([13](13-security-and-operations.md#project-access)) |
| **LLM endpoint** | An address where LUMINA calls models, with its key: the company's LLM proxy or another gateway. There can be several, and each model belongs to one ([09](09-analysis-engine.md#llm-endpoints)) |
| **Central folder** | `LUMINA_HOME`, where all data is |

## Overview

LUMINA is **one Python process on one server**, with PostgreSQL and a folder of files.

```
   Browser (LUMINA UI + LUMINA Admin)          AI assistants (Claude Code, IDE agents)
                 │ HTTPS                                  │ HTTPS, MCP (Streamable HTTP)
                 └───────────────────┬────────────────────┘
                                     ▼
                      reverse proxy (nginx): HTTPS, port 443
                                     │ HTTP, 127.0.0.1:8000
┌────────────────────────────────────▼─────────────────────────────────────────────┐
│ lumina serve  (systemd, user lumina)                                             │
│                                                                                  │
│  web app (static files)   REST + server-sent events /api/v1      MCP /mcp        │
│                                     │                               │            │
│                            services (all rules) ◄───────────────────┘            │
│                                     │                                            │
│  job threads (3): downloads, archives, inputs, graph checks                      │
│  agent threads (6): one turn each, Deep Agents on LangGraph                      │
└──────┬──────────────┬──────────────────┬──────────────────┬──────────────────────┘
       ▼              ▼                  ▼                  ▼
  PostgreSQL 16   /srv/lumina        LLM endpoints      Jira / RTC      Podman, one container
  (tables,        (files, indexes,   (Azure, OpenAI or  (REST / OSLC)   per Python script,
   both queues)    config, logs)      Anthropic style)                  no network (optional)
```

The database can live in the central folder too (`/srv/lumina/postgres`).

## Parts

| Part | Code | What it does |
|------|------|--------------|
| **Web app** | `frontend/` | React, TypeScript, Vite. Built into the Python package, served by LUMINA. LUMINA Admin is part of it |
| **REST API** | `backend/lumina/api/` | Thin routes over the services. The live trace is server-sent events. List of routes: [12](12-api.md) |
| **MCP server** | `backend/lumina/mcp/` | The official Python SDK in the same process, over the same services. See [11](11-mcp-server.md) |
| **Services** | `backend/lumina/services/` | The rules: projects, tickets, uploads, investigations, deleting |
| **Jobs** | `backend/lumina/jobs.py` | A table in PostgreSQL and a few threads. Jobs survive a restart and run at most three times |
| **Trackers** | `backend/lumina/trackers/` | Jira, RTC and a demo one behind one interface. See [06](06-ticket-sources.md) |
| **Agent** | `backend/lumina/harness/` | The queue of turns, prompt, tools, trace, sizes, compaction, sandbox. See [09](09-analysis-engine.md) |
| **Reports** | `backend/lumina/reports/`, `fta/` | Sections, checks, HTML in LUMINA's own layout or your template, fault tree. See [10](10-reports-and-sharing.md), [19](19-report-template.md) and [16](16-analysis-types.md) |
| **Code graphs** | `backend/lumina/graphs/` | Reads `graph.json` as a stream, checks it, builds one SQLite index per version. See [08](08-graphify.md) |
| **New graphs by themselves** | `services/graph_updates.py`, `graphs/arrivals.py` | Looks into a folder per project, takes a finished graph, and lets it go live when every check passes. Switched off at first. See [08](08-graphify.md#new-graphs-by-themselves) |
| **Health** | `services/health.py`, `health_numbers.py`, `work_times.py`, `meter.py`, `load.py` | One thread looks at every part each 5 minutes; requests are counted in memory and written down about once a minute. See [07](07-lumina-admin.md#health) |
| **Agent setup** | `backend/lumina/agentsetup/` | Versions of `AGENTS.md`, skills, sub-agents and scripts, global and per project. See [07](07-lumina-admin.md) |

## What is stored where

| Where | What |
|-------|------|
| **PostgreSQL** | Everything with a row: projects, models, tickets, investigations, turns, trace, reports, costs, settings, audit log, and both queues ([05](05-data-model.md)) |
| `config/` | `lumina.env`, and `secret.key`, which encrypts the LLM key and tracker secrets in the database |
| `data/files/` | Attachments and uploads, each once by SHA-256, with the list of what is inside |
| `data/investigations/<id>/` | The agent's workspace: `inputs/`, `notes/`, `history/`, `out/`, the log index, its conversation in `.lumina/checkpoints.sqlite`, and from releases 0.19 to 0.30 the log lines found for questions about the code in `.lumina/code-lines/` |
| `data/graphs/<project>/<version>/` | `graph.json.gz`, `graph.sqlite`, `graph.md`, and `source-<id>.sqlite` with the source code, if the project has it ([21](21-source-code.md)) |
| `data/documents/<id>/` | A document that the [skill builder](20-skill-builder.md) reads, such as a SWAD: the original, its text, its pictures |
| `new-graphs/<KEY>/` | Only when it is switched on: where the job that builds a project's graph puts the new one. LUMINA moves it to `data/graphs/` ([08](08-graphify.md#new-graphs-by-themselves)) |
| `backups/`, `logs/` | A dump before each change of the schema; LUMINA's own log |

Code is never in the central folder, and data never in a release folder. See
[Releases and the central folder](14-roadmap.md#releases-and-the-central-folder).

## An investigation from start to report

1. **Intake.** The ticket is fetched and saved. Attachments are downloaded by jobs, which also look inside
   archives. LUMINA suggests which files are logs. The page says if the ticket was investigated before.
2. **Start.** A row in `investigations`, status `preparing`. It keeps the code graph that is live now, or the one that the person chose ([08](08-graphify.md#several-versions-at-the-same-time)).
3. **Prepare** (job): the picked files are unpacked or linked into `inputs/`, the ticket text becomes
   `inputs/ticket.md`, and the first turn is queued: status `queued`.
   Steps 2 to 4, until the agent's first call, are the *start*. Each of its steps is written to
   `investigations.start_progress` as it begins, and about once a second while it runs (`services/starting.py`). The
   start screen reads it, and the same writes tell the worker that someone pressed *Cancel*.
4. **Turn** (agent thread): the log index is built, then the agent works: status `running`. Every message,
   model call and tool call is a row in `events`, which the page and MCP read. The agent's setup is taken
   fresh at each turn, so a new version applies from the next turn.
5. **Question.** When the agent asks something, the turn waits without holding a thread: status `waiting`.
6. **Report.** `submit_report` checks the draft: every cited line and tool result exists, labels, no scores.
   Then it is saved as v1, with a copy of the evidence, and rendered to one HTML file: status `completed`.
7. **Go on.** A chat message or a review of the report is the next turn, and may make v2. Files can come with a message or an
   answer: that turn puts them into `inputs/` first, and indexes only them ([06](06-ticket-sources.md#adding-files-later)).

`failed` and `cancelled` are the other two ends; both can be continued. A restart in the middle continues
from the last saved step.

## Stack

| Concern | Choice |
|---------|--------|
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Alembic |
| Agent | `deepagents` 0.7.53 (pinned), LangGraph, LangChain |
| Database | PostgreSQL 16. SQLite files for log indexes, graph indexes and the agent's conversation |
| Frontend | React 19, TypeScript, Vite |
| MCP | Official Python SDK 2.4, Streamable HTTP |
| Sandbox | Podman, one container per script (off until the LUMINA Admin turns it on) |
| Deployment | A zip with code and all packages, `install.sh`, systemd ([17](17-setup-guide.md), [INSTALL.md](../deploy/release/INSTALL.md)) |

## Decisions behind it

| # | Decision | Reason |
|---|----------|--------|
| AD-1 | The services are the only place with rules. REST and MCP call them. | The same behaviour everywhere |
| AD-2 | An investigation keeps its graph version; each turn records its agent setup version. | Reports can be explained later |
| AD-3 | Agent turns run in threads of the same process, with a queue in PostgreSQL. | One thing to run for one developer. 6 at once is enough (NF-2) |
| AD-4 | The agent has no shell and no internet, and can't change its inputs. | Logs and tickets are untrusted text |
| AD-5 | One index file per graph version, not a copy of the graph per investigation. | Fast look-ups, no load time |
| AD-6 | A report is checked data plus HTML made from it. | The same shape every time, safe to share, readable by MCP |

## Limits of this design

- **One server, one process.** Running two at once isn't supported; a second *release* is refused at start.
- **The agent's threads share the process with the web app.** A very big log being indexed makes the pages
  slower.
- **No login unless [company sign-in](13-security-and-operations.md#company-sign-in-sso) is on.** It is off at first, and
  whoever reaches the address can read everything. With it on, everyone who signs in can, until
  [project access](13-security-and-operations.md#project-access) is switched on too.
