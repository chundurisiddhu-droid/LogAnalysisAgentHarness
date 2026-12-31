# 10 – Reports & sharing

**As built, release 0.45.0.** See the **[sample report](samples/sample-report.html)**: open it in a browser. It has LUMINA's own
layout; your own HTML template can replace it ([19](19-report-template.md)).

The agent fills a fixed set of sections with checked data; LUMINA makes the HTML from it. An investigation
has report versions v1, v2, …: each turn that changes the findings makes a new one, and older ones stay as
they were.

## Evidence labels, not confidence

**Decision (Siddhu, 18 Dec 2026):** reports never show a confidence score: no
percentage and no high / medium / low. A score biases the reader. Instead, the
root cause and every finding carry an **evidence label** that says what the
evidence shows, not how sure the agent feels:

| Label | When (checked by `submit_report`) |
|-------|-----------------------------------|
| **Confirmed** | Direct proof is cited: a log line that shows it happening, a good-run log diff at the failure fence, a line of the ticket, or an engineer's review. **Code alone doesn't confirm a cause:** it shows what the software can do, not what happened. It does confirm an *implementation gap* ([21](21-source-code.md#what-code-can-show-and-what-it-cant)) |
| **Hypothesis** | It fits the evidence but isn't proven. The report says what would confirm it or rule it out |
| **Ruled out** | Cited evidence that it didn't happen: an explicit success line, a matching good-run milestone, code proof, or an engineer's review. **A missing log line never rules anything out** |

Each root cause also lists **evidence for**, **evidence against** and **how to
confirm** it (for example a bench test, or a log to collect). In the fault tree
events use the same labels, plus *no data* for events
the logs can't show ([16](16-analysis-types.md#fta-in-detail)). Engineers can
change a label in the report review, and "Send to agent" starts the next turn
with that feedback. Nothing anywhere in LUMINA shows a confidence score: not
the report, the banner about earlier investigations, the dashboard or MCP results.

## Report sections

The templates are in `backend/lumina/reports/template.py`. They decide what a report says, not how it looks. The one flow has `lumina-flow`
with a log of the failure and `lumina-flow-no-logs` without one ([below](#reports-without-logs)). The older agents have
`lumina-rca` (version 4), `lumina-rca-fta` (version 3) and `lumina-fta` (version 2). With a log of the failure:

| Section | Content | Required |
|---------|---------|:--------:|
| Summary | 2 to 4 sentences anyone can understand | ✔ |
| Use case | The bug as reported, the result in one line, which logs there are, what is missing, the steps from the ticket | ✔ |
| Expected and actual behaviour | What should have happened, and what the logs show | ✔ |
| Failure point | Component, time, the exact log line, and the failure class | ✔ |
| Root cause | Label, explanation, evidence for and against, how to confirm | ✔ |
| Implementation gap | Since 0.38.0, only when the agent had the [source code](21-source-code.md) and it shows one: what it should do, what the code does with its lines, and if it happened in this failure (*Yes* with a line of a log, or *Not known*). LUMINA sets the label | |
| Findings | Each with its label and evidence | ✔ |
| Timeline | Events across components, each expected, a deviation or a failure | ✔ |
| Expected and observed sequence | Who calls whom, as a sequence diagram that LUMINA draws. A step without a log line is marked *not in the logs* | ✔ |
| Call chain and failure fence | The stages from the trigger to the result, and where it broke. It comes from the fault tree, except in the older RCA | ✔ |
| Component map | The components, their role in the bug, and where their source is | ✔ |
| Log lines involved | The key excerpts, and why each matters | ✔ |
| Code involved | Functions and log statements from the code graph, or lines of the source code, and the call path between them. Each step must exist in the graph | |
| Alternative hypotheses | Other causes that were checked: ruled out with evidence, or still open and what would decide it | |
| Recommended next steps | Actions, who owns them, priority P1 to P3, how to tell that it worked | ✔ |
| Verification plan | How to prove the cause and the fix, step by step | ✔ |
| Gaps (*Logs and data to collect* in the one flow) | What is missing, and what it would decide. Required in the one flow while a cause is open and the root cause isn't Confirmed. Also what wasn't checked because someone stopped the search ([09](09-analysis-engine.md#redirecting-the-agent)), with their name | |
| Assumptions | What the agent assumed, for example instead of asking | |

LUMINA adds the header and the **appendix**: inputs, agent setup versions, template, graph version, model, tokens and
cost, and which stages of the one flow ran, with the reason when one was left out. With a fault tree it also adds the expected path, the lines that
each step should print and how many the logs and the good run have, the tree, its events and cut sets
([16](16-analysis-types.md#reports)).

### Compared with the good run

*Since release 0.29.0.* When a log was compared with a [good run](09-analysis-engine.md#comparing-with-a-good-run), the report has this section after the
root cause, in every kind of report. The agent doesn't write it: LUMINA copies what the agent found. It has

- one or two sentences on the first difference and what it leads to;
- a table of the steps, with the time in each log from the step where both are lined up, and the first difference marked;
- what follows from it, what was set aside and why, and how many differences nobody looked at.

Every line of it is cited and copied like other evidence, so the section stays readable after the logs are deleted. In LUMINA, *Open both logs side by
side* leads to the page that shows them; a downloaded report doesn't have this link. If a mark is taken away, the next version of the report no longer has the comparison.
A template of yours needs a few lines for it ([19](19-report-template.md)).

### Reports without logs

An investigation can run without a log of the failure ([16](16-analysis-types.md#without-a-log-of-the-failure)), so its report asks for less. The older FTA
reports are the same.
[A sample](samples/sample-report-fta.html), made without logs:

| Section | Compared with the table above | Required |
|---------|-------------------------------|:--------:|
| Summary, use case, expected and actual behaviour | The same. *Based on* says what the tree was built from | ✔ |
| **Leading cause** | In place of *Root cause*: the cause to check first. The same fields and the same rules for its label | ✔ |
| **Logs and data to collect** | In place of *Gaps*: each log, trace or test, and which cause it decides | while a cause of the tree is open |
| Recommended next steps, verification plan | The same | ✔ |
| Component map, code involved, timeline, expected and observed sequence, log lines involved, assumptions | The same, when there is something to show | |
| Failure point, findings, call chain, alternatives | Not in it: they need logs, or the fault tree shows them | |

## Checks before a report is accepted

`submit_report` refuses a draft, and tells the agent why, when a required section is missing, a cited line, tool
result or code node doesn't exist, a tool result that proves nothing is cited (a failed call, a call that only
writes), a hypothesis doesn't say how to confirm it, a cause is Confirmed by nothing but code, something is ruled out only because a log line is missing, or the
text contains a confidence score.

The cited lines are **copied into the report**, so it can be read and checked after the log files are deleted.

## From a cited line to the log

A click on a cited line opens the whole log at that line, below the report: the line is marked, with everything around it.
It works on the links behind a statement, in the drawings, on citations inside a sentence, on *Open in the log* in the evidence
list, and on every log line that the report shows. Ctrl+click, or *Open in a tab*, gives the log a browser tab of its own. The same links are in the
chat, the notes, the tool results and the fault tree; there they open a tab.

In the log, people can:

- scroll through all of it, whatever its size, and search it (Enter for the next one, Shift+Enter for the one before);
- go to a line, or to a time as the log writes it (`08:12:04`, `12-10 08:12`). A time without a date means the day of the lines in view;
- mark lines (click a line number, Shift+click for several), copy a link to exactly these lines, or *Ask about these
  lines*, which opens the investigation with them in the message box.

| Case | What happens |
|------|--------------|
| **The log files are deleted** | A click goes to the copy of the lines in the report, and the page says who deleted the files and when. The ticket text stays readable |
| **A file that was added later** | It opens once the turn it came with has started. Until then LUMINA says so |
| A report someone downloaded | As before: its links go to the copied lines. It has nothing from LUMINA in it |
| Reports from earlier releases, and reports in a template of yours | They work too, without making them again ([how](19-report-template.md#links-to-the-log)) |
| A file that isn't text (DLT, pictures) | It has no lines, and LUMINA says so |
| A line of more than 4,000 characters | Its beginning is shown; the download has all of it |

## Format

One HTML file with everything in it: styles and pictures inside, no requests to anywhere. It works
offline and as an attachment of an e-mail. LUMINA's own layout has no scripts; a template of yours may have some, and
they run closed off from LUMINA. While LUMINA shows a report, it adds one small script for the links to the log. All text is escaped, so a log line can't bring HTML into the page.
Reports are HTML only (R-5). The fault tree also downloads as JSON in the
team's format.

## Sharing

- *Open report* opens a new browser tab that shows only the report. Next to it, behind the button *Review*: the review, the
  other versions, *Copy link* and *Download HTML*.
- ***Download*** saves the report as its one HTML file, in the look it has. The button is next to *Review* on the report's page, and next to
  *Open report* on each report's card in the conversation. The file is called `lumina-<ticket>-v<n>.html`, and from the second
  [run](09-analysis-engine.md#run-again) on `lumina-<ticket>-run<m>-v<n>.html`.
- The link is the report's page: `/investigations/<id>/report/<n>`. Without `/<n>` it shows the newest version.
- Whoever can reach LUMINA can open it; there is no login (F-33). It doesn't expire, and works until someone deletes
  the investigation.
- LUMINA records who opened or downloaded a version, by typed name.
- *Was this right?*, left of *Review*, asks if the root cause was right, for when the real one is known. Only admins see the answers
  ([07](07-lumina-admin.md#root-cause-feedback)). It changes nothing in the report; to have the agent correct it, use *Review*.

## Posting the summary to the ticket

*Added in release 0.27.0; the LUMINA Admin [switches it on](07-lumina-admin.md#jira-and-rtc).* On the card of the latest report in the
conversation, and next to *Review* on the report's page, there is **Post to Jira** or **Post to RTC**. It opens the finished comment.
Nothing goes out before you press *Post to* and the ticket's number there.

- **The comment** has the root cause with its label, what happened, the next steps, the link to the report, and who posted it. For a
  *Hypothesis* it also says how to confirm it, and asks for the logs that are missing. It says that an AI agent wrote it.
- **Which files it is based on** (since 0.34.1): every comment names the logs and files that were taken for this report. An archive shows the
  files that were taken out of it, a file that wasn't taken from the ticket is marked *uploaded in LUMINA*, and a good run as well. If the
  agent read comments of the ticket, their number is there too. Without any files the comment says so. This part can't be left out.
- **You can** leave out the next steps and the question for logs, and put a note on top. *Copy text* takes the same text along for
  a ticket you want to write in yourself.
- **Afterwards** the card says who posted it and when, with a link to the ticket. A newer report can be posted too, and says that it
  replaces the earlier one.
- **With several [runs](09-analysis-engine.md#run-again)** each run's report can be posted. The comment says which run and model it is from, and
  that another comment has the summary of the other run. It doesn't say which one is right.
- Everyone who can open the ticket can read the comment, and Jira or RTC may e-mail it to those who follow the ticket.
- The link leads to LUMINA, so it works for people who can reach LUMINA. If the investigation is deleted, the comment stays and its link
  stops working.

The rules, and what happens when the server refuses: [06](06-ticket-sources.md#comments-that-lumina-writes).

## The tag on the ticket

*Added in release 0.32.0; the LUMINA Admin [gives each project its tag](07-lumina-admin.md#the-tag-on-analysed-tickets).* So people see in
Jira or RTC that the analysis is done. What LUMINA did is on the card of the report in the conversation:

- **By itself:** *IVI-342 has the tag … Added automatically*, a moment after the report is ready.
- **Or with *Add tag*,** next to *Post to Jira*, when the project doesn't want it by itself. One click, without a dialog: the tag says nothing
  about the root cause. Everyone who can open the investigation can press it; the card then says who did.
- **It was there already,** for example from report v1: nothing is added, and the card says so.
- **It didn't work:** the card says why, with *Try again*.
- **Someone stopped the analysis:** no tag and no button, and the card says who stopped it.

The rules: [06](06-ticket-sources.md#the-tag-on-analysed-tickets).

## Review

Behind *Review* an engineer can change the label of the root cause, a finding, an alternative or an event of the fault tree, say why,
and add a comment. *Send to agent* starts the next turn: the agent checks the review against the evidence, takes it up as
`engineer: …`, and writes the next version.

## Comparing two reports

*Built in release 0.28.0* (`services/comparison.py`, `reports/compare.py`, `pages/ComparePage.tsx`). An investigation that was
[run again](09-analysis-engine.md#run-again) with another model has two reports or more. *Compare with run 1* on the report's card, or *Compare runs* in the
menu of the runs, puts two of them side by side, in one of two ways:

- **Point by point:** root cause, what the good run showed (if there was one), failure point, findings, other causes checked, fault tree, code involved, next steps. What both have stands in one
  row; what only one has is beside an empty, hatched field. *Only differences* leaves out the rows that are the same.
- **Whole reports:** both reports next to each other, each with its own scroll bar. They are always in LUMINA's own layout, because a template made for a
  whole window doesn't fit into half of one. *Open report* opens the report as it was made.

**What belongs together** is found by what the reports cite, without a model:

| | A pair when |
|---|-------------|
| Findings, other causes checked | they cite the same log line, or have the same title word for word |
| Causes in the fault trees | the same, or they cite the same code |
| Comparisons with a good run | they are of the same two logs. *The same first difference*: the two cite a line in common for it |

- **Lines of the ticket don't count** for this: most findings could cite them. When there is a choice, the two with the most lines in common are a pair.
- **It can miss a pair:** two findings that say the same and cite different lines stand apart. The page says how it pairs.
- **LUMINA doesn't say which report is right**, and there is no score: only what both have, what only one has, and where the labels differ. A log line or a
  function that both reports cite has a grey background.
- **On top** it says what the two runs had in common (ticket, agent, files, code graph, agent setup, chat messages) and what differs, so that a difference isn't put down to the
  model when it came from a file that was added.
- The choice boxes offer every version of every run, so two versions of one run can be compared too.
- **Use this report** makes that run the one that stands for the investigation in lists and on the dashboard. Everyone can, and it can be changed again.
- It works when the log files are deleted, because it reads only the reports.

The page's address names what is compared: `/investigations/<id>/compare?left=1.1&right=2.1` (run and version).

## Not built

PDF files, links that expire or can be revoked, comments that aren't meant for
the agent.
