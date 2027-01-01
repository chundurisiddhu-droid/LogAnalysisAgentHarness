# 11 – MCP server

Lets AI assistants (Claude Code, Copilot in VS Code, other MCP clients) use
LUMINA. It calls the same service layer as the web app (AD-1).

**For the people who use it** there is a guide in the web app: *MCP guide* in the header, or
`https://<lumina server>/guide/mcp`. This page is the technical side.

**As built (phase 8, release 0.8.0):** the official MCP Python SDK (`mcp` 2.4),
served by the LUMINA process itself.

- **Address:** `https://<lumina server>/mcp`, Streamable HTTP. Every request stands
  alone (stateless, JSON answers), so restarts and many clients need nothing special.
  Clients of the 2026-07-28 protocol and of the earlier one (with `initialize`) both
  work.
- **Keys while people type their name (F-28):** one key per person, made and revoked by the LUMINA Admin under
  *MCP keys*. The key (`lmn_…`) is shown once; LUMINA keeps its SHA-256, the first
  characters (to tell keys apart), who made it, and when it was last used. Making and
  revoking a key is in the audit log. The client sends it as
  `Authorization: Bearer lmn_…`. No OAuth and no SSO (M-3): requests without a valid
  key get `401`, and `/.well-known/…` answers `404`.
