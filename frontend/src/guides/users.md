# User guide
You give LUMINA a bug ticket and its logs. An AI agent works out how the software should have behaved, checks that against the logs and the project's code, and writes a report with the root cause. You can watch it, answer its questions, correct it, and share the report with a link.

<!-- Start here -->
## The short version {#start}

1. Click **+ New investigation** and choose your project.
2. Type the ticket ID and click **Fetch details**. Tick the logs you want. Or drop log files on the page.
3. Click **Start investigation**. You can close the page, the work goes on.
4. If LUMINA asks a question, answer it. Anyone in the team can.
5. Open the report, check the cited log lines, and send your colleagues the link.

> **Check the report before you act on it.** An AI wrote it. Every statement about a log links to the exact line, so you can check it in seconds.

### What the labels mean

LUMINA never gives a percentage. It says how well something is proven:

| Label | Meaning |
|---|---|
| {confirmed} | Something shows that it happened: a log line, a line of the ticket, or an engineer who says so. |
| {hypothesis} | It fits what is known, but nothing proves it. The report says what would confirm it or rule it out. |
| {ruled_out} | Something shows that it did not happen. A missing log line is never enough for that. |
| {no_data} | Only in the fault tree: nothing speaks for it or against it. The report says which log would decide it. |

## Your first visit {#first}

LUMINA asks for your name once, and the browser remembers it. There is no password. Your name stands next to everything you start, answer or review, so use the name your colleagues know. If your company's sign-in is switched on, LUMINA takes your name from there.

![The welcome page with a box for the name](welcome)
1. Type your name.
2. Click **Continue to LUMINA**.

Then you see the dashboard: what all teams investigated, newest first. Everyone sees all investigations and all reports, unless your LUMINA Admin has limited who may open which project.

![The dashboard with project tiles, a search box and a list of investigations](dashboard)
1. A tile for each project. Click it to see only that project.
2. Search by ticket, title, root cause or name, and filter by status, root cause or time. Look here first: maybe somebody has investigated your problem already.
3. **+ New investigation** starts a new one. The button is on every page.
4. Change your name here, for example on a shared computer.

<!-- Start an investigation -->
## Start from a ticket {#ticket}

This is the usual way. LUMINA reads the ticket from Jira or RTC and downloads the attachments for you.

### 1. Choose the project and fetch the ticket

![The empty page New investigation](new-empty)
1. Choose the project. It decides which code graph and which know-how the agent uses. The line below says which software the code graph is of.
2. Type the ticket ID, or paste the link to the ticket.
3. Click **Fetch details**.
4. The log files will be listed here. You can also drop files here.
5. The bug description. LUMINA fills it from the ticket, and you can change it.
6. What you want from the agent. You can leave it empty.

**Run with** shows the model. Keep the project's default if you have no reason to change it. If the form also asks for a **software version**, choose the one that the logs come from.

### 2. Choose comments and attachments

A window shows the ticket. If somebody has investigated it before, the window says so and links to that report.

![The window with the ticket, its comments and its attachments](ticket)
1. Comments go to the agent **only if you tick them**. Tick those that say something about the problem.
2. Attachments that look like logs or archives are ticked already. Pictures can't be read yet.
3. Click **Download and unpack**. LUMINA opens archives, also archives inside archives.

### 3. Choose the files

![The window with the unpacked files as a tree](ticket-files)
1. All files from the attachments. The small tag says why a file is ticked or not, for example *Name rule* or *Looks like a log*.
2. Tick or untick what you need. Fewer, fitting files give a better and faster answer.
3. This line shows how much you have chosen. The limit is below it.
4. Click **Complete**.

### 4. Check and start

