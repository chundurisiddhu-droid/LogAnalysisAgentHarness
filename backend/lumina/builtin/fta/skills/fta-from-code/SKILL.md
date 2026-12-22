---
name: fta-from-code
description: How LUMINA builds a software fault tree on its own, from the ticket and the code graph, with logs or without them. Read it at the start of every FTA investigation, and when you brief or act as branch-checker or reviewer in one.
---
# Fault tree on its own (FTA)

The question of an FTA is: in which ways can this software produce the failure of the
ticket, and what would tell them apart? Logs help, but they aren't needed: the ticket says
what went wrong, the code graph says what should have run. LUMINA keeps the tree in
`/notes/fault-tree.json` and computes the minimal cut sets, their status and the suspect
path. Your job is the judgement.

## 1. Know what failed
- Read `/inputs/ticket.md`. Write down the expected and the actual behaviour, when it
  happens, and what still works: a part that works narrows the tree.
- The top event is one sentence, written as a fault: "The uplink stays down after ignition
  ON", not "Uplink issue". If the ticket states it, label it confirmed with source `ticket`
  and cite the line.

## 2. Find the code
- Collect the names of the ticket: messages, screens, components, classes, signals, error
  codes. Look each up with `graph_search`; a message or a quoted log line with
  `graph_locate`.
- Check every hit before you use it: does its file, its callers and its log text fit the
  failure? A shared word isn't a fit. Two or three verified starting points are worth more
  than ten guesses.
- No fit at all means that you don't know yet which code this is about. Ask for a class,
  function or component name, or a few log lines, as your instructions say. A tree built
  on a guess sends people to the wrong code.

## 3. Lay out the expected path
From the trigger to the result the user expected: which component does what, and how it
hands over (a call, a message, an IPC channel, a file). Walk it with `graph_path` and
`graph_neighbors`; give each stage its node and note its log statements. Set it with
`fault_tree_set_path`. Without logs the stages are `no_data`, unless a line of the ticket
shows that one worked (healthy) or went wrong (diverged). With logs, check each stage
against them and place the failure fence.

## 4. Ask each stage how it can fail
Start with the stages closest to the symptom and go back along the path. For each stage go
through the categories, and keep only what would really give *this* failure:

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

- Name the real thing: "The token cache returns an expired token", not "Wrong value". If
  you can't name the component or function, it isn't a cause yet.
- Causes under one gate don't overlap. If two would be proven by the same line, they are
  one cause.
- Judge a function that returns nothing by what it should leave behind: a state, a
  message, a file.
- **or** when any one cause is enough (the usual case); **and** only when all are needed
  together; **pand** when they must also happen in that order. Never put a vague cause
  under **and** or **pand**: it makes the whole combination vague.
- An event is *basic* when a log line, a test or an engineer can decide it, *undeveloped*
  when it is outside what this software shows (say why). Stop there: more levels don't
  make a better tree.

## 5. Label what the evidence shows

| Label | Without logs | With logs, also |
|-------|--------------|-----------------|
| confirmed | A line of the ticket or an engineer says that it happened. | A cited log line shows it. |
| ruled_out | A line of the ticket or an engineer says that it worked, or the code shows that it can't happen here. | A cited log line shows that it worked. |
| hypothesis | It fits the ticket and the code; nothing proves it. | |
| no_data | Nothing speaks for it or against it. | No log covers it. |

- Code shows that something *can* happen, never that it did. A missing line and a missing
  edge in the graph rule nothing out.
- For each hypothesis and no_data event, `would_decide` says what to get and how to read
  it: "Log line `use cached token` (TokenStore.get) right before the 401: the cause. A
  renewal line instead: ruled out."
- Use `review_prompt` for a question that an engineer can answer from memory.
- Never give probabilities, failure rates or confidence: labels and evidence only.

## 6. Check, choose, review
1. Give each independent branch to `branch-checker` with the `task` tool, in parallel when
   you can. The brief stands on its own: the top event, the branch (event id and title),
   the expected path with its nodes, what the ticket says about this part, and what you
   already looked at. Then `merge_results`, settle every conflict, and label the
   intermediate events, usually with source `derived`.
2. `fault_tree_view` must show no event *not checked* and nothing under "Before a report".
3. The leading cause goes into `root_cause`: the open or confirmed event of an active cut
   set to check first. Prefer the one that explains every fact of the ticket with the
   fewest assumptions, then the one that is quickest to check. Its label is the tree's
   label; share at least one piece of evidence. Name what speaks against it.
4. The gaps section is the shopping list for the engineers: for each open cause the log
   statement and level, the data or the test, and which events (E<n>) it decides. Put what
   decides the most causes first.
5. Run `reviewer` on the tree and the draft before you submit. Fix what it finds, or say in
   the report why you disagree.
