---
name: one-flow
description: LUMINA's method for every investigation - the expected path, the good run, the logs of the failure, the divergence and the fault tree that holds them together. Read it at the start of an investigation, and when you brief or act as branch-checker or reviewer.
---
# One flow

The question is always the same: how should the software have got to the result the user
expected, where did it leave that path, and why? The expected path is the map, the fault
tree holds the ways it can go wrong, and the evidence decides between them. LUMINA keeps
both in `/notes/fault-tree.json` and does the fixed work: it counts the expected log lines
of each step, and computes the minimal cut sets, their status and the suspect path. Your job
is the judgement. Your instructions say which of the stages run in this turn.

What an engineer asks for counts before this method: another way to check, something to leave
alone. When they want no report, do the stages as always, but leave out stage 5's draft and review:
label the events, call `skip_report`, and give the analysis as your reply.

## 1. Expected path and possible causes
- Write down the expected and the actual behaviour, when it happens, and what still works:
  a part that works narrows everything that follows.
- **Find the code.** Look up the names of the ticket: messages, screens, components, signals,
  error codes (`graph_search`, `graph_explore`; a quoted log line with `graph_locate`). Check
  each hit: do its file, its callers and its log text fit the failure? A shared word isn't a
  fit. No fit at all means that you don't know yet which code this is about: with logs, take
  the components they name; without, ask as your instructions say.
- **Lay out the whole path**, from the trigger to the result: which component does what, and how
  it hands over (a call, a message, an IPC channel, a file). Walk it with `graph_path` and
  `graph_neighbors`. Set it with `fault_tree_set_path`, each step with its node. For each step
  pick in `lines` the log statements that show its **result**, not only its start; if you leave
  them out, LUMINA takes all of the function's. The answer says how many lines of the logs
  each can have printed.
- **Top event**: one sentence, written as a fault: "The uplink stays down after ignition ON",
  not "Uplink issue". Confirmed when the ticket or a log line shows it.
- **Possible causes.** For each step ask how it could give *this* failure:

| Category | Ask |
|----------|-----|
| omission | Could it never run, or never send, receive or register something? |
| commission | Could it run when it shouldn't, or do the wrong thing? |
| timing | Could it be too late, time out, or give up too early? |
| sequence | Could something else come first: a race, a restart, an init order? |
| value_state | Could it work with a wrong, old or missing value, setting or state? |
| resource_ipc | Could memory, handles, a queue, a socket or a service be missing? |
| error_handling | Could an error be swallowed, mapped wrongly or retried forever? |
| external | Could hardware, the network, another system or the setup do it? |

  With a log of the failure, give each step that could be at fault one event for now; the
  detail comes in stage 4, where it is needed. Without one, break every such step down now.
- Name the real thing: "The token cache returns an expired token", not "Wrong value". Causes
  under one gate don't overlap. **or** when any one is enough (the usual case), **and** only
  when all are needed together, **pand** when they must also happen in that order.
- An event is *basic* when a log line, a test or an engineer can decide it, *undeveloped* when
  it is outside what this software shows (say why). Stop there.

## 2. Check the path with the good run
- Find each step in the good run (name the file in `files`) and cite its line in `good_refs`.
- The code graph misses callbacks, interfaces, reflection and messages between processes. When
  the good run shows a step you don't have, another order, or never comes to a step of yours,
  **the good run is right about what happens when it works**: correct the path and say in the
  step's `note` what it corrected.
- A step whose lines aren't in the good run either can't be seen in logs: its missing line in
  the failure means nothing.
- The good run says nothing about the failure. On its own it confirms no cause and rules none out.

## 3. Check the logs against the path
- Find the time of the failure first, then go along the path in that window. Set each step's
  status with its line:
  - **healthy**: a line shows its *result* (connected, answered, saved, the right value). "Started"
    or "sending" shows only that it ran;
  - **diverged**: a line shows that it went wrong;
  - **no_data**: nothing shows it. That proves nothing: the level may be off, or the log may not
    cover that time.
- With a good run, line both logs up at the last step that went well in both and compare
  (`compare_runs`, then `compare_findings`). The first difference on the path is worth more than
  the loudest error.
- Carry it into the tree: a cause that a line shows didn't happen, or whose step a line shows
  worked, is **ruled out** with that line. A cause that a line proves is **confirmed**.
  Everything else stays **hypothesis** or **no data**, with `would_decide`.

## 4. Find where it went wrong and go deeper
- Place the fence: the last step shown to work, and the first one that diverged or can't be seen.
- Go into the steps from the fence on that aren't shown to work. Break their events down until a
  log line, the code or a test can decide each, and look for exactly that.
- **The first divergence isn't always the cause.** A step can run and leave a wrong value, an old
  state or a late message that shows only later. So also go back from the symptom, and ask each
  step that "worked" whether its result was right.
- **Stop early when a line proves the cause**: a crash with its stack trace, an error that names
  it. Then that branch and its direct alternatives are enough. A small tree is a good tree.
- Otherwise give each independent branch to `branch-checker` with the `task` tool, in parallel
  when you can. The brief stands on its own: the top event, the branch (event id and title), the
  path with its nodes and statuses, the fence and the time window, clock notes, the files, and
  what you already searched. Then `merge_results`, and settle every conflict.
- **With the source code, read the functions around the fence** (`code_read`; the graph says
  which): the one that ran last, what it waits for, what it does with the answer. Compare what each
  should do with what it does. A difference is an *implementation gap*: it goes into the report
  with its lines, also when no log shows that it happened. When a log line shows that the gap was
  met in this failure, it is often the root cause; without such a line the cause stays a
  hypothesis, and `gaps` says which line would show it.
- Try to disprove the cause that leads. Keep what speaks against it.

## 5. Review and report
1. Label every event; intermediate ones usually with source `derived`. `fault_tree_view` must
   show no event *not checked* and nothing under "Before a report".
2. `root_cause` names a basic or undeveloped event of an active cut set, with the tree's label
   and at least one piece of its evidence. With logs of the failure it is the root cause; without
   them the leading cause: the one to check first, because it explains every fact of the ticket
   with the fewest assumptions, or is the quickest to check.
3. `gaps` is the shopping list: for each open cause the log statement and level, the data or the
   test, and which events (E<n>) it decides. What decides the most causes comes first.
4. Run `reviewer` on the tree and the draft before you submit. Fix what it finds, or say in the
   report why you disagree.

## Labels

| Label | When |
|-------|------|
| confirmed | A cited log line of the failure, a line of the ticket or an engineer shows it happened. |
| ruled_out | Cited evidence shows that it didn't happen, or that the step gave the right result. |
| hypothesis | It fits what is known; nothing proves it. |
| no_data | Nothing speaks for it or against it. |

- Code shows that something *can* happen, never that it did. A missing line, a missing edge in
  the graph and a search in the code without a hit rule nothing out.
- `would_decide` says what to get and how to read it: "Log line `use cached token`
  (TokenStore.get) right before the 401: the cause. A renewal line instead: ruled out."
- `review_prompt` is for a question that an engineer can answer from memory.
- Never give probabilities, failure rates or confidence: labels and evidence only.

## When files come later
Keep the path and the tree. Set the path again first, so that its lines are counted in the new
files, then run the stages that are new in this turn, and check every open event against the new
files.
