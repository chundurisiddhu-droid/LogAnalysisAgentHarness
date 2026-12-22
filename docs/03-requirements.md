# 03 – Requirements

Priority: **M** must (first release) · **S** should · **C** could (later).

## Functional requirements

### Projects & access

| ID | Requirement | Pri |
|----|-------------|-----|
| FR-1 | Users sign in with company SSO. | M |
| FR-2 | Users select a project before starting an analysis. | M |
| FR-3 | Users see analyses of all projects they have access to (visibility rules: Q P-2). | M |

### Ticket intake

| ID | Requirement | Pri |
|----|-------------|-----|
| FR-10 | Enter a Jira issue key or RTC work item ID (or paste its URL). | M |
| FR-11 | **Fetch details**: summary, description, status, priority, component, reporter, created/updated dates, attachments list, comments. | M |
| FR-12 | Show attachments with name, size and type. User selects which ones to analyse. Likely logs are pre-selected. | M |
| FR-13 | User decides whether comments are included in the analysis (default: included, Q T-4). | M |
| FR-14 | User can upload local files (single files and archives) in addition to, or instead of, ticket attachments. | M |
| FR-15 | "Local only" analysis without a tracker ticket, with a free-text problem description. | S |
| FR-16 | Optional free-text question / focus for the agent. | M |
| FR-17 | Archives (`zip`, `tar.gz`, `gz`, …) are extracted safely, including nested archives. | M |

### Duplicate check

| ID | Requirement | Pri |
|----|-------------|-----|
| FR-20 | On **Start analysis**, check whether the same project + ticket was analysed before. | M |
| FR-21 | If yes, show a popup listing previous analyses (date, user, status, root cause, verdict) and what changed since (new attachments/comments). | M |
| FR-22 | Options: open existing report, continue the existing analysis (new run), start a new analysis. | M |
| FR-23 | If an analysis of the same ticket is running, offer to follow it instead of starting another. | M |

### Analysis

| ID | Requirement | Pri |
|----|-------------|-----|
| FR-30 | Analyses run in the background. The user can leave and come back. | M |
| FR-31 | Live progress (steps, current activity) in the UI and via MCP. | M |
| FR-32 | The agent uses the project's **active agent config** (AGENTS.md, skills, tools). | M |
| FR-33 | The agent can query the project's **active Graphify graph** to correlate logs with code. | M |
| FR-34 | The agent handles large logs (hundreds of MB) without loading them whole into the model. | M |
| FR-35 | Each run records exactly what it used: inputs, config version, graph version, model, cost. | M |
| FR-36 | Cancel a running analysis. | M |
| FR-37 | Follow-up questions on a finished analysis, answered by the agent using the same workspace. | S |
| FR-38 | Quality check before the report is accepted (every finding has valid evidence). | S |

### Reports & sharing

| ID | Requirement | Pri |
|----|-------------|-----|
| FR-40 | Each successful run produces an HTML report with the sections in [10](10-reports-and-sharing.md). | M |
| FR-41 | Report has a shareable link. Anyone with access can open it (access rule: Q R-3). | M |
| FR-42 | Report can be downloaded as a single self-contained HTML file. | M |
| FR-43 | Download as PDF. | S |
| FR-44 | Download the machine-readable result (JSON). | S |
| FR-45 | Post a summary and the link back to the Jira/RTC ticket as a comment (manual button). | S |

### Collaboration

| ID | Requirement | Pri |
|----|-------------|-----|
| FR-50 | Comment on a report, and on individual findings. | S |
| FR-51 | Verdict on a report: confirmed / partially right / wrong, with reason. | S |
| FR-52 | Search analyses by ticket, text, error, component, person. | M |
| FR-53 | Notifications when my analysis finishes, or someone comments on my analysis. | C |
| FR-54 | "Similar analysed bugs" suggestions. | C |

### LUMINA Admin

| ID | Requirement | Pri |
|----|-------------|-----|
| FR-60 | Create, edit, deactivate and delete projects. | M |
| FR-61 | Per project: tracker connection (Jira/RTC URL, credentials, project key/area). | M |
| FR-62 | Per project: manage `AGENTS.md` files (edit in browser or upload). | M |
| FR-63 | Per project: manage skills (upload a skill folder/zip with `SKILL.md`, enable/disable). | M |
| FR-64 | Per project: enable/disable tools from a tool catalogue, with tool settings. | M |
| FR-65 | Agent config is versioned. Admin can see history and roll back. | M |
| FR-66 | "Test run" of a config draft on a chosen ticket before publishing. | S |
| FR-67 | Assign project admins. | M |
| FR-68 | Audit log of all admin changes. | M |

### Graphify

| ID | Requirement | Pri |
|----|-------------|-----|
| FR-70 | Upload a Graphify output as `.zip`. LUMINA extracts `graph.json` (and `GRAPH_REPORT.md` if present). | M |
| FR-71 | Validate `graph.json` (required fields, size), then index it in the background with progress. | M |
| FR-72 | Keep all graph versions. Exactly one is active per project (and per repo, Q G-4). | M |
| FR-73 | Show a change summary between the new and the active version before activation. | S |
| FR-74 | Activate or roll back a version. Running analyses keep the version they started with. | M |
| FR-75 | Agent tools to search the graph, get nodes, neighbours, paths, and map **runtime log lines to the log statements and functions that printed them** (via `PRINTS_LOG`) and stack frames to nodes. | M |
| FR-77 | Graphs must contain log statements (`PRINTS_LOG`, Graphify `--enable-logging`). Upload shows log-statement counts. A graph without them can't be activated unless a LUMINA Admin overrides. | M |
| FR-76 | Automatic graph updates from CI (API upload) instead of manual zip upload. | C |

### MCP

| ID | Requirement | Pri |
|----|-------------|-----|
| FR-80 | MCP server exposing: list projects, fetch ticket, find analyses, start analysis, status, get report, follow-up, comment. | M |
| FR-81 | MCP uses the same permissions as the UI (acts as the signed-in user). | M |

## Non-functional requirements

| ID | Requirement (proposed targets, Q NF-1…) |
|----|------------------------------------------|
| NFR-1 | **Scale:** up to 1 GB of attachments per analysis. Many analyses can run in parallel (pool size configurable). |
| NFR-2 | **Speed:** ticket fetch < 10 s. Typical analysis < 10 min. Graph lookups < 200 ms. |
| NFR-3 | **Availability:** business-hours SLA first (e.g. 99.5%). Analyses survive a worker restart (resume or clean retry). |
| NFR-4 | **Security:** SSO, role-based access, secrets in a vault, encrypted storage, audit log. See [13](13-security-and-operations.md). |
| NFR-5 | **Data policy:** logs are sent only to approved LLM endpoints. Optional redaction of secrets/PII. |
| NFR-6 | **Traceability:** every report states the inputs, agent config version, graph version and model used. |
| NFR-7 | **Cost control:** token and time budget per run and per project, plus usage dashboard. |
| NFR-8 | **Retention:** configurable retention for raw attachments vs. reports (Q S-5). |
| NFR-9 | **Quality:** an evaluation set of solved bugs per project, re-run when the agent config or model changes. |
| NFR-10 | **Usability:** a first-time user can run an analysis without training. |
