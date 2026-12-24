# 07 – LUMINA Admin

**As built, release 0.16.0.** The admin area of the web app, at `/admin`. Setting everything up in order:
[17](17-setup-guide.md).

## Pages

| Page | What for |
|------|----------|
| **Projects** | Create, change, lock, delete. Each project has its tracker connection with a test, its file rules, the passwords of its Graph Manager and Project Admin, and links to its code graph and agent setup |
| **Models and limits** | The LLM proxy and its key, the models with their context window and limits, sizes of tool results, calls before compaction |
| **Decision model** | A small model that reads big tool results before the agent: off, watch or on per project, its numbers and its wrong answers ([09](09-analysis-engine.md#decision-model)) |
| **Agent setup** | The global bundle, which every project gets |
| **Script approvals** | Yes or no to one exact Python file |
| **Python sandbox** | Engine, image, limits, and a test. Off at first |
| **Report template** | The HTML file that decides how new reports look: upload, preview, make live, go back ([19](19-report-template.md)) |
| **MCP keys** | One key per person, shown once, can be revoked. Links the MCP guide for the people who get one |
| **Storage** | Free disk space, deleting old investigations, unused downloads ([13](13-security-and-operations.md#freeing-the-disk)) |
| **Audit log** | Who changed what, before and after |
| **Company sign-in** | Single sign-on (SSO) with the company's own accounts: off, test or on, the values from the IT team, and a try ([13](13-security-and-operations.md#company-sign-in-sso)). Off at first |
| **Admin password** | Change it. This ends every admin sign-in |

Two pages are for one project's own people, each with a password that the LUMINA Admin sets:
`/graphs/<KEY>` (code graphs) and `/manage/<KEY>` (agent setup).

## Projects

| Action | What happens |
|--------|--------------|
| Create | Key, name, tracker type, default agent and model. The key can't be changed afterwards |
| Lock | No new work; reports stay readable (F-10) |
| Delete | The project disappears from the lists. LUMINA asks whether its reports stay readable. Files go on the *Storage* page. The key can be used again |

## Agent setup

What the agent knows about a project, as a **bundle** of text files. There is one global bundle and one
per project; the agent gets both.

| Part | Where | What it does |
|------|-------|--------------|
| `AGENTS.md` | top of the bundle | Always in the prompt: the system, its components, log formats, known harmless errors |
| Skills | `skills/<name>/SKILL.md` and files beside it | The agent sees name and description, and opens it when it fits |
| Sub-agents | `subagents/<name>.md` | An agent with its own context and only the tools it lists |
| Docs | `docs/…` | Specifications and notes to look things up in |
| Scripts | `scripts/<name>/` with `manifest.yaml` | A Python script that becomes a tool, once the LUMINA Admin approved exactly that file |

- **Draft, publish, versions.** Every change goes into the draft. Publishing makes the next version live, from the
  next turn of each investigation on. An older version can be made live again, and any two compared.
- **The project adds to the global bundle.** A skill, sub-agent or script with the same name replaces the global
  one. LUMINA's own evidence and safety rules are not in a bundle, so no setup can remove them.
- **Test run.** Runs a past investigation again with the draft, next to the original. Test runs don't appear in lists
  or numbers.
- **Tools** are LUMINA's own code and always there (graph tools when the project has a graph, Python when the
  sandbox is on). A project adds tools only as approved scripts.
- Limits: 1 MB a file, 20 MB and 1,000 files a bundle, text only.

See the [sample](samples/project-config/).

## Permissions

| Action | LUMINA Admin | Project Admin | Graph Manager | Everyone |
|--------|:-:|:-:|:-:|:-:|
| Read investigations and reports, start and continue them, review | ✔ | ✔ | ✔ | ✔ |
| Cancel or delete an investigation | ✔ | — | — | who started it |
| Projects, tracker, file rules, models, LLM proxy, sandbox, report template, MCP keys, *Storage*, company sign-in, audit log | ✔ | — | — | — |
| Global agent setup, approve scripts | ✔ | — | — | — |
| A project's agent setup, test runs | ✔ | own project | — | — |
| Upload a code graph, make it live, roll back | ✔ | own project | own project | — |
| Delete a graph, make one live that failed its checks | ✔ | — | — | — |

While company sign-in is off, "everyone" is whoever reaches the address, and "who started it" is a typed name. When it is
on, "everyone" is whoever the company's sign-in service lets in, and "who started it" is that person
([13](13-security-and-operations.md#who-can-do-what)). The three passwords stay as they are in both cases.

## Not built

A report template per project, a page with costs over all
investigations, and a set of known bugs per project to measure a setup with (phase 9).
