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

> **Status:** Planning. Documentation only, no code yet.
> Start with the [plan](docs/00-plan.md), then answer the [open questions](docs/15-open-questions.md).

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
| 14 | [Roadmap](docs/14-roadmap.md) | Phases and milestones |
| 15 | [**Open questions**](docs/15-open-questions.md) | Everything we need you to confirm |
| 16 | [Analysis types](docs/16-analysis-types.md) | RCA, or RCA + FTA: how users pick, how the agent runs each, report templates, admin |
| — | [Deep Agents features](docs/deep-agents-features.md) | Research on the agent framework (v0.7.53) |
| — | [Sample report](docs/samples/sample-report.html) | What a finished LUMINA report looks like |
| — | [Sample project config](docs/samples/project-config/) | Example `AGENTS.md` and skill for one project |
