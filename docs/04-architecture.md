# 04 – Architecture

## Overview

```
        Browser (LUMINA UI + Admin)          AI assistants (Claude, IDE agents)
                    │ HTTPS                               │ MCP (Streamable HTTP)
                    ▼                                     ▼
        ┌──────────────────────┐              ┌──────────────────────┐
        │  Web frontend (SPA)   │              │  MCP server           │
        └──────────┬───────────┘              └──────────┬───────────┘
                   │ REST + SSE                          │ (calls same services)
                   ▼                                     ▼
        ┌────────────────────────────────────────────────────────────┐
        │                    LUMINA API (backend)                      │
        │  auth · projects · tickets · analyses · reports · sharing   │
        │  admin (agent config, skills, tools, graphs) · audit        │
        └───┬───────────┬──────────────┬───────────────┬─────────────┘
            │           │              │               │
            ▼           ▼              ▼               ▼
     ┌──────────┐ ┌──────────┐  ┌─────────────┐ ┌──────────────────┐
     │PostgreSQL│ │ Object   │  │ Job queue    │ │ Tracker adapters │──▶ Jira / RTC
     │ (+ graph │ │ storage  │  │ (Redis)      │ └──────────────────┘
     │  index)  │ │ (S3/MinIO)│  └──────┬──────┘
     └────▲─────┘ └────▲─────┘         │
          │            │               ▼
          │            │   ┌────────────────────────────────────┐
          │            └───│ Analysis workers (N)                │──▶ LLM endpoint
          └────────────────│  Deep Agent per run                 │
                           │  workspace: attachments, extracted, │
                           │  index, notes                       │
                           └────────────────────────────────────┘
                           ┌────────────────────────────────────┐
                           │ Graph indexer worker               │
                           │  zip → graph.json → validate →     │
                           │  index tables → change summary     │
                           └────────────────────────────────────┘
```

## Components

| Component | Responsibility |
|-----------|----------------|
| **Web frontend** | User flows (intake, popup, progress, report viewer, search) and LUMINA Admin screens. |
| **LUMINA API** | Single source of business logic. REST for the UI, Server-Sent Events for live progress. Enforces permissions. |
| **MCP server** | Thin layer over the API's service functions. Exposes tools for assistants. Same auth model. |
| **Tracker adapters** | Jira and RTC clients behind one interface: fetch ticket, list/download attachments, post comment. See [06](06-ticket-sources.md). |
| **Job queue** | Holds analysis runs and graph-index jobs. Gives retries, priorities and a concurrency limit. |
| **Analysis workers** | Run the Deep Agent for one run in an isolated workspace. Stream progress events. Write results. See [09](09-analysis-engine.md). |
| **Graph indexer** | Processes Graphify uploads into queryable index tables. See [08](08-graphify.md). |
| **Report renderer** | Turns the agent's structured result into self-contained HTML (+ PDF). See [10](10-reports-and-sharing.md). |
| **PostgreSQL** | Projects, configs, tickets, analyses, runs, reports metadata, comments, audit, graph index. |
| **Object storage** | Attachments, extracted files, graph zips, skills bundles, report files. |

## Run lifecycle

1. **Intake**: API fetches the ticket through the adapter and caches a ticket snapshot.
2. **Start**: API runs the duplicate check. After the user decides, it creates an `Analysis` (or reuses one) and a `Run` with status `queued`.
3. **Prepare** (worker): downloads selected attachments and local uploads into the run workspace, extracts archives, builds a log index (files, time ranges, error groups).
4. **Investigate** (worker): builds the Deep Agent from the project's agent config **version** and graph **version** pinned on the run, then runs it. Progress events go to the UI via the API.
5. **Validate**: structured result is checked (schema, citations exist, quality rubric).
6. **Render**: HTML report written to object storage. Run becomes `completed`.
7. **Share**: share link available. Optionally post a summary to the ticket.

Run statuses: `queued → preparing → running → validating → rendering → completed`
(or `failed`, `cancelled`, `needs_input`).

## Technology (proposal)

> **Superseded (18 Dec 2026)** by the build stack in the
> [implementation plan](14-roadmap.md#build-stack): no SSO (typed name, admin
> password), no Redis (a Postgres job table), no MinIO (files on disk), Podman
> instead of Kubernetes. The table below is kept for the history of the decision.

| Concern | Proposal | Alternatives |
|---------|----------|--------------|
| Backend | Python 3.12, **FastAPI** | Django |
| Agent | **deepagents 0.7.x** (pinned), LangGraph | — |
| Workers / queue | **Celery or arq + Redis** | LangGraph Agent Server, Temporal |
| Database | **PostgreSQL 16** (+ `pg_trgm`, full-text, later `pgvector`) | — |
| Object storage | S3-compatible (**MinIO** on-prem / S3) | Shared filesystem |
| Frontend | **React + TypeScript** (Vite or Next.js) | Angular / Vue |
| MCP | Official **MCP Python SDK**, Streamable HTTP transport | — |
| Auth | **OIDC SSO** (Azure AD / Okta / Keycloak) | LDAP |
| PDF | Headless Chromium (Playwright) printing the HTML | WeasyPrint |
| Deployment | Docker images on **Kubernetes** (or Docker Compose for pilot) | VMs |
| Observability | OpenTelemetry, Prometheus/Grafana, LangSmith (optional) | — |

Hosting, SSO provider and LLM provider must come from you (Q D-1, D-2, M-1).

## Key design decisions (proposal)

| # | Decision | Reason |
|---|----------|--------|
| AD-1 | API is the only place with business logic. UI and MCP are clients. | Same behaviour and permissions everywhere. |
| AD-2 | Runs **pin** config version and graph version. | Reports stay reproducible and explainable after admins change things. |
| AD-3 | Agent runs in workers, never in the API process. | Long runs, isolation, scaling. |
| AD-4 | Agent only touches its run workspace (read-only logs) and LUMINA tools. No shell, no internet. | Safety: logs and tickets are untrusted input. |
| AD-5 | Graph index in PostgreSQL, not loaded from JSON per run. | Fast lookups, shared across runs, no per-run load cost. |
| AD-6 | Report = structured JSON result + HTML rendered from a template. | Consistent reports, JSON reusable for search/MCP, HTML safe to share. |
