# LUMINA

**LUMINA** is a shared bug-investigation platform. An AI agent analyses the
logs and attachments of a **Jira** or **RTC** ticket (or files uploaded
locally), correlates them with the project's **Graphify** knowledge graph, and
produces an **HTML report** you can share with a link.

It is one platform for all users and all projects. An investigation is done once and
everyone can see it, reuse it and build on it, instead of each person running
their own.

- **LUMINA UI**: web app for engineers (fetch a ticket, pick attachments, run, read, share).
- **LUMINA MCP**: the same capabilities as tools for AI assistants (Claude, IDE agents).
- **LUMINA Admin**: setup (LLM endpoints and models, Jira and RTC connections, projects, agent files and skills, Graphify graphs, MCP keys).

> **Status:** release 0.48.1. Everything up to the MCP server (phases 1 to 8) is built: ticket intake, the
> agent, reports, the Graphify code graph, agent setup, one flow with a fault tree, with or without logs, adding files to an investigation, comparing a log with one of a run that worked, running an investigation again with another model and comparing the reports, asking people if the root cause was right, a tag on tickets whose analysis is done, building skills in a chat from the code graph and the SWAD, giving the agent the source code of a project, a Health page for admins (what works, what failed, how long everything takes), guides with pictures for users, Graph Managers and Project Admins, deleting old investigations, and five things that are switched off: company sign-in (SSO), asking for access to a project, taking new code graphs from a folder, several versions of a code graph to choose from, and posting a report's summary to its Jira or RTC ticket. **Next:**
> setting it up on the company server. Not tried for real yet: the company's LLM proxy, Jira, attachments from RTC, a real code
> graph, and the RHEL install itself. Then phase 9 (known bugs to measure with, go-live).

## Start here

