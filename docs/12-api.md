# 12 – REST API (outline)

Base path `/api/v1`. JSON. Auth: SSO session (UI) or bearer token (MCP/CI).
Live progress uses Server-Sent Events.

## Users & projects

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/me` | current user, roles |
| GET | `/projects` | projects visible to me |
| GET | `/projects/{p}/analysis-types` | enabled analysis types and the default |

## Tickets & uploads

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/projects/{p}/tickets/fetch` | `{source, ticket_ref}` → ticket snapshot with attachments + comments |
| POST | `/uploads` | start an upload (resumable) → upload id + URL |
| PUT | `/uploads/{id}` | upload content (chunks) |

## Analyses & runs

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/projects/{p}/tickets/{t}/analyses` | duplicate check: previous analyses + what changed |
| POST | `/analyses` | start: `{project, ticket, attachments[], uploads[], include_comments, question, analysis_type, mode}` |
| GET | `/analyses?project=&q=&status=&user=&verdict=&type=` | list / search |
| GET | `/analyses/{id}` | analysis with runs, comments, verdicts |
| GET | `/runs/{id}` | run details |
| GET | `/runs/{id}/events` | **SSE** progress stream |
| POST | `/runs/{id}/cancel` | cancel |
| POST | `/analyses/{id}/followups` | ask a follow-up |
| POST | `/analyses/{id}/comments` | comment |
| PUT | `/analyses/{id}/verdict` | my verdict |
| POST | `/runs/{id}/post-to-ticket` | comment summary + link on Jira/RTC |

## Deleting investigations

*As built, release 0.10.0.* Rules: [13, Freeing the disk](13-security-and-operations.md#freeing-the-disk).
`mode` is `files` (the log files) or `all` (everything).

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/investigations/{id}/delete-plan` | how much each mode would free; changes nothing |
| DELETE | `/investigations/{id}?mode=files\|all` | delete, for who started it or the LUMINA Admin |
| GET | `/admin/storage` | disk space, stored files, and those no investigation uses |
| DELETE | `/admin/storage/unused` | delete downloads and uploads that no investigation uses |
| GET | `/admin/storage/investigations` | list with sizes; `project_id`, `q`, `older_than_days`, `kept`, `sort`, `limit`, `offset`. `ids` has every match, up to 5,000 |
| POST | `/admin/storage/investigations/plan` | `{ids}`: what deleting them together frees, and which can't be deleted and why |
| POST | `/admin/storage/investigations/delete` | `{ids, mode}`, up to 50 at a time; what can't be deleted is in `skipped` |

## Reports & sharing

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/reports/{run_id}` | report JSON |
| GET | `/reports/{run_id}/download?format=html\|pdf\|json` | download |
| POST | `/reports/{run_id}/share-links` | create link (expiry, access) |
| DELETE | `/share-links/{id}` | revoke |
| GET | `/r/{token}` | (web route) open shared report |

## Admin

| Method | Path | Purpose |
|--------|------|---------|
| POST/PATCH/DELETE | `/admin/projects[/{p}]` | project CRUD |
| PUT | `/admin/projects/{p}/tracker` | tracker connection; `POST …/tracker/test` |
| GET/POST | `/admin/projects/{p}/configs` | list versions / create draft |
| PUT | `/admin/projects/{p}/configs/{v}/agents-md` | edit AGENTS.md |
| POST/DELETE | `/admin/projects/{p}/configs/{v}/skills[/{name}]` | upload (zip) / remove skill |
| PUT | `/admin/projects/{p}/configs/{v}/tools` | enable/configure tools |
| POST | `/admin/projects/{p}/configs/{v}/test-run` | test on a ticket |
| POST | `/admin/projects/{p}/configs/{v}/publish` | publish |
| GET/PUT | `/admin/analysis-types[/{key}]` | built-in types: description, method prompt, rubric, sub-agents |
| GET/POST | `/admin/analysis-types/{key}/templates` | global template versions / new draft (upload or edit) |
| PUT | `/admin/projects/{p}/analysis-types/{key}` | enable, default, project notes, pinned skills, model |
| POST | `/admin/projects/{p}/analysis-types/{key}/templates` | project override of a type's template |
| POST | `/admin/projects/{p}/graphs` | upload Graphify zip → indexing job |
| GET | `/admin/projects/{p}/graphs[/{v}]` | versions, status, progress, diff summary |
| POST | `/admin/projects/{p}/graphs/{v}/activate` | activate / roll back |
| GET/PUT | `/admin/decision-model` | decision model: settings, and the numbers per project |
| PUT | `/admin/decision-model/projects/{p}` | off, watch, on or the default for one project (`reason` when it isn't ready for on) |
| GET | `/admin/decision-model/checks` | checked results, newest first (`show`: wrong, nothing, unsure, failed, all) |
| GET | `/admin/audit` | audit log |
