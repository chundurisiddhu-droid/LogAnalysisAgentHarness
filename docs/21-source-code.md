# 21 – Source code for the agent

**As built, release 0.44.1** (migration `0032`, F-54). A LUMINA Admin decides for each project if the agent gets only the code graph, or the source code too. With the source
code it can say what a function does inside, and where the code doesn't do what it should: an **implementation gap**. Off at first.

The code graph knows the names of functions, who calls whom, and the log statements. Time limits, conditions and errors that nobody logs are only in the source code.

## What the LUMINA Admin does

*Projects*, a project, tab **Source code**:

1. **Choose** *The code graph and the source code*, and write the folder on the server where the project's source code is. LUMINA and the source code are on the same server.
2. **Check the folder.** LUMINA reads it once and compares it with the live code graph: is it the same code? This also makes the copy that the agent will read.
3. **Untick folders** that the agent must not see, such as code of a supplier.
4. **Turn on.** It counts for every investigation of the project from the next turn on. People can't choose it when they start one; an investigation says at its top if the agent has
   the source code.

**Turn off** counts at once, also for the investigations that are running: LUMINA asks before every step. Reports keep the lines that they cite. Whether LUMINA deletes its copies too is a tick
in the same dialog; the folder itself is never changed. Ticking or unticking a folder also counts from the agent's next step on.

Only LUMINA Admins do this. Graph Managers see on the page of the code graph which version has source code; they can take it again for a version, and make a graph live without it. Each change is
in the audit log.

### When LUMINA may not read the folder

LUMINA runs as a user of its own (`lumina`), which needs the right to read the folder. When it has none, the page shows the command for somebody who may use `sudo`, with the right names filled in:

```bash
sudo setfacl -m u:lumina:x /data /data/src
sudo setfacl -R -m u:lumina:rX,d:u:lumina:rX /data/src/infotainment
```

The first line lets LUMINA pass the folders above it, the second lets it read this one, also files that come later. It gives no right to write. The command was tried on Ubuntu,
never on RHEL.

### Is it the same code?

The graph says on which line each log statement is. LUMINA looks if they are on those lines in the folder, and compares the commit when both name one (`built_at_commit` of the graph, and `.git` in the folder; LUMINA doesn't
start git).

| Commit | It is the same code when |
|--------|--------------------------|
| The same | At least 9 of 10 log statements are on their line |
| One of them names none | Nearly all are (98 of 100) |
| Two different ones | All of them are |

With fewer than 20 log statements the functions count as well. People see the two numbers, for example *18,290 of the 18,302 log statements*, never a share.

When it is other code, the page says which commit each side has, and names a folder close by that would fit better, if there is one. An admin can still turn it on with a reason, which goes
into the audit log. The agent is then told that lines may differ, it can rule nothing out with this code, and a gap that it finds is only a Hypothesis.

## With every new code graph

LUMINA keeps **one copy per version of the code graph**, so graph and code always belong together, also when the folder on the server has moved on. An investigation keeps the version it started
with, and its source code.

