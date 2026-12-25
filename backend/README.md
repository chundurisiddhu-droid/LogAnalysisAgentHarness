# LUMINA backend

FastAPI app `lumina`: the REST API under `/api/v1`, LUMINA Admin under `/api/v1/admin`,
and the built web app (shipped inside the release's wheel). See the repository README to run it.
Code only: every piece of data goes to the central folder (`LUMINA_HOME`) or the database.

| Module | Holds |
|--------|-------|
| `lumina/main.py` | App factory, start-up (migrations, first LUMINA Admin login), web app serving |
| `lumina/api/` | Routes: `public.py` (health, me, projects, models), `logins.py` (signing in with an ID and a password), `admin.py` (projects, models, audit, Jira and RTC connections, file rules), `intake.py` (tickets, downloads, uploads, file trees, investigations), `investigations.py` (messages, answers, cancel, retry, trace events and live stream, usage, workspace, notes), `reports.py` (report versions, HTML, views, review), `graphs.py` (a project's code graph page: upload, checks, graph.md, notes, make live, delete), `agentsetup.py` (agent setup: drafts, publish, versions, diff, download, test runs; script approvals; sandbox settings) |
| `lumina/services/` | Business logic used by the routes (and later by MCP and workers): `tickets`, `uploads`, `investigations`, `stored_files`, `file_tree`, `trackers`, `projects`… |
| `lumina/api/storage.py`, `lumina/services/deletion.py` | Deleting investigations (their log files, or everything), the Storage page's list, unused downloads |
| `lumina/trackers/` | Tracker adapters: `jira.py`, `rtc.py`, `demo.py`, the shared interface in `base.py`, `registry.py` |
| `lumina/files/` | `archives.py` (safe listing and unpacking, nested up to 5 levels), `detect.py` (archive and log detection), `rules.py` (file rules: which files are ticked) |
| `lumina/harness/` | The agent (phase 3): `turns.py` (turn queue, agent threads, cancel, recovery), `runner.py` (one turn with Deep Agents, pause and resume), `middleware.py` (trace, cost, big results, cancel), `tools.py` and `logindex.py` (log index and log tools, `ask_user`), `llm.py` (LLM proxy client and cost capture), `report_tools.py` (report draft, fill and submit), `graph_tools.py` (the 7 graph tools), `demo_model.py`, `prompt.py`, `output.py`, `trace.py`, `config.py` (proxy and size settings); phase 6: `agent_setup.py` (writes the setup into the workspace, skill listing, sub-agents, script tools), `sandbox.py` (`run_python` containers), `compaction.py` (context compaction); phase 7: `fta_tools.py` (the fault-tree tools, `merge_results`, `branch_result`, `review_result`), `demo_fta.py` |
| `lumina/reports/` | Reports (phase 4): `template.py` (the RCA template), `checks.py` (references, evidence labels, no confidence words), `render.py` (self-contained HTML), `service.py` (versions, views, review) |
| `lumina/graphs/` | Code graphs (phase 5): `reader.py` (streams `graph.json` from the zip, keeps a gzip copy), `index.py` (the SQLite index per version), `logcalls.py` (splits and parses log statements), `query.py` (lookups, `locate`, paths, trees), `checks.py` (the upload checks and the diff against the live version), `graphmd.py` (`graph.md`), `service.py` (versions, upload, the check job, make live, delete, which graph a turn uses) |
| `lumina/fta/` | RCA + FTA (phase 7): `tree.py` (the fault tree in `/notes/fault-tree.json`: changes, checks, minimal cut sets, suspect path, the agent's view), `results.py` (sub-agent results and how they merge), `report.py` (checks at submit, the copy into the report), `svg.py` (the tree in the report), `export.py` (the team's fault-tree format), `service.py` (Add FTA, the download) |
| `lumina/mcp/` | The MCP server (phase 8): `keys.py` (one key per person, made and revoked by the LUMINA Admin), `server.py` (the 16 tools, the prompt, and the `/mcp` endpoint with its key check), `details.py` (what `get_investigation` tells about a past investigation), `code_answer.py` (what `ask_code` answers) |
| `lumina/builtin/` | LUMINA's own skills (`fta-method`, `log-reading`) and sub-agents (`scope`, `branch-checker`, `reviewer`) for RCA + FTA, in the agent-setup bundle layout |
| `lumina/agentsetup/` | Agent setup (phase 6): `bundle.py` (bundle files, limits, headers, manifests and their checks), `service.py` (drafts, versions, publish, rollback, diff, script approvals, what a turn uses, test runs) |
| `lumina/jobs.py` | Background jobs in a PostgreSQL table (`FOR UPDATE SKIP LOCKED`): download, unpack, prepare an investigation. Worker threads start with the app |
| `lumina/secret_box.py` | Encrypts tracker secrets with `config/secret.key` |
| `lumina/identity.py` | Who is calling: typed name (`X-Lumina-User`, URL-encoded) or company sign-in (cookie), and what they may do: the roles of their company account or their login |
| `lumina/services/people.py`, `lumina/services/people_admin.py`, `lumina/api/people.py` | People, what they may do and whether an investigation is theirs; the page People: adding people, roles, blocking, old typed names |
| `lumina/services/logins.py`, `lumina/api/logins.py` | IDs and passwords of LUMINA Admins, Project Admins and Graph Managers: signing in, changing the password, the first login |
| `lumina/oidc.py`, `lumina/services/sign_in.py`, `lumina/api/sign_in.py` | Company sign-in (SSO, off at first): OpenID Connect, its settings and sessions, its routes |
| `lumina/models.py` | Tables. Migrations in `lumina/migrations/` (Alembic) |
| `lumina/config.py`, `lumina/home.py` | Settings; the central folder (`LUMINA_HOME`) and its `config/lumina.env` |
| `lumina/logs.py` | LUMINA's own log (`logs/lumina.log` and stderr): the line format, `bind()` for the ids on each line, one line per request, `X-Request-Id` |
| `lumina/migrate.py` | Schema status, guard against newer schemas, `pg_dump` backup, locked upgrade |
| `lumina/releases.py` | Release history, heartbeats, one release at a time |
| `lumina/cli.py` | `lumina init-home`, `status`, `migrate`, `backup`, `set-admin-password`, `serve` |

New migration after changing `models.py`:

```bash
LUMINA_DATABASE_URL=... alembic revision --autogenerate -m "what changed"
```
