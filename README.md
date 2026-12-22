# LUMINA

**LUMINA** is a shared bug-investigation platform. An AI agent analyses the
logs and attachments of a **Jira** or **RTC** ticket (or files uploaded
locally), correlates them with the project's **Graphify** knowledge graph, and
produces an **HTML report** you can share with a link.

It is one platform for all users and all projects. An analysis is done once and
everyone can see it, reuse it and build on it, instead of each person running
their own.

- **LUMINA UI**: web app for engineers (fetch a ticket, pick attachments, run, read, share).
- **LUMINA MCP**: the same capabilities as tools for AI assistants (Claude, IDE agents).
- **LUMINA Admin**: per-project setup (agent files, skills, tools, tracker connection, Graphify graphs).

> **Status:** Building. Phases 1 (foundation), 2 (ticket intake), 3 (the agent
> harness), 4 (reports and dashboard), 5 (Graphify code graph), 6 (agent setup
> in Admin: AGENTS.md, skills, sub-agents, Python scripts in a sandbox, context
> compaction, test runs) and 7 (RCA + FTA: the fault tree, LUMINA's own
> sub-agents and skills, the combined report, the review of events, Add FTA) and 8
> (MCP server: AI assistants such as Claude Code use LUMINA with a person's key)
> are built, and so is the decision model (a small model that reads big tool results
> before the agent; it only watches until you turn hiding on per project); phase 9
> (golden set, hardening, go-live) is next.
> Without real Jira or RTC details, set a project's tracker to **Demo** in LUMINA
> Admin to try the intake. Without the LLM proxy, add a model with the provider
> **Demo** to see the agent's steps, questions, notes, cost and report, and to send
> a review that makes report v2 (no LLM behind it). The phases are in the
> [implementation plan](docs/14-roadmap.md). Start with the [plan](docs/00-plan.md)
> and the [open questions](docs/15-open-questions.md).

## Run it

| Part | Folder | Stack |
|------|--------|-------|
| API, workers, migrations | [`backend/`](backend/) | Python 3.12, FastAPI, SQLAlchemy, Alembic, PostgreSQL 16 |
| Web app (UI + LUMINA Admin) | [`frontend/`](frontend/) | React, TypeScript, Vite |
| Release zip | [`deploy/release/`](deploy/release/) | Built by CI; installed offline with `install.sh`, run by systemd |

**On a server:** each release is a zip with code only; all data lives in one central
folder (`LUMINA_HOME`) that every release uses. Install, upgrade and rollback steps:
[deploy/release/INSTALL.md](deploy/release/INSTALL.md). Build a zip yourself with
`python deploy/release/build.py`, or download it from a CI run's artifacts.

**For development** (needs PostgreSQL 16 with a `lumina` database and user):

```bash
cd backend && python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"
lumina init-home --home ../lumina-home      # central folder + config/lumina.env (edit it)
LUMINA_HOME=../lumina-home lumina serve     # API on :8000, migrates on start
cd frontend && npm install && npm run dev                      # UI on :5173, forwards /api to :8000
```

Tests: `pytest` in `backend/` (uses `LUMINA_TEST_DATABASE_URL`, default
`postgresql+psycopg://lumina:lumina@localhost:5432/lumina_test`), and `npm test` in `frontend/`.

Settings live in `$LUMINA_HOME/config/lumina.env` (environment variables win):
`LUMINA_DATABASE_URL`, `LUMINA_ADMIN_PASSWORD` (first start only), `LUMINA_MIGRATE_ON_START`,
`LUMINA_LOG_LEVEL`. LUMINA's own log is `$LUMINA_HOME/logs/lumina.log`; how to use it is in
[13](docs/13-security-and-operations.md#finding-out-what-went-wrong).
`lumina status` shows the release, the central folder and the database schema.
To reset a lost admin password on the server: `lumina set-admin-password`.

## Documentation

| # | Doc | Covers |
|---|-----|--------|
| 00 | [Plan](docs/00-plan.md) | How we get from idea to product, and the order of work |
| 01 | [Product overview](docs/01-product-overview.md) | Vision, users, roles, glossary |
| 02 | [User workflows & screens](docs/02-user-workflows.md) | Step-by-step flows with wireframes |
| 03 | [Requirements](docs/03-requirements.md) | Functional and non-functional requirements |
| 04 | [Architecture](docs/04-architecture.md) | Components, deployment, tech stack |
| 05 | [Data model](docs/05-data-model.md) | Entities, relationships, statuses |
| 06 | [Ticket sources](docs/06-ticket-sources.md) | Jira, RTC and local uploads |
| 07 | [LUMINA Admin](docs/07-lumina-admin.md) | Projects, agent files, skills, tools |
| 08 | [Graphify integration](docs/08-graphify.md) | Graph upload, indexing, versions, agent graph tools |
| 09 | [Agent harness](docs/09-analysis-engine.md) | Sessions, tools, sub-agents, skills, Python sandbox, notes, questions to the user, cost tracking |
| 10 | [Reports & sharing](docs/10-reports-and-sharing.md) | HTML report content, share links, download |
| 11 | [MCP server](docs/11-mcp-server.md) | MCP tools for AI assistants |
| 12 | [REST API](docs/12-api.md) | Endpoints behind the UI and MCP |
| 13 | [Security & operations](docs/13-security-and-operations.md) | Auth, permissions, secrets, retention, monitoring |
| 14 | [Implementation plan](docs/14-roadmap.md) | Phases 1–9, build stack, what each phase delivers |
| 15 | [**Open questions**](docs/15-open-questions.md) | Everything we need you to confirm |
| 16 | [Analysis types](docs/16-analysis-types.md) | RCA, or RCA + FTA: how users pick, how the agent runs each, report templates, admin |
| — | [Deep Agents features](docs/deep-agents-features.md) | Research on the agent framework (v0.7.53) |
| — | [Sample report](docs/samples/sample-report.html) | What a finished LUMINA report looks like |
| — | [Sample project config](docs/samples/project-config/) | Example `AGENTS.md` and skill for one project |
