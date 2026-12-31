# Guide for Project Admins
The Project Admin maintains the project knowledge of the agent. The agent can read any log, but it has no information about harmless errors, the names of states, or the usual starting points of an analysis. This knowledge is recorded once and is then used in every investigation.

<!-- Introduction -->
## Responsibilities {#start}

1. Maintain short **instructions**: the purpose of the system, its log tags, and harmless errors.
2. Provide a **skill** for each known kind of problem. Skills can be written directly, or approved after another user has built them in LUMINA.
3. **Try** each change on a past investigation before it goes live.
4. Review the **root cause feedback** regularly. Each wrong root cause indicates missing knowledge.
5. Ensure that the **code graph** matches the release that the logs come from.

| Project Admins, in their project | LUMINA Admins only |
|---|---|
| Write and change skills, instructions, documents and sub-agents | Change the content that applies to **all** projects |
| Approve or reject skills from the skill builder | Switch the skill builder on and off |
| Add Python scripts | Approve scripts for use by the agent |
| Try changes on past investigations, and return to earlier versions | Add persons, assign roles, and send links to choose a password |
| Upload code graphs, make them live, and return to earlier ones | Delete a graph, or use a graph that failed a check |
| View the root cause feedback | Change the project settings, Jira or RTC, file rules, models, and the tag on tickets |

## Admin login {#signin}

A LUMINA Admin sends a link that works once. It opens a page on which a password is chosen. The password must have at least 10 characters, and nobody else knows it.

After that, **Admin login** at the top of every page of LUMINA opens the login page. It is the same page for LUMINA Admins, Project Admins and Graph Managers. The role decides which page opens.

![The page Admin login with an ID and a password](admin-login)
1. The ID from the message of the LUMINA Admin.
2. The chosen password. **Show** makes it visible.
3. Click **Log in**. The skills and instructions of the project open. The tab **Code graph** is next to them.
4. Shows what to do if the ID or the password is forgotten.

The login is valid for 12 hours, in all tabs of the browser. On a shared computer, click **Sign out** at the end of the work.

**Manage my project** at the top of every page leads back to the project. For several projects, it is a list. The page also has an address of its own, which ends with `/manage/` and the project key, for example `/manage/TCU`.

The password can be changed with **My password** at the bottom of the menu. If it is forgotten, a LUMINA Admin sends a new link.

> If company sign-in is switched on, the company account is sufficient: no ID and no password are required. **Manage my project** appears as soon as a LUMINA Admin has assigned the role to the company account.

## The project page {#page}

![The page Skills and instructions with the list of skills](skills)
The page **Skills and instructions**.
1. The areas of the project page: skills and instructions, code graph, root cause feedback, and this guide.
2. The project knowledge by kind. Below it: versions, tests and the files themselves.
3. The list. **Used in** states whether a skill applies to this project only or to all projects.
4. Creates a new entry on the page.
5. Uploads an existing file.
6. Changes the password.

### Kinds of project knowledge

| Kind | Content | Read by the agent |
|---|---|---|
| **Instructions** | General facts: the purpose of the system, its log tags, harmless errors, rules. | At the start of **every** investigation |
| **Skill** | Knowledge about one kind of problem: what to examine, and in which order. | When it matches the ticket |
| **Document** | Reference material: state tables, error codes, release notes, parts of a specification. | When information has to be looked up |
| **Sub-agent** | An assistant for one task, for example the detailed reading of a long trace. | When the agent assigns a task to it |
| **Python script** | A tool for files that the agent cannot read directly, for example a recording. | When required, and only after approval by a LUMINA Admin |

> **A small, precise set is recommended.** Instructions of half a page and two or three skills are more effective than twenty long documents.

<!-- Project knowledge -->
## Instructions {#instructions}

Click **Instructions** in the list on the left. The agent reads this text at the start of every investigation, so it should be short.

![The page Instructions with the text for all projects and the text of this project](instructions)
The instructions of a project.
1. The instructions for all projects are read first. They are shown here and are maintained by a LUMINA Admin.
2. The instructions of this project. The text can be edited here.
3. Uploads a file, which replaces the text.
4. Ticked: investigations started from now on use the text. Not ticked: the change waits and can be tried first.

The instructions should cover four points:

- **Purpose:** one or two sentences about the system.
- **Log tags:** for example, `UPLINK`: upload of the trips. `POWER`: ignition, sleep and wake-up.
- **Harmless errors:** for example, "`Frame 0x3E1 timeout` occurs at every start and is harmless." This information saves the most time.
- **Rules:** for example, "After every wake-up, the trips must be uploaded within 30 s."

