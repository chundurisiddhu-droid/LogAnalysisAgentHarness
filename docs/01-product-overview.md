# 01 – Product overview

## Problem

- Engineers investigate the same bugs again and again: each person downloads
  the attachments, greps the logs and builds their own picture. Results stay on
  their machine.
- Logs show **what** happened, but not **where in the code** or **why**.
  Linking a log line to the component that wrote it takes deep system knowledge.
- Knowledge about each project (log formats, known noisy errors, architecture)
  lives in people's heads.

## Vision

**One shared investigation platform.** Every analysis lives in LUMINA, is
visible to the team, and is improved over time. The agent knows each project
through its admin-managed agent files, skills and code graph.

## Principles

1. **Analyse once, share with everyone.** Avoid duplicate work (duplicate check, shared reports).
2. **Evidence first.** Every claim in a report points to a log line or a graph node.
3. **Per-project knowledge.** Each project has its own agent instructions, skills, tools and graph.
4. **Same power in the UI and through MCP.**
5. **Humans stay in control.** People can review, comment on and confirm or reject results.

## Users and roles (proposal)

| Role | Who | Can |
|------|-----|-----|
| **Viewer** | Anyone with a share link (see Q R-3) | Read and download a report |
| **User** | Any signed-in engineer | Fetch tickets, run analyses, see all analyses in projects they can access, comment, share |
| **Project Admin** | Project lead | Manage one project's agent files, skills, tools, graphs, tracker settings |
| **LUMINA Admin** | Platform owner | Everything: create/delete projects, assign project admins, global settings |

## Main capabilities

| Area | Capability |
|------|-----------|
| Intake | Select project → enter bug ID → fetch summary, description, attachments, comments |
| Intake | Choose attachments, optionally include comments, add local files |
| Intake | Duplicate check: "this bug was already analysed, open it or start new?" |
| Analysis | Deep Agent with project-specific `AGENTS.md`, skills and tools |
| Analysis | Reads logs at scale; correlates log lines with the **Graphify** code graph |
| Output | Self-contained HTML report: expected vs. actual, failure point, log lines, root cause, next steps |
| Sharing | Share link; read online or download |
| Collaboration | Comments, verdict (confirmed / wrong), follow-up questions, re-run with more data |
| Admin | Projects CRUD, agent files, skills, tools, tracker connections, Graphify versions |
| Access | Web UI and MCP server |

## Glossary

| Term | Meaning |
|------|---------|
| **Project** | A product/team area in LUMINA (e.g. *Suzuki*). Owns tracker settings, agent config and graphs. |
| **Ticket** | A Jira issue or RTC work item (or a "local" pseudo-ticket). |
| **Analysis** | One investigation request for a ticket. Can have several **runs**. |
| **Run** | One execution of the agent with a fixed set of inputs, config version and graph version. |
| **Report** | The HTML output of a successful run. |
| **Agent config** | A project's `AGENTS.md` files, skills and enabled tools, versioned. |
| **Graphify** | Tool that turns a codebase/docs into a knowledge graph (`graph.json`). |
| **Graph version** | One uploaded and indexed `graph.json` for a project. One is *active* at a time. |
| **Share link** | URL that opens a report (`/r/<token>`). |
| **MCP** | Model Context Protocol: lets AI assistants call LUMINA as tools. |
