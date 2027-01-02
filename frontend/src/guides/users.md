# User guide
LUMINA investigates bug tickets on the basis of their logs. An AI agent determines how the software should have behaved, checks this against the logs and the project's code, and writes a report with the root cause. Users can follow the investigation, answer questions, correct the result and share the report through a link.

<!-- Introduction -->
## Overview {#start}

1. Click **+ New investigation** and select the project.
2. Enter the ticket ID and click **Fetch details**. Select the required logs, or add log files from the computer.
3. Click **Start investigation**. The page can be closed; the investigation continues.
4. If LUMINA asks a question, any team member can answer it.
5. Open the report, verify the cited log lines and share the link.

> **Verify the report before acting on it.** The report is written by an AI. Every statement about a log is linked to the exact line and can be verified directly.

### Labels

LUMINA does not give percentages. A label states how well each finding is proven:

| Label | Meaning |
|---|---|
| {confirmed} | There is proof that it happened: a log line, a line of the ticket, or the statement of an engineer. |
| {hypothesis} | It is consistent with the known facts, but not proven. The report states what would confirm it or rule it out. |
| {ruled_out} | There is proof that it did not happen. A missing log line is never sufficient for this. |
| {no_data} | Only in the fault tree: no evidence for or against it. The report states which log would decide it. |

## First visit {#first}

LUMINA asks for a name once, and the browser stores it. No password is required. The name is shown with every investigation, answer and review, so it should be the name known to colleagues. If company sign-in is switched on, the name is taken from the company account.

![The welcome page with a box for the name](welcome)
1. Enter the name.
2. Click **Continue to LUMINA**.
3. Only for LUMINA Admins, Project Admins and Graph Managers. They have an ID, which contains the name.

The page **Home** then opens. It shows the investigations of the person, and what to do next.

![The page Home with the own investigations, one that waits for an answer, and the guides](home)
1. **+ New investigation** starts a new investigation. The button is available on every page.
2. The investigations that were started under this name, newest first. **Report** opens the report, and **Answer** opens the question of the agent.
3. Investigations of other persons in which the agent waits for an answer. Every user can answer. The box is only shown while there is one.
4. The most important parts of the guides.
5. The investigations of all teams, with a search by ticket, title, root cause or name, and filters by project, status and time. A search before starting shows whether the problem has already been investigated.
6. **Contact** shows whom to ask about LUMINA.

A project in the list on the left opens a page with only its investigations. At the top right, **change** changes the name, for example on a shared computer. **Admin login** is only for LUMINA Admins, Project Admins and Graph Managers.

All investigations and reports are visible to every user, unless a LUMINA Admin has restricted the access to projects.

<!-- Starting an investigation -->
## Start from a ticket {#ticket}

This is the standard procedure. LUMINA reads the ticket from Jira or RTC and downloads the attachments.

### 1. Select the project and fetch the ticket

![The empty page New investigation](new-empty)
1. Select the project. It determines the code graph and the project knowledge that the agent uses. The line below shows the version and the date of the code graph.
2. Enter the ticket ID, or paste the link to the ticket.
3. Click **Fetch details**.
4. The list of log files. Files can also be dropped here.
5. The bug description. It is filled in from the ticket and can be edited.
6. Instructions for the agent. This field is optional.

**Run with** shows the model. The project's default is suitable in most cases. If the form also contains the field **Software version**, select the version that the logs come from.

### 2. Select comments and attachments

A window shows the ticket. If the ticket has been investigated before, the window contains a link to that report.

![The window with the ticket, its comments and its attachments](ticket)
1. Comments are passed to the agent **only if they are ticked**. Tick the comments that are relevant to the problem.
2. Attachments that look like logs or archives are ticked in advance. Pictures cannot be read yet.
3. Click **Download and unpack**. Archives are unpacked, including archives inside archives.

A zip file that was split into parts, for example `logs.001`, `logs.002` and `logs.zip`, is one line in the list: `logs.zip` with the number of its parts. One tick downloads all parts, and LUMINA puts them together.

### 3. Select the files

![The window with the unpacked files as a tree](ticket-files)
1. All files from the attachments. The tag states why a file is ticked or not, for example *Name rule* or *Looks like a log*.
2. Tick or untick files as required. A small number of relevant files gives a better and faster result.
3. This line shows the size of the selection. The limit is stated below it.
4. Click **Complete**.

