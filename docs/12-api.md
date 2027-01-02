# 12 – REST API

**As built, release 0.48.3.** The web app and scripts use it; AI assistants use [MCP](11-mcp-server.md).
A running LUMINA describes itself: every route with its fields is at `/openapi.json`. (`/docs` shows the
same as a page, but loads its viewer from the internet, so it stays empty on a closed network.)

- **Base path** `/api/v1`, JSON.
- **Who you are:** the header `X-Lumina-User` with the typed name, URL-encoded (`Ana%20M`). There is no login;
  the name is only recorded. Routes that change something refuse to work without it.
- **With [company sign-in](13-security-and-operations.md#company-sign-in-sso) on**, that header counts for nothing. The
  browser's cookie says who it is, and every change also needs the header `X-Lumina-Web` (any value), which another site
  can't send. Without a sign-in every route answers 401 with the header `X-Lumina-Sign-In: required`, except `/health`,
  `/admin/status` and `/auth/…`. A script can use the token of a LUMINA Admin's ID and password; it opens the other
  routes too.
- **Admin routes** also need `Authorization: Bearer <token>` from `POST /auth/login`; it lasts 12 hours and opens what the
  person's roles allow at that moment: LUMINA Admin, or the code graph and agent setup of their projects. With company
  sign-in on, a person with the role needs no token, and only the token of a LUMINA Admin still opens something. `by_password` in
  the answers says which of the two it is.
- **Errors:** a 4xx status and `{"detail": "a sentence for the person"}`. Every answer has `X-Request-Id`, which
  finds its lines in LUMINA's log.
- Examples with `curl`: [17](17-setup-guide.md#8-sign-in-to-lumina-admin-and-try-it-without-an-llm).

## For everyone

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/health` | Is LUMINA up, its release and database. No name needed |
| GET | `/me`, `/projects`, `/projects/{key}`, `/models`, `/limits` | The name sent, projects, models to pick from, file limits. `graphs` of a project: the versions of its code graph that people can choose, the newest code first; empty when there is only one, or while choosing is switched off. `graph` is the default |
| GET | `/stats` | Numbers per project, for scripts. The dashboard showed them before 0.45.0 |
| GET | `/contact` | Whom to ask about LUMINA, as LUMINA Admins entered it: `{people: [{name, about, email, phone}], text}` |
| GET | `/report-example` | A made-up report in the template that is live for *Reports with logs*, for the user guide: `{html, scripts, custom}`. `custom`: the template is an uploaded one |

## Your own MCP keys

For the page *MCP guide*, with the company sign-in of the person. They work only with company sign-in on; else `can_make` is false and there are no keys.

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/mcp-keys` | `can_make`, and the caller's `keys`: name, first characters, when made and last used |
| POST | `/mcp-keys` | A new key `{note}`; `key` is in this answer only |
| POST | `/mcp-keys/{id}/revoke` | Remove one of the caller's own |

## Company sign-in

For the web app. `callback` is the address that the company's sign-in service sends the browser back to.

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/auth/session` | Is company sign-in on, who is signed in in this browser, until when, whether they are LUMINA Admin, and what they look after (`roles`, with who gave each). With a login in the `Authorization` header also `login`: its name and roles now, or null when it has ended. `lumina_admins`: whom to ask for a role, only for people who are signed in |
| GET | `/auth/sign-in?to=` | To the company's sign-in page, then back to the page `to` |
| GET | `/auth/callback` | Checks the answer, sets the cookie, goes on to that page |
| POST | `/auth/sign-out` | Ends this browser's sign-in. `company_url` ends the company's own one too, for whoever wants that |

## Project access

Off at first ([13](13-security-and-operations.md#project-access)). While it is on, every route about a project without access answers 403 with
`no_access: {key, name}` beside `detail`, and lists leave its things out. `people` is for Project Admins of the project and LUMINA Admins.

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/access` | Is it on for you (`everything` means no), all projects by name with who decides and your request, answers you haven't seen, and how many people wait for you |
| POST | `/access/requests` | Ask: `{projects: [key], text}` |
| POST | `/access/requests/{id}/take-back`, `/seen` | Take a request back; close the note about an answer |
| GET | `/projects/{key}/people`, `/projects/{key}/people/others?q=` | Who may open it and who asks; people without access, to let one in |
| POST | `/projects/{key}/people/requests/give` | Yes: `{requests: [id]}` |
| POST | `/projects/{key}/people/requests/{id}/decline`, `/undo` | No, with `{reason}` or an empty one; take an answer back, so that the request waits again |
| PUT, DELETE | `/projects/{key}/people/{person_id}` | Let someone in who didn't ask; remove someone |
| GET, PUT | `/admin/project-access` | For LUMINA Admins: the switch `{on}`, who decides for each project, the requests of all projects and the last 100 answers |

## Tickets and uploads

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/projects/{key}/tickets/fetch` | `{ref, refresh}`: fetch a ticket by key or link. `versions` are the software versions it names, and `graph_version_id` the code graph of one of them; both are empty while [people can't choose](08-graphify.md#several-versions-at-the-same-time) |
| GET | `/tickets/{id}` | The ticket again, with the state of its downloads. A [split zip](06-ticket-sources.md#split-zips) is one attachment: `parts` has the names of its parts, `size` is that of all |
| POST | `/tickets/{id}/downloads` | Download attachments (a background job) |
| GET | `/attachments/{id}/tree` | The files inside an attachment, archives opened |
| POST | `/uploads` | Start an upload: `{project_key, filename, size, parts}`. `parts`, only for a [split zip](06-ticket-sources.md#split-zips): `[{name, size}]` in the order in which their bytes come, one part after the other. If it fails, `error` says why |
| PUT | `/uploads/{id}?offset=` | Send a piece, from this position. `GET` says how far it is |
| POST | `/uploads/{id}/complete` | All sent. With company sign-in on, `PUT`, `GET` and `complete` also take the `key` from the commands of the MCP tool `create_upload` |
| GET, DELETE | `/uploads/{id}/tree`, `/uploads/{id}` | The files inside; take it back |

## Investigations

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/investigations` | Start one: `{project_key, ticket_id, description, additional_request, agent, model_id, comment_ids, files, graph_version_id}`. `graph_version_id` is one of the project's `graphs`; left out, it is the one of the ticket's software version, else the default. `agent` is `rca`, `rca_fta` or `fta`; `files` may be empty only for `fta`. A file is `{source, id, member, good_run}`; `good_run` marks a log of a run that worked ([06](06-ticket-sources.md#good-runs)) |
| GET | `/investigations` | List: `project`, `ticket`, `active`, `limit` |
| GET | `/investigations/search` | `q`, `project`, `agent`, `status`, `label`, `started_by`, `mine`, `days`, `limit`, `offset`. `mine=true`: what the caller started |
| GET | `/investigations/{id}` | One, with its turns, reports and open question. A report has `gaps`: the implementation gaps in it, with `id`, `statement`, `label` and `refs`. `stages`: those of the one flow, each with `runs` and a `note` (empty for the older agents). `mine`, here and in the lists: the caller started it. A file in `files` that was added later has `turn_number`, `added_by`, `added_at`, `gap` (the missing item it is for) and `waiting` (the agent doesn't have it yet). `good_run` says if it is a good run. `missing` is what the latest report says is missing, each with the files that were added for it. `run_number`, and with several [runs](09-analysis-engine.md#run-again) `runs` (all of them; `stands`: the lists show it) and `run_from`. In the lists an investigation with several runs is one row with `run_group` |
| POST | `/investigations/{id}/messages` | Continue: `{text, model_id, files}`. `files` are picks like at the start, `{source, id, member, gap, good_run}`, for files to add ([06](06-ticket-sources.md#adding-files-later)). `gap` is optional: the text of an item in `missing`. `text` may be empty when there are files |
| GET | `/investigations/{id}/start` | How far the start is: step (`space`, `ticket`, `logs`, `index`, `graph`, `agent`, `done`), bytes done and in total, the file, the place in the queue. Small, for asking once a second. An investigation has the same in `start`; null before 0.18.0 and for test runs |
| POST | `/investigations/{id}/retry` | Run a failed or cancelled turn again. Answers `null` instead of a turn when the files weren't ready: they are prepared again first |
| POST | `/investigations/{id}/cancel` | Cancel, from the first second on (who started it, or the LUMINA Admin). There is no report |
| POST | `/investigations/{id}/redirects` | A message for the working agent: `{text}`. It reads it after its current step ([09](09-analysis-engine.md#redirecting-the-agent)). Answers `{redirect, turn}`: `redirect` waits for the agent, or, when the agent doesn't work any more, `turn` is the next turn. This and the next three: who started it, or the LUMINA Admin |
| POST | `/investigations/{id}/write-report` | Write the report that nobody wanted before ([09](09-analysis-engine.md#what-people-ask)): `{model_id}`, which may be left out. Answers the new turn; 409 when there is a report already, or a turn is waiting or at work |
| POST | `/investigations/{id}/stop` | Stop searching after the current step and write the report with what is there |
| POST | `/investigations/{id}/redirects/{rid}/take-back` | Take a message or a Stop back, as long as the agent hasn't read it (then 409) |
| POST | `/investigations/{id}/redirects/{rid}/dont-wait` | Stop the sub-agents at work, so that the agent reads it soon |
| POST | `/investigations/{id}/questions/{qid}/answer` | Answer the agent's question: `{answers, skipped, files}`. `files` as in a message; they can be the whole answer |
| GET | `/investigations/{id}/events?after=` | The trace since a number. `source` says which [source code](21-source-code.md) the agent has, or why none any more; `code` is a step that found, read or searched code. A redirect is `redirect` (`id`, `kind`: `message` or `stop`, `author`, `text`, `turn`) and then `redirect_state` for each thing that happens to it (`id`, `state`: `read` with `after`, the last step before it; `taken_back`, `next_turn`, `not_needed`, `dont_wait`) |
| GET | `/investigations/{id}/stream?after=` | The same, live (**server-sent events**). Holds a connection: the web app closes it in a tab in the background |
| GET | `/investigations/{id}/usage`, `/notes`, `/workspace?path=`, `/workspace/file?path=` | Cost, notes, files |
| GET | `/investigations/{id}/log?path=&first=&count=` | Lines of a text file of the investigation, from line `first` on (up to 1,000), with the number of lines and the time of the first and last one. Reads only that part, so it is quick in a file of any size |
| GET | `/investigations/{id}/log/find?path=&text=&near=` | The numbers of the lines with this text, up to 1,000 before line `near` and 2,000 from it on, and how many there are |
| GET | `/investigations/{id}/log/time?path=&at=&near=` | The first line at or after a time. What `at` leaves out (year, day, which boot) is that of line `near` |
| PUT | `/investigations/{id}/good-run` | Mark files as a good run, or take the mark away: `{paths, good_run}`. The agent hears of it with its next turn |
| GET | `/investigations/{id}/good-run` | What the agent found when it compared, one item for each pair of logs |
| GET | `/investigations/{id}/good-run/compare?good=&problem=` | Both logs side by side, lined up at these two lines (`/inputs/<file>:<line>`): the rows, and the numbered differences. `before` and `after` in seconds, `only` a regular expression. Needs no model and changes nothing |
| GET | `/investigations/{id}/good-run/lines?zero=&first=&count=` | Lines that a comparison left out (up to 1,000), with their times from line `zero` |
| POST | `/investigations/{id}/add-fta` | The older agent RCA becomes RCA + FTA. Refused for the others, which have a tree already |
| GET | `/investigations/{id}/fault-tree` | The current fault tree |
| GET | `/investigations/{id}/runs/plan` | The number of the next run, and `said`: what people wrote that it would get, and `graphs`, the versions of the code graph to choose from (empty when there is nothing to choose). Changes nothing |
| POST | `/investigations/{id}/runs` | Run it again from the start, for everyone: `{model_id, with_chat, agent, graph_version_id}`. `graph_version_id` left out: the same graph. `agent` as at the start. Answers the new investigation |
| POST | `/investigations/{id}/runs/use` | From now on the lists show this run. It needs a report |
| GET | `/investigations/{id}/compare?left=&right=` | Two [reports side by side](10-reports-and-sharing.md#comparing-two-reports). `left` and `right` are run and version (`2.1`) or a run (`2`: its latest); without them the first run and this one |

## Reports

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/investigations/{id}/reports`, `/reports/{v}` | Versions; one version as data |
| GET | `/investigations/{id}/reports/{v}/html?download=&own=` | The HTML file. `own`: in LUMINA's own layout, whatever template drew it |
| GET | `/investigations/{id}/reports/{v}/fault-tree.json` | The fault tree in the team's format |
| GET | `/investigations/{id}/reports/{v}/views` | Who opened it |
| POST | `/investigations/{id}/reports/{v}/review` | Send a review; the agent's next turn works on it |
| GET | `/investigations/{id}/reports/{v}/ticket-comment` | The summary as it would go to the Jira or RTC ticket, in parts, and who posted it already. Nothing is posted. 409 when it can't be posted ([06](06-ticket-sources.md#comments-that-lumina-writes)) |
| POST | `/investigations/{id}/reports/{v}/ticket-comment` | Post it: `{note, next_steps, ask_for_logs, again}`. Answers with `state`: `posted`, or `unsure` when the server gave no clear answer. 502: the server refused, nothing was posted. 409: posted already (send `again: true` to post it once more) |
| POST | `/investigations/{id}/reports/{v}/ticket-tag` | Add the project's tag to the ticket if it isn't there. Answers with what the report's `ticket_tag` shows then: `state` is `added`, `there` (it had it already) or `failed`, with the reason in `error`. 409: this report gives no tag ([06](06-ticket-sources.md#the-tag-on-analysed-tickets)). In a report, `ticket_tag` can also be `open` (a person can add it now), `adding` (LUMINA is about to) or `stopped`, or null |

People share the page `/investigations/<id>/report/<v>`, or a place in a log: `/investigations/<id>/log?at=/inputs/<file>:<line>`
(or `:<first>-<last>`). `/investigations/<id>?ask=/inputs/<file>:<line>` opens the investigation with these lines in the message box.
Both logs side by side: `/investigations/<id>/good-run?good=/inputs/<file>:<line>&problem=/inputs/<file>:<line>`.

## Root cause feedback

What it does: [07](07-lumina-admin.md#root-cause-feedback). `scope` is `all` or a project's key. `verdict` is `right`, `partly` or `wrong`.

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/feedback/question` | What to ask this person before they start a new investigation; `null` when there is nothing to ask. Changes nothing |
| POST | `/investigations/{id}/feedback/question` | `{reply}`: `shown` when the question appears, then `later` or `skip`. Only for who started the investigation |
| GET | `/investigations/{id}/feedback` | The caller's own answers, one per report version |
| PUT | `/investigations/{id}/feedback` | Answer, or change the answer: `{version, verdict, comment, place}`; `place` is `question` or `report` |
| GET | `/feedback/results/{scope}?days=` | The numbers, for LUMINA Admins and the project's Project Admins. For others `results` is null, and `access` says why |
| GET | `/feedback/results/{scope}/answers` | The answers that count, newest first: `verdict` (several), `days`, `by` (`project`, `model`, `label`, `agent`) with `value`, `limit`, `offset` |
| GET | `/feedback/results/{scope}/answers/{id}` | One investigation: every answer, the versions of the skills and the code graph it ran with |

## Deleting investigations

Rules: [13, Freeing the disk](13-security-and-operations.md#freeing-the-disk). `mode` is `files` (the log
files) or `all` (everything).

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/investigations/{id}/delete-plan?only_run=` | How much each mode would free; changes nothing |
| DELETE | `/investigations/{id}?mode=files\|all&only_run=` | Delete, for who started it or the LUMINA Admin: all its runs, or with `only_run=true` just this one |
| GET | `/admin/storage` | Disk space, stored files, and those no investigation uses |
| DELETE | `/admin/storage/unused` | Delete downloads and uploads that no investigation uses |
| GET | `/admin/storage/investigations` | List with sizes; `project_id`, `q`, `older_than_days`, `kept`, `sort`, `limit`, `offset`. `ids` has every match, up to 5,000 |
| POST | `/admin/storage/investigations/plan` | `{ids}`: what deleting them together frees, and which can't be deleted and why |
| POST | `/admin/storage/investigations/delete` | `{ids, mode}`, up to 50 at a time; what can't be deleted is in `skipped` |

## Signing in with an ID and a password

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/auth/login` | `{login_id, password}` gives a token, the name and the roles. After a first password the answer is `must_change: true` without a token: send `new_password` as well. A shared ID needs `X-Lumina-User`; without it the answer is `name_needed: true` and no token. 401 for a wrong ID or password, 429 after 10 wrong ones in 15 minutes for one ID |
| POST | `/auth/logout` | End this sign-in |
| POST | `/auth/password` | `{current_password, new_password}`: one's own. This sign-in goes on, the others end |

## Code graphs

For the project's Graph Manager, its Project Admin or the LUMINA Admin.

| Method | Path | Purpose |
|--------|------|---------|
| GET, POST | `/projects/{key}/graphs` | Versions, and who you are here (`access`, or `signed_in_as` for someone without a role in this project); start an upload `{filename, size, code_date, software_version, notes, make_live_if_pass}`; `software_version` is optional since 0.39.1 |
| PUT | `/projects/{key}/graphs/{vid}/content?offset=` | Send a piece; then `POST …/complete` starts the checks |
| GET | `/projects/{key}/graphs/{vid}`, `/graph.md` | Checks and counts; the map the agent reads |
| POST | `/projects/{key}/graphs/{vid}/live` | Make it live, also an older one (roll back). `hold` true: stay on it; false: the next new graph may go live by itself. With `several` in the answer of `GET …/graphs`, also `default`: true makes it the one that is chosen at first, false only offers it, left out follows the [rules](08-graphify.md#several-versions-at-the-same-time) |
| POST | `/projects/{key}/graphs/{vid}/take-out` | People can't choose this version any more. Not for the default |
| PUT | `/projects/{key}/graphs/updates` | New graphs that come in by themselves: `{hold, quiet_days, settled_number}`. How it stands is in `updates` of `GET /projects/{key}/graphs`, which is null while it is switched off |
| POST | `/projects/{key}/graphs/look` | Look into the project's folder now |
| PUT, DELETE | `/projects/{key}/graphs/{vid}/notes`, `/projects/{key}/graphs/{vid}` | Notes; delete the files (LUMINA Admin) |
| POST | `/projects/{key}/graphs/{vid}/source` | Take the source code of this version again ([21](21-source-code.md)) |

`POST …/live` also takes `source`, for a version whose source code doesn't fit: `without` (the agent gets only the graph), or `with` it although it doesn't fit (LUMINA Admin).

### The source code of a project

Reading: who may open the project's code graph. Changing: the LUMINA Admin. Each answers with how it stands: `on`, `folder`, `left_out`, the live `graph`, the copy in use (`used`), one that waits (`check`), and `copies`.

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/projects/{key}/source` | How it stands |
| POST | `/projects/{key}/source/check` | Read a folder on the server and compare it with the live graph: `{folder}`. In the background: ask with GET until `check.status` isn't `checking` |
| POST | `/projects/{key}/source/on` | Turn it on: `{copy_id, left_out, reason}`. `reason` is needed when the code doesn't fit the graph |
| PUT | `/projects/{key}/source/folders` | The folders that the agent must not see: `{left_out}` |
| POST | `/projects/{key}/source/off` | Turn it off: `{delete_copies}` |

## Skill builder

What it does: [20](20-skill-builder.md). `{chat}` is `/projects/{key}/skill-chats/{id}`; every change of a chat answers with the chat as it is then. While LUMINA works, `status` is `working`, and the web
app asks again every second or two. 409 while it works, while the skill waits for an admin, and in a locked project.

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/skill-builder` | Is it on, the projects and if a skill can be built there, all skills with their status, and the caller's chats without a skill |
| GET | `/projects/{key}/skill-builder` | What a skill of this project can start from: code graph, components with their skills, documents, and the model it starts with |
| GET | `/skill-builder/news` | Is it on, and how many decisions of an admin the caller hasn't seen |
| POST | `/projects/{key}/skill-chats` | Start a chat, and LUMINA begins to build: `{text, documents, model_id, component}`. `documents` are the ids of files that are new with it; the project's other files are used anyway |
| GET, DELETE | `{chat}` | The chat with its items, documents, skill, `model`, and `usage` (calls, tokens and cost: `total`, `steps`, `models`); throw the draft away (who started it, or the LUMINA Admin), `null` when the chat is gone too |
| POST | `{chat}/messages` | `{text, answers: {item, picks}, documents, about}`: write, answer the questions of an item, add files, or several of them. `about` is the line of the skill that it is about. A pick is `null` when nobody knows |
| PUT | `{chat}/model` | `{model_id}`: which model works from the next answer on |
| POST | `{chat}/stop`, `/seen` | Stop the answer; the caller has seen the admin's decision |
| PUT | `{chat}/skill` | Change it by hand: `{use_when, text}` |
| POST | `{chat}/send`, `/take-back` | To the admin, with a `{note}`; back again |
| GET | `/projects/{key}/documents` | The documents of a project, with their `status` and what came out of them |
| POST | `/projects/{key}/documents?filename=` | Add one (raw bytes). LUMINA reads it at once; ask again until it is no longer `reading` |
| DELETE | `/projects/{key}/documents/{id}` | Remove a document (who added it, or the LUMINA Admin) |
| GET | `/projects/{key}/documents/{id}/pictures/{p}` | A picture of it, or a page of a PDF (`p12`) |

For the LUMINA Admin, and the Project Admin of that project:

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/admin/skills`, `/projects/{key}/skills` | All skills of all projects (LUMINA Admin), or of one |
| PUT | `/admin/skill-builder` | `{on}`: the chat for everyone (LUMINA Admin) |
| GET | `/admin/skills/usage?days=&project=` | Calls, tokens and cost of the skill builder: in all, per project, model and skill (LUMINA Admin). 30 days when left out |
| PUT | `/admin/projects/{key}/skill-model` | `{model_id}`: the model that new skills of a project start with, `null` for its default one (LUMINA Admin) |
| GET | `/projects/{key}/skills/{name}` | One skill to check: the version that waits, else the one in use, its versions, and what is worth a second look (`look`) |
| PUT | `/projects/{key}/skills/{name}/on` | `{on}`: turn it on or off |
| POST | `/projects/{key}/skills/{name}/approve`, `/reject` | `{number, read, on}`; `{number, read, reason}`. `number` is the version that was read, and `read` its `changed_at`: 409 when it is another one or was changed since |
| PUT | `/projects/{key}/skills/{name}/text` | Change the version that waits: `{number, read, use_when, text}` |
| POST | `/projects/{key}/skills/{name}/use/{number}` | Use an approved version again |
| POST | `/projects/{key}/skills/{name}/try` | `{investigation_id}`: a test run with this skill; answers its id |

## Agent setup

*Skills and instructions* in the web app ([07](07-lumina-admin.md#skills-and-instructions)). `{scope}` is `global` (LUMINA Admin) or a project's key (its Project Admin or the LUMINA Admin).

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/agent-setup/{scope}` | Draft, versions, what the agent gets, problems. `items` has each skill, document, sub-agent, script and the instructions with its `state` (`live`, `new`, `changed`, `removed`); `global_items` those that every project gets |
| POST | `/agent-setup/{scope}/recognize?filename=&hint=` | A file or zip as raw bytes: what it is (`kind`, `sure`), its name, description and files, in the form that `/item` takes. Stores nothing |
| PUT | `/agent-setup/{scope}/item` | Add or change one: `{kind, name, description, text, files, args, live}`; what is left out stays. `kind`: `skill`, `doc`, `subagent`, `script`, `instructions`, or `files` for several. `live` true makes this one live, as a version of its own, and leaves the rest of the draft waiting |
| DELETE | `/agent-setup/{scope}/item?kind=&name=&live=` | Delete one, at once or in the draft |
| GET | `/agent-setup/{scope}/file?path=&which=`, `/diff?old=&new=`, `/download?which=` | Read, compare, download. `which`: `draft`, `live`, a number, or `global` for the shared files of a project |
| PUT, DELETE | `/agent-setup/{scope}/draft/file?path=` | Change the draft |
| POST | `/agent-setup/{scope}/draft/upload`, `/draft/discard`, `/draft/from/{n}` | Upload a file or zip; start again |
| POST | `/agent-setup/{scope}/publish`, `/versions/{n}/live` | Publish; go back to an older version |
| GET, POST | `/agent-setup/{scope}/investigations`, `/test-runs` | Pick a past investigation and run it with the draft |

## LUMINA Admin

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/admin/status` | Is there an ID that opens LUMINA Admin (`has_login`) |
| GET | `/admin/session` | Whose token, until when |
| GET | `/admin/home` | What needs a LUMINA Admin: the parts of *Health* that don't work or need a look (`health`), then everything else (`needs`, the most urgent first), and per project what it has and how many investigations it had in 30 days |
| GET | `/admin/health` | The [Health page](07-lumina-admin.md#health): `parts` (state `ok`, `warn`, `fail` or `off`, since when, `facts`, and the last 24 hours), what is `running`, how many wait, the last two days, and what failed and can be tried `again`. `POST …/check` looks at everything first. Not `/health` above, which everyone may ask and which only says that LUMINA is up |
| GET | `/admin/health/parts/{id}/chart` | One part over time: a model's answers, the disk, CPU |
| GET, PUT | `/admin/health/limits` | When to warn, and what can be chosen |
| POST | `/admin/health/try-again` | `{investigation_ids}`: how many run again, and why others can't |
| GET | `/admin/health/failures`, `/times`, `/numbers` | `?days=1\|7\|30&project_id=&zone=Asia/Kolkata`: what failed; how long it takes; every number with count, `p50`, `p95`, `p99`, `longest` and errors, now and in the time before. All times in milliseconds. `/numbers/chart?key=` is one of them over time |
| GET | `/admin/health/work/{id}` | One investigation as a timeline |
| GET, POST | `/admin/projects` | List; create `{key, name, description, tracker_id, ticket_prefixes, agent_choice, default_model_id}`. Without a connection yet: `tracker_type` (`jira`, `rtc`) in place of `tracker_id` |
| GET, PATCH, DELETE | `/admin/projects/{id}` | One project; `PATCH {tracker_id}` or `{clear_tracker: true}` changes its connection, `{ticket_tag, auto_tag}` the tag on analysed tickets (`""` for none); `DELETE ?keep_reports=true\|false` |
| GET, POST | `/admin/trackers` | Jira and RTC connections with the projects that use them; create `{name, tracker_type, mode, base_url, auth_type, username, secret, post_summaries, ...}`. The secret is write-only. `state` says whether the last sign-in worked, and since when it doesn't |
| PATCH, DELETE | `/admin/trackers/{id}` | Change what is sent (`clear_secret` removes the secret); delete one that no project uses. `POST …/test` signs in once and, with `post_summaries`, asks for the right to add comments |
| GET, PUT | `/admin/graph-updates` | New code graphs by themselves: `{on}`, and how every project stands |
| GET, PUT | `/admin/graph-choice` | [Several versions of a code graph](08-graphify.md#several-versions-at-the-same-time) at the same time: `{on}`, and the projects in which people have a choice now, with their versions and the default |
| POST | `/admin/projects/{id}/lock`, `/unlock` | Stop and allow new work |
| POST | `/admin/projects/{id}/ticket-tag/check` | Asks the project's Jira if the service account may edit tickets: `{ok, message}`, always 200. RTC can't say it in advance |
| GET, PUT, DELETE | `/admin/projects/{id}/file-rules` | Which files are ticked; `DELETE` goes back to the defaults |
| GET, POST, PATCH | `/admin/models`, `/admin/models/{id}` | Models, their limits and `effort` (`""`: none is sent; `none`, `low`, `medium`, `high`, `xhigh`, `max`). `GET /models`, which everyone reads, leaves it out. `endpoint_id` says where it is called; it may be left out while there is only one endpoint. `POST /admin/models/test` `{deployment, provider, endpoint_id, effort}` tries a level before it is saved, `POST /admin/models/{id}/test` a model that is: `{ok, message}` |
| GET, POST | `/admin/llm-endpoints` | [LLM endpoints](09-analysis-engine.md#llm-endpoints), each with its `models` and its `state`; create `{name, api_style, base_url, api_version, key, cost_field, cost_header, ca_bundle, timeout_seconds, extra_headers, verify_tls}`. `{deployment}` in `base_url` stands for each model's deployment; `api_version` may be `""`. The key is write-only. Until 0.47 there was one, at `/admin/llm-proxy` |
| PATCH, DELETE | `/admin/llm-endpoints/{id}` | Change what is sent (`clear_key` removes the key); delete one that no model belongs to. `POST …/test` asks each of its models that people can pick, or only `{deployment}`: `{ok, message}` |
| POST | `/admin/llm-endpoints/test` | Tries values that aren't saved yet, with a `deployment`. With the `id` of an endpoint its stored key counts |
| GET, PUT | `/admin/harness` | Sizes of tool results, calls before compaction |
| GET, PUT | `/admin/sandbox` | Python sandbox. `POST …/test` tries it |
| GET, POST | `/admin/scripts`, `/admin/scripts/{id}`, `/approve`, `/reject` | Script approvals |
| GET, PUT | `/admin/decision-model` | Decision model: settings, and the numbers per project |
| PUT | `/admin/decision-model/projects/{id}` | Off, watch, on or the default for one project (`reason` when it isn't ready for on) |
| GET | `/admin/decision-model/checks` | Checked results, newest first (`show`: wrong, nothing, unsure, failed, all) |
| GET, POST | `/admin/report-layouts` | HTML templates for reports; upload one (`?name=`, raw bytes), which says what is wrong with it |
| PUT | `/admin/report-layouts/live` | `{agent, number}`; without a number LUMINA's own layout |
| GET | `/admin/report-layouts/preview?agent=&number=&small=` | A made-up report in a template |
| GET, DELETE | `/admin/report-layouts/{n}/file`, `/admin/report-layouts/{n}` | Download; delete one that isn't live |
| GET, POST | `/admin/mcp-keys`, `/admin/mcp-keys/{id}/revoke` | MCP keys; a new key `{person_id, note}` is shown once (`user_name` instead of `person_id` while company sign-in is off). `state`: `active`, `asleep`, `blocked`, `revoked`; `works_until`; `by_themselves`; `opens_nothing` |
| PUT | `/admin/contact` | What `GET /contact` shows, all of it at once. At most 30 people, each with a name |
| GET, PUT | `/admin/mcp-keys/makers` | Who makes keys while company sign-in is on: `{makers}` is `everyone` or `admins` |
| GET | `/admin/people?q=&project_id=&limit=` | People with their roles, and their `login` (ID) or `company` account; typed names that belong to nobody; with company sign-in on, `earlier`: roles of people with an ID, and the `accounts` that look like theirs |
| POST | `/admin/people` | Someone new: `{name, login_id, password, admin, roles: [{project_id, role}]}`, with a first password. While company sign-in is on, only with `admin: true` |
| PUT, DELETE | `/admin/people/{id}/password`, `/admin/people/{id}/login` | A new first password `{password}`; the ID opens nothing any more |
| POST | `/admin/people/{id}/earlier-roles` | `{from_id}`: give this company account the roles that a person had with an ID. The answer has those that are new |
| PUT | `/admin/people/{id}/role` | `{project_id, role}`: `project_admin`, `graph_manager` or null; without a project `lumina_admin` or null |
| POST | `/admin/people/{id}/block`, `/unblock` | Sign them out and keep them out; let them in again |
| POST, DELETE | `/admin/people/{id}/typed-names` | `{name}` belongs to this person; `DELETE ?name=` undoes it |
| GET, PUT | `/admin/company-sign-in` | Settings of company sign-in; the secret or certificate is write-only (`credential`). A field left out stays |
| POST | `/admin/company-sign-in/mode`, `/try` | `{mode}`: `off`, `test` or `on` (`on` only after a try that worked, and with a LUMINA Admin by name); the address to try it at |
| GET | `/admin/audit` | Audit log: `entity` (several with commas), `project_id`, `action`, `actor`, `before_id`, `limit` |
