# Guide for Graph Managers
The Graph Manager maintains the code graph of a project. The code graph is the agent's map of the code: it leads from a log line to the function that printed it, and from there to the functions that called it.

<!-- Introduction -->
## Responsibilities {#start}

1. Build the graph with Graphify from the code of the release, **with log extraction enabled**.
2. Click **Admin login** at the top of LUMINA and log in. The code graph of the project opens.
3. Click **Upload new graph**. Provide the file and the code date.
4. Review the checks.
5. Click **Make live**. Investigations started from then on use the new graph.

| Graph Managers | LUMINA Admins only |
|---|---|
| Upload graphs and review their checks | Issue IDs, and links to choose a new password |
| Make a graph live, including a graph with warnings | Make a graph live that has **failed** a check |
| Return to an earlier graph | Delete a graph |
| Write notes for the agent | Switch on the automatic transfer of new graphs |

Project Admins have the same rights in their project.

### Purpose of the code graph

![The part Code involved of a report, with functions, files and lines](code-involved)
With a code graph, a report names the functions behind the log lines. Without one, the agent has only the logs.

## Admin login {#signin}

A LUMINA Admin sends a link that works once. It opens a page on which a password is chosen. The password must have at least 10 characters, and nobody else knows it.

After that, **Admin login** at the top of every page of LUMINA opens the login page. It is the same page for LUMINA Admins, Project Admins and Graph Managers. The role decides which page opens.

![The page Admin login with an ID and a password](admin-login)
1. The ID from the message of the LUMINA Admin.
2. The chosen password. **Show** makes it visible.
3. Click **Log in**. The code graph of the project opens.
4. Shows what to do if the ID or the password is forgotten.

The login is valid for 12 hours, in all tabs of the browser. On a shared computer, click **Sign out** at the end of the work.

**Manage my project** at the top of every page leads back to the project. For several projects, it is a list.

The password can be changed with **My password** at the bottom of the menu. If it is forgotten, a LUMINA Admin sends a new link.

> If company sign-in is switched on, the company account is sufficient: no ID and no password are required. **Manage my project** appears as soon as a LUMINA Admin has assigned the role to the company account.

## The page Code graph {#page}

![The page Code graph with the list of versions and the details of one version](graph)
The code graph of a project.
1. The graph in use. An investigation that has started keeps the graph it started with.
2. Uploads a new graph.
3. All versions, newest first. Click a version to see its details on the right.
4. The size of the graph, and the number of investigations that used it. **Log statements** is the most important number.
5. The checks, the changes, the map for the agent, and the notes.
6. This guide.

