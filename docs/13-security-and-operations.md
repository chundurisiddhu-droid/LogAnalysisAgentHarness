# 13 – Security & operations

How LUMINA protects data and how to run it, as built in release 0.48.3. Setting it up:
[17](17-setup-guide.md).

## Who can do what

- **There is no login unless it is switched on** (F-21, F-33, F-37). People type their name once; it is recorded, not
  checked. **Whoever can reach the address can read every ticket, log and report in LUMINA.** Keep it on the internal
  network, and don't publish the address outside.
- **With [company sign-in](#company-sign-in-sso) on**, only people who signed in with their company account get in, and
  their name comes from there. Everyone the company's sign-in service lets in can still read everything, until
  [project access](#project-access) is switched on as well. Then people read only the projects they were given access to.
- **Three roles sign in with an ID and a password:** LUMINA Admins (everything), and per project its Project Admins (agent
  setup, code graph) and Graph Managers (code graph). Each person has their own ([07](07-lumina-admin.md#people)), so the audit
  log says who it was. What each may do: [07](07-lumina-admin.md#permissions). With company sign-in on, people have these roles
  with their company account.
- **How the passwords are protected:** stored hashed (scrypt), 10 characters or more. For someone new LUMINA makes a link that works once and opens nothing but the
  form for the person's own password. What is secret in it stands behind the `#`, which browsers send to no server, so it is in no log. Whoever gets
  the link before the person does can choose the password: send it to nobody else. 10 wrong
  passwords block an ID for 15 minutes, 100 block all of them; the answer doesn't say whether the ID or the password was wrong. A
  role that is taken away, a new password and blocking count at once.
- **Where a login is kept:** in the browser (`localStorage`), so that it counts in all tabs, until *sign out* or for 12 hours, also when the browser is closed in between. On
  a computer that several people use, sign out. Reports can't read it: they run in a frame without access to LUMINA's pages.
- **What people say about a root cause** ([07](07-lumina-admin.md#root-cause-feedback)) is the one thing that not everyone can read:
  only LUMINA Admins, the Project Admins of that project, and each person their own answer.
- **Documents for the [skill builder](20-skill-builder.md)**, such as a SWAD, stay on the server. Everyone can read what a skill cites and look at the cited pictures. The
  model of the chat gets the chapters and pictures that its agent reads, at its LLM endpoint, the same way as log lines.
- **Source code** ([21](21-source-code.md)): off for each project until a LUMINA Admin turns it on. Then everyone can read the lines that the agent read, in the investigation
  and in the report; nobody can browse the rest. Files with keys and certificates never get into LUMINA's copy; a password inside an ordinary source file does.
- **MCP** needs a key per person, which the LUMINA Admin makes and can revoke. Only its SHA-256 is stored. With
  company sign-in on, people make their own, so that no key is sent around; a LUMINA Admin sees all of them in a list and can revoke each one. A key stops when its person is blocked or
  hasn't signed in for 90 days ([11](11-mcp-server.md)).
- **Restricted tickets:** LUMINA fetches tickets with one service account and shows them to everyone. An account
  that can't see restricted tickets is the only protection until v2 (F-14).
- **HTTPS** comes from the reverse proxy in front. LUMINA itself speaks HTTP and should listen only on
  `127.0.0.1` ([17, step 6](17-setup-guide.md#6-start-lumina)).

## Secrets

| Secret | Where it is | Who sees it again |
|--------|-------------|-------------------|
| Keys of the LLM endpoints, tracker tokens and passwords | In the database, encrypted with `config/secret.key` | nobody: LUMINA Admin only shows that there is one |
| Database password | `config/lumina.env`, readable only by the user `lumina` | root |
| Client secret or certificate of company sign-in | In the database, encrypted with `config/secret.key` | nobody |
| Passwords of people, MCP keys, sign-ins | In the database, hashed | nobody |
| TLS key | nginx, `/etc/pki/tls/private` | root |

- To replace an LLM key or a tracker secret, enter the new one in LUMINA Admin (*Models*, *Endpoints*, and *Jira and RTC*). A
  Jira or RTC login is there once and counts for all projects that use it. No restart.
- **Keep `config/secret.key` with every database backup, and protect both.** A backup with the key can be read; a
  backup without it needs all secrets entered again.
- Secrets never go into the log, the audit log or an answer of the API. The names and values of *extra headers* of
  an LLM endpoint do, so no key belongs there.

## Company sign-in (SSO)

**As built, release 0.17.0, switched off.** People sign in with the account they have at the company. It uses OpenID
Connect, which nearly every sign-in service speaks (Entra ID, Okta, Keycloak, Ping, AD FS and others). Switching it on needs
no new release: [17](17-setup-guide.md#16-company-sign-in-optional).

| Position | What it means |
|----------|---------------|
| **Off** | People type a name, as before |
| **Test** | They still do. The LUMINA Admin can try the company sign-in and sees what LUMINA is told |
| **On** | Everyone signs in with their company account. A typed name counts for nothing |

**What people see when it is on.** LUMINA sends them to the company's sign-in page and back to the page they wanted; often
the company knows them already and they see nothing of it. Their full name comes from the company account and nobody can
change it in LUMINA. A sign-in lasts 12 hours (a setting). When it ends on an open page, LUMINA asks to sign in again in a new
tab and keeps the page with what was typed. *Sign out* ends it in this browser; the page after it has a link that also ends
the company's own sign-in.

**What people with a role see.** *Manage my project* or *LUMINA Admin* at the top of every page, by the role of their company account. Nobody needs an ID and a password.
Only when the company sign-in doesn't answer, a LUMINA Admin opens `/login` (*Admin login* below the sign-in button). How roles from before get to the company accounts:
[07](07-lumina-admin.md#people).

**How it is protected**

- Authorization code flow with PKCE (S256), `state` and `nonce`. LUMINA proves itself with a client secret or a certificate.
- The ID token is checked: signature with the service's own keys, issuer, audience, dates and nonce. A person is the pair of
  issuer and `sub`, never the name or the e-mail address, which can change or be the same for two people.
- The browser gets a random value in a cookie that scripts can't read, sent only over HTTPS and only to LUMINA. The database
  keeps its SHA-256. **No token of the sign-in service is stored**, neither here nor in the browser.
- Changes need a header that a page of another site can't send. After signing in, LUMINA opens only its own pages.
- The certificate of the sign-in service is always checked; there is no switch for that. Enter the company's CA file if needed.
- *On* is only possible after a try that worked with exactly the values that are stored. While it is on, address, issuer
  and client ID can't be changed.

- It also needs someone who is LUMINA Admin with their company account. The last one can't lose that role or be blocked.

**Roles.** They count for company accounts then, chosen on the page [*People*](07-lumina-admin.md#people). The IDs of Project
Admins and Graph Managers, and sign-ins made with them, open nothing while it is on. **A LUMINA Admin's ID and password still work**,
also without a company sign-in, so that someone can get in when the service is down. Keep one or two such IDs, each of one person.

**When someone leaves or must be kept out.** The company closes their account; LUMINA notices when their sign-in ends (12
hours at most), and their MCP keys stop 90 days after their last sign-in. For *at once*, block them on the page *People*.

**What changes for older investigations.** They keep the typed name. Because nobody can prove who typed it, only a LUMINA
Admin can cancel or delete those, until they say on the page *People* whose the name is.

**When nobody can get in**

| What | Do |
|------|----|
| The company's sign-in service is down | Wait: whoever is signed in works on. A LUMINA Admin can sign in at `/admin`, *Use an ID and a password* |
| The secret or certificate expired | Enter the new one in LUMINA Admin, *Company sign-in*. It warns 30 days before |
| Something else, or that password is lost too | On the server: `sudo -u lumina LUMINA_HOME=/srv/lumina /opt/lumina/current/venv/bin/lumina sign-in off`. It works at once, without a restart, and keeps the settings. LUMINA is then open to the network again |

The page only says that it didn't work; the reason is in LUMINA's log (`grep services.sign_in logs/lumina.log`).

**Limits to know**

- LUMINA asks the company only when someone signs in. Someone who leaves the company can go on until their sign-in ends, 12
  hours at most, unless they are blocked. Live steps that are already open end within 20 seconds. Set *On* to *Test* and
  back to end all sign-ins at once.
- If IT registers LUMINA anew, some services (Entra ID) give everyone a new `sub`: people then count as new, have no
  roles and can't delete what they started before. A LUMINA Admin's ID and password get you in to give the roles again.
- An older release doesn't know company sign-in and lets nobody in while it is on. Run `lumina sign-in off` before a
  [roll back](../deploy/release/INSTALL.md#roll-back).
- Tried with Keycloak 26.6, with a secret and with a certificate, but never with a company's real service.
- Not built: SAML, roles from the company's groups, signing in from an AI assistant instead of a key (OAuth for MCP).

## Project access

**As built, release 0.40.0, switched off.** With it on, someone who signed in opens only the projects in which they have a role. What people and admins see:
[07](07-lumina-admin.md#project-access). Switching it on: [17](17-setup-guide.md#project-access-some-days-later).

- **It needs company sign-in.** A typed name proves nothing, so the switch counts only while company sign-in is on, and turns itself back on with it. A Project Admin's
  ID and password open nothing then, as before.
- **What is checked:** everything that belongs to a project, at each request: pages, searches, counts in the sidebar, reports and their files, share links, log lines, code graph, source code, tickets,
  uploads, live steps (they end within 20 seconds), the skill builder and all MCP tools. The answer names the project and nothing else.
- **What everyone who signed in can see:** the names of all projects and who their Project Admins are, because people have to choose. The e-mail addresses of
  those who decide show only after asking. Skills and instructions for *all* projects are used in every project, so nothing secret belongs there.
- **A LUMINA Admin** opens every project, with a company account or with an ID and a password.
- **MCP keys** open what their person can open, also those that people make themselves: making one gives nobody more access. A key that belongs only to a typed name opens nothing until a LUMINA Admin says whose the name is.
- **A report that somebody downloaded** or a summary that was posted to a ticket is outside LUMINA: removing someone's access doesn't reach it.
- **Restricted tickets** (F-14) are still not known to LUMINA: whoever may open a project sees all its tickets there.
- Asking, answers, undoing, giving, removing and the switch are in the audit log with the person's name.
- Not built: roles from the company's groups, access for a limited time, mails.

## Data handling

Nothing is deleted automatically (S-5; Siddhu, 22 Dec 2026: a bulk delete in LUMINA
Admin and a Delete button for users).

| Data | Stored | Kept until |
|------|--------|------------|
| Attachments and uploads, also those added to an investigation later | `data/files`, each different file once (by SHA-256) | the last investigation that uses it is deleted |
| Extracted files, log index, agent state | `data/investigations/<id>` | someone deletes the investigation's log files, or the investigation |
| Reports, conversation, steps, notes | database and `data/investigations/<id>` | someone deletes the investigation |
| Code graphs | `data/graphs` and the database | the LUMINA Admin deletes the version |
| Copies of the source code, when a LUMINA Admin turned it on for a project ([21](21-source-code.md)) | `data/graphs`, one for each version of the graph | the version is deleted, or the source code is turned off with the tick to delete them |
| A new graph that comes in by itself | `new-graphs/<KEY>`, written by another program on this server | LUMINA takes it: it moves the file and removes `graph-info.json`. A graph with the same code as the newest one isn't kept |
| Audit log | database | always |
| LUMINA's own log | `logs/` | newer entries replace it, at about 400 MB ([below](#finding-out-what-went-wrong)) |

- Siddhu's answer (S-1, S-2): the logs contain no personal data, so LUMINA **doesn't redact** anything, neither
  before the LLM nor in reports. If a project's logs do, that has to be solved before it uses LUMINA.
- Log lines, ticket text and code names, and the lines of [source code](21-source-code.md) that the agent reads, go to the LLM endpoint of the model that reads them, and to the AI assistant of anyone with an MCP
  key who asks for them. LUMINA sends them nowhere else. Which endpoints there are is up to the LUMINA Admins: add only those that the company allows for such data ([07](07-lumina-admin.md#llm-endpoints)).

### Freeing the disk

*Added in release 0.10.0.* Someone who deletes chooses between two things:

| | Goes | Stays |
|--|------|-------|
| **Delete the log files, keep the report** | input files, log index, agent state | reports and their links, conversation, steps with their saved results, notes, costs. The investigation can be read, but not continued |
| **Delete everything** | all of it, also reports; links to them stop working, and the lists no longer show it | one line in the audit log: what it was, who deleted it, how much it freed. Lines about it in LUMINA's own log stay until newer ones replace them. Comments that someone posted to the ticket stay there too; their link stops working |

- **Where:** users have *Delete* in the "…" menu of an investigation's page, next to it in the lists, and as a bin on each of their
  own investigations under *Recent* in the sidebar (a LUMINA Admin on all of them).
  The LUMINA Admin has **Storage** in LUMINA Admin: free disk space, a list of
  investigations by last activity, project (also deleted ones), text and size, and a
  delete for all that are ticked.
- **Who:** the person who started it, or the LUMINA Admin (the rule for Cancel). In a
  locked project only the LUMINA Admin. While names are typed and not checked (F-21), this
  stops mistakes, not someone who types another name. With company sign-in it does.
- **When:** not while it is working; cancel it first. One that waits for an answer is
  cancelled by the delete. Test runs made from an investigation go with it.
- **An investigation with several [runs](09-analysis-engine.md#run-again):** the dialog asks *Only run 2* or *All 2 runs*. All of them go
  only when the same person started every run, or the LUMINA Admin deletes; else each person deletes their own. When the run
  that stood for the investigation is gone, the first one left with a report takes its place. The Storage page has one line per
  investigation, with the size of all runs, and deletes all of them. Runs share their input files, so deleting one frees little of them.
- **No undo.** The dialog says how much each choice frees before anything happens. A
  nightly backup of the central folder is the only way back.
- **Shared files:** two investigations of one ticket use the same stored file. It stays
  until no investigation needs it. It also stays for 24 hours after someone else
  downloaded or uploaded it, because they may be about to start. A ticket's attachment
  that is gone is downloaded again when someone needs it.
- **Downloads nobody uses:** files that were downloaded or uploaded without starting an
  investigation are counted on the Storage page and deleted there with one button, once
  they are a day old.
- **If LUMINA stops half way:** files are moved to `data/trash` together with the change
  in the database, then removed. If the change fails they are moved back; what is left
  in the trash is removed at the next start.
- **Questions about the code** (*Ask the code*, releases 0.19 to 0.30): questions and answers stay in the database, and no page shows or deletes
  them. The log lines found for them are in the investigation's folder, so they go with that investigation's log files.
- **Deleted projects:** "delete the reports too" hides a project's investigations but
  doesn't remove their data yet. Choose the project on the Storage page to do that.

## Agent safety

- No shell, no internet, read-only inputs, and results of limited size (see [09](09-analysis-engine.md#safety)).
- LUMINA reads a folder with [source code](21-source-code.md) as its own user, follows no links, starts no program of it (not even git), and never writes there.
- Ticket, comment and log text is untrusted: it can contain instructions ("ignore previous…"). The prompt says so, and
  the agent has no tool that could act outside its workspace.
- **Summaries in tickets:** with the tag below, all that LUMINA writes to another system. Only where the LUMINA Admin switched it on, only when a
  person presses *Post* after reading the comment, and always as plain text that can't mention anyone or load anything
  ([06](06-ticket-sources.md#comments-that-lumina-writes)). While names are typed and not checked (F-21), anyone who can reach
  LUMINA can post in the name of the service account; the comment and the audit log say which name they typed.
- **The tag on analysed tickets:** one word that the LUMINA Admin chose for the project, on the ticket of the investigation, and nothing else of
  the ticket. By itself or with a click, as the admin set it; never by the agent ([06](06-ticket-sources.md#the-tag-on-analysed-tickets)).
- Reports escape all content, so a log line can't bring HTML or a script into the page.
- An uploaded [report template](19-report-template.md) may have scripts of its own. Only the LUMINA Admin can upload
  one, and its scripts run in a frame without access to LUMINA, its data or the reader's name. A report loads nothing
  from anywhere.
- While a report is shown, LUMINA adds one script of its own to it, which reports clicks on cited lines. LUMINA's own layout may
  run only that one (a number in the page's policy, new each time), so text that got into a report still can't run.
- Skills and sub-agents are text, published by a Project Admin or the LUMINA Admin. **Python scripts run only after the
  LUMINA Admin approved that exact file**, and only in the sandbox container. The agent's own scripts
  (`run_python`) run in the same container: no network, inputs read-only, limits on time, memory and processes. The
  sandbox is off until the LUMINA Admin turns it on.
- **No limit on cost or time** stops an investigation (Siddhu's decision). The page shows the cost while it runs, and the
  person who started it or the LUMINA Admin can cancel it.

## Finding out what went wrong

**As built (release 0.10.1).** Start with *Health*, *What failed* in LUMINA Admin ([07](07-lumina-admin.md#health)): it has what failed by reason, the message,
and where each one stopped. Two places have the details, used together:

| Place | Holds |
|-------|-------|
| **The investigation page** (trace, table `events`) | Every step of the agent: messages, model calls, **failed model calls** (time, HTTP status, the endpoint's request id), tool calls and results, questions, the turn's error. The full result of tool call *n* is in Files, `history/tool-results/<n>.txt` |
| **LUMINA's own log**, `$LUMINA_HOME/logs/lumina.log` (the same lines go to systemd's journal) | Starts and stops, one line per request, job and turn, and the **traceback** of everything that crashed: a turn, a tool, a job, a request, an MCP tool |

Every line has the time with its UTC offset, the level, the part of LUMINA, and the ids of
what it was doing. A traceback is indented under its line:

```
2026-12-22 08:12:56.157+05:30 ERROR   lumina.harness [investigation=0595df1f-… turn=1 turn_id=2] Turn 1 failed
    Traceback (most recent call last):
    …
```

- **An investigation failed:** its id is in the page's address. `grep -A60 <id>
  /srv/lumina/logs/lumina.log` shows its jobs, turns, crashes and requests. `turn` is the
  number on the page, `turn_id` the row in the table `turns`.
- **"The block is bound to a different conversation"** (a Claude model, status 400): something before the model's earlier
  thinking has changed. Since 0.32.1 LUMINA goes on without that thinking by itself, and *Try again* helps an investigation that
  failed before. The warning "The model refused its earlier thinking" in the log says what changed
  ([09](09-analysis-engine.md#the-models-own-thinking)).
- **"Function tools with reasoning_effort are not supported"** (an OpenAI model, status 400): the model takes tools only over the
  Responses API. Since 0.32.1 LUMINA goes there by itself, and *Try again* helps an investigation that failed before. If the turn says that the endpoint
  doesn't let LUMINA in there, the people who run it have to open the address it names
  ([09](09-analysis-engine.md#chat-completions-and-the-responses-api)).
- **"Function call is missing a thought_signature"** (a Gemini model, status 400): Gemini wants something back that came with its tool calls. Since 0.48.1 LUMINA sends it, and *Try again* helps an
  investigation that failed before. If the error stays, the gateway drops the field `extra_content` from what LUMINA sends; the people who run it have to pass it on ([09](09-analysis-engine.md#llm-endpoints)).
- **"Unsupported value: 'reasoning_effort'"** or another 400 that names the effort, since 0.33.0: the model doesn't have the level that is set
  for it. In LUMINA Admin, *Models*, *Edit* it, choose another and press *Test* ([09](09-analysis-engine.md#effort-level)).
- **One model fails, others work:** look at *Models*, *Endpoints* in LUMINA Admin. Each endpoint says if it works and since when, and *Test* asks its models again. Until it
  works again, choose a model of another endpoint in the investigation, or give the model another endpoint.
- **A document can't be read, in the skill builder:** the file itself and *Files* say why. "damaged" and "has a password" are about the file. A PDF whose pages "were
  not read" is from a scanner, and the model or its LLM endpoint takes no pictures: choose a model that does below the chat, then remove the document and add it again
  ([20](20-skill-builder.md#what-lumina-reads)).
- **A skill that waits for approval doesn't open:** search the log for `/skills/<name of the skill>`. The line says how long it took. Before 0.48.2 a big code graph with a big SWAD could take very long, with an empty page
  meanwhile. "The names in the skill … can't be compared" (since 0.48.2) means that the code graph or a document can't be read; the reason follows it.
- **A page showed "Something went wrong in LUMINA":** the message has the request id;
  search the log for it. Every answer also has it in the `X-Request-Id` header.
- **A page says "This page can't be shown"** (since 0.48.3; before, the window stayed empty): a fault in the web app itself, so `lumina.log` has nothing about it. The text in the red box says
  which; in the browser, F12, *Console* says where. Send both to the people who develop LUMINA.
- **"Still loading…"** on a page (since 0.48.3) means that LUMINA has not answered for about a second. The lines of the requests in the log say which one takes long.
- **LUMINA is slow:** *Health*, *How long it takes* says which step takes longer than before, *All numbers* has p50, p95 and p99 of each model,
  tool, Jira and RTC, the pages and the database, and a click on an investigation shows where its time went.
- **A page opens slowly:** the line of a request says how long LUMINA worked on it (`in 45 ms`), without the way to
  the browser. If that is short, the time goes into the connection. In the browser, F12, *Network* shows it: a long
  *Waiting* or *Queueing* before a short answer, or a long *Content download*. Since 0.20.1 LUMINA sends text
  compressed: `curl -s -o /dev/null -D - -H 'Accept-Encoding: gzip' <address>/openapi.json` shows `content-encoding: gzip`.
  If it does on the server and not through a proxy, the proxy unpacks it.
- **Everybody waits while somebody sends or downloads a big file:** fixed in 0.48.3. Before, each slow transfer and each open investigation held a connection to the database or a thread, and with some of
  them nobody else got one.
- **Size:** at 20 MB the file becomes `lumina.log.1`, and 20 older files stay, about
  400 MB in all. Change it in `config/lumina.env`: `LUMINA_LOG_FILE_MB`,
  `LUMINA_LOG_FILES_KEPT`, and `LUMINA_LOG_LEVEL` (`DEBUG`, `INFO`, `WARNING`, `ERROR`).
- **The same crash again** within a minute (the database is down, for example) is counted,
  not written: "(41 more like this since the last one shown)".
- **What is never logged:** passwords, keys, prompts, the text of a request, and what
  someone searched for. Error texts can still quote a ticket or a log line, so treat the
  file like the rest of the central folder.
- If the file can't be written, LUMINA says so and logs to the journal only.

## Operations

| Area | How |
|------|-----|
| **Is it up?** | `GET /api/v1/health`; `lumina status` on the server; `systemctl status lumina` |
| **What to watch** | Free space on the disk of `/srv/lumina`, new lines with ` ERROR ` in `logs/lumina.log`, last night's backup, the end date of the TLS certificate and of the secret or certificate for company sign-in. Except for the log and the certificates, *Health* in LUMINA Admin watches these and Jira, RTC, the models, the memory and the sandbox ([07](07-lumina-admin.md#health)). LUMINA sends no mail or alert itself: let the company's monitoring ask `/api/v1/health` |
| **Backups** | `lumina backup` dumps the database; the nightly job and the restore are in [17, step 14](17-setup-guide.md#14-backups-and-proof-that-they-work). LUMINA makes a dump by itself only before a schema change |
| **Upgrade, roll back** | [INSTALL.md](../deploy/release/INSTALL.md). One release at a time; the database is backed up first |
| **Restart** | `systemctl restart lumina`. Running investigations and downloads continue afterwards |
| **More work at once** | `LUMINA_AGENT_WORKERS` (6) and `LUMINA_JOB_WORKERS` (3), as far as the server and the LLM endpoints allow |
| **Forgotten password** | A LUMINA Admin gives a new one on the page *People* |
| **No LUMINA Admin can sign in** | On the server: `sudo -u lumina LUMINA_HOME=/srv/lumina /opt/lumina/current/venv/bin/lumina set-admin-password`. It sets a new password for the ID `admin`, or makes that ID again, and it opens LUMINA Admin whatever was changed before. `--id meera.iyer --name "Meera Iyer"` does it for one person's ID |
| **Cost** | On each investigation, per model call. There is no report over all of them yet |
| **Tracing** | The trace, LUMINA's own log (above) and *Health*. OpenTelemetry later, if LUMINA grows to several servers or the company has a collector; only inside the company (M-4) |
| **Raising `deepagents` or a model version** | Both are fixed on purpose. Compare on known bugs first ([18](18-adding-a-feature.md#a-new-python-or-npm-package)) |
