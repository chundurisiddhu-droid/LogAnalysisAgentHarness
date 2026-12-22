# 05 – Data model (proposal)

## Entities and relationships

```
Project 1─* ProjectMember (user, role)
Project 1─* TrackerConnection (Jira | RTC)
Project 1─* AgentConfigVersion ─* Skill, ToolSetting     (one "published" at a time)
Project 1─* GraphVersion ─* GraphNode, GraphEdge          (one "active" at a time)
AnalysisType 1─* ReportTemplate (versions; global, or overridden per project)
Project 1─* ProjectAnalysisTypeSetting *─1 AnalysisType   (enabled, default, notes)
Project 1─* Ticket (snapshot of Jira/RTC data)
Ticket  1─* Analysis 1─* Run 1─1 Report 1─* ShareLink
Run     *─* Input (TicketAttachment | LocalUpload)
Analysis 1─* Comment, Verdict, FollowUp
User    1─* (Analyses, Runs, Comments, ...)
AuditEvent (who, what, when, before/after)
```

## Main tables

| Entity | Key fields |
|--------|-----------|
| **Project** | id, key (`SUZUKI`), name, description, status (active/inactive/deleted), default_source (jira/rtc), created_by |
| **ProjectMember** | project_id, user_id, role (user / project_admin) |
| **TrackerConnection** | project_id, type, base_url, auth_type, secret_ref (vault), jira_project_keys / rtc_project_area, attachment filters |
| **AgentConfigVersion** | project_id, version, status (draft/published/archived), agents_md (text, or several files), model, budgets, notes, created_by |
| **Skill** | config_version_id, name, description, bundle_uri (object storage), enabled |
| **ToolSetting** | config_version_id, tool_name, enabled, settings (JSON) |
| **GraphVersion** | project_id, version, repo (Q G-4), status (uploaded/indexing/ready/failed/active/archived), source_commit, node_count, edge_count, zip_uri, report_md, stats, diff_summary, uploaded_by |
| *(18 Dec)* | The graph index is now a **SQLite file per graph version** (built at upload by LUMINA, an approach learned from the team's toolkit), so GraphNode / GraphEdge below become columns of that file rather than Postgres tables. GraphVersion gains `index_uri` and an optional `source_snapshot_uri` (H-7). |
| **GraphNode** | graph_version_id, node_id, label, norm_label, file_type, source_file, source_location, community, attrs (JSON), search vector |
| **GraphEdge** | graph_version_id, source, target, relation, confidence, confidence_score, source_file, weight |
| **Ticket** | project_id, source (jira/rtc/local), external_id, url, summary, description, status, priority, component, reporter, fetched_at, raw (JSON) |
| **TicketAttachment** | ticket_id, external_id, filename, size, mime, created_at, author, sha256 (after download) |
| **LocalUpload** | id, uploaded_by, filename, size, sha256, object_uri |
| **AnalysisType** | key (`rca` / `rca_fta`), version, name, description, method_prompt, extra_tools, subagents, pinned_skills, rubric, status |
| **ReportTemplate** | analysis_type_key, project_id (null = global), version, html (with `data-lumina-*` section markers), sections (derived: id, title, kind, required, guidance), status (draft/published/archived) |
| **ProjectAnalysisTypeSetting** | project_id, analysis_type_key, enabled, is_default, project_notes, pinned_skills, model |
| **Analysis** | id, project_id, ticket_id, title, **analysis_type** (current), created_by, status (derived from latest run), latest_run_id, verdict summary |
| **Run** | id, analysis_id, number, parent_run_id (when "continue"), status, question, include_comments, **analysis_type, analysis_type_version, template_version**, config_version_id, graph_version_id, model, started/finished, tokens, cost, error |
| **RunInput** | run_id, kind (attachment/local/comments), role (failure log / good-run reference log), ref_id |
| **Report** | run_id, analysis_type, template_version, result_json (the filled template), html_uri, pdf_uri, summary, root_cause, root_cause_label (confirmed / hypothesis) |
| **ShareLink** | report_id (or analysis_id → latest), token, created_by, expires_at, access (Q R-3), revoked |
| **Comment** | analysis_id, run_id, anchor (finding id / log ref), author, body, created_at |
| **Verdict** | analysis_id, run_id, user_id, value (confirmed/partial/wrong), reason |
| **FollowUp** | run_id, question, answer, asked_by |
| **OutputCheck** *(22 Dec)* | The [decision model](09-analysis-engine.md#decision-model)'s answer for one tool result: investigation_id, turn_id, call_number, tool, args, agent_name, model_name, basis (model deployment and instructions), mode (watch / on), answer (relevant / nothing / unsure / failed), reason, noticed, hidden, opened_at, saved_tokens, duration_ms, measured_at, wrong, wrong_refs. **Project** gains decision_mode and decision_basis. |
| **AuditEvent** | actor, action, entity, entity_id, before, after, at |

## Duplicate-check key

`(project_id, ticket.source, ticket.external_id)`. Case-insensitive. A URL is
resolved to the key first. Local-only analyses are never duplicates, unless we
match by file hash (Q A-3).

## "What changed since last analysis"

Compare the latest run's inputs against the current ticket snapshot: new or
removed attachments (by external ID and hash), new comments (by ID / date),
description changed (hash).