### 4. Check the input and start

![The page New investigation, filled in](new-filled)
1. The ticket. **Change selection** opens the window again.
2. The files. If the problem did **not** occur in a file, mark the file as **Good run**. See [Add a good run](#good).
3. Adds further files from the computer.
4. Instructions for the agent. See [Additional requests](#request).
5. Click **Start investigation**.

LUMINA prepares the logs and starts the agent. This takes seconds for small logs and minutes for very large ones. **Continue in the background** closes this view; the preparation continues.

![The start screen with the steps space, logs, search index, code graph and agent](start)
The page and the browser can be closed during the preparation.

## Start with local files {#files}

A ticket is not required. Select the project, leave **Bug ID** empty, and drop the logs on the page. A **bug description** must then be entered. It should contain four items:

- **The symptom,** and since when it occurs.
- **The steps** that lead to it.
- **The expected behaviour.**
- **The time** at which it was observed, and the software version.

| Item | Limit |
|---|---|
| One file | Up to 2 GB. A LUMINA Admin can change this limit. |
| One investigation | Up to 5 GB after unpacking. A LUMINA Admin can change this limit. |
| Archives | Unpacked automatically, up to 5 levels deep. |
| A zip file split into parts | Select **all parts at once**, for example `logs.001`, `logs.002` and `logs.zip`. LUMINA puts them together. |
| Pictures | Cannot be read yet. The content has to be described in words. |

## Start without logs {#nologs}

An investigation can be started with the ticket only. The agent then works from the ticket and the code graph. It cannot determine what happened, but it states what in the software **could** cause the problem, which cause should be checked first (the *leading cause*), and which logs would decide it.

![An investigation without logs, with the stages that ran and the logs that are missing](no-logs)
The stages are shown on the right: without a log of the failure, three of the five are left out. The report card lists the logs to be collected.

When a log becomes available, add it to the same investigation with **Add files**. LUMINA then carries out the remaining stages and writes the next version of the report.

## Add a good run {#good}

A **good run** is a log of the same steps in which no problem occurred. It shows the agent the expected behaviour and the first point at which the two logs differ. This is often the most direct way to the cause.

- Click **Add good run**, or mark a file in the list as **Good run**.
- The log can come from another day, another vehicle or another test bench. State the differences in **Additional request**.
- A good run can also be added later, through the message box of the investigation.

![Two logs next to each other: the good run on the left, the log with the problem on the right](side-by-side)
**Open side by side** in the investigation shows both logs next to each other.
1. Moves from one difference to the next.
2. The point at which LUMINA has aligned the two logs. If it is not correct, click **Change**.
3. The first difference. The cause is often at this line or shortly before it.
4. Asks the agent about this difference.

## Additional requests {#request}

The field **Additional request** is optional. The agent follows the instructions given there, and first states how it has understood them.

| Purpose | Example |
|---|---|
| Provide a hint | "The antenna was changed the day before. Look at the modem first." |
| Specify the method | "Compare the time between wake-up and data connection for all wake-ups." |
| Exclude a source | "Do not use the kernel log, its clock is wrong." |
| Request an answer without a report | "No report, only the analysis." |

- Excluded sources are not checked. The report states this: *Not checked: left out on request*.
- If no report was requested, the analysis is given as an answer. **Write the report now** creates a report from it later.
- A request does not change the rules for the labels: *Confirmed* always requires proof.

<!-- During the investigation -->
## Progress of the investigation {#watch}

Every step of the agent is shown as it happens. Continuous monitoring is not necessary: **Home** shows the status of the own investigations, and **Investigations** with the status **Active** lists all that are running or waiting for an answer.

![An investigation that is running, with the comparison with the good run](working)
1. The result of the comparison with the good run.
2. The steps of the agent. Click a step to see the search and its result.
3. Sends the agent a new instruction. See "Redirecting the agent" below.
4. **Stop and write report** ends the search and creates a report from the results so far.
5. **Cancel** ends the work after the current step. **No** report is created. As soon as text is entered, this button is **Send**.
6. The side panel: plan, fault tree, good run, notes, files and cost.

Every investigation follows the same stages. Stages for which there is no file are left out:

| Stage | Content |
|---|---|
| 1. Expected path and possible causes | How the software should get from the trigger to the result, step by step, and how each step could fail. |
| 2. Check the path with the good run | Only with a good run: whether it follows the expected path. |
| 3. Check the logs against the path | Which steps succeeded and which failed. |
| 4. Find where it went wrong and go deeper | Each possible cause is examined from the first failed step onwards. |
| 5. Review and one report | A second agent checks the result. The report is then written. |

### Questions from LUMINA

If the logs cannot answer a question, the investigation waits for a reply. **Any user can answer,** not only the person who started the investigation.

![A question of LUMINA with three choices](question)
The status at the top shows **Waiting for answer**.
1. Select an answer.
2. Add further information in words, if available.
3. The assumption that LUMINA makes if the question is skipped.
4. **Skip** if the answer is not known. LUMINA continues with its assumption, and the report states this.
5. Sends the answer. The investigation continues.
6. **Cancel turn** ends the work without a report.

### Redirecting the agent

If the agent is examining the wrong area, enter an instruction in the message box while it works. The agent reads the message after its current step and changes its plan. The message can be withdrawn until then.

While LUMINA works, the button at the end of the message box has two functions: **Cancel** while the box is empty, and **Send** as soon as it contains text or a file. To cancel, clear the text first. LUMINA asks for confirmation before it cancels.

![The agent has read the message and changed its plan](redirect)
LUMINA has read the message, and the plan on the right has changed.

Only the person who started the investigation, or an admin, can redirect or stop it. Messages from other users are read when the current turn has ended.

## Side panel {#panel}

| Tab | Content |
|---|---|
| Plan | The stages and the progress of the agent. |
| Fault tree | The expected path, and the tree of possible causes as it develops. |
| Good run | The differences from the good run. Only if there is one. |
| Code | The source code that the agent has read. Only if a LUMINA Admin has switched it on for the project. |
| Notes | The agent's own notes. |
| Files | The logs, the missing logs, and the good run. |
| Cost | The cost of the models for this investigation. |

![The fault tree in the side panel](tree-panel)
The fault tree in the side panel. The red frames mark the path to the root cause.

<!-- The report -->
## Reading the report {#report}

The example below has the layout of the reports in this LUMINA. Its content is fictitious. It can be scrolled and clicked like a real report.

[example report]

### Opening the report

When the agent has finished, it gives its answer in the investigation and adds a card with the report. The card also lists missing logs and what they would decide.

![A finished investigation with the answer and the card of the report](finished)
A finished investigation. **Open report** opens the report in a new tab.

### Main parts

| Part | Content |
|---|---|
| Summary | The course of events in three sentences. |
| Failure point | Where and when the failure occurred. |
| Root cause | The cause, the evidence for and against it, and how to confirm it. Each item of evidence is linked to its log line or its code. Without a log of the failure, this part is called **Leading cause**. |
| Compared with the good run | The differences, in the order in which they occurred. |
| Fault tree | The problem is at the top, the possible causes are below it. |
| Implementation gap | Where the code does not do what it should. Only if the agent has the source code. |
| Findings | Each finding with its label and its log lines. |
| Timeline | The sequence of events across all logs. |
| Expected and observed sequence | The calls that should have been made, and those that were made. |
| Code involved | The functions behind the log lines. Only if the project has a code graph. |
| Alternative hypotheses | Other causes that were checked, and why they are ruled out or still open. |
| Recommended next steps, Verification plan | The proposed changes, and how to test them. |
| Logs and data to collect | What LUMINA could not see, and what it would decide. |

### Buttons at the bottom right

| Button | Function |
|---|---|
| Was this right? | Records whether the root cause was correct, once it is known. |
| Post to Jira | Posts the summary as a comment to the ticket. |
| Download | Downloads the report as one HTML file, which opens without LUMINA. |
| Review | Corrects the report. See [Correcting the report](#review). |

### Verifying a log line

Click a log line in the report. The full log opens at that line, next to the report.

![The report with the full log below it](log-lines)
1. The cited line.
2. Searches the log. <kbd>Enter</kbd> goes to the next match, <kbd>Shift</kbd> + <kbd>Enter</kbd> to the previous one.
3. Goes to a line number or a time.
4. Mark lines with <kbd>Shift</kbd> + click, and ask the agent about them.
5. Opens the log in a separate tab. <kbd>Esc</kbd> closes the log.

## Follow-up questions and files {#more}

An investigation can be continued after the report. Questions, additional information and corrections are entered in the message box at the bottom. This is open to every user. <kbd>Ctrl</kbd> + <kbd>Enter</kbd> sends the message.

![A follow-up question and the answer with log lines](follow-up)
A question about the second wake-up, answered with the log lines.

The **+** next to the message box adds files at any time: from the computer, a good run, or attachments that were added to the ticket after the start. If the report lists missing logs, **Add files** on its card has the same function.

![The menu of the plus button](add-files)

## Correcting the report {#review}

If a finding is known to be wrong, or has been tested, click **Review** in the report. Labels can be changed there with a reason, and the agent writes the next version. The previous version is kept.

![The review panel next to the report](review)
1. The version under review. Earlier versions are available here.
2. Sets another label, for example Confirmed in place of Hypothesis.
3. The reason. The agent uses it as evidence, together with the name of the reviewer.
4. A comment on the whole report.
5. Sends the review. The agent checks each point and writes the next version.

![The investigation with version 2 of the report](version-2)
Version 2. The root cause is now Confirmed, with the bench test as evidence.

## Second run with another model {#again}

**Run again** at the top of the investigation starts a new, independent run with another model. It has no knowledge of the result of the first run. If both runs find the same cause, the result is more reliable. If they differ, the comparison shows what should be tested.

![The window Run again with another model](run-again)
The new run receives the same ticket, files and code graph. The messages from the chat can be included or left out.

![Two runs next to each other](compare)
**Compare runs** shows the reports next to each other.
1. Selects the runs to be compared.
2. A summary of what is the same and what is different.
3. Hides everything that is the same.
4. **Use this report**: this run represents the ticket from now on.

## Sharing the report {#share}

| Purpose | Procedure |
|---|---|
| Send it to a colleague | Copy the address of the report, or click **Copy link** in the review panel. The link works for every user who can open the project in LUMINA. |
| Send it to a person without LUMINA | Click **Download**. The result is one HTML file with the complete report. |
| Inform the persons on the ticket | Click **Post to Jira** or **Post to RTC**. |
| Mark the ticket as analysed | Click **Add tag** on the card of the report. In some projects this is done automatically. |

![The window Post the summary to Jira with a preview](post)
The preview shows the exact comment before it is posted. Parts can be left out, and a note can be added at the top. The comment is visible to everyone who can open the ticket.

If **Post to Jira** or **Add tag** is not shown, a LUMINA Admin has not switched the function on for the project.

## Root cause feedback {#right}

When the actual cause is known, for example after the fix, it should be recorded in LUMINA. The admins use this information to improve the project knowledge of the agent. The answers are visible to admins only.

![The question Was the root cause right with Yes, Partly and No](right)
**Was this right?** in the report. After **Partly** or **No**, the actual cause can be entered.

LUMINA also asks for this feedback a few days after a report, at the start of the next investigation. **Don't know yet** postpones the question by a week. **Skip** closes it permanently.

<!-- Project knowledge -->
## Building a skill {#skill}

A **skill** is a short text that tells the agent how to examine one kind of problem, or how one part of the software works. It does not have to be written by hand: the **Skill builder** in the menu writes it from the code graph and the project's documents.

![The start page of the skill builder](skill-start)
1. Select the project. Only investigations of this project will use the skill.
2. Describe the required skill. The name of the component is sufficient.
3. Add documents, one or several at once: the software architecture (SWAD) as Word or PDF, interface documents, diagrams. The files remain with the project and are available for further skills.
4. Starts the skill builder. The page can be closed while LUMINA reads and writes.
5. The existing skills of the project and their status.

The skill opens next to the chat.

![The chat of the skill builder with a question on the left and the skill on the right](skill-chat)
1. LUMINA asks for information that is neither in the code nor in a document, one question at a time.
2. **Skip** if the answer is not known. The line remains open in the skill.
3. The source of each line: a place in the code, a chapter, or a person.
4. A line that is still open.

![A line of the skill with the words of its source](skill-line)
Click a line to see the exact words of its source. **Change this line** transfers it to the chat. Changes can also be requested in words, and further files can be added.

When the skill is complete, click **Send to the admin**. The agent receives the skill only after an admin has approved it.

| Status | Meaning |
|---|---|
| Not sent yet | The skill exists only in the chat. |
| Waits for admin approval | An admin has to check it. **Take it back** allows further changes. |
| Approved | The agent uses it. |
| Rejected | The chat shows the reason. The skill can be changed and sent again. |
| Turned off | It was approved, but an admin has turned it off. |

<!-- Further information -->
## Deleting an investigation {#delete}

An investigation can be deleted only by the person who started it, or by a LUMINA Admin. LUMINA does not delete anything automatically.

![The window with two ways to delete](delete)
**Deletion cannot be undone.** To free disk space only, delete the log files and keep the report. The investigation can then no longer be continued.

## Use from an AI assistant {#assistant}

LUMINA can be used from Claude Code, Copilot and similar assistants: they can fetch a ticket, start an investigation and return the report. The [MCP guide](/guide/mcp) contains the commands and examples of what to say.

A key is required. It is issued by a LUMINA Admin. If company sign-in is switched on, all users create their own keys in the MCP guide:

1. Enter a name for the key, for example the name of the computer, and click **Make my key**.
2. Copy the command below it. It already contains the new key.
3. Run the command in a terminal. The MCP guide shows **It works** as soon as the assistant has used the key.

> **A key is as confidential as a password.** Everything an assistant does with it is recorded under the name of its owner. A lost key can be removed in the MCP guide at any time.

An assistant can open the same projects as its user. It cannot answer questions of the agent, delete investigations or post to a ticket; this is possible only in LUMINA.

## Recommendations {#tips}

- **State the time of the problem.** A time in the description shortens the search considerably.
- **Select the logs that cover this time.** Logs from other days do not improve the result.
- **State what is already known,** including causes that have been ruled out, and why.
- **Add a good run,** if available.
- **Check the date of the code graph.** It is shown below the project on the page **New investigation**. The code should be of about the same date as the software that wrote the logs.
- **Add missing logs.** A Hypothesis often becomes Confirmed with the one log that the report asks for.

## Troubleshooting {#help}

| Problem | Solution |
|---|---|
| The ticket cannot be fetched | Check the ID and the project. If both are correct, inform a LUMINA Admin: the connection to Jira or RTC may need a new login. The investigation can be started with local files in the meantime. |
| A part of a split zip file is missing | The message names the part. Attach it to the ticket and fetch the ticket again, or add all parts at once from the computer. |
| A file is not ticked | The file rules of the project exclude it. Tick it manually. If this happens regularly, ask a LUMINA Admin to change the rule. |
| No investigation can be started in a project | The project is locked. A LUMINA Admin can unlock it. |
| The investigation has been waiting for a long time | Check the status. **Waiting for answer** requires an answer from a user. **Queued** starts when another investigation has ended. |
| The status is Failed | Click **Try again**. The same files are used. If it fails again, send the link to a LUMINA Admin. |
| The root cause is wrong | Click **Review** and state what is wrong. Answer **Was this right?** when the actual cause is known. |
| The report contains little about the code | The project may have no code graph, or an outdated one. The page **New investigation** shows its date below the project. Contact the Graph Manager of the project. |
| The investigation cannot be redirected or stopped | This is limited to the person who started it and to admins. Other messages are read after the turn. |
| A page shows **Still loading…** | LUMINA needs longer than usual. The page appears by itself. If this happens regularly, inform a LUMINA Admin. |
| A page shows **This page can't be shown** | Click **Load again**. If the message returns, send its text and the address of the page to a LUMINA Admin. |
| A project or report cannot be opened | A LUMINA Admin has restricted the access. The page contains a button to request access. |

### Contacts

**Contact** at the bottom of the list on the left shows the names of the persons in charge of LUMINA. In general, the roles have these responsibilities:

| Role | Responsible for |
|---|---|
| Project Admin | The project knowledge of the agent: skills, instructions, documents. |
| Graph Manager | The code graph of the project. |
| LUMINA Admin | All other matters: projects, Jira and RTC, models, keys, IDs and passwords. |
