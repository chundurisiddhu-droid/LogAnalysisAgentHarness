# 07 – LUMINA Admin

**As built, release 0.21.0.** The admin area of the web app, at `/admin`. Setting everything up in order:
[17](17-setup-guide.md).

## Pages

| Page | What for |
|------|----------|
| **Projects** | Create, change, lock, delete. Each project has the Jira or RTC connection it uses, its file rules, who manages it (two passwords, or people by name when company sign-in is on), and links to its code graph and agent setup |
| **Jira and RTC** | The servers that tickets come from, each with its login, kept once for all projects. [Below](#jira-and-rtc) |
| **New code graphs** | Lets the job that builds the code graphs hand them to LUMINA: the switch, how every project stands, and the text for the team that builds them ([08](08-graphify.md#new-graphs-by-themselves)). Off at first |
| **Models and limits** | The LLM proxy and its key, the models with their context window and limits, sizes of tool results, calls before compaction |
| **Decision model** | A small model that reads big tool results before the agent: off, watch or on per project, its numbers and its wrong answers ([09](09-analysis-engine.md#decision-model)) |
| **Agent setup** | The global bundle, which every project gets |
| **Script approvals** | Yes or no to one exact Python file |
| **Python sandbox** | Engine, image, limits, and a test. Off at first |
| **Report template** | The HTML file that decides how new reports look: upload, preview, make live, go back ([19](19-report-template.md)) |
| **People** | Everyone who signed in with a company account: their roles, blocking, and whose an earlier typed name is. [Below](#people) |
| **MCP keys** | One key per person, shown once, can be revoked. Links the MCP guide for the people who get one |
| **Storage** | Free disk space, deleting old investigations, unused downloads ([13](13-security-and-operations.md#freeing-the-disk)) |
| **Audit log** | Who changed what, before and after |
| **Company sign-in** | Single sign-on (SSO) with the company's own accounts: off, test or on, the values from the IT team, and a try ([13](13-security-and-operations.md#company-sign-in-sso)). Off at first |
| **Admin password** | Change it. This ends every admin sign-in |

Two pages are for one project's own people: `/graphs/<KEY>` (code graphs) and `/manage/<KEY>` (agent setup). Each has a
password that the LUMINA Admin sets. With company sign-in on, people have a role instead.

## People

Only for [company sign-in](13-security-and-operations.md#company-sign-in-sso). While it is off, the page is there to prepare: what is
set here counts from the day it is *On*.

- **Who is listed:** whoever signed in once, or tried the sign-in on the page *Company sign-in*. LUMINA doesn't ask the
  company for a list, so nobody can be given a role before that. Nobody is deleted.
- **Roles:** LUMINA Admin, and in each project Project Admin or Graph Manager. A change counts at the next click of that
  person. The last LUMINA Admin can't lose the role while it is on. The page of a project has the same for that project.
- **Block:** the person is signed out at once and can't sign in again, and their MCP keys stop. Every sign-in with the
  LUMINA Admin password ends too, except your own, because it doesn't say whose it is. If the person knows that
  password, change it. You can't block yourself.
- **Names that were typed** before the company sign-in, with their investigations and MCP keys. Say whose a name is, and
  that person can cancel and delete what was started under it, and goes on with the key. Investigations keep showing the typed name. It can be
  undone. LUMINA suggests nobody: anyone could have typed any name.

## Projects

| Action | What happens |
|--------|--------------|
| Create | Key, name, the Jira or RTC connection its tickets come from, default agent and model. The key can't be changed afterwards |
| Lock | No new work; reports stay readable (F-10) |
| Delete | The project disappears from the lists. LUMINA asks whether its reports stay readable. Files go on the *Storage* page. The key can be used again |

## Jira and RTC

A **connection** is one Jira or RTC server with one service account: address, login, password or token, company CA. It is
entered once. A project only chooses one, so a new password is typed in one place and counts for all its projects.

- **Add a connection**, give it a name that says which server it is, *Save and test*. The test signs in once and says what
  the server answered. The secret is stored encrypted and never shown again; leave the field empty to keep it.
- **Two logins on the same server** (for example because an account may not see every project) are two connections.
- **A project** chooses its connection when it is created, under *Edit*, or on its page *Tickets and files*. There a Jira
  project can also say which ticket keys are its own. *Connect later* is possible: people can then only use their own files.
- **Demo** is a connection without a server: made-up tickets with generated logs.
- **Delete** works only when no project uses the connection. Whether it is Jira or RTC can't be changed afterwards.

Until 0.19 every project had a login of its own. The update makes connections of them: projects with the same address, login
and password share one, so nobody has to type anything again. They are named after the server, such as *RTC rtc.example.com*,
and can be renamed.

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
| Projects, Jira and RTC connections, file rules, models, LLM proxy, sandbox, report template, MCP keys, *Storage*, company sign-in, people, audit log | ✔ | — | — | — |
| Global agent setup, approve scripts | ✔ | — | — | — |
| A project's agent setup, test runs | ✔ | own project | — | — |
| Upload a code graph, make it live, roll back | ✔ | own project | own project | — |
| Switch on that new graphs come in by themselves | ✔ | — | — | — |
| Stay on a graph, look for a new one now | ✔ | own project | own project | — |
| Delete a graph, make one live that failed its checks | ✔ | — | — | — |

While company sign-in is off, "everyone" is whoever reaches the address, and "who started it" is a typed name. When it is
on, "everyone" is whoever the company's sign-in service lets in, and "who started it" is that person
([13](13-security-and-operations.md#who-can-do-what)). The three roles then belong to people. Until it is on, each has a password.

## Not built

A report template per project, a page with costs over all
investigations, and a set of known bugs per project to measure a setup with (phase 9).