- **Keys with [company sign-in](13-security-and-operations.md#company-sign-in-sso) on (F-59):** people make their own on the page
  *MCP guide*, without asking anyone, and nobody else sees the key. They can have several, for example one for each computer, see when each was last used, and
  remove them. While the page is open it says when the assistant used the new key for the first time. LUMINA Admin, *MCP keys*, lists all keys, can revoke each one, and has
  the setting *Only LUMINA Admins*: then an admin makes each key again, for someone who signed in once; the keys that people have go on working, and people can still remove theirs.
- **A key belongs to a person** then. LUMINA doesn't hear when someone leaves the company, so a key stops when its person hasn't signed in to the
  web app for **90 days**, and works again after they do. It also stops while they are blocked. A key made
  earlier for a typed name belongs to whoever gets that name on the page
  [*People*](07-lumina-admin.md#people); without anyone it goes on for 90 days after the switch. The `401` says which of
  these it is. *MCP keys* shows it too (*Asleep*, *Person blocked*).
- **With [project access](13-security-and-operations.md#project-access) on,** a key opens the projects that its person can open. `list_projects` and the searches leave the
  others out; a tool that is asked for one says that the person has no access, with the link to ask for it. After the yes the same key works, without any change
  in the assistant. `list_projects` says in `note` when the person has no project yet, waits for an answer, or could ask for others. A key that belongs only to a typed name opens nothing.
- **Acts as the person:** everything an assistant does is recorded under the key's
  name, like the name typed in the web app, or the person's (started by, messages, report views). An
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

The *MCP keys* page shows the commands with the new key filled in, and the MCP guide has them with a
placeholder; both come from `frontend/src/mcpClients.ts`. Claude Code:

```
claude mcp add --transport http lumina https://<lumina server>/mcp \
  --scope user --header "Authorization: Bearer lmn_…"
```

Without `--scope user`, Claude Code knows LUMINA only in the folder where the command ran.

Other clients take the same URL and header, for example:

```json
{ "mcpServers": { "lumina": { "type": "http", "url": "https://<lumina server>/mcp",
  "headers": { "Authorization": "Bearer lmn_…" } } } }
```

VS Code reads `servers` instead of `mcpServers` and can ask for the key (`inputs`), so that it isn't in
the file.

**Claude Desktop's chat and claude.ai** don't reach a LUMINA inside the company network: they connect
to custom connectors [from Anthropic's servers](https://support.claude.com/en/articles/11175166-getting-started-with-custom-connectors),
not from the person's computer. Such a connector also uses one key for everyone in a team.

| Client | Tried |
|--------|-------|
| Official MCP Python client | the tools, on a running LUMINA |
| Claude Code 2.1.358 | connects, also with a key that its person made on the page *MCP guide*; finds the tools and the prompt (`/mcp__lumina__investigate`), says what is wrong with a bad key; on one computer, over `http://`, no tool called by a real model |
| VS Code, Cursor | not tried, written from their documentation (Dec 2026) |

Behind a reverse proxy, pass `/mcp` through without buffering, keep the
`Authorization` header, and allow request bodies as big as the largest upload.

## Tools

There are 15. Two rules for changing them, both checked by `tests/test_mcp.py`:

- **The server's instructions and every description stay below 2,000 characters.** Claude Code is reported to cut each of them at 2 KB
  ([issue](https://github.com/nexu-io/open-design/issues/7098), Dec 2026; not found in its documentation), and the end is lost without a word. What matters most stands first.
- **Every tool has a title and hints**: whether it only reads, and whether it can destroy something (only `cancel_investigation`). Assistants use them to decide when to ask the person.

| Tool | Input | Output |
|------|-------|--------|
| `list_projects` | — | the projects (key, tracker, default model, code graph, locked; `software_versions` where people can [choose the software version](#the-software-version)), the models, who you are, and `note` when there is something to say about access |
| `fetch_ticket` | project, ticket (key or link), refresh | summary, description, status, comments, attachments (with LUMINA's suggestion; a [split zip](06-ticket-sources.md#split-zips) is one, with its parts in `split_into`), earlier investigations of the ticket; `software_versions` that the ticket names, while people can choose one |
| `list_files` | project, ticket, attachments (ids or names; default the suggested ones), uploads, filter, wait_seconds | downloads what is missing, then every file inside the attachments and uploads, archives opened, each with a `pick`, size, suggested, why |
| `upload_text` | project, filename, text (up to 2 MB) | upload id |
| `create_upload` | project, filename, size, parts (only for a [split zip](06-ticket-sources.md#split-zips): the size of each part by its name) | upload id and the two `curl` commands that send the file, or one for each part and the last one (any size, resumable, and without reading all of it into memory first), for Linux and macOS in `commands` and for Windows in `on_windows`. The assistant puts in the path. With company sign-in on, they carry a key that works for 24 hours and only for this upload |
| `start_investigation` | project, ticket, description, attachments, uploads, files (picks; default the suggested files), good_runs, comments (`none`, `all` or ids), request, software_version (only in a project with [`software_versions`](#the-software-version)), model, mode (`ask` / `new`), wait_seconds. Without files: `attachments=[]` | `started` with the id, the link and the `stages` that LUMINA picked, with the reason for one that is left out, and `ask_the_person` when LUMINA wants to know [if an earlier root cause was right](#was-the-root-cause-right); or `already_investigated` with the earlier ones, or `files_not_ready` |
| `get_status` | investigation id, after, wait_seconds (up to 60) | status, turns (with who and via), the agent's messages, plan, reports, compactions and errors since `after`, the last reply when done, the next call to make |
| `get_report` | investigation id, version (0 = latest), full | root cause and label, summary, next steps, what is missing (`gaps`), the items a review can relabel, the fault tree's size and JSON link, the report link; `full` adds the whole content |
| `send_message` | investigation id, text, uploads, attachments, files (picks; default the suggested files), good_runs, gap, model, now, wait_seconds | the new turn; the agent works on it and updates the report. With files: which ones were added, or `files_not_ready` ([below](#adding-files-to-an-investigation)). With `now` the working agent reads it after its current step ([below](#redirecting-the-working-agent)) |
| `stop_and_report` | investigation id | `stopping`: the agent stops searching after its current step and writes the report with what it has (only the person who started it) |
| `review_report` | investigation id, version, changes (`item`, `label`, `why`; for fault-tree events also `disposition`, `notes`), comment | the new turn; the agent checks the review against the evidence and writes the next version |
| `cancel_investigation` | investigation id | turns cancelled, without a report (only the person who started it) |
| `rate_root_cause` | investigation id, verdict (`right`, `partly`, `wrong`, `not_known_yet`), comment, version (default the newest) | what was saved, and for which report version |
| `search_investigations` | text, project, status, label, mine, started_by, days, limit | matching investigations with links. `mine=true`: those that the key's person started, also under a typed name that is theirs |
| `get_investigation` | investigation (id, LUMINA link, ticket key or ticket link), project, include (parts), version (0 = latest), page | the details of an investigation LUMINA already did, see [Past investigations](#past-investigations) |

Prompt `investigate(project, ticket)`: the whole flow for one ticket.

### Duplicate check over MCP

`start_investigation` on a ticket that was investigated before returns
`already_investigated` with those investigations, unless `mode` is `new`. The
server's instructions tell the assistant to **ask the person**: start a new one, or
continue one with `send_message`. `get_investigation` shows what an earlier one found.

### Past investigations

*Added in release 0.9.2 (Siddhu, 22 Dec 2026).* `get_investigation` reads what LUMINA
already found. It starts nothing and changes nothing, and works for finished, failed
and cancelled investigations, also in a locked project.

It takes an investigation's id or link, or just the ticket (`SUZ-4821` or its link).
A ticket with several investigations gives the newest one that has a report, and
lists the others in `other_investigations`. If two projects have the same ticket key,
it asks for `project`.

The first page always has the overview: ticket, title, status, who started it and
when, the bug description and the extra request, every report version with its root
cause, and `available`, which counts what there is of each part. The parts:

| Part | What it has | By default |
|------|-------------|------------|
| `report` | every section of the report, in the template's order | yes |
| `evidence` | the log lines, tool results, code nodes and engineers' statements the report cites, each with what cites it; the root cause's come first | yes |
| `fault_tree` | Every event with its label, reasoning and references, the minimal cut sets, the suspect path, the reviewer's points | if there is one |
| `files` | the input files, with size, where each came from, and which one is a good run | yes |
| `conversation` | the chat, questions with their answers, report versions, and turns that failed or were cancelled | only if there is no report |
| `steps` | every tool call of the agent and its sub-agents: tool, arguments, start of the result | no |
| `notes` | the agent's own notes | no |

- **Size:** long parts come in pages of about 16,000 characters (the report's
  sections 30,000); `next` says how to get the rest. Once an answer has about 60,000
  characters, the remaining parts are named in `not_shown` for a call of their own.
- **When the files are gone:** all of this comes from the database, except the notes.
  The report keeps a copy of the lines it cites, so the evidence stays readable after
  an investigation's log files are deleted. Then `files_deleted_at` and
  `files_deleted_by` are set, `can_continue` is false, and `next` suggests a new
  investigation instead of a message. If the notes are gone, the tool says so.
- **Who sees it:** the same as in the web app, where everyone sees every
  investigation with its full trace. Reading a report this way is recorded as a view
  by the key's person. A deleted project's investigations are readable only if its
  reports were kept (P-4).
- **`get_report` or this?** `get_report` is for the investigation you are following:
  its result in short, and the items a review can relabel. `get_investigation` is for
  looking back: it finds the investigation by ticket and adds the cited lines and the
  work behind the report.

### Several runs of one investigation

*Added in release 0.28.0.* In the web app an investigation can be [run again](09-analysis-engine.md#run-again) with another model. Each run has an id
of its own, and all tools work with it.

- Answers about an investigation have `run` (its number) and `run_used` when there is more than one run: `run_used` is true for the one that the lists
  show. Without them it was run once.
- `get_investigation` with a ticket gives that run, and lists the others in `other_investigations`, with `model`. `search_investigations` finds an investigation
  once, as the run that the lists show.
- `get_status` shows as `run_started` that someone started another run, and as `run_used` that someone chose this one.
- Starting another run, choosing one and the comparison are only in the web app. An assistant can read both reports with `get_investigation`.

### Was the root cause right?

*Added in release 0.44.0.* The question of the web app ([07](07-lumina-admin.md#root-cause-feedback)), for people who work only with an assistant.

- After `start_investigation`, `ask_the_person` names the last investigation of this person that LUMINA would ask about in the web app, by the same rules (`services/feedback.py`): some days after its report, and rarely.
- `rate_root_cause` saves the answer. Its description and the server's instructions say that the assistant **must ask the person and never answer itself**. LUMINA can't check that: an answer that came
  this way has the place `mcp`, so that it can be told apart.
- `not_known_yet` saves no verdict; LUMINA asks again another time, as with the button in the web app. People can also say it unasked, at any time, and change it later.

### Older agents

*Changed in release 0.44.0.* `add_fta` and the choice of an older agent are gone from MCP: `start_investigation` always runs the [one flow](16-analysis-types.md). A script that still sends `agent` goes on working, and it has no
effect. Investigations of the older agents can be read, and messages to them work. Choosing one, where a project allows it, is only in the web app.

### Requests, and no report

*Changed in release 0.39.0.* `request` of `start_investigation`, and the text of `send_message`, are instructions to the agent ([09](09-analysis-engine.md#what-people-ask)):
another way to check, something not to use, no report. The server's instructions tell the assistant to pass on what the person asked for, in their words.

When a person wanted no report, `get_status` has the event `no_report` with who asked and their words, and `last_reply` is the whole analysis (up to 20,000 characters;
otherwise it is short, because the report has it all). For the report later: `send_message` with "Write the report now."

### Redirecting the working agent

*Added in release 0.25.0.* The rules are those of the web app ([09](09-analysis-engine.md#redirecting-the-agent)): only the person who
started the investigation, which is the key's person.

- **`send_message` with `now=true`** reaches the agent between two of its steps, and it goes on in the new direction. The answer is
  `waiting`; when the agent doesn't work any more, the message starts the next turn as without `now` and the answer is `sent`. It takes
  text only: files and another model come with a new turn.
- **`stop_and_report`** ends the search. `get_status` then shows the report, and `gaps` in `get_report` says what wasn't checked.
- `get_status` shows both as `redirect`, and when the agent has read it as `redirect_state` with `read`.
- Taking a message back works only in the web app.

### Adding files to an investigation

*Added in release 0.23.0.* `send_message` takes files along, so a missing log doesn't need a new investigation. The rules are
those of the web app ([06](06-ticket-sources.md#adding-files-later)).

1. Get the file to LUMINA: `create_upload` or `upload_text` for one from the PC. For one that was attached to the ticket since,
   `fetch_ticket` with `refresh`.
2. Optional: `list_files` shows what is inside, to choose with `files`. Without it LUMINA takes the files it suggests, and leaves out
   those that the investigation has.
3. `send_message` with `uploads` or `attachments`, and in `text` what the files are. When the report asked for them, `gap` is the
   `missing` text of that item in `get_report`.

If the files aren't ready within `wait_seconds`, the answer is `files_not_ready` and nothing was sent: call it again with the same
arguments. `get_status` tells when the agent got the files, and `get_investigation` shows for each file which turn it came with.

### A good run

*Added in release 0.29.0.* `start_investigation` and `send_message` take `good_runs`: logs of the same steps from a run that worked, to compare the
others with ([06](06-ticket-sources.md#good-runs)). It takes upload ids, attachments (id or name) and picks from `list_files`; they needn't be
in `uploads`, `attachments` or `files` too. `send_message` also takes the `/inputs/…` path of a file that the investigation has already, together with a
`text`. The server's instructions tell the assistant to ask the person whether there is such a log.

`get_status` says what the comparison showed, or why there was none. `get_report` and `get_investigation` have it as `good_run`. A mark is taken
away in the web app only.

### The software version

*Added in release 0.41.0, and only while [several versions of the code graph](08-graphify.md#several-versions-at-the-same-time) can be live.* Until a LUMINA Admin
switches that on, no answer has the fields below.

- `list_projects` has `software_versions` for a project with more than one: `software_version`, `code_graph`, and which one is the `default`. A graph without a software version
  is named by its number, such as `v7`.
- `start_investigation` takes one of them as `software_version`. For another one it refuses and lists those it has. Left out, LUMINA takes the one that the ticket names,
  else the default.
- `started` then says which `code_graph` the agent works with, and in `code_graph_note` when the logs are from other software. The web app makes the person choose in that case;
  an assistant goes on, and should pass the note on.
- Running an investigation again with another version is only in the web app.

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

Admin functions (projects, configs, graphs, source code, keys) stay in the web app (M-2).
Answering a question the agent asked in a web app turn stays in the web app. So do running an investigation again with another model, deleting, asking for
access to a project, and the skill builder.
Posting a report's summary to the ticket too: a person looks at the comment first ([06](06-ticket-sources.md#comments-that-lumina-writes)).
In `fetch_ticket`, a comment that LUMINA posted has `by_lumina: true`.
