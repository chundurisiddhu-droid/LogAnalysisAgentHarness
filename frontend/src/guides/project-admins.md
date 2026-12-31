# Guide for Project Admins
You teach the agent what your team knows about the project. The agent can read any log, but it doesn't know which error is harmless, what your states are called, or where to look first. Your team writes that down once, and every investigation uses it.

<!-- Start here -->
## Your job in short {#start}

1. Write short **instructions**: what the system is, its log tags, the errors that are harmless.
2. Have a **skill** for each kind of problem your team knows well. You can write it, or approve one that a colleague built with LUMINA.
3. **Try it** on a past investigation before it goes live.
4. Look at **Root cause feedback** from time to time. Each wrong answer shows you which know-how is missing.
5. Take care that the **code graph** fits the release your logs come from.

| You can, in your project | Only a LUMINA Admin can |
|---|---|
| Write and change skills, instructions, documents and sub-agents | Change what **all** projects have |
| Approve or reject the skills that people build | Switch the skill builder on and off |
| Add Python scripts | Approve a script, so that the agent may run it |
| Try changes on past investigations, and go back to earlier versions | Add people, and give them roles and passwords |
| Upload code graphs, make them live, go back | Delete a graph, or use one that failed a check |
| See what people said about root causes | Change the project's settings, Jira or RTC, file rules, models, the tag on tickets |

## Sign in {#signin}

A LUMINA Admin gives you an ID and a first password.

![The page of a project with the button Code graph](open-code-graph)
Open your project in LUMINA. Its key stands under its name, here `TCU`.
1. Click **Code graph** and sign in. The tab **Skills and instructions** is next to it.

Or go there directly: the address ends with `/manage/` and the key of your project, for example `/manage/TCU`. Save it as a bookmark.

The first time, you choose your own password. It needs at least 10 characters. If you forget it, a LUMINA Admin gives you a new first password. If your company's sign-in is switched on, you use your company account instead.

## Your project's page {#page}

![The page Skills and instructions with the list of skills](skills)
The page **Skills and instructions**.
1. The parts of your page: what the agent knows, the code graph, what people said about the root causes, and this guide.
2. Everything the agent knows, by kind. Below it: versions, tests and the files themselves.
3. The list. **Used in** says if a skill is only for your project or for all projects.
4. Write something new right here.
5. Upload a file you have already.
6. Change your password.

### What goes where?

| Kind | Use it for | When the agent reads it |
|---|---|---|
| **Instructions** | What is always true: what the system does, its log tags, harmless errors, your rules. | At the start of **every** investigation |
| **Skill** | Know-how for one kind of problem: what to look for, in which order. | When it fits the ticket |
| **Document** | Things to look up: state tables, error codes, release notes, parts of a specification. | When it needs to look something up |
| **Sub-agent** | A helper for one job, for example reading one long trace closely. | When the agent gives it work |
| **Python script** | A tool for a file the agent can't read by itself, for example a recording. | When it needs it, and only after a LUMINA Admin approved it |

> **Start small.** Good instructions of half a page and two or three skills help more than twenty long documents.

<!-- Teach the agent -->
## Write the instructions {#instructions}

Click **Instructions** in the list on the left. The agent reads this text at the start of every investigation, so keep it short.

![The page Instructions with the text for all projects and the text of this project](instructions)
The instructions of a project.
1. The instructions for all projects come first. You can read them, a LUMINA Admin changes them.
2. Your project's instructions. Change the text right here.
3. Or upload a file. It takes the place of the text.
4. Ticked: investigations that start from now on use it. Not ticked: it waits, so that you can try it first.

Good instructions answer four questions:

- **What is it?** One or two sentences about the system.
- **What do the log tags mean?** `UPLINK`: upload of the trips. `POWER`: ignition, sleep and wake-up.
- **What is harmless?** "`Frame 0x3E1 timeout` comes at every start and is harmless." This saves the most time.
- **Which rules hold?** "After every wake-up the trips must be uploaded within 30 s."

What a person writes as an additional request counts before these instructions, for that one investigation.

## Write a skill {#skill}

A skill is the advice you would give to a new colleague about one kind of problem. Click **Skills**, then **Write one here**, or open a skill to change it.

