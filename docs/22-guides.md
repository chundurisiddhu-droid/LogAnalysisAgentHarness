# 22 – The guides

**As built, release 0.42.0; the login part changed in 0.43.0, the part about AI assistants in 0.44.0, the first page and the example report in 0.46.0.** Three guides with pictures, inside LUMINA, for the people who use it. They say how to do things, step by step. How LUMINA works
inside is in these docs instead.

| Guide | For | Where people find it |
|-------|-----|----------------------|
| User guide | Everyone who investigates bugs | *User guide* at the top of every page, `/guide` |
| Guide for Graph Managers | Whoever maintains a code graph | The tab *Guide* on the project's page, `/graphs/<KEY>/guide` |
| Guide for Project Admins | Whoever maintains the skills and instructions of a project | The tab *Guide* on the project's page, `/manage/<KEY>/guide`. A switch opens the one for Graph Managers, because Project Admins do that work too |

A **LUMINA Admin** finds both guides for a project under *Guides* in the menu (`/admin/guides`), and in the search. A link to the guide of a project takes them there too.

The user guide is open to everyone who can open LUMINA. The two others need the same login as the pages they are about.

## Where it is

| What | Where |
|------|-------|
| The texts | `frontend/src/guides/users.md`, `graph-managers.md`, `project-admins.md` |
| The pictures | `frontend/src/assets/guides/*.webp`, and their sizes in `guides/pictures.json` |
| What reads a text | `guides/read.tsx` |
| What shows it: the list of sections, the pictures that open large | `guides/Guide.tsx`, `guides/Pic.tsx` |
| The example report in the user guide, and its numbered boxes | `guides/ExampleReport.tsx`, `guides/reportMarks.ts` |
| The pages | `pages/UserGuidePage.tsx`, `pages/RoleGuidePage.tsx`, `pages/admin/AdminGuides.tsx`; `guides/roles.tsx` says where each guide is |
| Tests | `src/guide.test.tsx` |

Texts and pictures are part of the web app, so a guide always belongs to the release that runs. Nothing is stored, and nothing comes from the internet. Only the example report comes from the server, because it is drawn in the template of that LUMINA
([19](19-report-template.md#boxes-in-the-user-guide)): a team's own template can't be in this repository. The texts load with the app; a
picture loads when someone comes near it.

## When a screen changes

**A change that people see also changes the guides.** Look for the words of the screen in the three texts. Take a new picture if the old one would confuse people: a button that is gone or has moved, not a
line that looks a bit different.

What is switched off at first is marked in the guides ("This function is switched off by default"), so that nobody looks for it.

## How a text is written

Markdown, but only what is in this list. The tests say when something else is left over.

| You write | You get |
|-----------|---------|
| `# Title`, then one paragraph | The head of the guide |
| `<!-- Name -->` | From here on, the sections stand under this name in the list on the left |
| `## Name {#id}` | A section. The `id` is its address: `/guide#ticket` |
| `### Name` | A heading inside a section |
| `**bold**`, `*slanted*`, `` `code` ``, `<kbd>Enter</kbd>` | As usual |
| `[text](#id)`, `[text](/guide/mcp)` | A link to a section, or to a page of LUMINA |
| `- `, `1. ` | A list, each item on one line |
| `> text` | Something to take note of |
| Lines with a pipe | A table. The first column says what its row is about |
| Three backticks | A command to copy |
| `{confirmed}`, `{hypothesis}`, `{ruled_out}`, `{no_data}` | The label as it looks in a report |
| `{ok:Live}`, `{warn:Warning}`, `{fail:Failed}`, `{old:Checked}` | The small tags of the page *Code graph* |
| `![What it shows](name)` | A picture. Right below it, without an empty line: one line of text, then a numbered list that explains the numbers in the picture |
| `[example report]` | A made-up report in the template of this LUMINA |

Blocks have an empty line between them. A table, a list and a picture with its explanations are one block each.

**The words:** formal, in short sentences and plain English (Siddhu, 31 Dec 2026: "please dont say, your job or you teach. keep it formal"). Nobody is spoken to as "you": name the role ("The
Graph Manager maintains the code graph"), or say what to do ("Click **Make live**"). No "don't" or "can't". The tests look for both. Names of buttons and states stay exactly as they are on the page, in bold.
Say "investigation". No percentages for findings.

## How a picture is made

1. Start LUMINA with **made-up projects, tickets, logs and names** (the *Demo* connection and the *Demo* model, [README](../README.md#run-it)). This repository is public: **never** a picture of a real project.
2. Take the screenshot in a window of 1360 x 850 with a `deviceScaleFactor` of 2, for example with Playwright. For a dialog, cut out the dialog and a bit around it.
3. Numbers: an orange circle and frame (`#d9480f`) on what the text explains, from 1, in the order in which people use it. At most six.
4. Make the picture. The script writes the file and its size:

   ```bash
   python frontend/guide-picture.py shot.png new-empty      # a third argument if the scale isn't 2
   ```

5. Write it into the text and run `npm test`. It fails for a picture that isn't there, and for one that no guide uses.

A window's place in the text is fixed by the size in `pictures.json`, so the page doesn't jump while pictures load.