| You want to | Read |
|-------------|------|
| **Set LUMINA up**: env file, LLM key, HTTPS, trackers, backups | [Setup guide](docs/17-setup-guide.md). Written so that an AI model can follow it alone; it lists what only a person can give |
| Upgrade or roll back | [INSTALL.md](deploy/release/INSTALL.md) |
| **Add or change a feature** | [Adding a feature](docs/18-adding-a-feature.md): what to consider, rules, what else to touch |
| Find out why something failed | [Finding out what went wrong](docs/13-security-and-operations.md#finding-out-what-went-wrong) |
| Try it on your own computer | [Run it](#run-it), below |

AI coding assistants find the short version in [CLAUDE.md](CLAUDE.md).

## Run it

| Part | Folder | Stack |
|------|--------|-------|
| API, workers, migrations | [`backend/`](backend/) | Python 3.12, FastAPI, SQLAlchemy, Alembic, PostgreSQL 16 |
| Web app (UI + LUMINA Admin) | [`frontend/`](frontend/) | React, TypeScript, Vite |
| Release zip | [`deploy/release/`](deploy/release/) | Built by CI; installed offline with `install.sh`, run by systemd |

**On a server:** each release is a zip with code only; all data lives in one central
folder (`LUMINA_HOME`) that every release uses. Follow the [setup guide](docs/17-setup-guide.md).
Build a zip yourself with `python deploy/release/build.py`, or download it from a CI run's artifacts.

**For development** (needs PostgreSQL 16 with a `lumina` database and user):

```bash
cd backend && python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"
lumina init-home --home ../lumina-home      # central folder + config/lumina.env (edit it)
LUMINA_HOME=../lumina-home lumina serve     # API on :8000, migrates on start
cd frontend && npm install && npm run dev                      # UI on :5173, forwards /api to :8000
```

Make the first LUMINA Admin login with `LUMINA_HOME=../lumina-home lumina set-admin-password` (in `backend/`), then click *Admin login* in the web app and log in with the ID `admin`. Without Jira or RTC, add a
**Demo** connection in LUMINA Admin, *Jira and RTC*, and choose it when you add a project. Without an LLM, add a model with the provider **Demo**: it shows the agent's steps,
questions, notes, cost and report, with no LLM behind it. With the deployment name `demo-slow` it takes 4 seconds for each step, so that there is time to
write to it or to stop it while it works.

Tests: `pytest` in `backend/` (uses `LUMINA_TEST_DATABASE_URL`, default
`postgresql+psycopg://lumina:lumina@localhost:5432/lumina_test`), and `npm test` in `frontend/`.

Settings live in `$LUMINA_HOME/config/lumina.env` (environment variables win); [all of them](docs/17-setup-guide.md#all-settings).
**The LLM keys are not among them:** they are entered in LUMINA Admin, *Models*, *Endpoints*, and stored encrypted.
LUMINA's own log is `$LUMINA_HOME/logs/lumina.log`. `lumina status` shows the release, the central folder and the
database schema.

## Documentation

These describe what is built. The first design (plan, overview, workflows, requirements, docs 00 to 03) was deleted on
22 Dec 2026 because the product had moved on; it is in the git history.

| # | Doc | Covers |
|---|-----|--------|
| 04 | [Architecture](docs/04-architecture.md) | Parts, what is stored where, an investigation from start to report |
| 05 | [Data model](docs/05-data-model.md) | Tables, relationships, statuses |
| 06 | [Ticket sources](docs/06-ticket-sources.md) | Jira, RTC and local uploads |
| 07 | [LUMINA Admin](docs/07-lumina-admin.md) | Its pages, a project's page, skills and instructions, who may do what |
| 08 | [Graphify integration](docs/08-graphify.md) | Graph upload, indexing, versions, agent graph tools |
| 09 | [Agent harness](docs/09-analysis-engine.md) | Sessions, tools, sub-agents, skills, Python sandbox, notes, questions to the user, cost tracking |
| 10 | [Reports & sharing](docs/10-reports-and-sharing.md) | Sections, evidence labels, checks, sharing, review |
| 11 | [MCP server](docs/11-mcp-server.md) | MCP tools for AI assistants |
| 12 | [REST API](docs/12-api.md) | Endpoints behind the UI and MCP |
| 13 | [Security & operations](docs/13-security-and-operations.md) | Who can do what, secrets, freeing the disk, finding errors, running it |
| 14 | [Implementation plan](docs/14-roadmap.md) | Phases 1–9, build stack, what each phase delivers |
| 15 | [**Open questions**](docs/15-open-questions.md) | Everything we need you to confirm |
| 16 | [The one flow](docs/16-analysis-types.md) | How an investigation works: its stages, the fault tree, and the older agents |
| 17 | [**Setup guide**](docs/17-setup-guide.md) | From an empty server to a working LUMINA: every step with its check, and what to do when it fails |
| 18 | [**Adding a feature**](docs/18-adding-a-feature.md) | What a change has to consider, rules that must not break, what else to touch, how to test and release |
| 19 | [Your own report template](docs/19-report-template.md) | Reports that look like your team's: the fields, the rules, how to upload one |
| 20 | [Skill builder](docs/20-skill-builder.md) | The chat that writes a project's skills from the code graph and the SWAD, and how an admin approves them |
| 21 | [Source code for the agent](docs/21-source-code.md) | How a project's source code gets to the agent, how it finds the right place, and what code can show |
| 22 | [The guides](docs/22-guides.md) | The guides inside LUMINA for users, Graph Managers and Project Admins: where they are, how to change a text or a picture |
| — | [Deep Agents features](docs/deep-agents-features.md) | Reference for the agent framework LUMINA is built on (0.7.53) |
| — | [Sample report](docs/samples/sample-report.html) | What a finished LUMINA report looks like |
| — | [Sample report without logs](docs/samples/sample-report-fta.html) | One made from the ticket and the code |
| — | [Sample project config](docs/samples/project-config/) | Example `AGENTS.md` and skill for one project |
