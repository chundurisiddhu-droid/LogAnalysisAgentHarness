# Guide for Graph Managers
You keep the code graph of your project up to date. The code graph is the agent's map of the code. With it, the agent goes from a log line to the function that printed it, and from there to whoever called it.

<!-- Start here -->
## Your job in short {#start}

1. Build the graph with Graphify from the code of the release, **with log extraction on**.
2. Open your project in LUMINA, click **Code graph** and sign in.
3. Click **Upload new graph**. Give the file and the code date.
4. Read the checks.
5. Click **Make live**. Investigations that start from now on use the new graph.

| You can | Only a LUMINA Admin can |
|---|---|
| Upload graphs and read their checks | Give you an ID, or a new password |
| Make a graph live, also one with warnings | Make a graph live that **failed** a check |
| Go back to an earlier graph | Delete a graph |
| Write notes for the agent | Switch on that new graphs come in by themselves |

Project Admins can do the same as you in their project.

### What the graph does for a report

![The part Code involved of a report, with functions, files and lines](code-involved)
With a code graph, a report names the functions behind the log lines. Without one, the agent has only the logs.

## Sign in {#signin}

A LUMINA Admin gives you an ID and a first password. One ID opens all projects you look after.

![The page of a project with the button Code graph](open-code-graph)
Open your project in LUMINA.
1. Click **Code graph** and sign in.

The first time, you choose your own password. It needs at least 10 characters. Later you can change it with **My password** at the bottom of the menu. If you forget it, a LUMINA Admin gives you a new first password. If your company's sign-in is switched on, you use your company account instead.

## The page Code graph {#page}

![The page Code graph with the list of versions and the details of one version](graph)
Your project's code graph.
1. The graph that the agent uses now. An investigation that has started keeps the graph it started with.
2. Upload a new graph.
3. All versions, newest first. Click one to see its details on the right.
4. How large it is, and how many investigations ran with it. **Log statements** is the most important number.
5. The checks, what changed, the map for the agent, and your notes.
6. This guide.

