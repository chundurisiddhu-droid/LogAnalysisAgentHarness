# 00 – Plan

## What we are building (one paragraph)

LUMINA is a web platform plus an MCP server. A user picks a project, enters a
Jira or RTC bug ID, and LUMINA fetches the ticket's summary, description,
attachments and (optionally) comments. The user selects the attachments to
analyse, can add local files, and starts the analysis. If the bug was already
analysed, a popup offers the existing result or a new run. A Deep Agents–based
agent, configured per project in **LUMINA Admin** (agent files, skills, tools),
investigates the logs, correlates them with the project's **Graphify** code
knowledge graph, and writes an **HTML report**: expected vs. actual behaviour,
failure point, log lines involved, root cause. Reports are shared by link,
readable and downloadable by anyone with access, and other users can build on
them.

## How we get there

| Step | Output | Status |
|------|--------|--------|
| 1. Capture the idea | This documentation set | ✅ Draft ready |
| 2. **Answer open questions** | [15-open-questions.md](15-open-questions.md) answered | ✅ All sections and nearly all follow-ups answered. Server questions SV-1 to SV-9, F-16, F-33, F-34 open |
| 3. Update docs with the answers | Docs v1 "agreed" | — |
| 4. Technical spikes (de-risk) | Spike results (see below) | — |
| 5. Build in phases | See [roadmap](14-roadmap.md) | — |

### Spikes before full build (each 1–3 days)

| Spike | Question it answers |
|-------|---------------------|
| S1 Jira fetch | Can our service account read issues and download attachments on our Jira? |
| S2 RTC fetch | Which RTC auth flow and OSLC endpoints work on our server? |
| S3 Graphify index | How big are real `graph.json` files, and how fast are lookups once indexed? |
| S4 Log ↔ graph correlation | Can we reliably map stack frames, logger names and error messages to graph nodes? |
| S5 Agent on a real bug | Does the agent find the right root cause on 3–5 known, solved bugs? |
| S6 Report rendering | Does a self-contained HTML report work offline, and print to PDF properly? |

## Order of work (summary of the roadmap)

1. **Foundation**: login, projects, LUMINA Admin basics.
2. **Ticket intake**: Jira/RTC fetch, attachment selection, local upload, duplicate check.
3. **Analysis engine MVP**: Deep Agent with log tools and per-project agent files.
4. **Reports & sharing**: HTML report, share links, download.
5. **Graphify**: upload zip → extract `graph.json` → index → agent graph tools.
6. **MCP server**.
7. **Collaboration**: comments, verdicts, follow-up questions, re-runs.
8. **Hardening**: security review, scale, monitoring, retention.

Graphify (5) can move earlier if correlation with code is the main value. See question G-1.

## How to read these docs

- Each doc is short and focused. Items marked **(proposal)** are my suggestions and need your OK.
- Requirement IDs (`FR-…`, `NFR-…`) are referenced across docs so we can trace them later.
- Every question raised anywhere is collected in [15-open-questions.md](15-open-questions.md).
