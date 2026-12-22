# 13 – Security & operations

## Authentication & authorisation

- Company **SSO (OIDC)** for UI and MCP. No local passwords.
- Roles: User, Project Admin, LUMINA Admin (see [07](07-lumina-admin.md#permissions)).
- Project visibility (Q P-2): all projects visible to all employees, or membership-based.
- **Tracker permission leak risk:** with a shared service account (Q T-5), a
  report may show content of a ticket a viewer can't open in Jira/RTC.
  Options: check the viewer's tracker access before showing, restrict by
  project membership, or accept the risk for internal projects.

## Secrets

- Tracker credentials and LLM keys in a secret store (Vault / cloud KMS / K8s secrets). Never in the DB in plain text, never in logs or reports.
- Credentials can be rotated per project from Admin.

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

- Logs may contain **personal data** (e.g. VINs, phone numbers, emails) and
  **secrets**. Optional per-project **redaction** before data reaches the LLM
  and before evidence goes into reports (Q S-2).
- The LLM provider/endpoint must be approved for this data (Q M-1, S-1).

### Freeing the disk

*Added in release 0.10.0.* Someone who deletes chooses between two things:

| | Goes | Stays |
|--|------|-------|
| **Delete the log files, keep the report** | input files, log index, agent state | reports and their links, conversation, steps with their saved results, notes, costs. The investigation can be read, but not continued |
| **Delete everything** | all of it, also reports; links to them stop working, and the dashboard no longer counts it | one line in the audit log: what it was, who deleted it, how much it freed. Lines about it in LUMINA's own log stay until newer ones replace them |

- **Where:** users have *Delete* on an investigation's page and next to it in the lists.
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

- No shell, no internet, read-only inputs, capped tool output (see [09](09-analysis-engine.md#budgets--safety)).
- Ticket, comment and log text is untrusted: it can contain instructions ("ignore previous…"). The prompt and tools are designed so such text can't trigger actions.
- Reports escape all content (no HTML/script injection through logs).
- Skills are reviewed Markdown/text. Tools are code from the catalogue only.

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

| Area | Plan |
|------|------|
| Monitoring | API latency/errors, queue length, run durations, success rate, LLM cost per project |
| Tracing | The trace and LUMINA's own log (above). OpenTelemetry later, if LUMINA grows to several servers or the company has a collector; only inside the company (M-4). |
| Scaling | Worker pool autoscaling on queue length. Concurrency limits per project and per user. |
| Reliability | Runs checkpointed (LangGraph checkpointer). A crashed worker leads to resume or a clean retry. |
| Backups | DB daily + point-in-time recovery. Object storage versioning. |
| Environments | dev → staging → prod. Pilot with 1–2 projects. |
| Upgrades | `deepagents` and model versions pinned. Golden-set evaluation before upgrades. |