| Status | Meaning |
|---|---|
| {ok:Live} | The agent uses this graph. |
| {old:Checked} | The checks are done, but nobody has made it live. |
| {old:Earlier} | It was live before. You can go back to it. |
| {warn:Checking} | LUMINA is checking it. The page updates by itself. |
| {old:Upload not finished} | The upload stopped. You can continue it with the same file. |
| {fail:Couldn't be read} | The file is not a graph that LUMINA can read. |

<!-- Your tasks -->
## Build a good graph {#build}

You build the graph with **Graphify**, outside of LUMINA. Four things decide if it is useful:

- **Log extraction must be on.** Without it, the agent can't find the code behind a log line, and LUMINA stops the graph.
- **The right build of Graphify.** LUMINA was tested with Graphify 0.9.111 with the log extraction of PR #1875 (commit e357907).
- **The code of the release that the logs come from.** If the code is newer or older than the software in the car, the agent reads the wrong lines.
- **The whole code base.** If a folder is missing, the agent says "not found in the graph", and nobody notices why.

```
graphify extract . --enable-logging --logging-config logging_config.yaml
```

Log statements are found in **Java, Kotlin, C and C++**. If your code uses its own logging macro or function, name it in the file `logging_config.yaml`. Otherwise these lines are missing.

## Upload a new graph {#upload}

![The window Upload a new graph](graph-upload)
The window **Upload a new graph**.
1. The zip that Graphify made, or `graph.json` alone. LUMINA takes only `graph.json` out of the zip.
2. The day of the code, not the day of the upload.
3. The software version that the logs will come from. You can leave it empty. If you give it, people see it when they start an investigation.
4. Optional: what the agent should know about this code. You can change it later.
5. Tick this if it may go live without you when every check passes. With a warning it always waits for you.
6. Start the upload.

> **Keep the tab open while it uploads.** If the connection drops, LUMINA goes on where it stopped. If you closed the tab, open the version in the list, click **Continue the upload** and choose the same file again.

## Read the checks {#checks}

LUMINA checks each graph after the upload. The live graph stays in use until you change it.

| Result | Meaning | What you do |
|---|---|---|
| {ok:Pass} | Fine. | Nothing. |
| {old:Info} | A number to look at. | See if it is what you expect. |
| {warn:Warning} | Something looks wrong, but the graph works. | Read it. Then decide: make it live, or build the graph again. |
| {fail:Failed} | The graph would mislead the agent. | Build it again. Only a LUMINA Admin can make it live anyway, and has to say why. |

![A version with warnings](graph-warnings)
A graph with warnings.
1. The list shows how many warnings there are.
2. Each warning says what LUMINA found. This graph doesn't say from which commit it was built.
3. You can use it, but read the warnings first.

![A version that failed the check of the log statements](graph-failed)
A graph that failed.
1. One check failed.
2. The reason: there are no log statements in it. It was built without log extraction.
3. The button is off for you.

### The warnings you will see most

| Warning | Usual reason | What to do |
|---|---|---|
| Fewer nodes, or fewer log statements, than the live graph | A folder was left out, or the logging settings are missing. LUMINA warns when a fifth or more is gone. | Look at the tab **Changes**: which files were removed? If they were really deleted from the code, go on. |
| No commit | The graph was built outside of a Git folder. | Build it in the checked-out repository. Then people can see which code it is. |
| Duplicate IDs, edges to missing nodes | Graphify had trouble with some files. | A few are harmless. If there are many, tell the people who build the graph. |

### What makes a graph fail

| Failed check | What to do |
|---|---|
| Log statements: there are none | Build the graph again with `--enable-logging`. |
| Graphify build: not tested with LUMINA | Build it with the tested version. LUMINA names it in the check. A LUMINA Admin can try another one. |
| Nodes or edges: something is missing | The file is damaged or incomplete. Build it again. |

### What changed

![The tab Changes with numbers and a list of files](graph-changes)
The tab **Changes** compares the new graph with the one that was live. A new release usually adds files. If hundreds are removed, something went wrong.

## Make it live {#live}

Click **Make live** at the bottom of the version. If there are warnings, LUMINA shows them once more.

![The window to make a version with two warnings live](graph-live)
Making a graph with warnings live.
1. The warnings. Here half of the code is missing. The right answer is **Cancel**, and to build the graph again.
2. Tick this when you have read them.
3. New investigations use this graph from now on.

Investigations that are running finish with the graph they started with. Nothing stops, and nobody has to start again.

## Go back to an earlier graph {#back}

All versions stay. If the new graph is worse, click the earlier version in the list, then **Roll back to this version**. It takes effect at once, and you can change it again at any time.

![The window to roll back to version 3](graph-back)
Going back to version 3.

## Tell the agent about the code {#notes}

At the start of each investigation the agent reads a short map of the graph. LUMINA writes it, and you see it on the tab **graph.md**. On the tab **Notes** you can add what no tool can know:

- your own logging macros, and the tag they print with
- folders the agent should ignore, for example generated code or old variants
- names that mean something special, or that changed with the last release

![The tab Notes with a text for the agent](graph-notes)
The tab **Notes**. Keep it short. Know-how about problems belongs into a skill: ask your Project Admin.

![The tab graph.md with the map of the graph](graph-map)
The tab **graph.md**: what the agent reads first.

<!-- If it is switched on -->
## New graphs by themselves {#auto}

> **This is switched off at first.** A LUMINA Admin switches it on for all projects. If you see **Upload by hand** in place of **Upload new graph**, it is on.

A job, for example in Jenkins, builds the graph and puts it into your project's folder on the server. LUMINA looks there from time to time, takes the graph and checks it. If every check passes, it goes live without you. With a warning it waits for you.

![The card of the automatic updates, with a graph that waits for a decision](graph-auto)
A graph came in with warnings.
1. How it stands. The live graph stays in use.
2. See what is wrong.
3. Keep the graph you have. The message goes away.
4. Use the new graph anyway.
5. Everything that came in, and what LUMINA did with it.

| The card says | Meaning |
|---|---|
| By hand so far | No graph has come in by itself yet. |
| A new graph is coming | LUMINA is taking or checking one. |
| Up to date | The last graph that came in is live. |
| Waits for you | A graph is ready but didn't go live, for example because of a warning. Please decide. |
| Stopped by a check | A check failed. **Tell the Graphify team** gives you a text to send. |
| Stays on v6 | You went back to version 6 and wanted to stay there. |
| Nothing new | No graph has come in for some days. Ask the owners of the job. |
| Can't take graphs | LUMINA can't read the folder. The card says why. Tell your LUMINA Admin. |

If the code hasn't changed, LUMINA keeps the graph it has. You see that on **What came in**.

### Going back when graphs come in by themselves

![The window to roll back with two choices](graph-back-auto)
LUMINA asks what should happen with the next graph.
1. Stay on this version. New graphs are checked and kept, but none goes live until you click **Let new graphs go live again**.
2. Take the next graph that passes every check.

### What the job has to do

**What to ask the Graphify team** opens a text for the people who own the job. It has the right folder of your project in it. Copy it and send it.

![The window with the text for the Graphify team](graph-team)
The text for the team that builds the graphs.

## Several software versions {#several}

> **This is switched off at first.** A LUMINA Admin switches it on for all projects.

If tickets come in for two releases, for example 1.2.2 in the cars and 1.2.3 in the test, both graphs can be live. Whoever starts an investigation picks the software version that the logs come from.

- **Give the software version** when you upload. Without it, people can only choose by the date of the code.
- **Each software version is in the list once.** A newer graph of 1.2.3 takes the place of the older one.
- **One of them is the default.** It is chosen at first. **Make it the default** changes that.
- **Take out of the list** when nobody works with a release any more. The default can't be taken out.

## Source code {#source}

> **This is switched off at first.** A LUMINA Admin switches it on for a project. If the list of versions has a column **Source code**, it is on.

Then LUMINA takes a copy of the source code with each graph, and the agent can read the functions themselves. The report says where the code doesn't do what it should.

- The source code has to be **the same as in the graph**. LUMINA compares both. If they are different, the new graph waits for you.
- Bring the folder on the server to the right code, then click **Take the source code again**.
- Or make the graph live without source code. The agent then has the graph and the logs, as before.

<!-- Help -->
## When something doesn't work {#help}

| What you see | What to do |
|---|---|
| You can't sign in | Check the ID. After 10 wrong tries your ID is locked for 15 minutes. A LUMINA Admin can give you a new password. |
| Your project isn't in the menu | You have no role in it. Ask a LUMINA Admin. |
| The upload stopped | Open the version and click **Continue the upload**. Choose the same file. |
| No log statements | Build the graph with `--enable-logging`. If your code has its own logging macros, name them in `logging_config.yaml`. |
| Few log statements in one language | Look at **Per language** in the checks. If a language has almost none, its logging calls have other names. Add them to the logging settings. |
| Reports name the wrong function | The graph may be from another release than the logs. Compare the software version of both. |
| No graph comes in by itself | Click **Look now**. If there is nothing, ask the owners of the job. LUMINA takes only `.zip` and `.json`. |
| Old graphs take too much space | Ask a LUMINA Admin to delete them. Nothing is deleted by itself. |

### Words

| Word | Meaning |
|---|---|
| Node | One thing in the code: a file, a class, a function or a log statement. |
| Link, or edge | How two things belong together, for example "calls", "contains" or "prints this log". |
| Log statement | The place in the code that prints a log line. |
| Live | In use for new investigations. |
| Commit | The exact state of the code in Git. |
