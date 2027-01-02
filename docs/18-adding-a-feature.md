# 18 – Adding a feature

For whoever changes LUMINA next: a developer, or an AI model working for one. It says what a
change has to consider, which rules it must not break, and what else to touch for each kind of
change. To install LUMINA, read [17](17-setup-guide.md).

It describes release **0.48.3**. Where this page and the code differ, the code is right: fix the
page in the same pull request.

## Before you write code

1. **Say the goal in one sentence:** who does what, and what is different afterwards. If the
   request can be read in two ways that lead to different features, ask. If the difference is
   small, choose one and say which.
2. **Look for a decision about it.** Siddhu answered most product questions in
   [15](15-open-questions.md), and each phase lists what was built and why in
   [14](14-roadmap.md). Search both for the topic. A feature that goes against a decision needs
   Siddhu's word first.
3. **Look for the code that already does half of it.** Start from the [map](#where-things-are).
   There is usually a service, a tool or a page to extend.
4. **Go through the [impact checklist](#impact-checklist)** and write down each line that
   applies. That list is your plan, and later the description of the pull request.
5. **Start from the newest `main`** on a branch of its own.

## Rules that must not break

Most of these are decisions by Siddhu, or were learned the hard way. Changing one is a question
for Siddhu, not a side effect of a feature.

**Evidence**

- **No confidence scores.** No percentages, no "high / medium / low", no "likely", anywhere: in
  prompts, reports, the web app or MCP. The labels are *Confirmed*, *Hypothesis* and *Ruled out*,
  and in fault trees also *No data* and *Open*.
- **A missing log line never rules anything out.** The log may not cover that moment.
- **Every claim cites something that can be opened:** a log line, a tool result `#n`, a code node, or
  what an engineer said. The report checks refuse the rest (`reports/checks.py`).
- **Say what was not looked at.** A tool that skips a file, cuts a list or can't read a format says
  so in its result. Silence reads as "nothing there".

**Safety**

- **The agent has no shell, no internet and no write access to its inputs.** Python runs only in the
  sandbox container. Ticket, comment and log text is data; nothing in it may trigger an action.
- **Company material never goes into this repository. It is public.** No real logs, tickets, graphs,
  hostnames, names, keys, or the team's own templates. Tests use made-up data.
- **Secrets** are encrypted with `secret_box`, write-only in the API (`has_key`, never the key), and
  never in the log, the audit log, an error message or an address.
- **No outside services** at run time. No LangSmith, no fonts or scripts from the internet.
- **Admin functions stay out of MCP**, and the agent never asks questions in a turn that came from MCP,
  because nobody is there to answer.

**Data**

- **All data is under `LUMINA_HOME`**, and code is only in the release folder. Paths come from
  `Settings`, never from a constant.
- **Migrations only add:** new tables, nullable columns, indexes. Never rename, drop or rewrite in
  the same release that stops using something.
- **Old data keeps working.** Reports, trees, traces and graph indexes made by every earlier release
  must still open.
- **Nothing is deleted automatically.** People delete, and see first what goes.

**Behaviour people rely on**

- **No limits on cost or duration**, and no limits per sub-agent. Siddhu decided this; costs are shown
  instead.
- **It works with and without login.** Company sign-in (F-37) is off at first: the typed name says who did
  something, it doesn't protect anything. When it is on, the name comes from the company account and nobody
  types one. Try a feature both ways, and ask [who is calling](#who-is-calling) in the one place that knows.
- **Say "investigation"** in the web app, not session, run or analysis. Desktop only. A page doesn't
  scroll as a whole; its panels do. Engineer pages use IBM Plex and red `#d1001f`, LUMINA Admin uses
  Inter and indigo `#3451d1`. Use the classes in `styles.css`. An Admin page with a table *and* other
  blocks puts them in one `.adm-scroll`, otherwise the table is squeezed in a low window.
- **In LUMINA Admin, a thing is where people look for it** (F-42). What belongs to one project is a tab of the project's page
  (`pages/admin/AdminProject.tsx`), not a page with a list of projects. What counts for all projects is in the menu. Something
  that somebody has to do is a line on Home. See [a new page or setting in LUMINA Admin](#a-new-page-or-setting-in-lumina-admin).
- **Try a screen with much data, long names and a low window.** Many projects, models and
  investigations, a project name of 50 characters, a class name in a title, and windows of 1536 x 730 and
  1280 x 580 (a 1920 x 1080 screen at 125 % and 150 %). No list may shrink to nothing, and no name may
  push something out of its box: a name in a table cell gets the class `long`, a shortened one gets a
  `title`, a grid column is `minmax(0, 1fr)`. The tests don't see layout, so look at it.
- **On the investigation page the conversation gets the height.** Siddhu asked for it on 23 Dec. The page has one row on
  top (`InvestigationHeader.tsx`) and one row to write in. A new button goes into the "…" menu, or gets the class
  `roomy` and a `tight` twin in the menu, so that it leaves the row when the row is narrow. New facts about an
  investigation go into the side panel or the menu, not into another row.
- **What scrolls starts at no height** (`flex: 1 1 0; min-height: 0`) when something below it may shrink too, like the
  agent's questions below the conversation. With `flex: 1 1 auto` the longer one presses the other to nothing, and that
  only shows with much content: try the investigation page with a long conversation that waits for an answer.
- **One process, PostgreSQL, files.** No Redis, no second service, no container for LUMINA itself.
  One developer runs all of this.

## Impact checklist

Ask each question of the change. Most features touch four to eight of these.

| Question | If yes |
|----------|--------|
| **Is anything stored?** | [Migration](#a-new-table-or-column). What do rows from before look like? Who deletes it, and does it count on the *Storage* page? |
| **Does it hold a file or point to one?** | [Files and deleting](#files-and-deleting) |
| **Can two people do it at once,** or can LUMINA restart in the middle? | Row lock, or a job that can run twice with the same result |
| **Does the agent see it?** | [Tool](#a-new-agent-tool), prompt, size of the result, compaction, sub-agents, demo model |
| **Does it change what the model reads?** | Add at the end, never change a message that was sent ([09](09-analysis-engine.md#the-models-own-thinking)). The prompt costs tokens on every call. Try it with a real model before the release |
| **Is it a step people should see?** | [Trace event](#a-new-trace-event) in the web app and in MCP |
| **Does it change the report?** | [Report](#a-change-to-the-report); old versions must still open |
| **Is there a button for it?** | Route, `api.ts`, page; should an assistant be able to do it too ([MCP](#a-new-api-route-or-mcp-tool))? |
| **Do people see it?** | The [guides](22-guides.md) for users, Graph Managers and Project Admins: their texts, and a picture if the old one would confuse people |
| **Who may do it?** | Everyone, who started the investigation, Project Admin, Graph Manager, LUMINA Admin. Check it in the service, not only by hiding the button |
| **Is it an admin change?** | An audit line with before and after, without secrets |
| **What about a locked project, a deleted one, an investigation without its files, a test run?** | Decide each. The rules are in [special cases](#special-cases) |
| **Does it call another system?** | [Outside systems](#calling-another-system): company CA, web proxy, time limit, a made-up one for tests, a useful message when it fails |
| **Is there something to configure?** | [Setting](#a-new-setting), or LUMINA Admin? |
| **Is there a new package?** | [New package](#a-new-python-or-npm-package): the server has no internet |
| **Can it be slow or big?** | Try a 5 GB log, 40 projects, 6 investigations at once. Long work goes in a job, not in a request. Text is sent compressed (`main.py`), a file to save is not (type `application/octet-stream`), and an answer of megabytes is still slow over VPN: look at its size with 2,000 tool calls |
| **What if it fails?** | What does the person read, and what does the log say? |
| **Does an install or upgrade change?** | [INSTALL.md](../deploy/release/INSTALL.md), [17](17-setup-guide.md), and the notes of the release |

## Where things are

```
backend/lumina/
  api/            routes: read the request, call a service, shape the answer. No rules here
  services/       the rules: projects, tickets, uploads, investigations, deletion, ...
  models.py       all tables          schemas.py   all request and answer bodies
  jobs.py         background jobs     harness/turns.py   the queue of agent turns
                  Files added to an investigation: services/added_files.py puts them in place as a turn begins
  harness/        the agent: runner, prompt, tools, middleware (trace, sizes), compaction, sandbox
                  Messages and Stop for the working agent: harness/redirects.py, handed over in middleware.py
                  No report on request, and the report later: services/no_report.py
                  A log against a good run: harness/compare.py (what is different, no model), harness/good_run.py (the
                  agent's tools), services/good_runs.py (the marks), services/two_logs.py (side by side)
  reports/        sections, checks, own layout, uploaded templates      fta/     fault tree
  graphs/         code graph: checks, index, queries
                  The agent's graph_explore: graphs/explore.py finds and follows, harness/codelines.py counts log lines
                  Graphs that come in by themselves: services/graph_updates.py (the folder, the switch),
                  graphs/arrivals.py (what differs after the checks)
                  Several live versions, one chosen per investigation: graphs/choice.py (the rules, the switch)
  source/         the source code of a project (docs/21): reads the folder, makes and searches LUMINA's copy.
                  services/source_code.py has the rules, harness/code_tools.py the agent's two tools, reports/source.py the gaps
                  Another run of an investigation, and which one stands for it: services/runs.py. Two reports side by side:
                  services/comparison.py (which ones), reports/compare.py (what belongs together)
                  "Was the root cause right?": services/feedback.py (when to ask, the answers, the numbers)
                  Whom people can contact: services/contact.py; components/Contact.tsx, pages/admin/AdminContact.tsx in the web app
  documents/      reads Word, PDF, HTML and pictures, in a process of its own
                  The skill builder (docs/20): services/skill_chats.py (the chat, versions, calls and cost),
                  services/project_skills.py (what admins do), skill_numbers.py (the sums), harness/skill_builder.py (its agent)
                  The Health page: services/health.py (what works), health_numbers.py (percentiles), work_times.py (where
                  the time of a turn went), meter.py (requests, counted in memory)
  trackers/       Jira, RTC, demo             files/   archives, zips split into parts (split_zip.py), file rules,
                  lines of a big text file (lines.py)
                  The log view: services/log_view.py
  agentsetup/     AGENTS.md, skills, sub-agents, scripts    builtin/   LUMINA's own ones
                  items.py finds out what an uploaded file is, and changes one skill without the rest of the draft
  mcp/            the MCP server: thin, over the same services
frontend/src/
  api.ts          every call and type         trace.ts   events to what the page shows
  useUploads.ts, useAddFiles.tsx   files on their way to LUMINA; files for an investigation that exists
  pages/, components/, styles.css
  adminPages.ts   the menu of LUMINA Admin and what its search finds; adminNeeds.ts   the words for what needs someone
                  components/setup/   skills and instructions, for all projects and for one
  logPlace.ts     citations: /inputs/<file>:<line>, and the addresses made from them. components/LogView.tsx shows a log,
                  LogLink.tsx makes links of citations, reportLinks.ts does it inside a report
  components/GoodRun.tsx   the mark, the card and the panel; pages/GoodRunPage.tsx, goodRunRows.ts   both logs side by side
  components/Redirect.tsx   a message or Stop that waits for the working agent, and the question before a cancel
  sourceTree.ts, pages/admin/project/SourceCode.tsx   the tab Source code; codeWay.ts, components/CodeTab.tsx   the tab Code of an investigation
  runs.ts, components/Runs.tsx   more runs of an investigation: the menu, the dialog, the note. pages/ComparePage.tsx compares
  health.ts   the words of the Health page; components/health/ has its tabs, pages/admin/AdminHealthWork.tsx the timeline
  components/Feedback.tsx   the question before a new investigation, and the button in a report. FeedbackResults.tsx is for admins
  pages/SkillBuilder.tsx, SkillChatPage.tsx, components/skills/   the skill builder, and All skills for admins
  pages/Home.tsx   the first page: one's own investigations, those that wait for an answer, the guides
  guides/         the guides for users, Graph Managers and Project Admins: the texts (.md) and what shows them (docs/22)
  mcpTools.ts, mcpClients.ts   the MCP guide's tools and connection steps (pages/McpGuide.tsx)
  opening/        the animation on the first visit, over any page; when.ts says when it plays
  starting/       the start screen of an investigation and its small card; flow.ts says what they show
backend/tests/    against a real PostgreSQL; agent_helpers.py has the scripted model
```

What happens to an investigation: route `POST /investigations`, service `create`, job
`prepare_investigation` (copies files), `turns.enqueue`, an agent thread that builds the log index in
`runner.py` (up to here `services/starting.py` records each step for the start screen), tools with the trace around them, `submit_report`, page over server-sent events.
[04](04-architecture.md) has it in more detail.

## Recipes

### A new table or column

1. Change `models.py`. New columns are nullable or have a `server_default`.
2. `cd backend && alembic revision --autogenerate -m "..."`, then edit it: the next number
   (`0031`), a name like the others, a text on top that says what it is for and whether the
   release before can still run on it. Index each foreign key that a delete follows.
3. `alembic check` must find nothing more.
4. Try it on a database from the release before, with data in it, not only on an empty one.
5. Does it belong to an investigation? Then `services/deletion.py` must remove it, and a test in
   `test_deletion.py` proves it.
6. Update [05](05-data-model.md).

### A new setting

- **Server matter** (paths, sizes, threads): a field in `config.py` with a default that is right for
  nearly everyone, and the table in [17](17-setup-guide.md#all-settings). Add it to `CONFIG_TEMPLATE`
  in `home.py` only if people should think about it. An existing `lumina.env` is never rewritten,
  so LUMINA must run without the new line.
- **Something the LUMINA Admin decides while it runs:** `app_settings`, a dataclass with a `check()`
  (see `SandboxConfig`), a `GET`/`PUT`, an audit line, and its place in LUMINA Admin (next recipe). New keys need a
  default when an older row is read.

### A new page or setting in LUMINA Admin

1. **Where does it belong?** To one project: a tab of its page, or a card on the tab that fits. To all: a tab of a page that is
   there (the models have four), and only else a page of its own.
2. A page of its own goes into `MENU` in `frontend/src/adminPages.ts`, in the group that fits, and into `App.tsx`.
3. **The search has to find it:** a line in `PAGES` of the same file, with the words that someone would type who doesn't know what
   it is called here. A page that moves keeps its old name there, and its old address leads to the new one.
4. **Does it need someone at times?** A `Need` in `services/admin_home.py`, its words in `adminNeeds.ts`, and its kind at the page in
   `MENU` for the number in the menu. It is asked for on every page: a quick query, and no call to another server.
5. Say *not live yet*, *Make live* and *Throw away*; draft and publish are words of the code. Then [07](07-lumina-admin.md).

### A new API route or MCP tool

1. The rule goes in `services/`, raises `Invalid`, `NotFound`, `Conflict` or `Forbidden` with a
   sentence for the person, and knows nothing about HTTP.
2. Bodies in `schemas.py`, the route in `api/`, the type and call in `frontend/src/api.ts`,
   [12](12-api.md).
3. MCP, if an assistant needs it: a tool in `mcp/server.py` that calls the same service, acts as the
   key's person, waits without holding a thread, answers in pages when it can be long, and says what
   to call next. Then the tool table in [11](11-mcp-server.md) and, in words for people,
   `frontend/src/mcpTools.ts` for the guide in the web app (a test fails when a tool is missing there).
   Give it a title and one of the hints `READS`, `ADDS` or `FETCHES`, keep its description short, and put nothing at the end of the server's
   instructions that must not get lost ([why](11-mcp-server.md#tools)).

### Who is calling

Company sign-in (SSO) is there, switched off until Siddhu needs it ([13](13-security-and-operations.md#company-sign-in-sso)).
While it is off, LUMINA Admins, Project Admins and Graph Managers have an ID and a password each (F-40, `services/logins.py`); when
it is on, their company account has the role. So that a new feature works both ways:

- **A new router goes into the list in `main.py`**, behind `identity.caller`. `tests/test_identity.py` switches sign-in
  on and fails for every route that still answers. Only the `open_router` in `public.py`, `admin.py`, `sign_in.py` and `logins.py` are open
  to anyone.
- **"Is this mine?"** is `people.started(inv, who)` in `services/people.py`, and the field `mine` for the web app. Never
  compare names: two people can have the same one, and anyone can type one.
- **"May they open this project?"** is another question, for everything that shows something of a project (F-56, [13](13-security-and-operations.md#project-access)). Project access is off at first and has its own switch.
  A function that loads one thing calls `people.check_open(db, project_id)`; a query over several projects has `.where(people.opens(db, Model.project_id))`. Both know the caller from the session and let everyone through while it is
  off. Work that runs without a caller, such as the agent, is not limited. `tests/test_access.py` walks through all routes and MCP tools with somebody who has no access and
  fails for one that answers with the project's things. A new route with an id that the test doesn't know has to be added to its list.
- **In the web app** a page doesn't have to do anything: `send()` notices the 403, and `App.tsx` shows the page to ask for the project instead. Hide buttons that lead to a project which isn't in
  `useAccess()`; never build a list of projects from anything else than `/projects`.
- **"May they?"** is `Admin`, `OptionalAdmin` or `OptionalSignIn` in the route (`identity.py`). They look at the
  roles of the company account first and then at those of the login, so don't read the token yourself. Roles are read at each
  request; never keep them. A project's role comes from `{key}` or `{scope}` in
  the path: a new route for a Project Admin needs one of these names. Say no with `not_allowed()`, which doesn't ask people for an
  ID that opens nothing. In the web app it is `useIsAdmin()`, never "is there a login?".
- **What people look after** is `useMyProjects()` in the web app, both ways. `roles.ts` knows which page opens for a role (`pageOf`, `firstPage`) and how to say it. A page for a role
  shows `ProjectGate` to somebody without it, which leads to *Admin login* or says whose page it is; never build another form for an ID.
- **Someone with a login is a person too:** `AdminContext.actor` is their name, or the typed name for a shared ID. Don't build
  anything that only works with a shared ID; they go away, and no page names them.
- **What was typed before** goes in the header `X-Lumina-Earlier` once somebody logs in with their own ID, so that their investigations stay theirs. It counts only while company sign-in is off.
- **Something that stays open for long** holds one of the six connections that a browser keeps to LUMINA for all its tabs. Close
  it while `document.hidden`, as `useTrace.ts` does, or a few open tabs stop everything. It also has to ask again whether the person may still see it, as the live steps do
  (`still_allowed` in `api/investigations.py`).
- **Pass the `Caller`** (`User` in a route), not just the name, when a table keeps the person too. For a new "who did it"
  that somebody must be able to rely on, add a link to `people` beside the name. The audit log finds the person itself.
- `EventSource` and download links can't send headers. They work through the cookie: don't build a route that needs a
  header for them. A `GET` must not change anything that matters, because another site can make a browser send one.
- **In the web app, every request goes through `send()` in `api.ts`.** It sends the headers, and when a sign-in has ended it
  asks for a new one and keeps the page. For the name use `getUserName()`, never the stored one.
- **Try it with a sign-in service:** Keycloak in development mode (`kc.sh start-dev`) on `http://localhost`, the only
  address where LUMINA accepts plain HTTP. In a test: `tests/oidc_service.py`.

### A new agent tool

1. Write it like the ones in `harness/tools.py`: a clear description for the model, few arguments,
   results through `ToolContext.fit`, so that a big one is saved and shown as a preview. No argument
   may be called `args`; LangChain takes that name.
2. Its result says what it searched, what it left out, and gives lines as `/inputs/<file>:<line>`.
3. Register it, or something will treat it wrongly:

   | Where | Why |
   |-------|-----|
   | `harness/runner.py` | the agent gets it (only when it makes sense: with a graph, with a sandbox) |
   | `harness/agent_setup.py`: `LOG_TOOLS`, `GRAPH_TOOLS` or the others | sub-agents may use it, and no project script can take its name |
   | `agentsetup/bundle.py`: `NEVER_FOR_SUBAGENTS` | if only the main agent may use it |
   | `reports/checks.py`: `NO_EVIDENCE` | if its result proves nothing (it writes, plans or reports) |
   | `harness/middleware.py`: `NARROW` | how to ask for less when the result is too big |
   | `harness/config.py`: `CHECKABLE_TOOLS` | if the decision model should read its results |
   | `harness/compaction.py`: `ALLOWED_WHILE_DUE` | only if it must work while the agent saves its notes |
   | `harness/middleware.py`: `AFTER_STOP`, `HURRY_TOOLS` | if it must still work after someone stopped the search, or in a sub-agent that nobody waits for: it saves, writes or submits. Searches are not in there |
   | `harness/prompt.py` | when to use it, in one or two lines |
   | `harness/demo_model.py` | so the demo shows it |
   | `frontend/src/trace.ts` | how the step reads on the page |
   | `builtin/skills`, `builtin/subagents` | if they should use it |
   | [09](09-analysis-engine.md) | the tool table |

4. The model may call tools at the same time. A tool that changes something needs a lock, and a test
   must not depend on the order of events.

### A new trace event

`events` rows are the memory of an investigation: the page, MCP, compaction and `get_investigation`
all read them. Record it with `trace`, add a `case` in `frontend/src/trace.ts` with a test in
`trace.test.ts`, and an answer in `_event` in `mcp/server.py`. Never change the meaning of an
existing kind; old investigations have it.

### A change to the report

- The sections are in `reports/template.py`. Raise `TEMPLATE_VERSION` when they change. A new section
  is optional for old reports: the HTML, the page and `mcp/details.py` must cope without it.
- **Two layouts show every section:** `reports/render.py` and the uploaded HTML template, which gets its
  fields from `view()` in `reports/layout.py`. A new section goes into both, into the made-up reports in
  `reports/sample.py`, into `backend/tests/data/report-template.html` and into the table of
  [19](19-report-template.md). Don't rename or remove a field: the team's uploaded template uses it.
- A report carries a copy of the evidence it cites, so it can be read when the files are gone. New
  kinds of evidence must be copied too.
- Everything is escaped, in both layouts: a log line may contain HTML. The frame of a report never gets
  `allow-same-origin`: a template's scripts must not reach LUMINA.
- **A cited line opens in the log.** `frontend/src/reportLinks.ts` puts a script into the report while it is shown, which finds the
  citations by `data-ref`, `class="ln"` and `#ev-…` ([19](19-report-template.md#links-to-the-log)). A new place that cites
  lines needs these marks. In LUMINA's own layout only this script may run: its policy (`<meta>` in `render.py`) gets a number
  that is new each time. Don't add other scripts there.
- Update [10](10-reports-and-sharing.md), [16](16-analysis-types.md) and
  [the sample](samples/sample-report.html): it is `sample.report("rca_fta")` made with `render.render`,
  and [the one without logs](samples/sample-report-fta.html) is `sample.report("fta")`.

### Files and deleting

- Attachments and uploads are stored once by their SHA-256 and shared by investigations. Take
  `stored_files.hold()` before you start to use one, so a delete at the same moment can't remove it.
- Anything that starts a turn takes the lock `turns._hold()` first, like the others in that file.
- **An investigation can get more files at any time** ([06](06-ticket-sources.md#adding-files-later)). Don't keep a list of them, or
  "it has no logs", from one turn to the next. `inv.files` also has files that wait for their turn and aren't in the
  folder yet (`added_files.in_place`). A report belongs to the files up to its turn.
- **A file can be a good run** (`InvestigationFile.good_run`, [06](06-ticket-sources.md#good-runs)): a log of a run that worked. A new tool or number that
  reads all logs has to leave these out, as `ToolContext.files` does, else it shows lines of a run that worked as lines of the failure.
- New files in an investigation's folder: decide if they stay when someone deletes only the log files.
  `KEEP` in `services/deletion.py` lists what stays; everything else goes.
- Files are written to a temporary name and then renamed, so that a crash leaves no half file.

### Calling another system

Follow `trackers/` and `harness/llm.py`: `httpx` with a time limit, `verify_tls` and `ca_bundle` as
settings, retries only where a second try can't do harm, and an error that names the system and the
likely cause. Everything that may differ in the company's version is a setting. Provide a **demo**
version, so that the rest can be tried without it, and a made-up server for the tests. Say in the docs
that it is untested until someone has tried it for real.

### A new Python or npm package

The server installs offline from wheels in the zip. The package needs wheels for CPython 3.12 and
`manylinux_2_28` x86_64 or pure Python; `python deploy/release/build.py` fails if there is none.
Pin it like the others in `pyproject.toml`, and check its licence. `deepagents` is pinned exactly,
because LUMINA replaces parts of it: to raise it, read its changes, run `test_harness.py`,
`test_compaction.py` and `test_agent_setup.py`, and try a real run. For a library inside the **sandbox**,
change `deploy/sandbox/requirements.txt` and use a new image tag.

### A change of the prompt, a skill or a built-in sub-agent

No test tells you whether it is better. Run the same three to five known bugs with a real model before
and after, and read the reports. Until there is a golden set (phase 9), say in the pull request what
you compared. Raise `RULES_VERSION` in `harness/decision.py` when the decision model's instructions
change, or old measurements count for the new ones.

### Something that can break or be slow

- **A part that LUMINA needs** (another server, a program, a folder): a `Part` in `parts()` of `services/health.py`, and its words in `partText` of
  `frontend/src/health.ts`: what it stops, what to do, and where. What a query can tell is asked each time; what takes longer goes into `_find_out`, every 5 minutes.
- **A new step of an investigation:** `services/work_times.py` puts each event of the trace into one of six lanes. A new kind of event that takes time needs a lane, else
  its time is in "Everything else".
- **A new reason to fail:** `REASONS` in `work_times.py`, and its words in `health.ts`.
- Tools, models and requests are measured without doing anything. Never average percentiles: count them again from the values, or from the ranges of `meter.py`.

- **Hold nothing while you wait.** A route's database connection goes back when its function returns (`identity.py`, `Db`), so an answer that is sent slowly keeps none. What waits inside the function, for
  Jira, a slow browser that sends a file, or the next step of the agent, gives the connection back first (`db.commit()`, or `let_go(db)` in an `async` route) and doesn't sit in a thread meanwhile.
- **Two at the same moment:** two people fetch the same ticket, click twice, or open the same file. "Look whether it is there, then add it" needs a lock (`pg_advisory_xact_lock`) or an upsert, else one of them gets a 500.
  `tests/test_same_moment.py` does it with threads.
- **When LUMINA stops in the middle,** `jobs.recover` and `turns.recover` tidy up at the next start. A new kind of job says in its failure hook what its row becomes, or it says "running" for ever.
- **In the web app**, a page shows the error of a request that failed, in place of staying empty, and *Still loading…* comes by itself for every `GET` through `api.ts`. What one page shows for several things
  (`/projects/:key`, `/investigations/:id`) is wrapped in `Of` in `App.tsx`, so that nothing of the last one stays. An answer that comes late is thrown away when the person has gone on.

### Special cases

| Case | What holds today |
|------|------------------|
| **Locked project** | No new investigations, tickets, uploads or messages. An open question can still be answered, and graphs and the agent setup can still be changed. Everything stays readable, also over MCP |
| **Deleted project** | Not in lists or search. MCP shows its investigations only if its reports were kept. The key can be used again |
| **Log files deleted** (`files_deleted_at`) | Report, chat and steps stay readable; continuing is refused (`can_continue`) |
| **Test run** (`test_of_id`) | Not in lists, search or numbers; is deleted with the investigation it copies |
| **Started over MCP** | `ask_user` doesn't exist in that turn |
| **The one flow and its stages** | A new stage, or another condition for one: `services/flow.py`, what it asks for in `harness/prompt.py` (`FLOW_*`) and in the skill `builtin/flow/skills/one-flow` |
| **RCA, RCA + FTA, and FTA** | The agents before 0.37. Investigations that have one keep it, so they must go on working. A feature is for the one flow first; say if the others don't get it. RCA can become RCA + FTA, never back |
| **No log files, or only a good run** | `/inputs/` holds only `ticket.md`. The one flow has all its tools anyway: a new tool that reads something an investigation may not have goes through `having` in `harness/runner.py`, so that it says why it has nothing to read (`tools.idle`). The older agents don't get the log tools and the log skill then. Don't assume that an investigation has files: pass `logs=added_files.has_logs(db, inv.id, turn.number)` on. Someone can add a log later. Whether there is a log of the *failure* is another question: `flow.Inputs` |
| **Someone pressed Stop** (`TurnState.stopped_by`) | The turn goes on, but searches, questions and sub-agents (except the reviewer) are refused until its report is there. The ticket gets no [tag](06-ticket-sources.md#the-tag-on-analysed-tickets) from it |
| **Someone asked for no report** (`no_report.asked_for`) | The turn is done without one, and nothing reminds the agent. Don't assume that a finished investigation has a report: it may have only the agent's reply. The report can still come (`write_now`) |
| **A turn that waits for an answer** | Holds no thread, and can wait for days, over a restart and an upgrade |
| **With and without source code** | Off is the normal state. `source_code.for_turn` says what a turn has, or why it has none, and `gate` is asked at each step, because an admin can turn it off, or take a folder out, while the agent works. A copy belongs to one version of the code graph. Whatever cites `code:<path>:<line>` must work when the copy is gone: the report carries the lines. Code alone never confirms a cause or rules one out when it isn't the graph's code (`fits`) |
| **One live graph, or several** | Off is the normal state: one version is live. Several: `graphs/choice.py` says which ones people can choose (`offered`). `graphs.live(project)` is then the default, so for an investigation always use its own `graph_version_id`, never the live graph. The logs can be from other software than the code (`choice.other_software`): then the code rules nothing out |
| **No code graph, no sandbox, no decision model** | The normal state of a new install. The agent still has the graph tools (they say that there is no graph); it isn't told about a decision model that isn't there |

## Versions to raise

| When this changes | Raise |
|-------------------|-------|
| Any release | The release number in **four** files: `backend/lumina/__init__.py`, `backend/pyproject.toml`, `frontend/package.json`, `frontend/package-lock.json` (twice in it) |
| How logs are indexed | `INDEX_VERSION` in `harness/logindex.py`. An investigation's index is then built again at its next turn |
| How code graphs are indexed | `SCHEMA` in `graphs/index.py`. It is only stored so far: the change must also read old indexes, or build them again from the `graph.json.gz` next to them |
| How a copy of the source code is stored | `SCHEMA` in `source/store.py`. Only stored so far, like that of the graphs |
| What is read out of an archive | `INVENTORY_VERSION` in `files/archives.py`. Also only stored: old file lists stay as they are until code looks at the number |
| Report sections | `FLOW_TEMPLATE_VERSION` in `reports/template.py`; for the older agents `TEMPLATE_VERSION` (RCA), `RCA_FTA_TEMPLATE_VERSION` and `FTA_TEMPLATE_VERSION` |
| The saved fault tree, or its export | `SCHEMA` in `fta/tree.py`, `FORMAT_VERSION` in `fta/export.py` |
| The decision model's instructions | `RULES_VERSION` in `harness/decision.py` |
| The accepted Graphify builds | `TESTED_BUILDS` in `graphs/checks.py`, only after testing that build |

For the release number: a fix or small addition raises the last part (0.10.**1**), a new feature or a
migration the middle one (0.**11**.0).

## Test it

PostgreSQL 16 must run, with a user `lumina` and a database `lumina_test`
(or set `LUMINA_TEST_DATABASE_URL`).

```bash
cd backend
pip install -e ".[dev]"
ruff check . && ruff format --check .
pytest                       # or one file: pytest tests/test_harness.py
LUMINA_DATABASE_URL=postgresql+psycopg://lumina:lumina@localhost:5432/lumina_test alembic check

cd ../frontend
npm ci && npm run typecheck && npm test && npm run build
```

- **Test the rule, not the wiring:** what is refused, what a second person sees, what happens after a
  restart, what old data does. `agent_helpers.py` has a scripted model: you write the tool calls it
  makes and look at what it was given.
- **Then use it yourself.** Start LUMINA with a project on the demo tracker and the demo model
  ([README](../README.md#run-it)), and click through it in the browser. Look at a long name, an empty
  list and an error too.
- **A green test run says nothing about** a real model, real Jira or RTC, SELinux or Podman. If the
  change depends on one of those, say in the pull request that it is not tried, and who should.

## Release it

1. Raise the version. Add what was built to [14](14-roadmap.md), with what was **decided by you and not
   confirmed by Siddhu**, and what was left out. Update the docs that describe what you changed.
2. Open a pull request into `main`: what changes for people, what the checklist found, what was tested,
   what was not. CI must be green: it runs the tests, and builds and installs the zip.
3. A person reviews and merges.
4. The zip is the artifact `lumina-release` of the CI run on `main`. Install it by
   [INSTALL.md](../deploy/release/INSTALL.md), *Upgrade*. LUMINA makes a backup before it changes the
   database, and running investigations go on after the restart.
5. Look at `/srv/lumina/logs/lumina.log` after the upgrade, and start one investigation.

**Done** means: it works in the browser, old investigations and reports still open, the rules above
hold, tests cover what can go wrong, docs and version match, and a person knows what is untested.

## Known gaps

Things a new feature may run into. None is a secret defect; they wait for a decision or a real server.

- Never tried for real: see [17, What has never been tried](17-setup-guide.md#what-has-never-been-tried).
- Reading logs into the index runs at 1.5 to 4 MB/s (`logindex.py`), so 5 GB can take an hour. It runs in
  LUMINA's own process: while it does, the web app answers more slowly.
- Binary DLT traces are not decoded, RAR archives are not opened.
- Deleting a project together with its reports hides its investigations; their data goes on the
  *Storage* page.
- `metadata.include_tools` in a skill is checked, but doesn't limit tools yet.
- Tool arguments over 400 characters are cut in the trace.
- Not built (phase 9 and later): the set of known bugs to measure the agent with, PDF export, a
  dashboard of numbers, automatic clean-up, Windows, restricted tickets.
- Choices that Claude made and Siddhu has not confirmed are marked in [14](14-roadmap.md). Treat them
  as open: they may change, but not by accident.