An additional request, entered at the start of an investigation, takes precedence over these instructions for that investigation.

## Writing a skill {#skill}

A skill describes how one kind of problem is examined. Click **Skills**, then **Write one here**, or open an existing skill to change it.

![The window of a skill with the line when to use it and the text](skill-text)
A skill.
1. **The most important line.** The agent initially sees only this line, and decides on this basis whether to open the skill. It should contain the errors and terms that appear in the ticket or in the log.
2. The procedure for the agent. Short steps in the correct order are most effective.
3. Not ticked in this example: the change waits and can be tried first.
4. Replaces the text with a file.
5. Saves the skill.

| Suitable | Not suitable |
|---|---|
| "Use when the log shows UPLINK errors, HTTP 401, or uploads that do not continue after the ignition." | "Uplink knowledge." |
| "Use when the battery is empty, or the unit does not sleep." | "Everything about power." |

### Uploading a file

An existing text can be added with **Upload skill**. LUMINA accepts a `.md`, `.py` or other text file, or a `.zip`, and identifies its kind.

![The window Upload a skill after a file was chosen](skill-upload)
The window after a file has been selected.
1. The identified kind. If it is not clear, LUMINA asks.
2. The name. An existing entry with the same name in the project is replaced.
3. The condition for its use. It should be changed if it is not specific enough.
4. Determines whether the skill goes live immediately.

If a skill has the same name as a skill for all projects, the project uses its own version. A shared skill can thus be adapted without affecting other projects.

## Approving skills from the skill builder {#approve}

Every user can open **Skill builder** in the menu of LUMINA and have a skill written from the code graph and the project's documents. The agent receives such a skill **only after approval**.

![The message that a skill waits for approval](skill-waits)
A message on the project page states when a skill is waiting.
1. Click **Check**, and open the skill.

![The page on which a skill is checked](skill-check)
The skill with its sources.
1. The source of the line: a place in the code, a chapter of a document, or a person. Click it to read the original words.
2. **Worth a second look:** points that the sources cannot prove, for example lines based only on the statement of a person, or names that LUMINA cannot find.
3. Corrects the text.
4. Approves the skill. It applies from the next answer of the agent.
5. Rejects the skill. The reason is shown to the author, who can change the skill and send it again.

The skill can also be tried on a past investigation first. A change to an approved skill requires a new approval. Until then, the agent uses the previous version.

If no skill is waiting, the button is called **All skills**. It opens the list of all skills of the project, where each skill can be turned off and on. Nothing is deleted.

## Documents, sub-agents and scripts {#docs}

The procedure is the same: open the list on the left, then write or upload the content.

### Documents

Each document should cover one topic and have a clear name, so that the agent can find it. Only text is supported: important tables from a PDF or Word file have to be copied into a text file. The skill builder does read PDF and Word files. Content that always has to be followed belongs in the instructions or in a skill.

### Python scripts

![A Python script that waits for approval](script-waits)
A new script waits until a LUMINA Admin has read and approved it. A changed script has to be approved again.

### Limits

One file: 1 MB. All files of a project together: 20 MB and 1,000 files. Passwords, keys and personal data must not be included.

<!-- Changes -->
## Trying a change {#try}

If **Make it live right away** is not ticked, the change waits. Investigations continue to use the previous version, and a bar at the top of the page shows the pending change.

![The bar that says that one change is not live yet](change-waits)
One change is waiting.
1. Shows the exact differences.
2. Discards the change.
3. Tries the change on a past investigation.
4. Applies the change to all investigations started from now on.

![The changes line by line](change-lines)
**See the changes.** Red lines are removed, green lines are new.

### Repeating a past investigation

Select an investigation whose actual cause is known. LUMINA runs a copy of it with the change, and shows both root causes next to each other.

![The page Try it with a finished test run](try)
The page **Try it**.
1. Find the investigation, for example one with a wrong root cause.
2. Select the version for the test: the change, the live version, or an earlier one.
3. Starts the test run. It takes as long as a normal investigation.
4. The result: the original report on the left, the new result on the right. In this example, the changed skill directs the agent to the antenna.

Test runs are not included in lists or statistics, and no feedback is requested for them. Two or three investigations should be tested, including one whose root cause was correct before.

## Versions {#versions}

![The window Make this change live](make-live)
A short note documents the reason for the change.

Running investigations finish with the version they started with. LUMINA stores a version each time a change goes live.

![The list of versions](versions)
The page **Versions**.
1. The version in use.
2. Makes an earlier version live again.
3. Compares it with the version in use.
4. Uses this version as the basis for a new change.
5. Downloads all files of this version.

### All files