![The page New investigation, filled in](new-filled)
1. The ticket. **Change selection** opens the window again.
2. The files. If the problem did **not** happen in one of them, mark it as **Good run**. See [Add a good run](#good).
3. Add more files from your computer.
4. Tell the agent what you want. See [What to write as a request](#request).
5. Click **Start investigation**.

LUMINA prepares the logs and starts the agent. This takes seconds for small logs and minutes for very large ones. You can wait, or click **Continue in the background** and do something else.

![The start screen with the steps space, logs, search index, code graph and agent](start)
You can leave this page, and even close the browser.

## Start with your own files {#files}

You don't need a ticket. Choose the project, leave **Bug ID** empty, and drop the logs on the page. Then write a **bug description** yourself. A good one has four short parts:

- **What happens,** and since when.
- **The steps** that lead to it.
- **What should happen** instead.
- **The time** at which you saw it, and the software version.

| What | How much |
|---|---|
| One file | Up to 2 GB. Your LUMINA Admin can change this. |
| One investigation | Up to 5 GB, after unpacking. Your LUMINA Admin can change this. |
| Archives | Are opened for you, up to 5 levels deep. |
| Pictures | Can't be read yet. Describe in words what the picture shows. |

## Start without logs {#nologs}

You can also start with only the ticket. The agent then works from the ticket and the code graph. It can't say what happened, but it says what in the software **could** cause it, which cause to check first (the *leading cause*), and which logs would decide it.

![An investigation without logs, with the stages that ran and the logs that are missing](no-logs)
On the right, the stages: without a log of the failure, three of the five are left out. In the report card, the logs to collect.

When you have a log, add it in the same investigation with **Add files**. LUMINA then does the stages that were left out and writes the next version of the report.

## Add a good run {#good}

A **good run** is a log of the same steps in which everything worked. With it, the agent sees how it should look, and finds the first place where the two logs differ. That is often the shortest way to the cause.

- Click **Add good run**, or mark a file in the list as **Good run**.
- It can come from another day, another car or another bench. Write in **Additional request** what was different.
- You can also add it later, in the message box of the investigation.

![Two logs next to each other: the good run on the left, the log with the problem on the right](side-by-side)
**Open side by side** in the investigation shows both logs next to each other.
1. Go from one difference to the next.
2. The place where LUMINA has lined up the two logs. If it is the wrong place, click **Change**.
3. The first difference. Often the cause is just before or at this line.
4. Ask the agent about this difference.

## What to write as a request {#request}

The box **Additional request** is optional, but the agent follows what you write there. First it says how it understood you.

| You want | Write, for example |
|---|---|
| Give a hint | "The antenna was changed the day before. Look at the modem first." |
| Say how to check it | "Compare the time between wake-up and data connection for all wake-ups." |
| Leave something out | "Don't use the kernel log, its clock is wrong." |
| Only an answer | "No report, just tell me what you find." |

- What you left out wasn't checked. The report says so: *Not checked: left out on request*.
- If you asked for no report, you get the analysis as an answer. **Write the report now** makes a report from it later.
- A request can't change the labels: *Confirmed* always needs proof.

<!-- Follow the work -->
## While LUMINA works {#watch}

You see each step as it happens. You don't have to watch: **Active runs** in the menu lists everything that is running or waiting for an answer.

![An investigation that is running, with the comparison with the good run](working)
1. What LUMINA has found out by comparing with the good run.
2. The steps of the agent. Click one to see exactly what it searched for and what it got.
3. Send the agent in another direction, see below.
4. **Stop and write report**: enough searching, write down what you have.
5. **Cancel turn** stops at once. You get **no** report.
6. The side panel: plan, fault tree, good run, notes, files and cost.

Every investigation goes through the same stages. LUMINA leaves out those for which there is no file:

| Stage | What happens |
|---|---|
| 1. Expected path and possible causes | How the software should get from the trigger to the result, step by step, and how each step could fail. |
| 2. Check the path with the good run | Only with a good run: does it take the same way? |
| 3. Check the logs against the path | Which steps worked, and which went wrong? |
| 4. Find where it went wrong and go deeper | From the first wrong step on, the agent looks at each possible cause. |
| 5. Review and one report | A second agent checks the result. Then you get the report. |

### When LUMINA asks a question

Sometimes the logs can't answer something. Then the investigation waits. **Anyone can answer,** not only the person who started it.

![A question of LUMINA with three choices](question)
The status at the top says **Waiting for answer**.
1. Pick an answer.
2. Add your own words, if you know more.
3. What LUMINA assumes if you skip the question.
4. **Skip** if you don't know. LUMINA goes on with its assumption, and the report says so.
5. Send the answer. The work goes on.

### Send it in another direction

If you see that the agent looks in the wrong place, write it in the message box while it works. The agent reads your message after its current step and changes its plan. Until then you can take the message back.

![The agent has read the message and changed its plan](redirect)
LUMINA has read the message, and the plan on the right has changed.

Only the person who started the investigation, or an admin, can redirect it or stop it. What others write is read when the current turn is done.

## The side panel {#panel}

| Tab | What you see |
|---|---|
| Plan | The stages, and how far the agent is. |
| Fault tree | The expected path, and the tree of possible causes while it grows. |
| Good run | The differences to the good run. Only if there is one. |
| Code | The source code the agent has read. Only if your LUMINA Admin has switched it on for the project. |
| Notes | What the agent has written down for itself. |
| Files | Your logs, which logs are missing, and which one is the good run. |
| Cost | What the models have cost for this investigation. |

![The fault tree in the side panel](tree-panel)
The fault tree in the side panel. The red frames mark the way to the root cause.

<!-- Use the report -->
## Read the report {#report}

When the agent is done, it answers in the investigation and adds a card with the report. The card also says which logs are still missing, and what they would decide.

![A finished investigation with the answer and the card of the report](finished)
A finished investigation. **Open report** opens it in a new tab.

![The first page of a report](report)
The report. The label of the root cause is at the top right.
1. Tell us if the root cause was right, once you know it.
2. Post the summary as a comment to the ticket.
3. Download the report as one HTML file. It opens without LUMINA.
4. Correct the report. See [Correct it](#review).

### The parts you will use most

![The part Root cause with the evidence for it and how to confirm it](report-cause)
**Root cause:** the cause, what speaks for it, what speaks against it, and how to confirm it. Each piece of evidence links to its log line or its code. Without a log of the failure this part is called **Leading cause**.

![The part Compared with the good run](report-good-run)
**Compared with the good run:** what is different, in the order in which it happened.

![A fault tree with a confirmed path in red](report-tree)
**Fault tree:** the problem is at the top, the possible causes are below it. Red: the way to the root cause. Crossed out: ruled out. Dashed: no data.

| Part | What it answers |
|---|---|
| Summary | What happened, in three sentences. |
| Failure point | Where and when it went wrong. |
| Implementation gap | Where the code doesn't do what it should. Only if the agent has the source code. |
| Findings | Each single finding, with its label and its lines. |
| Timeline | What happened when, across all logs. |
| Expected and observed sequence | Who should have called whom, and what really happened. |
| Code involved | The functions behind the log lines. Only if the project has a code graph. |
| Alternative hypotheses | Other causes that were checked, and why they are ruled out or still open. |
| Recommended next steps, Verification plan | What to change, and how to test it. |
| Logs and data to collect | What LUMINA couldn't see, and what it would decide. |

### Check a log line

Click any log line in the report. The full log opens next to it, at that line.

![The report with the full log below it](log-lines)
1. The cited line.
2. Search in the log. <kbd>Enter</kbd> goes to the next match, <kbd>Shift</kbd> + <kbd>Enter</kbd> to the one before.
3. Go to a line number or a time.
4. Mark lines with <kbd>Shift</kbd> + click, and ask the agent about them.
5. Open the log in its own tab. <kbd>Esc</kbd> closes the log.

## Ask more, add files {#more}

An investigation doesn't end with the report. Write in the message box at the bottom: ask a question, add what you know, or tell the agent what is wrong. Everyone can do this. <kbd>Ctrl</kbd> + <kbd>Enter</kbd> sends the message.

![A follow-up question and the answer with log lines](follow-up)
A colleague asked a question about the second wake-up. LUMINA answered with the log lines.

The **+** next to the message box adds files at any time: from your computer, a good run, or attachments that came to the ticket after you started. If the report lists missing logs, **Add files** on its card does the same.

![The menu of the plus button](add-files)

## Correct it {#review}

You know better, or you have tested it on the bench? Click **Review** in the report. You change labels, say why, and the agent writes the next version. The old version stays.

![The review panel next to the report](review)
1. The version you review. Older versions are here too.
2. Set another label, for example from Hypothesis to Confirmed.
3. Say why. The agent uses this as evidence, with your name.
4. Add a comment about the whole report.
5. Send it. The agent checks your points and writes the next version.

![The investigation with version 2 of the report](version-2)
Version 2. The root cause is now Confirmed, with the bench test as evidence.

## Get a second answer {#again}

**Run again** at the top of the investigation lets another model investigate the same problem from the start. It doesn't know what the first run found. If both come to the same cause, you can trust it more. If not, you know what to test.

![The window Run again with another model](run-again)
The new run gets the same ticket, files and code graph. You choose if it also gets what people wrote in the chat.

![Two runs next to each other](compare)
**Compare runs** puts the reports next to each other.
1. Choose the runs to compare.
2. What is the same, and what is different, in one line.
3. Hide everything that is the same.
4. **Use this report**: this run counts for the ticket from now on.

## Share it {#share}

| You want to | Do this |
|---|---|
| Send it to a colleague | Copy the address of the report, or click **Copy link** in the review panel. The link works for everyone who can open the project in LUMINA. |
| Send it to somebody without LUMINA | **Download**. You get one HTML file with everything in it. |
| Tell the people on the ticket | **Post to Jira** or **Post to RTC**. |
| Mark the ticket as analysed | **Add tag** on the card of the report. In some projects LUMINA does it by itself. |

![The window Post the summary to Jira with a preview](post)
Before you post, you see exactly what the ticket will show. You can leave out parts and add your own note on top. Everyone who can open the ticket can read the comment.

If you don't see **Post to Jira** or **Add tag**, your LUMINA Admin has not switched it on for the project.

## Was it right? {#right}

When you know the real cause, for example after the fix, please say so. It takes ten seconds, and your admins see where the agent needs better know-how. Only admins see the answers.

![The question Was the root cause right with Yes, Partly and No](right)
In the report: **Was this right?** After **Partly** or **No** you can write what it really was.

LUMINA also asks by itself, a few days after your report, when you start the next investigation. **Don't know yet** asks again in a week. **Skip** never asks again about this one.

<!-- Teach the agent -->
## Build a skill {#skill}

A **skill** is a short text that tells the agent how to look into one kind of problem, or how one part of your software works. You don't have to write it. Open **Skill builder** in the menu, say which skill you need, and LUMINA writes it from the code graph and your documents.

![The start page of the skill builder](skill-start)
1. Choose the project. Only its investigations will use the skill.
2. Say which skill you need. The name of the component is enough.
3. Add documents, several at once if you like: the software architecture (SWAD) as Word or PDF, interface documents, diagrams. The files stay with the project, so the next skill has them too.
4. Start. You can leave the page while LUMINA reads and writes.
5. The skills your project has already, and how far each one is.

The skill opens next to the chat.

![The chat of the skill builder with a question on the left and the skill on the right](skill-chat)
1. What neither the code nor a document says, LUMINA asks. One question at a time.
2. **Skip** if you don't know. The line stays open in the skill.
3. Where each line comes from: a place in the code, a chapter, or a person.
4. A line that is still open.

![A line of the skill with the words of its source](skill-line)
Click a line to see the exact words of its source. **Change this line** takes it into the chat. You can also write what should be different, or add more files.

When you are content, click **Send to the admin**. The agent gets the skill only after an admin has approved it.

| Status | What it means |
|---|---|
| Not sent yet | Only in the chat. |
| Waits for admin approval | An admin has to look at it. **Take it back** if you want to change it. |
| Approved | The agent uses it. |
| Rejected | The chat shows the reason. Change the skill and send it again. |
| Turned off | It was approved, but an admin has turned it off. |

<!-- Good to know -->
## Delete an investigation {#delete}

Only the person who started it, or a LUMINA Admin, can delete an investigation. Nothing is deleted by itself.

![The window with two ways to delete](delete)
**There is no undo.** If you only want to free space, delete the log files and keep the report. The investigation can't be continued after that.

## Use it from your AI assistant {#assistant}

If you work with Claude Code, Copilot or a similar assistant, it can use LUMINA for you: fetch a ticket, start an investigation and bring back the report. The [MCP guide](/guide/mcp) has the commands to copy. You need a key, and your LUMINA Admin gives you one.

## Tips for better results {#tips}

- **Say when it happened.** A time in the description saves the agent a long search.
- **Choose the logs that cover the time of the problem.** Ten extra logs from other days don't help.
- **Write down what you know already,** also what you have ruled out and why.
- **Add a good run** if you have one.
- **Look at the software version.** The code graph belongs to one version, and the project page shows which.
- **Add the missing logs.** A Hypothesis often becomes Confirmed with the one log the report asks for.

## When something doesn't work {#help}

| What you see | What to do |
|---|---|
| The ticket can't be fetched | Check the ID and the project. If both are right, tell your LUMINA Admin: the connection to Jira or RTC may need a new login. You can go on with your own files. |
| A file is not ticked | The project's file rules leave it out. Tick it yourself. If it happens each time, ask your LUMINA Admin to change the rule. |
| You can't start an investigation in a project | The project is locked. A LUMINA Admin can unlock it. |
| It has waited for a long time | Look at the status. **Waiting for answer** needs an answer from somebody. **Queued** starts when another investigation is done. |
| The status is Failed | Click **Try again**. It goes on with the same files. If it fails again, send your LUMINA Admin the link. |
| The root cause is wrong | Click **Review** and say what is wrong. Later, answer **Was this right?** |
| The report says little about the code | The project may have no code graph, or an old one. The project page shows its date. Ask the project's Graph Manager. |
| You can't redirect or stop it | Only the person who started it or an admin can. Your message is read after the turn. |
| You can't open a project or a report | Your LUMINA Admin has limited who may open it. The page has a button to ask for access. |

| Person | Ask them about |
|---|---|
| Project Admin | The know-how of the agent in your project: skills, instructions, documents. |
| Graph Manager | The code graph of your project. |
| LUMINA Admin | Everything else: projects, Jira and RTC, models, keys, IDs and passwords. |
