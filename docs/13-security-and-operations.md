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

| Data | Stored | Retention (proposal, Q S-5) |
|------|--------|-----------------------------|
| Raw attachments & uploads | Object storage, encrypted | 90 days after the last run |
| Extracted files / workspace | Object storage / worker disk | Deleted after the run (keep the log index) |
| Reports (HTML/JSON) | Object storage + DB | Kept until the project is deleted |
| Graph zips + index | Object storage + DB | Last N versions |
| Audit log | DB | 1 year+ |

- Logs may contain **personal data** (e.g. VINs, phone numbers, emails) and
  **secrets**. Optional per-project **redaction** before data reaches the LLM
  and before evidence goes into reports (Q S-2).
- The LLM provider/endpoint must be approved for this data (Q M-1, S-1).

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
