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

- Logs may contain **personal data** (e.g. VINs, phone numbers, emails) and
  **secrets**. Optional per-project **redaction** before data reaches the LLM
  and before evidence goes into reports (Q S-2).
- The LLM provider/endpoint must be approved for this data (Q M-1, S-1).

### Freeing the disk

*Added in release 0.10.0.* Someone who deletes chooses between two things:

| | Goes | Stays |
|--|------|-------|
| **Delete the log files, keep the report** | input files, log index, agent state | reports and their links, conversation, steps with their saved results, notes, costs. The investigation can be read, but not continued |
| **Delete everything** | all of it, also reports; links to them stop working, and the dashboard no longer counts it | one line in the audit log: what it was, who deleted it, how much it freed |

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

## Operations

| Area | Plan |
|------|------|
| Monitoring | API latency/errors, queue length, run durations, success rate, LLM cost per project |
| Tracing | OpenTelemetry across API → worker → LLM. LangSmith only if approved for log data. |
| Scaling | Worker pool autoscaling on queue length. Concurrency limits per project and per user. |
| Reliability | Runs checkpointed (LangGraph checkpointer). A crashed worker leads to resume or a clean retry. |
| Backups | DB daily + point-in-time recovery. Object storage versioning. |
| Environments | dev → staging → prod. Pilot with 1–2 projects. |
| Upgrades | `deepagents` and model versions pinned. Golden-set evaluation before upgrades. |
