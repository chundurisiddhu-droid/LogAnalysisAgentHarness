# 07 – LUMINA Admin

LUMINA Admin is the admin area of the same web app (separate menu, admin roles
only). Each project carries its own knowledge for the agent.

> **As built in phase 6 (21 Dec 2026).** LUMINA Admin has: Projects (each with
> its tracker, file rules, code graph card with the Graph Manager password, and
> agent setup card with the Project Admin password), Models and limits (with the
> compaction setting), **Agent setup** (the global bundle), **Script approvals**,
> **Python sandbox**, Audit log and Admin password. A project's Project Admin signs
> in with that password at `/manage/<key>` (the same sign-in opens the project's
> code graph page) and edits the project bundle there. Both bundles use one editor:
> Files (tree, editor, new file from a template, upload a zip or a file), What the
> agent gets, Versions (make live, changes, edit from here, download as zip) and
> Test runs. Not built yet: Analysis types, Tool catalogue, Evaluation, Usage, the
> create wizard. The tracker connection and file rules stay with the LUMINA Admin.
> Choices made in phase 6 and not yet confirmed: text-only bundles (1 MB a file,
> 20 MB and 1,000 files a bundle); a script the LUMINA Admin saves is approved by
> that save; the sandbox is off until the LUMINA Admin turns it on.

## Screens

```
LUMINA Admin
├── Projects                 list, create, deactivate, delete
│   └── <Project>
│       ├── General          name, key, description, project admins, members/visibility
│       ├── Tracker          Jira/RTC connection, credentials, field mapping, attachment filters, [Test connection]
│       ├── Agent config     AGENTS.md files · Skills · Tools · Model & budgets · Versions · [Test run]
│       ├── Analysis types   enable RCA / RCA + FTA · default type · project notes, skills, model and report template per type
│       ├── Graphify         graph versions, upload (zip + logging_config.yaml), log-statement counts, indexing status, compare, activate/rollback
│       ├── Evaluation       known bugs + expected root causes; scores per config version
│       └── Usage            runs, cost, success rate, verdict stats
├── Analysis types           built-in RCA and RCA + FTA: description, method prompt, report template, rubric, sub-agents (see 16)
├── Decision model           small model that reads big tool results before the agent: settings; off, watch or on per project; its numbers and wrong answers (see 09)
├── Tool catalogue           global list of available tools (built by developers)
├── Storage                  free disk space, bulk delete of old investigations, unused downloads (see 13)
├── Global settings          models allowed, default budgets, share-link policy
└── Audit log
```

## Project lifecycle

| Action | Behaviour (proposal) |
|--------|----------------------|
| Create | Wizard: General → Tracker → Agent config (start from template) → Graphify (optional) → Test → Activate |
| Deactivate | No new analyses. Existing reports stay readable. |
| Delete | Soft delete first (30 days, restorable), then hard delete of data and files. Requires typing the project key. Needs LUMINA Admin role. Q P-4 covers what happens to the reports and share links. |

## Agent config

A project's agent config is a **versioned bundle**:

| Part | Format | Example |
|------|--------|---------|
| **AGENTS.md** (one or more) | Markdown, always loaded into the agent's prompt | System overview, component names, log formats, known noisy errors, how to read timestamps |
| **Skills** | Folder with `SKILL.md` (+ helper files), uploaded as zip, follows the Agent Skills spec | `can-trace-analysis`, `tcu-state-machine`, `android-logcat` |
| **Tools** | Pick from the tool catalogue and configure | `graph.*` tools, `jira_search_similar`, `grafana_metrics` (if ever needed) |
| **Model & budgets** | Settings | model, max tokens, max duration, max cost per run |

See the [sample config](samples/project-config/).

### Versioning workflow

```
Draft ──(Test run passes)──▶ Published (active) ──(new publish)──▶ Archived
   ▲                                                      │
   └───────────── Rollback = publish an old version ◀─────┘
```

- Edits always go into a **draft**. Publishing creates a new immutable version.
- Each run stores the config version it used (shown in the report footer).
- **Diff view** between versions (text diff for AGENTS.md, list diff for skills/tools).
- **Test run**: run the draft on a chosen ticket and compare with the published version. Results are hidden from normal users.

### Layering (proposal)

```
Global AGENTS.md (LUMINA-wide rules: report format, evidence rules, safety)
  + Project AGENTS.md
  + Project skills  (+ global skills shared by all projects)
```

Project content can add to the global rules but can't remove them. Q AD-2.

## Analysis types and report templates

Users pick an analysis type when they start an investigation: RCA, or
RCA + FTA (Siddhu, 18 Dec; FTA is not offered on its own). Each type has its own method and its own **report
template** that the agent fills in. LUMINA Admin manages the built-in types and
their default templates; Project Admins enable types, choose the default, and
can override a type's template and add project notes for it. Templates are
versioned with the agent config and can be tried with a test run. Full design:
[16](16-analysis-types.md).

## Tools: what "tools if required" means

Tools are **code**, written and reviewed by the LUMINA developers and
registered in the **tool catalogue**. Project admins **enable and configure**
them. They do not upload code (proposal, for security; Q AD-3).

Examples for the catalogue:

| Tool | Purpose |
|------|---------|
| `log_search`, `log_slice`, `error_groups`, `stacktraces`, `timeline` | Core log tools (always on) |
| `graph_search`, `graph_node`, `graph_neighbors`, `graph_path`, `graph_locate` | Graphify tools (on when a graph is active) |
| `ticket_history` | Read other LUMINA analyses of the same/similar tickets |
| `decode_can_trace` | Project-specific parser (example) |
| `symbolicate_crash` | Map crash addresses to symbols (example) |

## Permissions

| Action | LUMINA Admin | Project Admin | User |
|--------|:-:|:-:|:-:|
| Create / delete project | ✔ | — | — |
| Edit project settings, tracker | ✔ | ✔ (own) (phase 6: LUMINA Admin only) | — |
| Edit agent config, publish | ✔ | ✔ (own) | — |
| Approve a Python script (exact content) | ✔ | — | — |
| Python sandbox settings | ✔ | — | — |
| Upload / activate graph | ✔ | ✔ (own) | — (Q G-6) |
| Manage tool catalogue | ✔ | — | — |
| Edit global analysis types and their templates | ✔ | — | — |
| Enable analysis types, set the default, override a type's template (own project) | ✔ | ✔ (own) | — |
| Delete an investigation, or only its log files (see [13](13-security-and-operations.md#freeing-the-disk)) | ✔ | — | own, unless the project is locked |
| Bulk delete, unused downloads (*Storage*) | ✔ | — | — |
| View audit log | ✔ | own project | — |