![The page All files with the files of the project](all-files)
**All files** shows the files themselves. This page is suitable for changing several files at once, or for keeping them in a separate Git repository: **Download** creates a zip file, and **Upload** imports it.

<!-- Continuous improvement -->
## Root cause feedback {#feedback}

LUMINA asks users whether the root cause was correct, once the actual cause is known. The answers are visible only to Project Admins and LUMINA Admins.

![The page Root cause feedback](feedback)
The page **Root cause feedback**.
1. The number of correct root causes, and the number of reports with an answer.
2. The results by month. They show the effect of changes to the skills.
3. The results by group, for example by model or by label. Click a row to see only its answers. If many root causes marked Confirmed were wrong, inform a LUMINA Admin.
4. The list of answers. It begins with the root causes that were not correct.
5. Click a title to see the details.
6. Limits the period of the reports.

![One answer with what the report said and what it really was](feedback-answer)
One answer. It shows the root cause in the report, the actual cause, and the versions of the skills and of the code graph that were used.

### Improving a skill on the basis of feedback

1. Open the answer and read the actual cause.
2. Open the report. Determine what the agent examined and what it missed.
3. Identify the information that would have led to the actual cause.
4. Click **Open the skills** and add this information to the relevant skill. Do not make the change live yet.
5. **Try it** on the same investigation. If the root cause is now correct, make the change live.

> **Record the general rule, not the individual case.** Suitable: "A loose antenna plug has the same symptoms as a filter that does not restart: check the signal first." Not suitable: "In TCU-1779 it was the plug."

## Code graph {#graph}

The code graph is the agent's map of the code. It is maintained by the Graph Manager or, if the project has none, by the Project Admin. It is on the tab **Code graph**.

![The page Code graph with the versions of the graph](graph)
The code graph of a project.
1. The graph in use, with its date and software version. It should belong to the release that the logs come from.
2. Uploads a new graph.
3. All versions.
4. The size of the graph. If **Log statements** is 0, the agent cannot find the code behind a log line.
5. The checks.
6. The guides.

The guide for Graph Managers describes how a graph is built, uploaded and checked, and how to return to an earlier one. The switch at the top of this page opens it.

## Access to the project {#people}

> **This function is switched off by default.** A LUMINA Admin switches it on after the introduction of company sign-in. Until then, every user can open every project.

When it is switched on, users can open only the projects for which they have access. They request access in LUMINA, and the Project Admin decides:

- **Access requests** in the menu shows the number of open requests. LUMINA does not send e-mails.
- Click **Give access** or **Decline**. A reason can be added to a refusal. **Undo** reverses the decision.
- The tab **People** lists everyone with access to the project. Access can also be given without a request, or removed. A removal takes effect immediately.

A Project Admin can give access to the project only. The roles Project Admin and Graph Manager are assigned by a LUMINA Admin.

## Recommended schedule {#routine}

| Occasion | Action |
|---|---|
| Start of the project | Write the instructions and two or three skills. Try them on two past tickets with a known cause. Check that a code graph is available. |
| A skill waits for approval | Check it within a few days. |
| Every two weeks | Review the wrong root causes in **Root cause feedback**, and improve the relevant skill. |
| New software release | Check that the code graph of the release is live. Add new log tags and states to the instructions. |
| An error proves to be harmless | Add it to the instructions. |
| A team member joins or leaves | Inform a LUMINA Admin which IDs are required and which are no longer needed. |

<!-- Support -->
## Troubleshooting {#help}

| Problem | Solution |
|---|---|
| The login fails | Check the ID. After 10 failed attempts, the ID is locked for 15 minutes. A LUMINA Admin can send a new link. |
| The link from the LUMINA Admin does not work | It works only once. If the password has been chosen already, use **Admin login**. If not, ask the LUMINA Admin for a new link. |
| The agent does not use a skill | Check the line **The agent uses it when**. It should contain the terms that appear in the ticket or in the log. Also check that the skill is **Live**. |
| The agent does not follow a rule in a document | Documents are read only when required. Move the rule to the instructions. |
| A change has no effect | Check that it is live. Investigations that had already started keep the previous version. Start a new investigation. |
| A script is not executed | It waits for approval, or Python is switched off on the server. The list states which. Contact a LUMINA Admin. |
| The results are worse after a change | Open **Versions** and click **Go back to it** at the previous version. |
| A skill cannot be changed | It applies to all projects. Contact a LUMINA Admin, or create a skill with the same name for the project. |
| The same file is never ticked in tickets | A file rule excludes it. A LUMINA Admin can change the rule for the project. |
| A graph has failed its checks | Check the reason. The guide for Graph Managers describes the required action. |
