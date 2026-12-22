# 16 – Analysis types: RCA, or RCA + FTA

> **Decision (Siddhu, 18 Dec 2026):** when starting an investigation, the user
> picks which agent runs. There are **two options: root cause analysis (RCA)**,
> or **RCA + fault tree analysis (RCA + FTA)**. FTA is not offered on its own
> (Siddhu, 18 Dec). **Each type has its own report template** that the agent fills in:
> RCA gets the RCA template, RCA + FTA the combined one.
>
> Built in phase 7, release 0.7.0. This page describes release 0.10.1.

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
| **New investigation** | *Agent*: RCA, or RCA + FTA. The project's default is chosen already |
| **Banner about earlier investigations** | Shows the type of each, so people see whether there is a fault tree |
| **In an RCA investigation** | *Add FTA*: it becomes RCA + FTA from the next turn on, and can't go back (AT-3). Earlier report versions stay as they are |
| **MCP** | `start_investigation(…, agent="rca" \| "rca_fta")`, and `add_fta` |

## How the agent runs each type

**One agent in two phases:** the FTA phase builds and checks the tree, then the RCA phase digs into the branches that
are confirmed or a hypothesis. So there is one set of notes, no log is searched twice, and there is one answer.
(Two agents side by side were considered: faster, but they repeat searches and can disagree.)

| Part | RCA | RCA + FTA adds |
|------|-----|----------------|
| Tools | Logs, code graph, files, notes, Python, questions, report | Fault-tree tools, `merge_results` |
| Sub-agents | Those of the agent setup | `scope`, `branch-checker`, `reviewer` |
| Skills | Those of the agent setup | `fta-method`, `log-reading` |
| Notes | `/notes/` | `/notes/fault-tree.json` |
| Report template | `lumina-rca` | `lumina-rca-fta` |
| Checks | Evidence checks ([10](10-reports-and-sharing.md#checks-before-a-report-is-accepted)) | The checks of the tree, and a review by `reviewer` |

The types are code (`AgentType`, `harness/prompt.py`, `fta/`). A third type needs a developer (AT-2).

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
- Every event with children has a gate.
- Every *confirmed* or *ruled out* event cites evidence, and the evidence exists (same checks as RCA: the log line contains the quoted text, the graph node exists).
- Every *no data* event is listed in gaps, with the data that would decide it.
- The suspect path runs from a basic event to the top event without passing through a ruled-out event.

**Extra checks for RCA + FTA:** the root cause is a basic event on the suspect
path, labelled confirmed or hypothesis, and the RCA timeline and the tree cite the same
key evidence.

## Report templates

Both templates are in the code (`reports/template.py`): sections with a kind, a guidance text for the agent, an example,
and whether they are required. The agent fills one at a time with `report_fill_section`; the draft is a note, so it
survives compaction. `submit_report` checks it and makes the next version. Every report records its template and version.

**Planned, not built (AT-6, Siddhu 18 Dec):** LUMINA should use the teams' own **HTML templates** as they are. An admin
uploads one, LUMINA proposes the sections in it, and the agent's data fills them, escaped and without anything loaded
from the internet. It waits for a copy of the templates without company content. The full design is in the history of this file
(before 22 Dec 2026).

## Reports

The sections of both templates are in [10](10-reports-and-sharing.md#report-sections). LUMINA adds to an RCA + FTA
report, from the tree itself: the expected path and the failure fence, the tree as a picture (gates, events
coloured by label, ruled-out ones struck through, the suspect path highlighted), a table of all events with their
evidence, the minimal cut sets, the undecided events and the reviewer's open points. The picture is SVG inside the
file, without scripts.

### Engineer review (in the report)

An event can carry a question for the engineers that the logs couldn't answer. It doesn't stop the agent, unlike
`ask_user`. On the report page an engineer can change the label of an event (also to try a what-if), set a disposition
(no defect, fix needed, more logs needed) and add a note. **Send to agent** starts the next turn: the agent works through
the tree with it and writes the next version.

## Cost

RCA + FTA usually takes more tokens, because it checks many branches. The page shows the cost while it runs; there is no
limit (A-8).

## Open points

| ID | Question | Proposal |
|----|----------|----------|
| AT-1 | Should FTA be **quantitative** (a probability for each basic event, and for the top event), or qualitative with evidence status only? | ✅ **Answered (18 Dec): qualitative.** No probabilities or confidence scores anywhere, only evidence labels |
| AT-2 | Only these two types, or may admins add others later (for example crash triage, performance analysis, FMEA)? | Two in v1. The definition format already allows more; a new type needs a schema and report template from a developer |
| AT-3 | Inside a session, may users add FTA to an RCA session for the next turn? | Yes; the session becomes RCA + FTA, and FTA can't be removed again |
| AT-4 | Does your company use an FTA standard or tool the tree should match or export to (IEC 61025 symbols, a specific FTA tool, Excel)? | IEC 61025-style symbols in the report; tree also downloadable as JSON |
| AT-5 | Default type for new projects? | RCA |
| AT-6 | What format are your RCA and FTA templates in today? | ✅ **Answered (18 Dec): HTML files.** LUMINA should use them as they are (see [Report templates](#report-templates)); not built yet. ⏳ Please share the two templates, or a copy with the company content removed, so the defaults and the upload screen fit them |
| AT-7 | Is the shared template the one for both RCA and FTA, or is there also a separate FTA-only template? Can you share the fault-tree JSON schema file it refers to? | ✅ **Answered (18 Dec):** schemas shared (result and feedback); the toolkit's interactive viewer shows the fault tree. One combined template, tagged per type |
| AT-8 | Which agents can users pick? | ✅ **Answered (18 Dec): RCA, and RCA + FTA.** No FTA on its own |