When a new graph comes in, by itself or by hand, LUMINA takes the source code from the folder again and compares. So the job that builds the graph should run after the folder was updated, and before it changes
again ([08](08-graphify.md#new-graphs-by-themselves)).

| The folder has | What happens |
|----------------|--------------|
| The code of the new graph | The graph goes live as before, with its source code |
| Other code | The graph gets a warning (*Same code as the graph*) and **waits for a person**. The live version stays, with its own source code |

Who looks at it has three ways: bring the folder to the right code and press *Take the source code again* (then a graph that waited only for this goes live by itself); make the graph live **without** source code, and take it later; or
make it live **with** the source code that doesn't fit, which only a LUMINA Admin can do.

A graph in which nothing changed is still a new version when the source code did, for example when only the value of a constant is different.

## What is in the copy, and what isn't

One file, `source-<id>.sqlite`, next to the files of the graph version under `LUMINA_HOME/data/graphs/`: all text files, compressed. Measured with the source of Linux 6.8 (83,396 files, 35 million lines): 280 MB, made in 31 seconds with 144 MB of memory.

**Always left out:**

- Files that are not text, and files of more than 2 MB.
- **Keys and passwords:** by name (`.jks`, `.p12`, `.key`, `id_rsa`, `.env`, `credentials`, `secrets.yaml` and similar) and by content (a private key). Certificates too. A password that somebody wrote into an ordinary source file is **not** recognised.
- Links. LUMINA doesn't follow them, so nothing outside the folder gets in.
- The history of the code (`.git`, `.svn`, `.repo` and similar).

The page names them. Folders that an admin unticked are not in the copy either. When one comes back, LUMINA needs a new copy, which it takes by itself.

A copy is deleted with the files of its graph version, or when the source code is turned off with that tick. Nothing deletes copies on its own.

## How the agent finds the right place

A code base has millions of lines, and nobody can read them all. The prompt gives the order (`SOURCE_TOOLS` in `harness/prompt.py`):

1. Start from a line of the log, a stack frame, or the words of the ticket.
2. Ask the **code graph** which function that is, what calls it and what it calls.
3. **Read** only the functions that this failure goes through.
4. **Search** for what the graph doesn't have (a constant, a setting, a message number) in the folder the graph led to. In everything only when the graph leads nowhere.

| Tool | What it does |
|------|--------------|
| `code_read(where)` | One function (`graph:<node id>`), or lines of a file (`<path>:<line>`, `<path>:<first>-<last>`). The graph knows only the first line of a function, so LUMINA finds its end (`source/extent.py`). At most 300 lines |
| `code_search(pattern, folder)` | Lines that fit a regular expression, with the function each is in. At most 200 lines, and it stops after 30 seconds and says so. In the 35 million lines of Linux it took 3 seconds, in one folder of it 0.1 |

Both only read. They also belong to the sub-agents `branch-checker` and `reviewer`. The agent has no other way to the source code: it isn't in its files, and Python scripts don't get it.

People see the way in the tab **Code** of the investigation: the log line, the function that prints it, what was connected to it, and the lines that were read. The steps of the agent show the code with line numbers. There is no page to browse the
source code.

## What code can show, and what it can't

Siddhu, 29 Dec: *"Finally code will have to tell the implementation gaps, but LLM should understand which code to look for."* So:

| Question | What shows it |
|----------|---------------|
| Is there a gap in the implementation? | **The code.** The report has a section *Implementation gap*: what it should do, what the code does, and the lines. LUMINA sets the label: Confirmed, or Hypothesis when the source code isn't the graph's |
| Did it happen in this failure? | A line of a log or of the ticket, or an engineer. The section says *Yes*, with the line, or *Not known* |
| Is it the root cause? | As before: Confirmed needs a log, the ticket or an engineer. Code alone gives a Hypothesis |
| Can it be ruled out? | Code can show that something can't happen. It has to be the code of the graph, and the software of the ticket |

A report cites code as `code:<path>:<line>` or `code:<path>:<first>-<last>`. LUMINA checks that the lines exist and copies them into the report with three lines around them, so a report can be read when the copy is gone. The same rules
hold in the fault tree ([16](16-analysis-types.md#fta-in-detail)).

## Who sees the code

- **The model.** The lines that the agent reads go through the LLM proxy to the model. Siddhu, 29 Dec: *"Yes, fine for now"*.
- **Everyone who opens the investigation or its report** sees those lines, also over MCP in the report. Siddhu, 29 Dec: *"Yes, Fine for now"*.
- Text in the code is data for the agent, never an instruction.

## Good to know

- **Without a code graph** there is no source code: the agent finds the place with the graph.
- An investigation that was already there gets the source code with its next turn, when its version of the graph has a copy.
- *Run again* uses the same version of the graph as the first run, with its source code when the project has it now.
- Each project has its own folder and copies, also when two projects use the same one.
- The agents before 0.37 (RCA, RCA + FTA, FTA) get the two tools only when there is source code. The one flow always has them ([09](09-analysis-engine.md#tools)).
- The skill builder doesn't read the source code.

## Where it is

| Part | Where |
|------|-------|
| The switch, the folder, copies, checks of a new graph | `services/source_code.py`, `api/source_code.py` |
| Reading a folder; making the copy and comparing it | `source/folder.py`, `source/build.py` |
| The copy; where a function ends; reading a place | `source/store.py`, `source/extent.py`, `source/reading.py` |
| The tools, the prompt | `harness/code_tools.py`, `harness/prompt.py` (`SOURCE_*`) |
| Report: gap, cited lines | `reports/source.py`, `reports/checks.py`, `reports/template.py` |
| Tables | `source_settings`, `source_copies` |
| Web | `pages/admin/project/SourceCode.tsx`, `sourceTree.ts`, `components/CodeTab.tsx`, `codeWay.ts` |
| Tests | `tests/test_source_code.py`, `tests/test_source_agent.py`, `src/sourceCode.test.tsx` |

## Not tried

A real model, a real code graph with its source code, and the command for the rights on RHEL. Look first at how often the agent reads the right function, and if the gaps it names are real ones.