![The window of a skill with the line when to use it and the text](skill-text)
A skill.
1. **The most important line.** At first the agent sees only this one, and decides by it if it opens the skill. Name the errors and words that stand in the ticket or in the log.
2. What the agent should do. Short steps in the right order work best.
3. Not ticked here: the change waits, and can be tried first.
4. Take a file in place of this text.
5. Save it.

| A line that works | A line that doesn't |
|---|---|
| "Use when the log shows UPLINK errors, HTTP 401, or uploads that don't go on after the ignition." | "Uplink know-how." |
| "Use when the battery is empty, or the unit does not sleep." | "Everything about power." |

### Upload a file

If you have the text already, click **Upload skill**. LUMINA takes a `.md`, `.py` or other text file, or a `.zip`, and finds out what it is.

![The window Upload a skill after a file was chosen](skill-upload)
After you have chosen a file.
1. What LUMINA found. If it isn't sure, it asks you.
2. The name. If your project has one with this name, the new one takes its place.
3. When the agent should use it. Change it if it isn't clear enough.
4. Live at once, or not yet.

If a skill has the same name as one for all projects, your project uses yours. So you can adapt a shared skill without changing it for others.

## Approve the skills that people build {#approve}

Everyone can open **Skill builder** in the menu of LUMINA and have a skill written from the code graph and the team's documents. The agent gets such a skill **only after you have approved it**.

![The message that a skill waits for approval](skill-waits)
A message on your page tells you when a skill waits.
1. Click **Check**, and open the skill.

![The page on which a skill is checked](skill-check)
The skill with its sources.
1. Where the line comes from: a place in the code, a chapter of a document, or a person. Click it to read the words.
2. **Worth a second look:** what the sources can't show by themselves. For example lines that only a person said, or names that LUMINA can't find anywhere.
3. Correct a line yourself.
4. Approve it. The agent has it from its next answer on.
5. Reject it. Write why: the person sees it in the chat, can change the skill and send it again.

You can also try it on a past investigation first. If an approved skill is changed, the change needs your approval again. Until then the agent keeps the version before.

When nothing waits, the button is called **All skills**. It opens the list of all skills of your project. You can turn one off and on again there. Nothing is deleted.

## Documents, sub-agents, scripts {#docs}

They work the same way: open the list on the left, then write or upload.

### Documents

Give each document one topic and a clear name, so that the agent finds the right one. Text only: copy the important tables out of a PDF or Word file into a text file. The skill builder does read PDF and Word files. If the agent must follow something each time, put it into the instructions or a skill instead.

### Python scripts

![A Python script that waits for approval](script-waits)
A new script waits until a LUMINA Admin has read and approved it. If you change it, it has to be approved again.

### Limits

One file: 1 MB. All files of a project together: 20 MB and 1,000 files. Never put passwords, keys or personal data into them.

<!-- Change it safely -->
## Try it before it goes live {#try}

If you didn't tick **Make it live right away**, your change waits. Investigations go on with the old version, and a bar at the top reminds you.

![The bar that says that one change is not live yet](change-waits)
One change is waiting.
1. See exactly what is different.
2. Forget the change.
3. Try it on a past investigation.
4. Use it for all investigations that start from now on.

![The changes line by line](change-lines)
**See the changes.** Red lines go away, green lines are new.

### Run a past investigation again

Choose an investigation whose real cause you know. LUMINA runs a copy of it with your change, and puts both root causes next to each other.

![The page Try it with a finished test run](try)
The page **Try it**.
1. Find the investigation, for example one whose root cause was wrong.
2. Choose what to run it with: your change, the live version, or an earlier one.
3. Start the test run. It takes as long as a normal investigation.
4. The result: on the left what the report said, on the right what the agent says now. Here the changed skill makes it look at the antenna.

Test runs don't appear in lists or numbers, and nobody is asked about them. Try two or three investigations, also one that was right before: it should stay right.

## Make it live, or go back {#versions}

![The window Make this change live](make-live)
Write a short note, so that others understand later why you changed it.

Investigations that are running finish with what they started with. Each time something goes live, LUMINA keeps a version.

![The list of versions](versions)
The page **Versions**.
1. The version in use.
2. Make an earlier version live again.
3. Compare it with the version in use.
4. Take this version as the start for a new change.
5. Download all files of this version.

### All files

![The page All files with the files of the project](all-files)
**All files** shows the files as they are. Use it if you want to change several files at once, or keep them in your own Git repository: **Download** gives you a zip, and **Upload** takes it back.

