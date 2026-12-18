# 14 – Roadmap (proposal)

Durations are rough and depend on team size (Q D-5).

| Phase | Scope | Exit criteria |
|-------|-------|---------------|
| **0. Decisions & spikes** | Answer [open questions](15-open-questions.md). Spikes S1–S6 (Jira, RTC, Graphify index, correlation, agent on real bugs, report). | Docs agreed. Spikes green. |
| **1. Foundation** | Repo, CI, SSO login, DB, object storage, project model, minimal Admin (create project, tracker connection). | Admin can create "Suzuki" and test the Jira connection. |
| **2. Ticket intake** | Fetch ticket, attachment list + selection, comments toggle, local upload, duplicate check popup. | User completes the intake flow end to end (no agent yet). |
| **3. Analysis MVP** | Workers + queue, workspace prep, extraction, log index, Deep Agent with core log tools + project AGENTS.md, live progress. | Correct root cause on golden set (≥ 3 bugs) for the pilot project. |
| **4. Reports & sharing** | AnalysisResult, HTML template, share links, download HTML/JSON, report viewer. | Shared link opens for another user. Report matches the sample. |
| **5. Graphify** | Zip upload, validation, indexing, versions, activate/rollback, diff summary, agent graph tools, "Code involved" section. | Agent cites code nodes. Lookups < 200 ms on the real graph. |
| **6. MCP** | MCP server with the tool set in [11](11-mcp-server.md), auth. | Full flow from Claude via MCP. |
| **7. Collaboration** | Comments, verdicts, follow-ups, continue-runs, search, post to ticket. | Pilot users build on each other's analyses. |
| **8. Admin complete & RTC** | Skills, tool catalogue, config versions, test runs, evaluation screen, audit; RTC adapter. | Second project (RTC-based) onboarded by its own admin. |
| **9. Hardening & rollout** | Security review, redaction, retention, PDF, monitoring, load tests, docs. | Go-live for all projects. |

Order can change: if code correlation is the main selling point, Graphify (5)
moves before Reports (4) (Q G-1).
