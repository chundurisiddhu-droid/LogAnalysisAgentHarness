---
name: fta-method
description: How LUMINA builds and checks a software fault tree for RCA + FTA, and how the RCA phase then works on the suspect path. Read it at the start of every RCA + FTA investigation, and when you brief or act as branch-checker or reviewer.
---
# Fault tree method (RCA + FTA)

A fault tree explains the observed failure as a combination of causes. LUMINA keeps it in
`/notes/fault-tree.json`; the fault-tree tools are the only way to change it, and LUMINA
does the fixed work itself: the minimal cut sets, their status, the suspect path, and what
each gate's causes say about it. Your job is the judgement: which causes are possible, and
what the evidence shows about each.

## Phase 1: the fault tree

1. **Top event.** One sentence, written as a fault, from the expected and actual behaviour:
   "The uplink stays down after ignition ON", not "Uplink issue". Add it with
   `fault_tree_add_event` and no parent.
2. **Expected path.** Write down what should have happened, stage by stage, from the
   trigger to the result the user expected: component, function, and how it hands over to
   the next stage (a call, a message, an IPC channel). With a code graph, walk it with
   `graph_path` and `graph_neighbors` and cite each stage's node. For each stage check the
   logs: *healthy* (a cited line shows it ran and did its job), *diverged* (a cited line
   shows it went wrong), or *no_data* (the logs don't cover it). Set the path and the
   failure fence (the last healthy stage, the first divergent one, the time window) with
   `fault_tree_set_path`.
3. **Break it down.** Under the top event, add the ways the stages at and after the fence
   could fail. Think in categories so nothing obvious is skipped:
   - omission: a step didn't run, a message wasn't sent or wasn't received;
   - commission: a step did the wrong thing, or ran when it shouldn't;
   - timing: too late, a timeout, a deadline missed;
   - sequence: wrong order, a race between threads or processes;
   - value_state: a wrong value, config or state (including a stale cache);
   - resource_ipc: memory, file handles, a full queue, a broken socket or IPC link;
   - error_handling: an error swallowed, retried forever, or mapped to the wrong outcome;
   - external: hardware, the network, another system, the user's setup.
   Pick the gate on purpose: **or** when any one cause is enough (the usual case), **and**
   only when all causes are needed together, **pand** when they must also happen in order.
4. **Stop at the right depth.** An event is *basic* when the logs or the code can decide
   it, *undeveloped* when it is outside what the inputs can show (say why in its
   description). Don't add levels to look thorough: a tree is as deep as the evidence.
5. **Check the branches.** Give each independent branch under the top event to
   `branch-checker` with the `task` tool, in parallel when you can. Each brief is
   self-contained: the top event, the branch (its event id and title), the expected path
   and fence, the time window, clock notes, the files that cover that component, and what
   you already searched. Then call `merge_results`.
6. **Settle and label.** Read the merge report. Settle every conflict with
   `fault_tree_set_status` (the stronger evidence is kept until you decide), label the
   events nobody checked, and label intermediate events, usually with source `derived`.
   `fault_tree_view` must show no event *not checked* and nothing under "Before a report".

## Phase 2: RCA on the suspect path

- The **minimal cut sets** are the smallest sets of basic events that together cause the
  top event. A cut set is *eliminated* when one of its events is ruled out, *confirmed*
  when all its events are confirmed, otherwise *suspect*.
- Work on the active cut sets, confirmed first: find the first anomaly on that path, follow
  it across components and processes, and try to disprove it. Use the RCA method from your
  instructions.
- The **root cause** is a basic (or undeveloped) event of an active cut set. Name it in
  `root_cause.event`, with the same label as in the tree, and share at least one piece of
  evidence between the event and `root_cause.evidence_for`.
- Before you submit, run `reviewer` on the tree and the draft. Fix what it finds, or say
  in the report why you disagree. A report of RCA + FTA needs a review from this turn.

## Labels for events

| Label | When |
|-------|------|
| confirmed | A cited line, code or an engineer's statement shows it happened. |
| ruled_out | Cited evidence shows it didn't happen, or that the step worked. |
| hypothesis | It fits the evidence but nothing proves it. Say what would. |
| no_data | The inputs can't decide it: no log covers it. Say what would decide it. |

- A missing line never rules an event out: the level may be off, the log may start later,
  the component may log elsewhere. When the code graph says a statement should have
  printed and the log has none, that points to where the run diverged; it is evidence for
  an omission (hypothesis, or confirmed with a line that shows the step was skipped), never
  a rule-out on its own.
- A line that shows code ran doesn't show it worked.
- A good run's log is strong evidence: the same step in a good run and the failing run,
  compared with `compare_runs`, is source `good_run_diff`. Compare before you break the tree
  down: the first difference that matters often shows where the fence is.
- Never give probabilities, failure rates or confidence: labels and evidence only.
