# LUMINA

A shared bug-investigation platform. An agent reads the logs of a Jira or RTC ticket, matches them with
the project's code graph (and its source code, when an admin turned that on), and writes one HTML report (the cause and a fault tree) that people share. Web app, REST
API and MCP server in one Python process, with PostgreSQL and files on disk. Release: see
`backend/lumina/__init__.py`. Phases 1 to 8 are built; phase 9 (known bugs to measure with, go-live) is
next.

## What are you here for?

| Job | Read |
|-----|------|
| **Set LUMINA up on a server:** env file, LLM key, hosting | `docs/17-setup-guide.md`, from top to bottom |
| Upgrade or roll back a running one | `deploy/release/INSTALL.md` |
| **Add or change a feature** | `docs/18-adding-a-feature.md` first, then the doc of that part |
| Prepare an HTML template for the reports | `docs/19-report-template.md` |
| Change the skill builder, or what reads Word and PDF files | `docs/20-skill-builder.md` |
| Change the source code for the agent: the copies, `code_read`, `code_search`, implementation gaps | `docs/21-source-code.md` |
| Change a text or a picture of the guides for users, Graph Managers and Project Admins | `docs/22-guides.md` |
| Find out why something failed | `docs/13-security-and-operations.md`, "Finding out what went wrong" |
| Know why something is the way it is | `docs/15-open-questions.md` (Siddhu's answers), `docs/14-roadmap.md` (what was built) |

The docs describe release 0.47.0. 06, 08 and 09 began as designs and say where the build differs. When a doc and
the code differ, the code is right: fix the doc. Words used everywhere are explained in `docs/04-architecture.md`.

## Rules

- **This repository is public.** Never commit company logs, tickets, code graphs, hostnames, names, keys or
  internal documents, also not in tests, commit messages or pull requests.
- **Never print a secret**, and never put one in a command line, a log or the audit log. The LLM key and
  tracker secrets are entered in LUMINA Admin (stored encrypted), not in the env file.
- **No confidence scores or percentages** for findings: only Confirmed, Hypothesis, Ruled out (and No data
  and Open in fault trees). A missing log line never rules something out.
- **One flow** (28 Dec 2026): nobody picks a method. LUMINA's code picks the stages from the inputs (`docs/16-analysis-types.md`).
- **The agent gets no shell and no internet.** Python only in the sandbox container.
- **No cost, time or sub-agent limits**, nothing deleted automatically: Siddhu's decisions.
- **Company sign-in (SSO) is built and switched off**; people type a name, and only LUMINA Admins, Project Admins and
  Graph Managers sign in, each with their own ID and password. A feature must work both ways: read
  `docs/18-adding-a-feature.md`, "Who is calling".
- **Project access is built and switched off too**, with a switch of its own for some days after SSO. While it is on, people open only the
  projects they were given access to. So whatever shows something of a project asks `people.check_open` or `people.opens` first.
- **Migrations only add.** Reports and investigations of every earlier release must still open.
- All data under `LUMINA_HOME`, none in the release folder. No new service, no Redis.
- Business rules live in `backend/lumina/services/`; routes and MCP tools only call them.
- In the web app, say "investigation". Desktop only.
- A change that people see also changes the guides (`frontend/src/guides/*.md`, `docs/22-guides.md`).
- Ask Siddhu before going against an answer in `docs/15-open-questions.md`.

## Commands

```bash
cd backend && pip install -e ".[dev]"            # Python 3.12
ruff check . && ruff format --check . && pytest   # needs PostgreSQL 16, database lumina_test
alembic check                                     # with LUMINA_DATABASE_URL: migrations match the models

cd frontend && npm ci                             # Node 22
npm run typecheck && npm test && npm run build

python deploy/release/build.py                    # dist/lumina-<version>-linux-x86_64.zip
```

Run it for development: `README.md`, "Run it". Without Jira or an LLM, use a *Demo* connection (LUMINA Admin, *Jira and RTC*) and a
model with the provider *Demo*.

## Working here

- Branch from `main`, open a pull request into `main`, let a person merge. CI runs the tests and builds
  and installs the release zip.
- Raise the version in four files (`docs/18-adding-a-feature.md`, "Versions to raise") when code changes.
- Say in the pull request what was not tried for real. No one has yet used a real model through the
  company's proxy, real Jira, a real code graph, or Podman on RHEL. From a real RTC, tickets were read, but no
  attachment downloaded yet.