| Status | Meaning |
|---|---|
| {ok:Live} | The agent uses this graph. |
| {old:Checked} | The checks are complete, but the graph has not been made live. |
| {old:Earlier} | The graph was live before. It can be made live again. |
| {warn:Checking} | LUMINA is checking the graph. The page updates automatically. |
| {old:Upload not finished} | The upload was interrupted. It can be continued with the same file. |
| {fail:Couldn't be read} | The file is not a graph that LUMINA can read. |

<!-- Tasks -->
## Building a graph {#build}

The graph is built with **Graphify**, outside of LUMINA. Four conditions determine its quality:

- **Log extraction is enabled.** Without it, the agent cannot find the code behind a log line, and LUMINA rejects the graph.
- **The supported build of Graphify is used.** LUMINA has been tested with Graphify 0.9.111 with the log extraction of PR #1875 (commit e357907).
- **The code belongs to the release that the logs come from.** If the code is newer or older than the software in the vehicle, the agent reads the wrong lines.
- **The code base is complete.** If a folder is missing, the agent reports "not found in the graph", and the reason is not apparent.

```
graphify extract . --enable-logging --logging-config logging_config.yaml
```

Log statements are found in **Java, Kotlin, C and C++**. Project-specific logging macros and functions must be listed in the file `logging_config.yaml`. Otherwise, their log lines are missing.

## Uploading a graph {#upload}

![The window Upload a new graph](graph-upload)
The window **Upload a new graph**.
1. The zip file created by Graphify, or `graph.json` alone. LUMINA takes only `graph.json` from the zip file.
2. The date of the code, not the date of the upload.
3. The software version that the logs will come from. This field is optional. The version is shown at the start of an investigation.
4. Optional: information about this code for the agent. It can be changed later.
5. If ticked, the graph goes live automatically when every check passes. With a warning, it always waits for a decision.
6. Starts the upload.

> **Keep the tab open during the upload.** If the connection is interrupted, LUMINA continues where it stopped. If the tab was closed, open the version in the list, click **Continue the upload** and select the same file again.

## Reviewing the checks {#checks}

LUMINA checks each graph after the upload. The live graph remains in use until another graph is made live.

| Result | Meaning | Action |
|---|---|---|
| {ok:Pass} | No problem was found. | None. |
| {old:Info} | A number for information. | Compare it with the expected value. |
| {warn:Warning} | A possible problem. The graph can be used. | Read the warning. Then make the graph live, or build it again. |
| {fail:Failed} | The graph would mislead the agent. | Build it again. Only a LUMINA Admin can make it live, and has to give a reason. |

![A version with warnings](graph-warnings)
A graph with warnings.
1. The list shows the number of warnings.
2. Each warning states what LUMINA found. In this example, the graph does not state from which commit it was built.
3. The graph can be used after the warnings have been read.

![A version that failed the check of the log statements](graph-failed)
A graph that has failed.
1. One check has failed.
2. The reason: the graph contains no log statements. It was built without log extraction.
3. The button is not available to Graph Managers.

### Frequent warnings

| Warning | Usual reason | Action |
|---|---|---|
| Fewer nodes, or fewer log statements, than the live graph | A folder was left out, or the logging settings are missing. LUMINA warns when a fifth or more is missing. | Check the removed files on the tab **Changes**. If they were deleted from the code intentionally, continue. |
| No commit | The graph was built outside of a Git folder. | Build it in the checked-out repository, so that the state of the code is known. |
| Duplicate IDs, edges to missing nodes | Graphify had difficulties with some files. | A small number is harmless. Report a large number to the team that builds the graph. |

### Reasons for a failed check

| Failed check | Action |
|---|---|
| Log statements: none found | Build the graph again with `--enable-logging`. |
| Graphify build: not tested with LUMINA | Use the tested build, which is named in the check. A LUMINA Admin can try another one. |
| Nodes or edges: data is missing | The file is damaged or incomplete. Build the graph again. |

### Changes

![The tab Changes with numbers and a list of files](graph-changes)
The tab **Changes** compares the new graph with the graph that was live. A new release usually adds files. If hundreds of files are removed, the graph is probably incomplete.

## Making a graph live {#live}

Click **Make live** at the bottom of the version. If there are warnings, LUMINA shows them again.

![The window to make a version with two warnings live](graph-live)
Making a graph with warnings live.
1. The warnings. In this example, half of the code is missing. The correct decision is **Cancel**, and to build the graph again.
2. Confirms that the warnings have been read.
3. New investigations use this graph from now on.

Running investigations are not interrupted. They finish with the graph they started with.

## Returning to an earlier graph {#back}

All versions are kept. If the new graph is not suitable, click the earlier version in the list, then **Roll back to this version**. The change takes effect immediately and can be reversed at any time.

![The window to roll back to version 3](graph-back)
Returning to version 3.

## Notes for the agent {#notes}

At the start of each investigation, the agent reads a short map of the graph. LUMINA creates it and shows it on the tab **graph.md**. The tab **Notes** is for information that cannot be derived from the code:

- project-specific logging macros, and the tag they print
- folders that the agent should ignore, for example generated code or old variants
- names with a special meaning, or names that changed with the last release

![The tab Notes with a text for the agent](graph-notes)
The tab **Notes**. The text should be short. Knowledge about problems belongs in a skill, which is maintained by the Project Admin.

![The tab graph.md with the map of the graph](graph-map)
The tab **graph.md**: the map that the agent reads first.

<!-- Optional functions -->
## Automatic transfer of new graphs {#auto}

> **This function is switched off by default.** A LUMINA Admin switches it on for all projects. It is active if the button is called **Upload by hand** instead of **Upload new graph**.

A job, for example in Jenkins, builds the graph and places it in the project's folder on the server. LUMINA checks this folder regularly, takes the graph and checks it. If every check passes, the graph goes live automatically. With a warning, it waits for a decision.

![The card of the automatic updates, with a graph that waits for a decision](graph-auto)
A graph has arrived with warnings.
1. The current state. The live graph remains in use.
2. Shows the checks.
3. Keeps the current graph and closes the message.
4. Makes the new graph live.
5. All graphs that have arrived, and the result for each.

| State on the card | Meaning |
|---|---|
| **By hand so far** | No graph has arrived automatically yet. |
| **A new graph is coming** | LUMINA is taking or checking a graph. |
| **Up to date** | The last graph that arrived is live. |
| **Waits for you** | A graph is ready but did not go live, for example because of a warning. A decision is required. |
| **Stopped by a check** | A check has failed. **Tell the Graphify team** provides a text to send. |
| **Stays on v6** | Version 6 was restored and is to be kept. |
| **Nothing new** | No graph has arrived for some days. Contact the owners of the job. |
| **Can't take graphs** | LUMINA cannot read the folder. The card states the reason. Inform a LUMINA Admin. |

If the code has not changed, LUMINA keeps the current graph. This is shown on **What came in**.

### Returning to an earlier graph with automatic transfer

![The window to roll back with two choices](graph-back-auto)
LUMINA asks how to proceed with the next graph.
1. Keep this version. New graphs are checked and stored, but none goes live until **Let new graphs go live again** is clicked.
2. Use the next graph that passes every check.

### Requirements for the job

**What to ask the Graphify team** opens a text for the owners of the job. It contains the project's folder and can be copied and sent.

![The window with the text for the Graphify team](graph-team)
The text for the team that builds the graphs.

## Several software versions {#several}

> **This function is switched off by default.** A LUMINA Admin switches it on for all projects.

If tickets are received for two releases, for example 1.2.2 in the field and 1.2.3 in test, both graphs can be live. The software version that the logs come from is then selected at the start of an investigation.

- **Provide the software version** at the upload. Without it, the graph is listed by the date of its code.
- **Each software version is listed once.** A newer graph of 1.2.3 replaces the previous one.
- **One version is the default.** It is selected in advance. **Make it the default** changes this.
- **Take out of the list** removes a release that is no longer in use. The default version cannot be removed.

## Source code {#source}

> **This function is switched off by default.** A LUMINA Admin switches it on for each project. It is active if the list of versions has a column **Source code**.

LUMINA then stores a copy of the source code with each graph, and the agent can read the functions directly. The report states where the code does not do what it should.

- The source code must **match the graph**. LUMINA compares both. If they differ, the new graph waits for a decision.
- To correct this, update the folder on the server to the matching code, then click **Take the source code again**.
- Alternatively, make the graph live without source code. The agent then uses the graph and the logs only.

<!-- Support -->
## Troubleshooting {#help}

| Problem | Solution |
|---|---|
| The login fails | Check the ID. After 10 failed attempts, the ID is locked for 15 minutes. A LUMINA Admin can send a new link. |
| The link from the LUMINA Admin does not work | It works only once. If the password has been chosen already, use **Admin login**. If not, ask the LUMINA Admin for a new link. |
| The project is not in the menu | No role has been assigned for it. Contact a LUMINA Admin. |
| The upload was interrupted | Open the version, click **Continue the upload** and select the same file. |
| There are no log statements | Build the graph with `--enable-logging`. List project-specific logging macros in `logging_config.yaml`. |
| One language has few log statements | Check **Per language** in the checks. If a language has almost none, its logging calls have other names. Add them to the logging settings. |
| Reports name the wrong function | The graph may belong to another release than the logs. Compare the software versions. |
| No graph arrives automatically | Click **Look now**. If no graph is found, contact the owners of the job. LUMINA accepts only `.zip` and `.json`. |
| Old graphs use too much disk space | Ask a LUMINA Admin to delete them. LUMINA does not delete anything automatically. |

### Terms

| Term | Meaning |
|---|---|
| Node | An element of the code: a file, a class, a function or a log statement. |
| Link, or edge | The relation between two elements, for example "calls", "contains" or "prints this log". |
| Log statement | The place in the code that prints a log line. |
| Live | In use for new investigations. |
| Commit | The exact state of the code in Git. |
