# 05 – Data model

**As built, release 0.48.2** (migration `0036`). The tables are in
`backend/lumina/models.py`, which has the full list of columns; this page says what each is for. A new
table or column: [18](18-adding-a-feature.md#a-new-table-or-column).

## Relationships

```
Project *─0..1 Tracker                       (a Jira or RTC connection, shared by projects)
Project 1─* Ticket 1─* TicketAttachment ─┐
Project 1─* Upload ──────────────────────┴─▶ StoredFile   (each different file once, by SHA-256)
Project 1─* GraphVersion                     (one is live)
Project 1─0..1 GraphInbox, 1─* GraphArrival  (graphs that come in by themselves)
Project 1─0..1 SourceSettings; GraphVersion 1─* SourceCopy   (one is used; docs/21)
Project 1─0..1 AgentConfig 1─* AgentConfigVersion      (+ one global AgentConfig)
                AgentConfig 1─* ScriptApproval
Project 1─* Investigation *─0..1 Ticket
Investigation 1─* InvestigationFile ─▶ StoredFile
Investigation 1─* Turn 1─* Event, ModelCall, Question, OutputCheck
Investigation 1─* Report 1─* ReportView, FeedbackAnswer      (v1, v2, …)
Investigation 1─* WorkTime *─0..1 Turn, 1─* StepTime      (how long it took)
Investigation 1─0..1 FeedbackQuestion        (was the root cause right?)
Investigation 0..1─* Investigation           (test runs, test_of_id)
Investigation 0..1─* Investigation           (runs of the same problem, run_group_id)
Project 1─* ProjectComponent, ProjectDocument          (what the skill builder knows)
Project 1─* SkillChat 1─* SkillChatItem, SkillVersion  (one skill per chat)
Project 1─* AccessRequest *─1 Person         (who asked to open it, and the answer)
Project 1─* SkillUsage                       (what building skills used; stays without the chat)
Project 1─* CodeQuestion *─0..1 GraphVersion, Investigation
```

## Tables

**Set up by admins**

| Table | What it holds |
|-------|---------------|
| `projects` | Key, name, tracker type, its Jira or RTC connection (`tracker_id`) and ticket prefixes, default model, whether people may pick an older agent (`agent_choice`, off at first; `default_agent` is only there for going back to 0.36), the model that new skills start with (`skill_model_id`, empty: the default one), the tag for tickets whose analysis is done and whether LUMINA adds it by itself (`ticket_tag`, `auto_tag`; empty and off at first), status (`active`, `locked`, `deleted`), whether a deleted project's reports were kept, file rules, the decision model's mode. (`graph_password_hash` and `admin_password_hash` hold the shared passwords from before 0.21, only for going back to 0.20) |
| `trackers` | Jira and RTC connections, kept once for all projects: name, address, login type, user, **encrypted** secret, CA file; mode `live` or `demo`; whether people may post report summaries with it (`post_summaries`, off at first) |
| `tracker_connections` | The same per project, as 0.19 kept it. Not read any more, only there for going back to 0.19. When a login changes, its old copies are removed |
| `llm_endpoints` | Where models are called: name, API style (`azure`, `openai`, `anthropic`), address, key (encrypted), API version, CA bundle, timeout, where the cost is in an answer ([09](09-analysis-engine.md#llm-endpoints)) |
| `llm_models` | Name, deployment, provider (`proxy`: behind an endpoint, `demo`), its endpoint (`endpoint_id`), effort level (empty: none is sent, [09](09-analysis-engine.md#effort-level)), context window, soft and hard limit, enabled |
| `agent_configs`, `agent_config_versions` | The draft and the published versions of a bundle: `AGENTS.md`, skills, sub-agents, docs, scripts. One global, one per project. `off`: the skills of a project that an admin turned off, which stay in the bundle |
| `project_components` | The parts of a project's software ([20](20-skill-builder.md#components)): name, other names, code folders, log tags, chapters, what each does, what it gets from and gives to others. (`decided` is from before 0.36, when people were asked if a component belongs in the list) |
| `project_documents` | What the skill builder reads, such as the SWAD: number (`D1` in a source), label, file name, `status` (`reading`, `scanned`: a model still has to read its pictures, `ready`, `failed`), what came out of it (pages, chapters, pictures, what couldn't be read). The file, its text and pictures are in `data/documents/<id>`. The row stays when it is removed (`removed_at`) |
| `skill_chats`, `skill_chat_items` | A chat of the [skill builder](20-skill-builder.md): the skill's name and component, who started it, the version in use, the model that people chose (`model_id`), if an admin's decision is `news` for them; and everything in it in order (`user`, `say`, `ask`, `steps`, `state`, `error`) |
| `skill_usage` | One row for each answer in a skill chat: what it was about (`step`: `build`, `answers`, `files`, `message`, or `earlier` for everything before 0.36), the model, calls, tokens in, from the cache and out, cost. Counted while LUMINA works. It stays when the chat is thrown away, then with the skill's name and who started it. The same columns in `skill_chats` are from before 0.36, only for going back |
| `skill_versions` | The versions of that skill: sections with their lines and a copy of what each source says, `status` (`draft`, `waiting`, `rejected`, `approved`), who sent and who decided it, the note and the reason. The agent reads the skill from `agent_config_versions`, where approving puts it |
| `script_approvals` | The LUMINA Admin's yes or no to one exact script (by SHA-256) |
| `graph_versions` | One uploaded code graph: status, date and version of the code, checks, counts, comparison with the live one, who made it live. `offered`: people can choose it although it isn't the live one, which is the default ([08](08-graphify.md#several-versions-at-the-same-time)). The row stays when the files are deleted |
| `graph_inboxes` | What a project says about graphs that come in by themselves ([08](08-graphify.md#new-graphs-by-themselves)): stay on the live one (`hold`, who and when), the number up to which someone has read what was wrong, after how many days without a new graph to say so, when LUMINA looked last, why the last file couldn't be taken. No row: the defaults |
| `graph_arrivals` | Every graph that came in by itself: file, size, what `graph-info.json` said, and what LUMINA did: `live`, `same` (the code of a version that is there already, so it got none of its own), `waiting`, `stopped`, `kept` |
| `source_settings` | If the agent gets the [source code](21-source-code.md) of the project: on or off, the folder on the server, the folders that stay out, who changed it and when. No row: off |
| `source_copies` | LUMINA's copies of the source code, each for one version of the code graph: status (`checking`, `ready`: waits for a person, `used`, `failed`), if it is the code of the graph (`fits`), what a look at the folder showed (`found`: files, lines, commit, statements on their line, the folders), and the reason when it is used although it doesn't fit. At most one of a version is `used`. The code itself is in a file next to the graph |
| `app_settings` | Settings for the whole instance as key and value: limits, sandbox, decision model, company sign-in (secret encrypted) and its last try, project access on or off, the last test of each LLM endpoint (`llm_endpoint_test:<id>`), several versions of a code graph at the same time (`graph_choice`), whom people can contact (`contact`) |
| `logins` | The ID and the hashed password of a person: one row at most for each. `must_change`: a LUMINA Admin made the password, and it opens only the form for a new one. `shared`: carried over from the time of one password for everyone |
| `admin_sessions`, `mcp_keys` | Sign-ins with an ID and a password (`person_id` says whose; empty for those from before 0.21, which open nothing), and MCP keys, both only as SHA-256. A key made while people sign in has its person (`person_id`). Who makes keys then is the setting `mcp_keys` in `app_settings`: everyone for themselves, or only LUMINA Admins |
| `audit_events` | Who changed what, with before and after |
| `people` | Someone with a login or a company account: `issuer` and `subject` together, name, e-mail, blocked or not. Without a company account `issuer` is `lumina`. Everyone who only runs investigations is here only once [company sign-in](13-security-and-operations.md#company-sign-in-sso) is switched on. Never deleted |
| `sign_ins` | One browser of a person that signed in with a company account: only the SHA-256 of its cookie, when it began, when it ends or was ended |
| `person_roles` | What a person may do beyond everyone: one role for LUMINA as a whole (`project_id` empty: LUMINA Admin) and one per project (Project Admin, Graph Manager or User). While [project access](13-security-and-operations.md#project-access) is on, a role in a project is what opens it. A role that was taken away is deleted; the audit log keeps it |
| `access_requests` | Who asked for which project, with their words, and what became of it: `waiting`, `given`, `declined` or `taken_back`, by whom, when, the reason of a no, and when the person closed the note about it. One person has at most one waiting request per project |
| `typed_names` | A name that was typed before, and the person a LUMINA Admin said it belongs to. No row of an investigation is rewritten |

**Work**

| Table | What it holds |
|-------|---------------|
| `tickets`, `ticket_attachments` | The last fetched state of a ticket, with the software `versions` that it names (null: never asked, because choosing is switched off); each attachment and its download. `parts`, on the one that stands for a [split zip](06-ticket-sources.md#split-zips): what its download was put together from (`[]`: looked at, and it is complete alone) |
| `uploads` | Files from someone's PC, sent in pieces. `parts`: names and sizes of the parts of a [split zip](06-ticket-sources.md#split-zips), which is one upload. `error`: why those are no zip |
| `stored_files` | One row per different file in `data/files`, and whether LUMINA has looked inside |
| `investigations` | Ticket or description, extra request, agent (`rca`, `rca_fta`, `fta`), model, status, who started it and how (web or MCP), totals of cost and tokens, last root cause and label, graph version, the software that its logs are from (`logs_versions`, null when nobody could choose), how far its start is (`start_progress`, null before 0.18.0 and for test runs), who deleted its log files and when. When it was [run again](09-analysis-engine.md#run-again): `run_group_id` (the id of the first run; empty as long as there is only one), `run_number`, `run_stands` (exactly one run of a group stands for it in lists and on the dashboard), and `run_from` (what a later run got from the one it was started from: its id and number, the ticket's text, what people had written) |
| `investigation_files` | Each input: where it came from, the path inside its archive, the path the agent sees, why it was suggested. For a file that was added later also: the turn it came with (`turn_id`), who added it and when, the missing item it is for (`gap`), and the turn in which the agent heard of it (`told_turn_id`; empty: the next turn takes care of it). All of this is empty for the files of the start. `good_run`: a log of a run that worked, and `told_good_run`: what the agent heard last about that ([06](06-ticket-sources.md#good-runs)) |
| `turns` | One run of the agent, from a message to its reply: number, kind (`start`, `message`, `retry`), channel (web or MCP), status, setup versions, error. This table is also the agent's queue |
| `redirects` | What the starter or an admin told the working agent: a message (`message`) or Stop (`stop`), by whom, for which turn, and what became of it: `waiting`, `read`, `taken_back`, `next_turn` (the agent was done before it read it), `not_needed` (the same for a Stop). `dont_wait`: the sub-agents were told to stop for it ([09](09-analysis-engine.md#redirecting-the-agent)) |
| `events` | The trace: every message, model call, tool call, result, plan and question in order |
| `questions` | What the agent asked, and the answer |
| `model_calls` | Tokens, cost and time of each call, also of sub-agents |
| `output_checks` | What the [decision model](09-analysis-engine.md#decision-model) said about a tool result, and whether that was wrong |
| `reports` | One version of a report: the checked sections, a copy of the cited evidence, label, root cause, template version, which HTML template drew it. Never changed afterwards |
| `ticket_posts` | Comments that LUMINA wrote to a ticket because a person pressed *Post*: which report version, ticket, who and when, the text that was sent, the comment's id and address, and `state`: `sending`, `posted`, `unsure` (the server gave no clear answer). Go with their report ([06](06-ticket-sources.md#comments-that-lumina-writes)) |
| `ticket_tags` | What became of the project's tag on the ticket ([06](06-ticket-sources.md#the-tag-on-analysed-tickets)), one row per report for the last try: ticket, tag, `state` (`adding`, `added`, `there`: the ticket had it already, `failed` with the `error`), who added it (empty: LUMINA by itself) and when. Go with their report |
| `report_layouts` | HTML templates for reports, uploaded by the LUMINA Admin ([19](19-report-template.md)). Which one is live is in `app_settings` |
| `report_views` | Who opened or downloaded which version |
| `feedback_answers` | Was the root cause right ([07](07-lumina-admin.md#root-cause-feedback))? `verdict` is `right`, `partly` or `wrong`, with what it really was, by whom, when, for which report version, and if it was the question, the button in the report, or an AI assistant that asked (`place`). One row per person and report version, changed when they change their mind. The newest one of an investigation counts |
| `feedback_questions` | How often LUMINA asked the starter about an investigation, when last, and the reply when it wasn't an answer: `later` (*Don't know yet*), `skip`, or empty (closed without a reply) |
| `code_questions` | Questions of *Ask the code*, which was taken out in 0.31.0 ([08](08-graphify.md#ask-the-code)). Nothing writes or shows them now; only their cost still counts in the project's. The question, who asked, the graph version and model, the answer (sentences, code, links), cost and tokens, and how many log lines of an investigation fit it. The lines themselves are in that investigation's folder |
| `jobs` | Background work and its state |

**Health** ([07](07-lumina-admin.md#health))

| Table | What it holds |
|-------|---------------|
| `work_times` | One row for each turn that ended with a reply or a failure, and for files that couldn't be prepared: how long it took in all, and how much of it was waiting for a place, files, index, model, tools and report. The time until a person answered is in none of them. If it failed, the `reason` (`model`, `limit`, `key`, `request`, `setup`, `files`, `disk`, `stopped`, `other`) and the message. Counted from the trace once the turn has ended (`services/work_times.py`) |
| `step_times` | One row for each tool call, each model call without an answer, each test of a model by an admin, and each model call of the skill builder: which one, how long, and what was wrong. A model call with an answer is in `model_calls`. The trace has all of this too, but together with what each step showed, so counting there would read everything |
| `request_times` | How long requests took in one quarter of an hour, for the pages and the API (`web`), MCP (`mcp`), the database (`db`), each Jira and RTC (`tracker:<id>`), and how often an LLM endpoint said "too many requests" (`limited:<model>`). Not one row per request: how many fell into each range of time (`ranges`), because percentiles can't be added up (`lumina/meter.py`) |
| `health_checks` | What LUMINA found every 5 minutes: CPU, memory, busy places, connections to the database, free disk, and the state of each part |

The first two go with their investigation. The other two hold nothing about people or tickets, about 700 rows a day together,
and stay, like everything in LUMINA. The upgrade counts the last 61 days of older investigations from their trace.

**Releases**

| Table | What it holds |
|-------|---------------|
| `releases` | Each release that has run on this data |
| `release_heartbeats` | The processes that are alive now, so that two releases never run together |

## Names and people

Who did something is kept as the name they typed. Seven tables also have a link to `people` beside that name, empty as
long as nobody signs in: `investigations.started_by_id`, `turns.requested_by_id`, `questions.answered_by_id`,
`report_views.viewer_id`, `investigation_files.added_by_id`,
`code_questions.asked_by_id` (not used now) and `audit_events.actor_id`. An old row keeps only its typed name, because nobody checked it. A LUMINA Admin
can say whose it is (`typed_names`); that changes who may cancel and delete, not the row.
The other names (who uploaded, who deleted the files) are only shown; for deletes, the audit log has the person.

## Statuses

| Of | Values |
|----|--------|
| Investigation | `preparing`, `queued`, `running`, `waiting` (for an answer), `completed`, `failed`, `cancelled` |
| Turn | `queued`, `running`, `waiting`, `done`, `failed`, `cancelled` |
| Graph version | `receiving`, `checking`, `checked`, `live`, `retired`, `failed`, `deleted` |
| Root cause | `confirmed`, `hypothesis` |
| Request for access | `waiting`, `given`, `declined`, `taken_back` |

## Not in the database

The log index, the agent's conversation, its notes, the full tool results, code graphs and the files
themselves are in the central folder ([04](04-architecture.md#what-is-stored-where)). A backup needs both.

## Has this ticket been investigated before?

LUMINA looks for investigations with the same project and ticket key (a link is turned into the key first,
upper and lower case don't matter). Test runs and deleted investigations don't count, and the runs of one investigation count once. An investigation
without a ticket is never a repeat.
