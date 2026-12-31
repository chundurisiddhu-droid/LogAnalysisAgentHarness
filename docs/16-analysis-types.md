# 16 – The one flow: how an investigation works

> **Decision (Siddhu, 28 Dec 2026):** there is one investigation flow, and nobody picks a method. LUMINA
> picks the stages from what an investigation has: a code graph, a good run, a log of the failure. Built in release 0.37.0.
>
> Until 0.36 people picked one of three agents: root cause analysis (**RCA**), RCA + fault tree analysis (**RCA + FTA**), or **FTA** on
> its own (AT-8, AT-9). Their investigations go on as they are: [the agents before 0.37](#the-agents-before-037).

## The five stages

The question is always the same: how should the software have got to the result that the user expected, where did it leave that
path, and why? The **expected path** is the map. The **fault tree** holds the ways it can go wrong. The logs decide between them.

| Stage | Runs | What happens |
|-------|------|--------------|
| 1. **Expected path and possible causes** | always | From the code graph and the ticket: the path step by step, the log lines that show each step's result, and how each step could give exactly this failure |
| 2. **Check the path with the good run** | with a good run | Each step is found in the good run. Where the good run shows another step or another order, it corrects the path |
| 3. **Check the logs against the path** | with a log of the failure | Each step is *healthy*, *diverged* or *no data*, with its line. That carries over to the tree: proven causes are Confirmed, disproven ones Ruled out, the others stay open |
| 4. **Find where it went wrong and go deeper** | with a log of the failure | The fence stands between the last step shown to work and the first one that isn't. Only from there on the causes are broken down further. If a line proves the cause, the agent stops there: a short tree |
| 5. **Review and one report** | always, unless a person [asked for no report](09-analysis-engine.md#what-people-ask) | `reviewer` looks at the tree and the draft, then there is one report |

**LUMINA's code picks the stages, not the model** (`services/flow.py`), so the same inputs always give the same stages. The agent decides only
how deep it goes in one. A stage that is left out is shown with the reason: in the *Plan* tab, in the report and over MCP. The start form
doesn't show the stages (Siddhu, 29 Dec: no need for it there).

| An investigation has | Stages | The report names |
|----------------------|--------|------------------|
| Only the ticket, or the ticket and a code graph | 1, 5 | the **leading cause**: the one to check first |
| A good run, and no log of the failure | 1, 2, 5 | the leading cause |
| A log of the failure | 1, 3, 4, 5 | the **root cause**, Confirmed or Hypothesis |
| A log of the failure and a good run | all | the root cause |

**Without a code graph** the path comes from the ticket and the logs. It is weaker then, and the first stage says so.

**Files that come later** ([06](06-ticket-sources.md)) bring their stages into the same investigation: with the next turn the agent hears which
stages are new, keeps its path and tree, and checks the open causes against the new files. The next report version follows.

### Rules that decide most

- **A step works only when a line shows its result.** "Sending" shows that it ran, not that it worked. Otherwise a value that is wrong and
  shows only later would hide the cause.
- **A missing line proves nothing.** It says where to look further.
- **A good run corrects the path** and confirms or rules out no cause by itself. The code graph misses calls (callbacks, interfaces, messages
  between processes), and the good run shows what really happens.
- **The first divergence isn't always the cause.** The agent also goes back from the symptom.
- **Code shows what the software can do, not what happened.** With the [source code](21-source-code.md) the agent reads the functions around the divergence. A place where the code doesn't do what it should is an
  *implementation gap*, with a section of its own in the report. It confirms no cause in the tree by itself.
- **Whole path first, detail only where it is needed.** Before the logs were read, each step gets one event.

### The lines of a step

A step of the path (`fault_tree_set_path`) has `lines`: the log statements that show it. The agent names them, as `graph:<node>:L<line>` or as text;
without that LUMINA takes those of the step's function in the code graph, at most 12. LUMINA (`harness/path_lines.py`) counts how many lines
of the logs each one can have printed, apart from them in the good run, and says which steps are in the good run and not in the logs with the problem.
The agent, the *Fault tree* tab and the report show the same numbers. They are pointers: the counts never set a step's status.

### What it is made of

| Part | What |
|------|------|
| Instructions | `harness/prompt.py`, `FLOW_*`: only the stages that run |
| Skills | `one-flow` (the method) and `log-reading` |
| Sub-agents | Those of the agent setup, `scope`, `branch-checker` and `reviewer` |
| Tools | All of them, whatever the files are ([09](09-analysis-engine.md#tools)) |
| Report template | `lumina-flow`, or `lumina-flow-no-logs` without a log of the failure. They have the sections of `lumina-rca-fta` and `lumina-fta`, so the team's HTML template shows them too |
| Checks | Those of the tree, a review by `reviewer`, and *Logs and data to collect* while a cause is open. When a log line proved the root cause, that list may be empty |

**Only the stages follow the files.** Tools, skills and sub-agents are the same in every investigation (F-53, since 0.37.2). A tool
that has nothing to read, because there is no log, no good run, no code graph or no source code, says so.

### Without a log of the failure

- **The way into the code** is the words of the ticket: classes, functions, messages, component names. When nothing matches, the agent asks which
  class, function or component this is about, once and only in the web app. Over MCP it goes on with an assumption that the report states.
- **Labels.** The code shows what *can* happen, not that it *did*, and a good run shows what happens when it works. So a cause is a
  **Hypothesis**, unless a line of the ticket or an engineer says that it happened. `fault_tree_set_status` refuses *Confirmed* without one.
- **What decides it.** Each open cause says which log line, trace or test would confirm it or rule it out. *Logs and data to collect* lists them.

### Comparing with the older agents

A LUMINA Admin can switch on *Let people pick an older agent* for a project (*Projects*, the project, *Settings*). Then the form and *Run again* offer RCA,
RCA + FTA and FTA next to the one flow; over MCP it is always the one flow (since 0.44.0). It is meant for solved tickets: run the same ticket both ways and put the reports side by
side ([10](10-reports-and-sharing.md)). It is off at first, also after an update. *Run again* on an investigation of an older agent uses the one
flow, so those can be compared without the switch.

### Chosen while building, not confirmed by Siddhu

The names of the stages; that it works without a code graph; the names *root cause* and *leading cause*; the switch for the older agents, off at
first; that an agent named over MCP has no effect; that `reviewer` always looks at the result; at most 12 lines for a step.

## The agents before 0.37

Investigations that were started with one of them keep it, with its method, its skills and its report template.

| Agent | Question it answers | Method | Main output |
|-------|---------------------|--------|-------------|
| **RCA** | Why did this bug happen? | From the symptom back in time to the first anomaly, then confirm one root cause | Root cause with its label, failure point, timeline, log and code evidence. No fault tree |
| **RCA + FTA** | What could cause it, and which one happened? | First the tree, top-down in the style of IEC 61025, every event checked against logs and code. Then RCA on the branch that the evidence supports | The tree, and the RCA sections |
| **FTA** | What in the software could cause it, and what would tell the causes apart? | From the ticket to the code, stage by stage. Checked against the logs if there are any | The tree, the leading cause, and what to collect |

RCA and RCA + FTA need a log of the failure. *Add FTA* turns an RCA investigation into RCA + FTA for good (AT-3). An FTA that started without logs can get
them later (since 0.23.0) and stays FTA.

| Part | RCA | RCA + FTA | FTA |
|------|-----|-----------|-----|
| Skills | Those of the agent setup | and `fta-method`, `log-reading` | and `fta-from-code`, with logs `log-reading` |
| Sub-agents | Those of the agent setup | and `scope`, `branch-checker`, `reviewer` | and its own `branch-checker`, `reviewer` |
| Report template | `lumina-rca` | `lumina-rca-fta` | `lumina-fta` |

The agents are code (`AgentType`, `harness/prompt.py`, `fta/`, `builtin/`). Another one needs a developer (AT-2).

## FTA in detail

The one flow, RCA + FTA and FTA use the same tree, tools and checks.

> **As built in phase 7 (21 Dec 2026, release 0.7.0):** option A, one agent in two
> phases. The tree is `/notes/fault-tree.json`, changed only by the fault-tree tools;
> LUMINA computes the minimal cut sets (AND, OR, priority-AND; undeveloped events are
> leaves), their status, the suspect path and what each gate's causes say. Sub-agents
> `scope`, `branch-checker` and `reviewer` hand in result files; `merge_results`
> applies them strongest evidence first (engineer, code, good-run diff, log) and keeps
> every disagreement as a conflict. Event labels are Confirmed, Hypothesis, Ruled out
> and No data. The report template is `lumina-rca-fta`; the tree also downloads in
> the team's format. Details: [14](14-roadmap.md#phase-7-in-detail).

**Method of RCA + FTA's first phase:** this adopts the phases of the team's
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
   the good-run log ([how](09-analysis-engine.md#comparing-with-a-good-run)). The **failure fence** is the boundary between the last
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

**Extra checks for a report with a root cause:** the root cause is a basic event on the suspect
path, labelled confirmed or hypothesis, and the RCA timeline and the tree cite the same
key evidence.

## Report templates

The templates are in the code (`reports/template.py`): sections with a kind, a guidance text for the agent, an example,
and whether they are required. The agent fills one at a time with `report_fill_section`; the draft is a note, so it
survives compaction. `submit_report` checks it and makes the next version. Every report records its template and version.

**How a report looks** is separate: LUMINA's own layout, or the team's HTML template that the LUMINA Admin uploads
(AT-6, built in 0.11.0): [19](19-report-template.md).

## Reports

The sections of the templates are in [10](10-reports-and-sharing.md#report-sections). LUMINA adds to every
report with a fault tree, from the tree itself: the expected path with the lines of each step, the failure fence, the tree as a picture (gates, events
coloured by label, ruled-out ones struck through, the suspect path highlighted), a table of all events with their
evidence, the minimal cut sets, the undecided events and the reviewer's open points. The picture is SVG inside the
file, without scripts.

### Engineer review (in the report)

An event can carry a question for the engineers that the logs couldn't answer. It doesn't stop the agent, unlike
`ask_user`. On the report page an engineer can change the label of an event (also to try a what-if), set a disposition
(no defect, fix needed, more logs needed) and add a note. **Send to agent** starts the next turn: the agent works through
the tree with it and writes the next version.

## Cost

A fault tree takes more tokens than RCA did, because more causes are checked. The one flow keeps it short for simple bugs. The page shows the cost while it
runs; there is no limit (A-8).

## Open points

| ID | Question | Proposal |
|----|----------|----------|
| AT-1 | Should FTA be **quantitative** (a probability for each basic event, and for the top event), or qualitative with evidence status only? | ✅ **Answered (18 Dec): qualitative.** No probabilities or confidence scores anywhere, only evidence labels |
| AT-2 | Only these types, or may admins add others later (for example crash triage, performance analysis, FMEA)? | Three now. The definition format already allows more; a new type needs a schema and report template from a developer |
| AT-3 | Inside a session, may users add FTA to an RCA session for the next turn? | Yes; the session becomes RCA + FTA, and FTA can't be removed again |
| AT-4 | Does your company use an FTA standard or tool the tree should match or export to (IEC 61025 symbols, a specific FTA tool, Excel)? | IEC 61025-style symbols in the report; tree also downloadable as JSON |
| AT-5 | Default type for new projects? | RCA. Gone with the one flow (AT-10) |
| AT-6 | What format are your RCA and FTA templates in today? | ✅ **Answered (18 Dec): HTML files.** LUMINA uses them: the LUMINA Admin uploads one ([19](19-report-template.md)). Siddhu shared the combined template; it stays out of this repository |
| AT-7 | Is the shared template the one for both RCA and FTA, or is there also a separate FTA-only template? Can you share the fault-tree JSON schema file it refers to? | ✅ **Answered (18 Dec):** schemas shared (result and feedback); the toolkit's interactive viewer shows the fault tree. One combined template, tagged per type |
| AT-8 | Which agents can users pick? | ✅ **Answered (18 Dec): RCA, and RCA + FTA.** No FTA on its own. Replaced by AT-9 |
| AT-9 | FTA on its own as well? | ✅ **Answered (22 Dec): yes.** RCA and RCA + FTA need logs, FTA doesn't. Built in 0.12.0. Replaced by AT-10 |
| AT-10 | Why are RCA, RCA + FTA and FTA separate at all? | ✅ **Answered (28 Dec): one flow.** People don't pick a method; the workflow decides which of its stages run. Built in 0.37.0, [see above](#the-five-stages) |
