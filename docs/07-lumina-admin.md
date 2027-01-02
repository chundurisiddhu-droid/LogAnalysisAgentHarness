# 07 – LUMINA Admin

**As built, release 0.48.4.** The admin area of the web app, at `/admin`. Setting everything up in order:
[17](17-setup-guide.md).

## Pages

The menu on the left has the pages in groups. Above it is a box that finds a page, a project or a setting, also by the name
that a page had before 0.26 (try *agent setup*).

| Group | Page | What for |
|-------|------|----------|
| | **Home** | What needs you, with a button that goes there; the usual jobs, such as *Upload a skill*; how much each project was used in the last 30 days; the last changes |
| | **Health** | What works and what doesn't, what failed and why, how long everything takes, with p50, p95 and p99. [Below](#health) |
| | **Projects** | All projects. A click opens [the project's page](#a-projects-page), which has everything about it |
| | **All skills** | The skills of all projects: what people built in the [skill builder](20-skill-builder.md) and waits for approval, and a switch for each skill in use. [Below](#all-skills) |
| | **Root cause feedback** | If the agent's root causes were right, as people say once they know the real one. [Below](#root-cause-feedback) |
| | **Guides** | Step by step, with pictures: the work of a Project Admin and of a Graph Manager. They have theirs in a tab *Guide* on their own pages ([22](22-guides.md)) |
| | **Contact** | The names, e-mail addresses and the text that everyone sees with *Contact* at the bottom of the sidebar. *Preview* shows it before it is saved |
| For all projects | **Skills and instructions** | What the agent knows in every project. [Below](#skills-and-instructions) |
| | **Python scripts** | *Approvals*: yes or no to one exact Python file. *Where scripts run*: the Python sandbox, its engine, image, limits and a test. Off at first |
| | **Report template** | The HTML file that decides how new reports look: upload, preview, make live, go back ([19](19-report-template.md)) |
| Connections | **Jira and RTC** | The servers that tickets come from, each with its login, kept once for all projects, and since when one doesn't work. [Below](#jira-and-rtc) |
| | **New code graphs** | Lets the job that builds the code graphs hand them to LUMINA: the switch, how every project stands, and the text for the team that builds them ([08](08-graphify.md#new-graphs-by-themselves)). Off at first. *Several versions at the same time*: people choose the software version when they start an investigation ([08](08-graphify.md#several-versions-at-the-same-time)). Off at first too |
| | **Models** | *Models* with their context window, limits and [effort level](09-analysis-engine.md#effort-level), which a button tries. *Endpoints*: where LUMINA reaches them, each with its address and key. [Below](#llm-endpoints). *Long investigations*: sizes of tool results, calls before compaction. *Decision model*: a small model that reads big tool results before the agent, off, watch or on per project, its numbers and its wrong answers ([09](09-analysis-engine.md#decision-model)) |
| Access | **People** | Who looks after LUMINA and its projects: adding someone with an ID and a password, roles, blocking. With company sign-in also whose an earlier typed name is. With project access also the tab *Access requests*. [Below](#people) |
| | **MCP keys** | The keys that people's AI assistants use LUMINA with, each shown once; they can be revoked. An admin makes them, or with company sign-in the people themselves. [Below](#mcp-keys) |
| | **Company sign-in** | Single sign-on (SSO) with the company's own accounts: off, test or on, the values from the IT team, and a try ([13](13-security-and-operations.md#company-sign-in-sso)). A second switch, *Project access*: people open only the projects they were given access to ([below](#project-access)). Both off at first |
| Server | **Storage** | Free disk space, deleting old investigations, unused downloads ([13](13-security-and-operations.md#freeing-the-disk)) |
| | **Audit log** | Who changed what, before and after; also for one project or one person |

At the bottom of the menu: who you are, *Sign out*, *My password* (you stay signed in; every other sign-in with your ID ends),
the release, and the way back to LUMINA.

**A number in the menu** says how much on that page needs someone. Everything that is broken counts at *Health*, also a Jira or a full disk. What belongs to one project, such as a missing code graph, is
on Home, and has a dot on the tab of the project's page.

**The addresses from before 0.26** (`/admin/agent-setup`, `/admin/sandbox`, `/admin/decision-model`, `/admin/projects/<ID>`) lead to the new ones.

### What needs you

LUMINA looks again each time a page of LUMINA Admin opens (`services/admin_home.py`), and calls nothing outside the server for it. First comes
what is wrong on the [Health](#health) page, each with *What to do*. Then what stops
work: no model, a model without an endpoint, an endpoint without an address, new code graphs that can't come in.
Then what waits for someone: a skill or a change of one that somebody sent, scripts to approve, a code graph that a check stopped or that isn't live yet, an endpoint without a key. Then what is good to know: a project without a code graph or without a connection, and changes of skills that nobody made live.

## Health

`/admin/health`, only for LUMINA Admins. Siddhu, 27 Dec: "We have to add open telemetry or something like that", then "design Health page" and "include p99
and p95 and other stuff as well". LUMINA measures itself: no other service, nothing leaves the server, and **LUMINA sends no mail**. If LUMINA or its database is
down, this page is down too, so the server's own monitoring should ask `/api/v1/health` ([13](13-security-and-operations.md#operations)).

LUMINA looks at every part each 5 minutes (`services/health.py`), and at once with *Check now*. An open page reads the state again every 30 seconds, as long as
somebody sees it.

| Tab | What it shows |
|-----|---------------|
| **Now** | *Doesn't work*, *Needs a look* and *Works*, each part with its last 24 hours. A click says what it stops, what to do, and has the button that goes there. Beside it: what runs this moment and in which step, and the last 24 hours in short |
| **What failed** | Investigations that failed, by reason, each with *Try again* and *Where it stopped*. Beside it what went wrong without stopping one: tool errors, scripts that ran too long, tags that aren't on their ticket, attachments that weren't downloaded |
| **How long it takes** | The usual time of an investigation, the slow ones, where the time goes beside the time before, the longest investigations, models and slowest tools |
| **All numbers** | Number, p50, p95, p99, longest and errors of each step, model, tool, Jira and RTC, the pages and the API, MCP and the database; a click on a row shows it over time. CPU, memory, busy places, connections to the database. Tokens per second, tokens read, how much came from the cache, and how often an endpoint said "too many requests" (429) |

The last three have a period (24 hours, 7 or 30 days) and a project, both also in the address. A click on an investigation shows it as a timeline
(`/admin/health/work/<number>`): each step, each sub-agent, and how long similar ones take.

**p50** is the usual time: half are faster. **p95** and **p99** are the slow ones: 95 or 99 of 100 are faster. With fewer than 100 values p99 is in
italics, because then it is only a hint. Brown means a third longer than in the time before, and only if there are enough values to say so.

### What LUMINA looks at

| Part | Doesn't work | Needs a look |
|------|--------------|--------------|
| Each **Jira and RTC** | The last sign-in or request failed. LUMINA signs in every 5 minutes, but not while the login is refused, because that could lock the account: an admin presses *Test now* | |
| Each **model** | A call got no answer, and none came since. Judged only by the work of the agents and of the [skill builder](20-skill-builder.md), never by test questions, because those cost money | An answer takes three times as long as usual |
| **Disk** | Less than 1 GB is free | At the pace of the last 30 days it is full in 14 days, or less than 5 % or 5 GB is free |
| **LUMINA** | | 5 of 100 requests take longer than 2 seconds |
| **Server** | | More than 90 % of the memory is used, for 15 minutes |
| **Database** | If it doesn't answer, no page opens | |
| **Python sandbox** | Its engine or image is missing | |
| **New code graphs** | | One waits for someone |
| **Backup of the database** | | The newest dump in `backups/` is older than 2 days |
| **Investigations** | | One shows no step for 20 minutes, one waits for a place for 30 minutes, or 3 failed within an hour |

*When to warn* changes these limits. What doesn't work always shows. A part that is switched off, or that nobody used, is grey.

When a model works again, or the disk has room again, the page offers *Try all again* for the investigations that failed because of it in the last 24 hours. LUMINA doesn't
start them by itself.

## A project's page

`/admin/projects/<KEY>`, with a tab and an address for each part. *Go to* changes to another project and stays on the same tab.

| Tab | What for |
|-----|----------|
| **Overview** | What the project has and what is still open, each with a button; its use in the last 30 days; the last changes |
| **Tickets and files** | The Jira or RTC connection, the ticket keys that are its own, the [tag on analysed tickets](#the-tag-on-analysed-tickets), and which files of a ticket are ticked for the agent |
| **Code graph** | Upload, checks, make live, go back; with several live versions also which one is the default, and taking one out of the list ([08](08-graphify.md)) |
| **Source code** | If the agent gets only the code graph, or the source code too: the folder on the server, the check, the folders that stay out ([21](21-source-code.md)). Off at first |
| **Skills and instructions** | What the agent knows only here. [Below](#skills-and-instructions) |
| **Root cause feedback** | If the root causes were right in this project. [Below](#root-cause-feedback) |
| **People** | Its Project Admins and Graph Managers. With [project access](#project-access) on, everyone who may open it, and who asks to |
| **Settings** | Name, description, the agent and model that investigations start with; lock and delete |

A project's own people have three of these parts at `/manage/<KEY>` (skills and instructions), `/graphs/<KEY>` (code graph) and
`/feedback/<KEY>` (root cause feedback, not for Graph Managers), with a menu of their projects. *Manage my project* at the top of every page of LUMINA leads there; only people who look after a project see it, and with several projects it is a list.
The project's page has the same button. A LUMINA Admin who opens one of these addresses lands on the project's page in LUMINA Admin.

## People

Each LUMINA Admin, Project Admin and Graph Manager has an ID and a password of their own (F-40). **Several people can have
the same role**, also in one project, and one person can look after several projects. Whoever only runs investigations types a
name and needs no ID.

- **Admin login:** one page for all three roles, `/login`. Its button is at the top of every page and beside the question for the name. What the person looks after
  decides what opens: LUMINA Admin, or their (first) project. Somebody who opened a page that needs a role gets back to it. The page names no IDs.
- **How long:** 12 hours, in all tabs of the browser, until *sign out*. The name comes from the ID, so nobody types one as well.
- **Add a person:** name, ID, and what they look after; no role is chosen beforehand. LUMINA shows a text with a **link that works once**. Send it yourself: LUMINA
  sends nothing. On that page the person chooses a password, which nobody else knows, and is logged in. Only a LUMINA Admin adds people.
- **Roles:** LUMINA Admin, and in each project Project Admin or Graph Manager. A change counts at the next click of that
  person. A project's page has the same for that project, on the tab *People*.
- **Forgot the password:** *Change*, then *New link…*. They choose a new one with it, and the old one stops working.
- **Not your page:** somebody without the role reads whose page it is, gets to what they do look after, and is told which LUMINA Admins to ask.
- **Remove the ID:** it opens nothing any more, at once, and can be given to someone else. What the person did stays.
- **Block:** the person is signed out at once and can't sign in again; their roles stay for the day you let them in. Everyone
  who is logged in with a *shared* ID has to log in again, because that doesn't say who it is.
- **Nobody is locked out:** the last ID that opens LUMINA Admin can't be removed, blocked or lose its role, and you can't
  block yourself.

**Shared IDs.** Before 0.21 there was one password for all LUMINA Admins and two per project. The update made an ID for each:
`admin`, `<key>-admin` (Project Admin) and `<key>-graph` (Graph Manager), with the password they had. No page of the web app names them (Siddhu, 31 Dec): whoever still uses one has to know it. What is done with one is recorded under
the typed name, so *Admin login* asks for a name when the browser has none. Give everyone their own ID, then remove the shared ones.

**With [company sign-in](13-security-and-operations.md#company-sign-in-sso) on,** people have these roles with their company
account:

- Whoever signed in once is listed, or tried the sign-in on the page *Company sign-in*. LUMINA doesn't ask the company for a
  list, so nobody can be given a role before that. The last LUMINA Admin with a company account can't lose the role.
- **Roles from before company sign-in:** *People* shows on top who had a role with an ID and whose company account that seems to be, by the name. One click gives
  the role to the account, with *Undo*. LUMINA only proposes: when several accounts fit, you choose, and whoever hasn't signed in yet waits in the list. The person
  reads on the page *Home* who gave them which role.
- An ID and a password open only LUMINA for a LUMINA Admin, for the day the company sign-in is down. The IDs of Project Admins and Graph
  Managers open nothing; they count again when company sign-in is switched off. So *Add an ID for a LUMINA Admin* takes the place of *Add a person*, and the link
  *Admin login* is only on the pages that ask for the company account.
- Blocking someone also stops their MCP keys.
- **Names that were typed** before the company sign-in, with their investigations and MCP keys. Say whose a name is, and
  that person can cancel and delete what was started under it, and goes on with the key. Investigations keep showing the typed name. It can be
  undone. LUMINA suggests nobody: anyone could have typed any name.

## MCP keys

- **While people type their name,** you make one key per person here and give it to them. LUMINA shows it once, with the command for Claude Code.
- **With company sign-in on,** everyone makes their own on the page *MCP guide* (F-59), and you have nothing to do. The list shows every key with its person, by whom it was made, when it was last used, and if it
  works: *Asleep* after 90 days without a sign-in, *Person blocked*, or that it belongs to nobody. Find a person, or look only at the keys that were never used, are asleep or belong to nobody. *Revoke* stops one at once.
- **Who makes the keys:** *Only LUMINA Admins* takes the making back to you. Keys that people have go on working, and they can still remove theirs. The setting shows only while company sign-in is on.
- Making, removing and revoking a key and changing the setting are in the audit log, never the key itself.

## Project access

Since 0.40.0, **off at first**: everyone opens every project, as before. It has a switch of its own on the page *Company sign-in*, because it is meant to come some days
after company sign-in (F-56). While company sign-in is off it can't be switched on, and doesn't count. The order of the steps: [17](17-setup-guide.md#project-access-some-days-later).

**With it on, people open only the projects in which they have a role.** The role *User* opens a project and does nothing else; Project Admins and Graph
Managers open theirs anyway, and a LUMINA Admin opens all of them.

| Who | What they see |
|-----|---------------|
| Someone without a project | One page, *Which project do you need?*: the names of all projects and who decides about each. They tick one or more, may write what they need it for, and send. LUMINA opens by itself after the first yes |
| Someone who opens a link to a report of another project | Whose project it is, and a button to ask for it. After the yes the report opens at the same address |
| Someone with some projects | Their projects, and *Ask for another project* below the projects on the left. What they asked for is on the page *Home* |
| A Project Admin | *Access requests* in the menu, with the number that waits, and the page `/people/<KEY>`: *Give access* or *Decline*, one click each, and *Undo*. Everyone who may open the project, to remove them or to let in someone who didn't ask |
| A LUMINA Admin | The same for all projects: *People*, tab *Access requests*, with the last 100 answers, and the tab *People* of each project |

- **Who decides:** the Project Admins of the project, and LUMINA Admins for every project. A Project Admin can give and remove only the role *User*. Making someone a Project Admin or Graph Manager
  stays with a LUMINA Admin. A project without a Project Admin who has a company account is up to the LUMINA Admins; the page *Company sign-in* lists who decides for each project.
- **LUMINA sends no mails.** Home shows a LUMINA Admin the requests that only they can answer, and those that wait for more than 3 days. A person who
  waits can write to the Project Admins from their own mail program.
- **A no** can have a reason, which the person sees. They can ask again. Requests don't expire.
- **Removing someone counts at once,** also for a page that is open, live steps and their MCP key. What they started stays, and running investigations go on.
- **Switching it off** lets everyone who signs in open everything again. Roles and requests stay for the next time.

## Projects

| Action | What happens |
|--------|--------------|
| Add | Name, key, the Jira or RTC connection its tickets come from, default model. The key can't be changed afterwards. Then the project's page shows what is still open |
| *Let people pick an older agent* | In its *Settings*, off at first. RCA, RCA + FTA and FTA can then be picked next to the one flow, to compare them on solved tickets ([16](16-analysis-types.md#comparing-with-the-older-agents)) |
| Lock | No new work; reports stay readable (F-10) |
| Delete | The project disappears from the lists. LUMINA asks whether its reports stay readable. Files go on the *Storage* page. The key can be used again |

## Jira and RTC

A **connection** is one Jira or RTC server with one service account: address, login, password or token, company CA. It is
entered once. A project only chooses one, so a new password is typed in one place and counts for all its projects.

- **Add a connection**, give it a name that says which server it is, *Save and test*. The test signs in once and says what
  the server answered. The secret is stored encrypted and never shown again; leave the field empty to keep it.
- **Two logins on the same server** (for example because an account may not see every project) are two connections.
- **A project** chooses its connection when it is added, or on its tab *Tickets and files*. A Jira
  project can also say which ticket keys are its own. *Connect later* is possible: people can then only use their own files.
- **People can post report summaries to tickets** (since 0.27.0, off at first): LUMINA then writes comments with this service
  account, one each time a person presses *Post*. The account needs the right to add comments. *Save and test* asks Jira for it, in
  the ticket prefixes of the projects that use the connection; RTC shows it only with the first comment. What is posted:
  [06](06-ticket-sources.md#comments-that-lumina-writes).
- **Field with the software version** (since 0.41.0, only while several versions of a code graph can be live): where a ticket says which software it is about. Empty
  means *Affects versions* in Jira and *Found In* in RTC ([06](06-ticket-sources.md#the-software-version)).
- **State** says whether the last sign-in worked, of a test or of someone who fetched a ticket or posted a summary, and since when it doesn't.
  A missing right to add comments doesn't count here, because tickets still come in; the test says it.
- **Demo** is a connection without a server: made-up tickets with generated logs.
- **Delete** works only when no project uses the connection. Whether it is Jira or RTC can't be changed afterwards.

Until 0.19 every project had a login of its own. The update makes connections of them: projects with the same address, login
and password share one, so nobody has to type anything again. They are named after the server, such as *RTC rtc.example.com*,
and can be renamed.

## LLM endpoints

*Models*, tab *Endpoints*, since 0.48.0 (F-64), only for LUMINA Admins. An endpoint is an address where LUMINA calls models: the company's LLM proxy, a
gateway for Claude, or any other that the company allows. There can be any number, and each model belongs to one. The people who investigate see only the
names of the models. How LUMINA uses them: [09](09-analysis-engine.md#llm-endpoints).

- **Adding one:** name, API style (*Azure OpenAI*, *OpenAI* or *Anthropic*), address and key. Certificate, timeout and the place of the cost are under
  *Certificate, timeout and cost*. *Test* calls one deployment there before anything is saved. **LUMINA sends parts of logs, tickets and code to this address,**
  so add only what the company allows for that.
- **The address:** below it, LUMINA shows what it will call. When the address looks like one of another API style, one click takes that style. *API version* may be empty. When the model's name is a part of the address,
  as with many gateways for Gemini, write `{deployment}` in its place, for example `https://llm.example.com/google/v1/endpoints/{deployment}/openapi` with the API style *OpenAI*: then all models there share one
  endpoint (since 0.48.1).
- **Then its models,** on the tab *Models*: *Endpoint* and *Deployment there*. With one endpoint it is chosen already; with several, the admin has to choose.
- **State:** *Works*, *Doesn't work* or *Not tested yet*, and since when. It comes from the last test and from real calls of its models. *Test* in the list asks
  each of its models that people can pick. After a change, LUMINA asks them by itself.
- **The key** is stored encrypted and never shown again. An empty field keeps it.
- **When an endpoint fails,** only its models stop. LUMINA doesn't switch to another one by itself: an admin gives the model another endpoint, or people choose
  another model in the investigation.
- **Deleting** works once no model belongs to it, also none that is turned off.

## The tag on analysed tickets

On a project's tab *Tickets and files*, since 0.32.0. **No project has a tag at first**, so nothing changes until you type one.

- **Tag on analysed tickets:** the word that the project's Jira or RTC tickets get, such as `lumina-analysed`. In Jira it is a label. No spaces
  and no comma. Leave it empty and LUMINA adds none.
- **Add the tag automatically:** on, LUMINA adds it as soon as a report is ready; off, people press *Add tag* in the investigation. If the
  ticket has the tag already, nothing is added.
- **After *Save*** LUMINA asks Jira if the service account may edit tickets of the project's ticket prefixes, and shows the answer. RTC shows it
  only with the first tag. The account needs *Edit issues* in Jira, or the right to save work items in RTC.
- **Another tag later:** tickets that have the old one keep it, because LUMINA never takes a tag away. They get the new one with their next report.
- What was added, by whom, is in the audit log.

The rules, such as no tag for a stopped or failed analysis: [06](06-ticket-sources.md#the-tag-on-analysed-tickets).

## Skills and instructions

What the agent knows about a project, as text files. There is one set for all projects and one for each project; the agent gets
both. In the code and the API this is the **agent setup**, and a set of files is a **bundle**.

| In the web app | File | What it does |
|------|-------|--------------|
| **Instructions** | `AGENTS.md` | Always in the prompt: the system, its components, log formats, known harmless errors |
| **Skills** | `skills/<name>/SKILL.md` and files beside it | The agent sees name and description, and opens it when it fits |
| **Documents** | `docs/…` | Specifications and notes to look things up in |
| **Sub-agents** | `subagents/<name>.md` | An agent with its own context and only the tools it lists |
| **Python scripts** | `scripts/<name>/` with `manifest.yaml` | A Python script that becomes a tool, once a LUMINA Admin approved exactly that file |

- **Upload.** *Upload skill* takes one file or a zip. LUMINA finds out what it is, a skill, a document, a sub-agent, a script or
  the instructions, and asks only when the file doesn't say. A LUMINA Admin then picks one project or all of them. LUMINA writes the header of a
  skill and the `manifest.yaml` of a script itself. *Write one here* needs no file.
- **Live at once, or not yet.** *Make it live right away* is ticked: investigations that start from then on use it. Only this one
  goes live; other changes that wait go on waiting. Without the tick it waits, and can be tried first.
- **What is not live yet** is named above the lists, with *See the changes*, *Throw away*, *Try it first* and *Make live*.
- **Versions.** Every time something goes live, LUMINA keeps a version. *Go back to it* makes an earlier one live again, and
  any one can be compared with the live one or downloaded.
- **A project adds to what all projects have.** A skill, sub-agent or script with the same name takes the place of the shared
  one. LUMINA's own evidence and safety rules are not in these files, so nothing here can remove them.
- **Try it.** Runs a past investigation again with the changes that are not live yet, next to the original. Test runs don't appear in lists
  or numbers.
- **All files** shows the files as they are, to change them by hand, or to download and upload all of them.
- **Tools** are LUMINA's own code and always there (Python when the sandbox is on). One that has nothing to
  read, such as a graph tool in a project without a code graph, says so. A project adds tools only as approved scripts.
- Limits: 1 MB a file, 20 MB and 1,000 files a bundle, text only.

See the [sample](samples/project-config/).

## All skills

*Added in release 0.34.0* (F-49). People build skills for their project in the [skill builder](20-skill-builder.md), and an admin approves each one.

- **What waits** is on top, on Home and as a number in the menu. *Check it* shows the skill with the source of every line, what is worth a second look, and what
  the person wrote. Then *Approve*, *Reject* with a reason, *Edit the text* first, or *Try it first* on a past investigation.
- **A change** of an approved skill comes as a new version. Only what is different is marked, the version in use stays until the change is approved, and
  *Use version 1 again* goes back.
- **The switch** turns a skill off and on, also one that an admin uploaded. It counts from the agent's next answer on. Nothing is deleted, and changes in *Skills and
  instructions* that are not live yet go on waiting.
- **Models and cost** (a tab for the LUMINA Admin, since 0.36.0, F-51) shows what building skills used in the last 7 or 30 days or 12 months: calls, tokens in and out, and the cost that
  the LLM endpoints report, for each project, model and skill, also for skills that were not sent or were thrown away. It counts only the skill builder, not the investigations. Here you also set **the model
  that new skills of a project start with**; without one it is the project's default model. People can choose another one for their skill, from the models that are turned on.
- **The switch *Skill builder*** takes the chat away from everyone, or gives it back. It is on at first.
- A **Project Admin** has the same for their project: the button on `/manage/<KEY>`.

## Root cause feedback

*Added in release 0.30.0* (F-46). Nobody knows if a root cause is right when the report is new. So LUMINA asks later.

**The question.** When someone opens *New investigation*, LUMINA asks about the last one they started: *Was the root cause right?* Yes,
Partly, No, Don't know yet, or Skip. For a report without logs it asks if the real cause was in the fault tree. *Yes* is saved with one click; *Partly* and *No* ask what it
really was, which people can leave empty. It asks:

- when the newest report is at least 3 days old, and nobody has answered yet for that investigation;
- one person at most once a day;
- after *Skip* never again about that investigation, after *Don't know yet* again in a week, and about one investigation at most three times
  in all. Closing the question or the page counts as asked, without a reply;
- when an investigation was [run again](09-analysis-engine.md#run-again), about the run whose report is used;
- not about test runs, investigations that are running, and deleted projects, and not when someone has started to fill in the form already.

**In the report.** *Was this right?* next to *Review* is there at any time and for everyone, not only for who started it. Afterwards it shows
that person's own answer, which they can change. Nobody sees there what others said.

**The results** count each investigation once: the last answer counts, for the report version it was given for. They are numbers ("28 of 41 were right"),
never percentages: by month of the report, project, model, label of the root cause (is *Confirmed* really right?), and agent. The list below starts with what was wrong or partly
right, and what it really was. One of them opens with every answer, and with the versions of the skills and the code graph it ran with, so
that a Project Admin can see what the skills are missing. LUMINA itself changes nothing because of an answer, and the agent never sees them.

Good to know:

- While company sign-in is off, *who started it* is a typed name. Two people who type the same name are one person here.
- When an investigation was run again with another model, each run's report has its own button and answers, and each run with an answer
  counts: one model can be right where the other is wrong.
- Deleting an investigation with everything deletes its answers too, so the numbers go down. Deleting only its log files keeps them.
- Nothing of it is in the audit log. Over MCP people can answer the question about their own last investigation ([11](11-mcp-server.md#was-the-root-cause-right)); the results are only here.

## Permissions

| Action | LUMINA Admin | Project Admin | Graph Manager | Everyone |
|--------|:-:|:-:|:-:|:-:|
| Read investigations and reports, start and continue them, review | ✔ | ✔ | ✔ | ✔ |
| Say if a root cause was right | ✔ | ✔ | ✔ | ✔ |
| See what people said about root causes | ✔ | own project | — | own answer |
| Make and remove their own [MCP keys](#mcp-keys), while company sign-in is on | ✔ | ✔ | ✔ | ✔ |
| Give people access to a project and remove it, while [project access](#project-access) is on | ✔ | own project | — | — |
| Cancel or delete an investigation | ✔ | — | — | who started it |
| Projects, Jira and RTC connections, file rules, models, LLM endpoints, sandbox, report template, MCP keys, *Storage*, company sign-in, people, audit log | ✔ | — | — | — |
| *Health*, and trying failed investigations again there | ✔ | — | — | — |
| Skills and instructions for all projects, approve scripts | ✔ | — | — | — |
| Build a skill in the skill builder, choose its model, see its calls, tokens and cost, change it, send it to an admin | ✔ | ✔ | ✔ | ✔ |
| Approve or reject it, turn skills on and off | ✔ | own project | — | — |
| Switch the skill builder on and off, see what all skills cost, set the model that a project's new skills start with | ✔ | — | — | — |
| A project's skills and instructions, test runs | ✔ | own project | — | — |
| Upload a code graph, make it live, roll back | ✔ | own project | own project | — |
| Switch on that new graphs come in by themselves | ✔ | — | — | — |
| Give the agent the [source code](21-source-code.md) of a project, choose the folders that stay out, turn it off | ✔ | — | — | — |
| Take the source code again for a version of the graph, or make a graph live without it | ✔ | own project | own project | — |
| Stay on a graph, look for a new one now | ✔ | own project | own project | — |
| Delete a graph, make one live that failed its checks | ✔ | — | — | — |

While company sign-in is off, "everyone" is whoever reaches the address, and "who started it" is a typed name. When it is
on, "everyone" is whoever the company's sign-in service lets in, and "who started it" is that person
([13](13-security-and-operations.md#who-can-do-what)). With [project access](#project-access) on too, "everyone" is whoever has access to the project. The three roles belong to people, with an ID and a password or, once it is on, with their company account.

## Not built

A report template per project, a page with costs over all
investigations, and a set of known bugs per project to measure a setup with (phase 9).
