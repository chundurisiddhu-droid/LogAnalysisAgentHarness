# 13 – Security & operations

How LUMINA protects data and how to run it, as built in release 0.11.0. Setting it up:
[17](17-setup-guide.md).

## Who can do what

- **There is no login** (F-21, F-33). People type their name once; it is recorded, not checked. **Whoever can
  reach the address can read every ticket, log and report in LUMINA.** Keep it on the internal network, and
  don't publish the address outside. Company sign-in is planned (F-37); since release 0.13.0 every route is ready for
  it, but there is nothing to switch on yet.
- **Passwords exist for three roles:** the LUMINA Admin (everything), and per project a Project Admin (agent
  setup, code graph) and a Graph Manager (code graph). They are stored hashed (scrypt). A sign-in lasts 12
  hours, and 10 wrong tries block for 15 minutes. What each may do: [07](07-lumina-admin.md#permissions).
- **MCP** needs a key per person, which the LUMINA Admin makes and can revoke. Only its SHA-256 is stored.
- **Restricted tickets:** LUMINA fetches tickets with one service account and shows them to everyone. An account
  that can't see restricted tickets is the only protection until v2 (F-14).
- **HTTPS** comes from the reverse proxy in front. LUMINA itself speaks HTTP and should listen only on
  `127.0.0.1` ([17, step 6](17-setup-guide.md#6-start-lumina)).

## Secrets

| Secret | Where it is | Who sees it again |
|--------|-------------|-------------------|
| LLM proxy key, tracker tokens and passwords | In the database, encrypted with `config/secret.key` | nobody: LUMINA Admin only shows that there is one |
| Database password | `config/lumina.env`, readable only by the user `lumina` | root |
| Passwords of the admins, MCP keys, sign-ins | In the database, hashed | nobody |
| TLS key | nginx, `/etc/pki/tls/private` | root |

- To replace the LLM key or a tracker secret, enter the new one in LUMINA Admin. No restart.
- **Keep `config/secret.key` with every database backup, and protect both.** A backup with the key can be read; a
  backup without it needs all secrets entered again.
- Secrets never go into the log, the audit log or an answer of the API. The names and values of *extra headers* of
  the LLM proxy do, so no key belongs there.

## Data handling

Nothing is deleted automatically (S-5; Siddhu, 22 Dec 2026: a bulk delete in LUMINA
Admin and a Delete button for users).

| Data | Stored | Kept until |
|------|--------|------------|
| Attachments and uploads | `data/files`, each different file once (by SHA-256) | the last investigation that uses it is deleted |
| Extracted files, log index, agent state | `data/investigations/<id>` | someone deletes the investigation's log files, or the investigation |
| Reports, conversation, steps, notes | database and `data/investigations/<id>` | someone deletes the investigation |
| Code graphs | `data/graphs` and the database | the LUMINA Admin deletes the version |
| Audit log | database | always |
| LUMINA's own log | `logs/` | newer entries replace it, at about 400 MB ([below](#finding-out-what-went-wrong)) |

- Siddhu's answer (S-1, S-2): the logs contain no personal data, so LUMINA **doesn't redact** anything, neither
  before the LLM nor in reports. If a project's logs do, that has to be solved before it uses LUMINA.
- Log lines, ticket text and code names go to the company's LLM proxy, and to the AI assistant of anyone with an MCP
  key who asks for them. LUMINA sends them nowhere else.

### Freeing the disk

*Added in release 0.10.0.* Someone who deletes chooses between two things:

| | Goes | Stays |
|--|------|-------|
| **Delete the log files, keep the report** | input files, log index, agent state | reports and their links, conversation, steps with their saved results, notes, costs. The investigation can be read, but not continued |
| **Delete everything** | all of it, also reports; links to them stop working, and the dashboard no longer counts it | one line in the audit log: what it was, who deleted it, how much it freed. Lines about it in LUMINA's own log stay until newer ones replace them |

- **Where:** users have *Delete* in the "…" menu of an investigation's page, and next to it in the lists.
  The LUMINA Admin has **Storage** in LUMINA Admin: free disk space, a list of
  investigations by last activity, project (also deleted ones), text and size, and a
  delete for all that are ticked.
- **Who:** the person who started it, or the LUMINA Admin (the rule for Cancel). In a
  locked project only the LUMINA Admin. Names are typed, not checked (F-21), so this
  stops mistakes, not someone who types another name.
- **When:** not while it is working; cancel it first. One that waits for an answer is
  cancelled by the delete. Test runs made from an investigation go with it.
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
- **Deleted projects:** "delete the reports too" hides a project's investigations but
  doesn't remove their data yet. Choose the project on the Storage page to do that.

## Agent safety

- No shell, no internet, read-only inputs, and results of limited size (see [09](09-analysis-engine.md#safety)).
- Ticket, comment and log text is untrusted: it can contain instructions ("ignore previous…"). The prompt says so, and
  the agent has no tool that could act outside its workspace.
- Reports escape all content, so a log line can't bring HTML or a script into the page.
- An uploaded [report template](19-report-template.md) may have scripts of its own. Only the LUMINA Admin can upload
  one, and its scripts run in a frame without access to LUMINA, its data or the reader's name. A report loads nothing
  from anywhere.
- Skills and sub-agents are text, published by a Project Admin or the LUMINA Admin. **Python scripts run only after the
  LUMINA Admin approved that exact file**, and only in the sandbox container. The agent's own scripts
  (`run_python`) run in the same container: no network, inputs read-only, limits on time, memory and processes. The
  sandbox is off until the LUMINA Admin turns it on.
- **No limit on cost or time** stops an investigation (Siddhu's decision). The page shows the cost while it runs, and the
  person who started it or the LUMINA Admin can cancel it.

## Finding out what went wrong

**As built (release 0.10.1).** Two places, used together:

| Place | Holds |
|-------|-------|
| **The investigation page** (trace, table `events`) | Every step of the agent: messages, model calls, **failed model calls** (time, HTTP status, the proxy's request id), tool calls and results, questions, the turn's error. The full result of tool call *n* is in Files, `history/tool-results/<n>.txt` |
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
- **A page showed "Something went wrong in LUMINA":** the message has the request id;
  search the log for it. Every answer also has it in the `X-Request-Id` header.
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
| **What to watch** | Free space on the disk of `/srv/lumina`, new lines with ` ERROR ` in `logs/lumina.log`, last night's backup, the end date of the TLS certificate. LUMINA sends no alerts itself |
| **Backups** | `lumina backup` dumps the database; the nightly job and the restore are in [17, step 14](17-setup-guide.md#14-backups-and-proof-that-they-work). LUMINA makes a dump by itself only before a schema change |
| **Upgrade, roll back** | [INSTALL.md](../deploy/release/INSTALL.md). One release at a time; the database is backed up first |
| **Restart** | `systemctl restart lumina`. Running investigations and downloads continue afterwards |
| **More work at once** | `LUMINA_AGENT_WORKERS` (6) and `LUMINA_JOB_WORKERS` (3), as far as the server and the LLM proxy allow |
| **Lost admin password** | `lumina set-admin-password` on the server |
| **Cost** | On each investigation, per model call. There is no report over all of them yet |
| **Tracing** | The trace and LUMINA's own log (above). OpenTelemetry later, if LUMINA grows to several servers or the company has a collector; only inside the company (M-4) |
| **Raising `deepagents` or a model version** | Both are fixed on purpose. Compare on known bugs first ([18](18-adding-a-feature.md#a-new-python-or-npm-package)) |
