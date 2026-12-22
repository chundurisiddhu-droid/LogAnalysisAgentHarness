# 16 – Analysis types: RCA, or RCA + FTA

> **Decision (Siddhu, 18 Dec 2026):** when starting an investigation, the user
> picks which agent runs. There are **two options: root cause analysis (RCA)**,
> or **RCA + fault tree analysis (RCA + FTA)**. FTA is not offered on its own
> (Siddhu, 18 Dec). This doc plans how that works across the intake screen,
> the agent harness ([09](09-analysis-engine.md)), LUMINA Admin
> ([07](07-lumina-admin.md)) and the reports ([10](10-reports-and-sharing.md)).
> **Each type has its own report template** that the agent fills in (Siddhu,
> 18 Dec): RCA gets the RCA template, RCA + FTA the combined FTA & RCA template.

## The two types

| Type | Question it answers | Method | Main output |
|------|---------------------|--------|-------------|
| **RCA** | Why did this bug happen? | Evidence first: from the symptom back in time to the first anomaly, then confirm one root cause | Root cause with its evidence label, failure point, timeline, log and code evidence |
| **RCA + FTA** | What could cause this failure, which causes do the logs support or rule out, and which one actually happened? | Two phases. **FTA phase:** top-down (deductive), in the style of IEC 61025: the failure is the **top event**, broken down through **AND / OR gates** into intermediate and **basic events**; every event is checked against the logs and the code graph. **RCA phase:** digs into the supported branch. The root cause must be a confirmed or hypothesis event in the tree | A fault tree with every event marked *confirmed*, *hypothesis*, *ruled out* or *no data*, plus the RCA sections, linked to each other |

Why FTA comes with RCA: FTA guards against tunnel vision. It shows the causes
that were ruled out and the ones the logs can't decide. RCA gives depth on the
cause that actually happened.

## Choosing the type

| Where | How |
|-------|-----|
| **New investigation** | An *Analysis type* choice above **Start analysis**: RCA, or RCA + FTA, each with a one-line description. Preselected: the project's default. Only the types the project has enabled are shown. See [02](02-user-workflows.md). |
| **"Already analysed" banner** | Lists each existing session with its type, so the user can see whether a fault tree already exists before starting one. |
| **Inside a session** | In an RCA session the user can **add FTA** for the next turn. The session becomes RCA + FTA from then on, and the next report version contains both. Earlier report versions keep their type. (AT-3) |
| **MCP** | `start_analysis(..., analysis_type="rca" \| "rca_fta")`. Left out: the project's default. |
| **Dashboard** | Filter by type; stats per type. |

## How the harness runs each type

An analysis type is a **versioned definition** that the harness reads at the
start of each turn, the same way it reads the agent config. Everything that
isn't type-specific is shared.

