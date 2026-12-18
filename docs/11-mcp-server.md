# 11 – MCP server

Lets AI assistants (Claude Desktop/Code, IDE agents, other MCP clients) use
LUMINA. It calls the same service layer as the UI (AD-1).

- **Transport:** Streamable HTTP at `https://lumina.<company>/mcp`.
- **Auth:** OAuth 2.1 with company SSO (MCP's auth spec), or a personal access token from the LUMINA profile page (Q M-3).
- **Acts as the user:** same permissions and audit as the UI.

## Tools

| Tool | Input | Output |
|------|-------|--------|
| `list_projects` | — | projects the user can use |
| `fetch_ticket` | project, ticket_id (or URL) | summary, description, status, attachments (id, name, size, type, suggested), comment count |
| `list_analysis_types` | project | the types enabled for the project (RCA, FTA, RCA + FTA) and the default |
| `find_analyses` | project, ticket_id | previous analyses: id, date, user, **analysis type**, status, root cause, verdict, link, what changed since |
| `create_upload` | project, filename, size | upload URL + upload id (for local files) |
| `start_analysis` | project, ticket_id, attachment_ids[], upload_ids[], include_comments, question, **analysis_type** (`rca` / `fta` / `rca_fta`; default: the project's), mode (`new` / `continue:<analysis_id>`) | analysis_id, run_id, status |
| `get_run_status` | run_id | status, current step, progress events since last call |
| `cancel_run` | run_id | ok |
| `get_report` | run_id or analysis_id, format (`summary` / `json` / `html_link`) | report content or link |
| `ask_followup` | analysis_id, question | answer (waits or returns a pending id) |
| `add_comment` | analysis_id, text, anchor? | comment id |
| `set_verdict` | analysis_id, value, reason | ok |
| `search_analyses` | text, project?, filters | matching analyses with links |

### Duplicate check over MCP

`start_analysis` with no `mode` on an already-analysed ticket returns
`status: "already_analysed"` with the previous analyses and the three choices.
The tool description tells the assistant to **ask the user**, then call again
with `mode`.

### Long runs

`start_analysis` returns at once. The assistant polls `get_run_status`. Later we
can add MCP progress notifications or the MCP *tasks* feature for background
work.

## Resources and prompts (optional)

- Resource `lumina://reports/{id}`: report JSON, for clients that support resources.
- Prompt `investigate-bug`: a ready-made prompt that runs the whole flow.

## Not in MCP (proposal)

Admin functions (projects, configs, graphs) stay in the UI only (Q M-2).
