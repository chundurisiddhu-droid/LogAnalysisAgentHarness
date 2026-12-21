# 11 – MCP server

Lets AI assistants (Claude Code, Claude Desktop, IDE agents, other MCP clients) use
LUMINA. It calls the same service layer as the web app (AD-1).

**As built (phase 8, release 0.8.0):** the official MCP Python SDK (`mcp` 2.4),
served by the LUMINA process itself.

- **Address:** `https://<lumina server>/mcp`, Streamable HTTP. Every request stands
  alone (stateless, JSON answers), so restarts and many clients need nothing special.
  Clients of the 2026-07-28 protocol and of the earlier one (with `initialize`) both
  work.
- **Keys (F-28):** one key per person, made and revoked by the LUMINA Admin under
  *MCP keys*. The key (`lmn_…`) is shown once; LUMINA keeps its SHA-256, the first
  characters (to tell keys apart), who made it, and when it was last used. Making and
  revoking a key is in the audit log. The client sends it as
  `Authorization: Bearer lmn_…`. No OAuth and no SSO (M-3): requests without a valid
  key get `401`, and `/.well-known/…` answers `404`.
- **Acts as the person:** everything an assistant does is recorded under the key's
  name, like the name typed in the web app (started by, messages, report views). An
  investigation started over MCP says so on its page (*via MCP*), and so does every
  MCP turn.
- **No questions on MCP turns:** the agent doesn't get `ask_user`; it states its
  assumptions in the report instead (docs/09). If a turn started in the web app is
  waiting for an answer, `get_status` says so and links the page.
- **No admin tools (M-2):** projects, models, trackers, graphs, agent setups and keys
  stay in LUMINA Admin.
- **Other sites:** a request with an `Origin` header from another host is refused
  (DNS rebinding), even with a key.
- **Links:** answers link to the investigation and report pages. They use
  `LUMINA_PUBLIC_URL` when set, else the request's `X-Forwarded-Host`/`-Proto` or
  `Host`.

## Setting up a client

The *MCP keys* page shows the commands with the new key filled in. Claude Code:

```
claude mcp add --transport http lumina https://<lumina server>/mcp \
  --header "Authorization: Bearer lmn_…"
```

Other clients take the same URL and header, for example:

```json
{ "mcpServers": { "lumina": { "type": "http", "url": "https://<lumina server>/mcp",
  "headers": { "Authorization": "Bearer lmn_…" } } } }
```

Behind a reverse proxy, pass `/mcp` through without buffering, keep the
`Authorization` header, and allow request bodies as big as the largest upload.

## Tools

| Tool | Input | Output |
|------|-------|--------|
| `list_projects` | — | the projects (key, tracker, agents, default agent and model, code graph, locked), the models, and who you are |
| `fetch_ticket` | project, ticket (key or link), refresh | summary, description, status, comments, attachments (with LUMINA's suggestion), earlier investigations of the ticket |
| `list_files` | project, ticket, attachments (ids or names; default the suggested ones), uploads, filter, wait_seconds | downloads what is missing, then every file inside the attachments and uploads, archives opened, each with a `pick`, size, suggested, why |
| `upload_text` | project, filename, text (up to 2 MB) | upload id |
| `create_upload` | project, filename, size | upload id and the two `curl` commands that send the file (any size, resumable) |
| `start_investigation` | project, ticket, description, attachments, uploads, files (picks; default the suggested files), comments (`none`, `all` or ids), request, agent (`rca` / `rca_fta`), model, mode (`ask` / `new`), wait_seconds | `started` with the id and link, or `already_investigated` with the earlier ones, or `files_not_ready` |
| `get_status` | investigation id, after, wait_seconds (up to 60) | status, turns (with who and via), the agent's messages, plan, reports, compactions and errors since `after`, the last reply when done, the next call to make |
| `get_report` | investigation id, version (0 = latest), full | root cause and label, summary, next steps, open questions, the items a review can relabel, the fault tree's size and JSON link, the report link; `full` adds the whole content |
| `send_message` | investigation id, text, model | the new turn; the agent works on it and updates the report |
| `review_report` | investigation id, version, changes (`item`, `label`, `why`; for fault-tree events also `disposition`, `notes`), comment | the new turn; the agent checks the review against the evidence and writes the next version |
| `cancel_investigation` | investigation id | turns cancelled (only the person who started it) |
| `add_fta` | investigation id | the new turn; RCA becomes RCA + FTA (one way) |
| `search_investigations` | text, project, status, label, started_by, days, limit | matching investigations with links |

Prompt `investigate(project, ticket)`: the whole flow for one ticket.

### Duplicate check over MCP

`start_investigation` on a ticket that was investigated before returns
`already_investigated` with those investigations, unless `mode` is `new`. The
server's instructions tell the assistant to **ask the person**: start a new one, or
continue one with `send_message`.

### Long runs

`start_investigation` returns at once. The assistant follows the run with
`get_status(…, after, wait_seconds)`: it waits up to 60 s for something new, then
returns what happened since `after` and the number to pass next time. MCP
progress notifications or the MCP *tasks* feature can come later.

### Files

Ticket attachments are downloaded and opened by LUMINA's background jobs, as in the
web app; `list_files` and `start_investigation` wait for them (up to `wait_seconds`)
and say when to call again. Files inside archives are picked by their path
(`ticket/<attachment>/<path inside>`, `uploads/<file>/…`), the same paths the agent
sees under `/inputs/`. Without `files`, LUMINA uses the files it suggests, like the
ticks the web app sets.

## Not in MCP

Admin functions (projects, configs, graphs, keys) stay in the web app (M-2).
Answering a question the agent asked in a web app turn stays in the web app.