| Part | Shared by all types | Type-specific |
|------|:-------------------:|---------------|
| Workspace, inputs, log index | ✔ | |
| Tools: logs, graph, files, `run_python`, `ask_user`, `compact_context` | ✔ | RCA + FTA adds the fault-tree tools (below) |
| Notes, tool-call ledger, coverage map, compaction | ✔ (one set per session) | RCA + FTA adds `/notes/fault-tree.json`, kept through compaction like the other notes |
| `AGENTS.md`, skills, project sub-agents | ✔ | A type can pin skills (for example a project's FTA subsystem list) |
| Method prompt | | RCA method; RCA + FTA method (FTA phase, then RCA phase) |
| Built-in sub-agents | `log-investigator`, `code-correlator`, `timeline-builder`, `script-writer` | RCA + FTA adds `branch-checker` |
| **Report template** | | One per type: the sections the agent must fill in. See [Templates](#report-templates) |
| Checks, rubric | Evidence checks | Template completeness, type-specific checks |

```python
atype = load_analysis_type(project, turn.analysis_type)   # rca | rca_fta, versioned
agent = create_deep_agent(
    system_prompt=LUMINA_PROMPT + atype.method_prompt + project_type_notes,
    tools=shared_tools + atype.extra_tools + report_tools(atype.template, atype.checks),
    subagents=builtin_subagents() + atype.subagents + cfg.subagents,
    skills=["/skills/global/", "/skills/project/"],         # plus atype.pinned_skills
    ...                                                     # everything else as in 09
)
```

### RCA + FTA: one agent in two phases (recommended)

| Option | How | Verdict |
|--------|-----|---------|
| **A. One agent, two phases** | Phase 1 builds and checks the fault tree (one `branch-checker` sub-agent per branch, in parallel). Phase 2 runs the RCA method on the branches marked confirmed or hypothesis. | ✅ One set of notes, one ledger, no duplicate searches, one consistent answer |
| B. Two agents in parallel, then merge | RCA agent and FTA agent run side by side; a merge step combines them | Faster on the clock, but searches the same logs twice and the two can disagree |

## FTA in detail

This is the **FTA phase** of RCA + FTA. It never runs on its own.

> **As built in phase 7 (21 Dec 2026, release 0.7.0):** option A, one agent in two
> phases. The tree is `/notes/fault-tree.json`, changed only by the fault-tree tools;
> LUMINA computes the minimal cut sets (AND, OR, priority-AND; undeveloped events are
> leaves), their status, the suspect path and what each gate's causes say. Sub-agents
> `scope`, `branch-checker` and `reviewer` hand in result files; `merge_results`
> applies them strongest evidence first (engineer, code, good-run diff, log) and keeps
> every disagreement as a conflict. Event labels are Confirmed, Hypothesis, Ruled out
> and No data. The report template is `lumina-rca-fta` 1; the tree also downloads in
> the team's format. Details: [14](14-roadmap.md#phase-7-in-detail).

**Method (system prompt for the FTA phase):** this adopts the phases of the team's
existing FTA method (index, scope, call tree, branch expansion, log correlation
and sequence, code deep dive and independent review, deliver), written new for
LUMINA (see [09](09-analysis-engine.md)). No probabilities and no confidence
scores, only evidence labels (Siddhu, 18 Dec). Its key rule: **a missing log line never
eliminates a cause**. Only explicit success messages, matching good-run log
milestones, code proof or an engineer's override can, and any "not observed"
claim needs a verified-absence search. In outline:

1. **Top event:** state the observed failure from the ticket, for example
   "Trip data not uploaded after ignition cycle".
2. **Build the expected path:** from the code graph, list the stages the
   feature should pass through (S1..Sn: component, function, IPC boundaries),
   and find each stage's log evidence in the failure log and, if there is one,
   the good-run log. The **failure fence** is the boundary between the last
   healthy stage and the first divergent one.
3. **Break it down:** for each event ask "what could directly cause this?"
   Join the causes with **OR** (any one is enough) or **AND** (all are needed).
   Use the code graph to find real causes: callers, conditions, the components
   that log on the path (`graph_neighbors`, `graph_path`, `graph_locate`), and
   the project's `AGENTS.md` and skills for known failure modes.
4. **Stop** at **basic events** (something the logs can show, or a cause outside
   the system such as "no network"), or mark an event **undeveloped** when
   there isn't enough knowledge to break it down further.
5. **Check every event** against the logs (in parallel, with `branch-checker`):
   - *confirmed*: log evidence that it happened;
   - *ruled out*: evidence that it didn't;
   - *hypothesis*: indirect evidence only;
   - *no data*: the logs don't show it; listed under gaps with the log that would.
6. **Mark the suspect path** from a basic event up to the top event, and
   the **minimal cut sets** among confirmed and hypothesis events (the smallest
   combinations of basic events that are enough to cause the top event).
7. **Hand the tree to the RCA phase**, which digs into the confirmed and hypothesis
   branches.

**Fault-tree format:** LUMINA's fault-tree JSON uses the same structure as
the team's existing format (the team's report template embeds one, read by its
interactive viewer), so that template can show LUMINA's trees. LUMINA writes
its own schema to match; no files are copied. Each event records a **verdict
source** (direct log evidence, good-run log diff, code inspection, no log
coverage, engineer review…). The team's verdict values map onto the labels:
*fail confirmed* is confirmed, *pass eliminated* is ruled out, a suspected
event is a hypothesis, and *inconclusive, not instrumented* is no data. Gates can also be **priority-AND** (the causes must happen in
a given order), which matters for timing bugs.

**Fault-tree tools** (they edit `/notes/fault-tree.json`, validate every change,
keep event IDs stable, and update the live tree in the UI):

| Tool | Does |
|------|------|
| `fault_tree_view` | Show the tree, or one branch, compactly |
| `fault_tree_add_event` | Add an event under a parent: label, kind, gate |
| `fault_tree_update_event` | Change label, gate or kind; move it to another parent |
| `fault_tree_set_status` | Set status, evidence (log lines, graph nodes) and reasoning |
| `fault_tree_remove_event` | Remove an event and its branch (kept in the trace) |

**The `fault_tree` section** (the template section kind that holds the tree):

| Field | Content |
|-------|---------|
| `top_event` | ID of the top event |
| `events[]` | id, label, kind (top / intermediate / basic / undeveloped), gate (AND / OR), children[], label (confirmed / hypothesis / ruled_out / no_data), evidence refs, reasoning |
| `suspect_path[]` | Event IDs from a basic event up to the top event |
| `minimal_cut_sets[]` | Lists of basic event IDs |
| `gaps[]` | Events with no data, and which logs or data would decide them |

**Checks in `submit_report`** (problems go back to the agent to fix):

- It is a tree with one top event, no cycles, and the top event matches the ticket's symptom.
- Every event with children has an AND or OR gate.
- Every *confirmed* or *ruled out* event cites evidence, and the evidence exists (same checks as RCA: the log line contains the quoted text, the graph node exists).
- Every *no data* event is listed in gaps, with the data that would decide it.
- The suspect path runs from a basic event to the top event without passing through a ruled-out event.

**Extra checks for RCA + FTA:** the root cause is a basic event on the suspect
path, labelled confirmed or hypothesis, and the RCA timeline and the tree cite the same
key evidence.

## Report templates

Each analysis type has a **template**: the list of sections its report must
contain. The agent's job is to fill it in, so reports of the same type always
have the same structure, the one your teams already use.

- **Who provides it:** LUMINA ships a default template per type (below). A
  LUMINA Admin can replace a type's template for all projects, and a Project
  Admin can override it for one project. Templates are versioned with the agent
  config, and each report version records the template version it used.
- **Templates are HTML files** (AT-6, Siddhu 18 Dec), so reports keep the
  layout and look your teams already use. LUMINA fills the template's sections
  and keeps everything else as it is.
- **What LUMINA needs to know about each section:** its title, what the agent
  should write there (guidance), whether it is required, and its **kind**, which
  tells the renderer how to show it and the checks what to verify. This is
  stored as `data-lumina-*` attributes on the section's element:

```html
<!-- Example: part of an RCA template -->
<h2>Problem description</h2>
<div data-lumina-section="problem" data-lumina-kind="text" data-lumina-required="true"
     data-lumina-guidance="What the user saw, in 2–4 sentences, from the ticket and the extra info."></div>

<h2>5 Whys</h2>
<ol data-lumina-section="five_whys" data-lumina-kind="list" data-lumina-min-items="3"
    data-lumina-guidance="Each why must cite a log line or graph node."></ol>

<h2>Root cause</h2>
<div data-lumina-section="root_cause" data-lumina-kind="root_cause" data-lumina-required="true"></div>

<h2>Corrective actions</h2>
<table data-lumina-section="corrective_actions" data-lumina-kind="table">
  <thead><tr><th>Action</th><th>Owner component</th><th>Priority</th></tr></thead>
</table>
```

- **Uploading a template:** nobody has to add those attributes by hand. When an
  admin uploads an HTML template, LUMINA reads it and proposes the sections:
  - each `<section id="…">` (or each heading, if there are no sections) becomes a section;
  - each `[BRACKETED PLACEHOLDER]` becomes a field, and its text becomes the agent's guidance;
  - example rows (table rows, timeline entries, cards) become **repeatable rows**.
  The admin checks the kinds, marks required sections, tags each section with
  the analysis types it belongs to, and previews the template filled with
  sample content. LUMINA then saves the markers into the template.
- **One template can serve several types.** A combined FTA + RCA template is
  common (the team's own template is one). Each section is tagged with its
  types: an RCA report hides the FTA sections.
- **Interactive templates:** a template may contain scripts (tabs, an
  interactive fault-tree viewer) once a LUMINA Admin has approved that template
  version. The agent's output never goes in as HTML: the agent fills
  structured data (JSON), and the template renders it, escaping all text, so
  log content can't inject HTML or script.
- **Self-contained and offline:** stylesheets and images are inlined.
  Libraries a template loads from the internet (for example Mermaid from a CDN)
  are not loaded when the report opens: LUMINA pre-renders Mermaid diagrams to
  inline SVG when it builds the report (keeping the diagram source), and bundles
  any other library at upload. So the report opens offline, as an email
  attachment, and never calls outside the company.

**Section kinds:** `text`, `list`, `table`, `expected_actual`, `failure_point`,
`root_cause`, `timeline`, `log_evidence`, `code_involved`, `fault_tree`,
`events_table`, `cut_sets`, `ruled_out`, `gaps`, `next_steps`. Kinds that hold
evidence get the evidence checks automatically.

**How the agent fills it:**

- At the start of a turn the agent gets the template (titles, guidance, required sections).
- `report_fill_section(section_id, content)` fills or updates one section in a
  draft (`/notes/report-draft.json`). The draft is part of the notes, so it
  survives compaction, and the UI can show it filling up live.
- `submit_report()` checks the draft: every required section is filled, each
  section matches its kind (a table has its columns, a `fault_tree` is a valid
  tree), and all evidence exists. Problems go back to the agent. When it passes,
  the draft becomes the next report version and is rendered to HTML.
- For RCA + FTA, the template is the combined FTA & RCA template (the team's
  own template is one).

## Reports

The tables below are LUMINA's **default templates**; your own HTML templates
replace them. Every report also gets a header (with a type badge) and an
appendix (inputs, config, template and graph versions, model, cost). The HTML
stays one self-contained file that works offline: the tree diagram is drawn as
inline SVG by the renderer, with no external scripts.

| RCA | RCA + FTA |
|-----|-----------|
| Summary | Summary: the root cause, where it sits in the tree, and the suspect path in one sentence |
| Expected vs. actual behaviour | Expected vs. actual, failure point, root cause with its label, evidence for and against, how to confirm (RCA sections) |
| Failure point | **Fault tree diagram**: AND/OR gate symbols; events coloured by status (confirmed red, hypothesis orange, ruled out grey and struck through, no data dashed); root-cause path highlighted; branches collapsible; click an event to see its evidence |
| Root cause with its label, evidence for and against, how to confirm | **Events table**: event, gate, status, evidence (`file:line`), reasoning |
| Timeline | Minimal cut sets |
| Log lines involved | Timeline |
| Code involved | Log lines involved, grouped by event |
| Ruled out | Code involved, linked from events |
| Next steps, gaps, appendix | Ruled-out branches and gaps (undecided events and the data that would decide them), merged from both phases |
| | Next steps, appendix |

### Engineer review (in the report)

Each fault-tree event can carry a **review prompt**: a question for the
engineers that the logs couldn't answer (non-blocking, unlike `ask_user`).
In the report's interactive view an engineer can set a **disposition** per
event (for example defect-free, fix needed, need more logs), **override a
verdict** to try a what-if, add notes and attach a log snippet. **"Send to
agent"** starts the session's next turn with this feedback, and the agent
re-evaluates the tree and writes the next report version. No exporting and
re-importing of feedback files.

## LUMINA Admin

**Global (LUMINA Admin):** the two built-in types (RCA, and RCA + FTA). For each: name and
description shown to users, method prompt, **report template**, rubric,
built-in sub-agents, pinned skills. Versioned and test-run like the agent
config. The section kinds, the evidence checks and the fault-tree checks are
code, so they change only with a LUMINA release.

**Per project (Project Admin):**

- Enable or disable each type, and choose the **default** type.
- Override a type's **report template** for this project (upload or edit in the browser, preview with sample content).
- Add **project notes per type**, for example for RCA + FTA: "Start from these
  subsystems: power management, connectivity, backend, CAN gateway."
- Pin project skills per type (for example `fta-tcu-subsystems`).
- Optionally choose a model per type (RCA + FTA may need a stronger model).
- **Golden set per type**: expected root cause for RCA; expected root cause and confirmed path for RCA + FTA.

See [07](07-lumina-admin.md).

## Data, cost and evaluation

- New entities: `AnalysisType`, `ReportTemplate` and `ProjectAnalysisTypeSetting`;
  sessions, turns and report versions record their type and template version.
  See [05](05-data-model.md).
- RCA + FTA usually takes more tokens (many branches). The session's
  cost display shows it as always; the dashboard shows cost per type. No limits (A-8).
- Each type is evaluated on its own golden set before a change goes live.

## Build order

Added to the harness build order in [09](09-analysis-engine.md#build-order-fits-roadmap-phase-3):
templates come with the report step (H8: template format, `report_fill_section`,
`submit_report`, renderer for each section kind, default RCA template). Then
**H9: RCA + FTA** (fault-tree tools, `branch-checker`, `fault_tree` section
and checks, tree diagram, two-phase method, combined template, extra checks).

## Open points

| ID | Question | Proposal |
|----|----------|----------|
| AT-1 | Should FTA be **quantitative** (a probability for each basic event, and for the top event), or qualitative with evidence status only? | ✅ **Answered (18 Dec): qualitative.** No probabilities or confidence scores anywhere, only evidence labels |
| AT-2 | Only these two types, or may admins add others later (for example crash triage, performance analysis, FMEA)? | Two in v1. The definition format already allows more; a new type needs a schema and report template from a developer |
| AT-3 | Inside a session, may users add FTA to an RCA session for the next turn? | Yes; the session becomes RCA + FTA, and FTA can't be removed again |
| AT-4 | Does your company use an FTA standard or tool the tree should match or export to (IEC 61025 symbols, a specific FTA tool, Excel)? | IEC 61025-style symbols in the report; tree also downloadable as JSON |
| AT-5 | Default type for new projects? | RCA |
| AT-6 | What format are your RCA and FTA templates in today? | ✅ **Answered (18 Dec): HTML files.** LUMINA uses them as they are (see [Report templates](#report-templates)). ⏳ Please share the two templates, or a copy with the company content removed, so the defaults and the upload screen fit them |
| AT-7 | Is the shared template the one for both RCA and FTA, or is there also a separate FTA-only template? Can you share the fault-tree JSON schema file it refers to? | ✅ **Answered (18 Dec):** schemas shared (result and feedback); the toolkit's interactive viewer shows the fault tree. One combined template, tagged per type |
| AT-8 | Which agents can users pick? | ✅ **Answered (18 Dec): RCA, and RCA + FTA.** No FTA on its own |
