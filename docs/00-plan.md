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
| 5. Build in phases | See the [implementation plan](14-roadmap.md) | 🔨 Phase 1 (foundation) in progress |

### Spikes before full build (each 1–3 days)

| Spike | Question it answers |
|-------|---------------------|
| S1 Jira fetch | Can our service account read issues and download attachments on our Jira? |
| S2 RTC fetch | Which RTC auth flow and OSLC endpoints work on our server? |
| S3 Graphify index | How big are real `graph.json` files, and how fast are lookups once indexed? |
| S4 Log ↔ graph correlation | Can we reliably map stack frames, logger names and error messages to graph nodes? |
| S5 Agent on a real bug | Does the agent find the right root cause on 3–5 known, solved bugs? |
| S6 Report rendering | Does a self-contained HTML report work offline, and print to PDF properly? |

## Order of work (summary of the [implementation plan](14-roadmap.md))

1. **Foundation**: typed name (no login), LUMINA Admin password, projects, models and limits, audit log, UI shell.
2. **Ticket intake**: Jira/RTC fetch, attachment and file picking, local upload, "investigated before" banner.
3. **Agent harness core**: worker and queue, log index and tools, live trace, notes, cost, questions to the user.
4. **Reports and dashboard**: report templates and checks, versions, HTML report, links, dashboard.
5. **Graphify**: upload, checks, versions, graph index and tools, code in reports.
6. **Agent setup in Admin**: agent files, skills, sub-agents, scripts in a sandbox, compaction.
7. **RCA + FTA**: fault tree, sub-agents, combined template.
8. **MCP server**.
9. **Golden set, hardening, go-live**.

## How to read these docs

- Each doc is short and focused. Items marked **(proposal)** are my suggestions and need your OK.
- Requirement IDs (`FR-…`, `NFR-…`) are referenced across docs so we can trace them later.
- Every question raised anywhere is collected in [15-open-questions.md](15-open-questions.md).