<!-- Make it better -->
## Learn from root cause feedback {#feedback}

LUMINA asks people if the root cause was right, once they know the real one. Only you and the LUMINA Admins see the answers.

![The page Root cause feedback](feedback)
The page **Root cause feedback**.
1. How many root causes were right, and how many reports have an answer.
2. The same by month. Does it get better after you changed a skill?
3. In groups, for example by model or by label. Click a row to see only its answers. If many root causes marked Confirmed were wrong, tell your LUMINA Admin.
4. The list starts with those that were not right.
5. Click a title to see everything about it.
6. Only the reports of the last weeks or months.

![One answer with what the report said and what it really was](feedback-answer)
One answer. You see what the report said, what it really was, and with which version of your skills and of the code graph it ran.

### From a wrong answer to a better skill

1. Open the answer and read what it really was.
2. Open the report. What did the agent look at, and what did it miss?
3. Ask yourself: which sentence would have led a new colleague to the right place?
4. Click **Open the skills** and add that sentence to the skill that fits. Don't make it live yet.
5. **Try it** on the same investigation. If the root cause is right now, make it live.

> **Write the general rule, not the single case.** "A loose antenna plug looks the same as a filter that doesn't start again: look at the signal first" helps next time. "In TCU-1779 it was the plug" doesn't.

## Look after the code graph {#graph}

The code graph is the agent's map of your code. If your project has a Graph Manager, that person looks after it. If not, you do. You find it on the tab **Code graph**.

![The page Code graph with the versions of the graph](graph)
The code graph of a project.
1. The graph in use, with its date and software version. It should be the release that your logs come from.
2. Upload a new graph.
3. All versions.
4. How large it is. If **Log statements** is 0, the agent can't find the code behind a log line.
5. The checks of LUMINA.
6. The guides.

How to build, upload and check a graph, and how to go back, is in the guide for Graph Managers. The switch at the top of this page takes you there.

## Give people access {#people}

> **This is switched off at first.** A LUMINA Admin switches it on, some time after the company's sign-in. As long as it is off, everyone can open every project.

When it is on, people open only the projects that they were given. They ask in LUMINA, and you decide for your project:

- **Access requests** in the menu shows how many people are waiting. LUMINA sends no mails.
- Click **Give access** or **Decline**. With a no you can write a reason. **Undo** takes your answer back.
- The tab **People** shows who may open your project. You can let somebody in who didn't ask, or remove a person. That counts at once.

You give only the right to open the project. A LUMINA Admin makes somebody a Project Admin or a Graph Manager.

## A simple routine {#routine}

| When | What |
|---|---|
| When the project starts | Write the instructions and two or three skills. Try them on two past tickets whose cause you know. Check that the code graph is there. |
| When a skill waits | Check it within a few days. The person who built it is waiting. |
| Every two weeks | Open **Root cause feedback**. Look at each answer that was not right, and improve one skill. |
| With each software release | Is the code graph of the new release live? Are there new log tags or states? Add them to the instructions. |
| When a new error turns out to be harmless | Add one line to the instructions, right away. |
| When somebody leaves or joins | Tell your LUMINA Admin who needs an ID, and who no longer does. |

<!-- Help -->
## When something doesn't work {#help}

| What you see | What to do |
|---|---|
| You can't sign in | Check the ID. After 10 wrong tries your ID is locked for 15 minutes. A LUMINA Admin can give you a new password. |
| The agent doesn't use a skill | Open the skill and read the line **The agent uses it when**. Does it have the words that stand in the ticket or in the log? Also check that the skill is **Live**. |
| The agent ignores a rule in a document | It opens documents only when it needs them. Put the rule into the instructions. |
| Your change has no effect | Is it live? Investigations that had started before keep the old version. Start a new one. |
| A script never runs | It waits for approval, or Python is switched off on the server. The list says which. Ask a LUMINA Admin. |
| Results got worse after a change | Open **Versions** and click **Go back to it** at the version before. |
| You can't change a skill | It is for all projects. Ask a LUMINA Admin, or make one with the same name for your project. |
| The same file is never ticked in tickets | That is a file rule. A LUMINA Admin changes it for your project. |
| A graph failed its checks | Read which check failed. The guide for Graph Managers says what to do. |
