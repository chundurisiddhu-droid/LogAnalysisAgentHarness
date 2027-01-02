# 15 – Open questions

Please answer in the **Answer** column, or reply with the IDs. Where I have a
proposal, it is what I'll assume if you don't change it. ⭐ = blocking: we
can't build that part without it.

## G. Graphify

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| G-1 ⭐ | Confirmed: Graphify with Ajith KSR's log-extraction feature ([PR #1875](https://github.com/Graphify-Labs/graphify/pull/1875), open). Will project graphs be built from **that PR branch / a fork**, or only once it's merged into an official release? | Which `graph.json` format we support | — | ✅ **Answered:** all projects build graphs with Graphify + PR #1875 log extraction. Remaining: which build. See G-12. |
| G-2 ⭐ | What does "delta update" mean: re-upload the full new zip (we compute the diff), or upload only the changed part? | Upload/merge design | Full zip, LUMINA computes the diff |  ✅ **Answered:** every week a new full graph arrives (old + delta). Each one is saved as a separate version. Your question "can we just append the delta?" is answered [below](#g-2-can-we-just-append-the-delta). |
| G-3 | Should a bug be analysed against the graph of the **software version it was found in** (older graph), or always the latest? | Version selection, retention | Latest by default; user can pick an older version |  ✅ **Answered:** the LUMINA Admin decides which graph version analyses use. Changed on 30 Dec 2026 by F-57: with several versions live, people choose one. |
| G-4 | Does one project have **one graph** or several (several repos/ECUs/components)? | Data model, tools | Several, each tagged with a repo/component name |  ✅ **Answered:** one graph per project for now. |
| G-5 | How many old graph versions should we keep? | Storage | Last 10 + any used by a report |  ✅ **Answered:** the LUMINA Admin decides. They can delete any graph version or roll back to an older one. If a user opens an analysis whose graph was deleted, it is linked to the current graph. See F-3. |
| G-6 | Who may upload graphs: Project Admins only, or also normal users / CI? | Permissions | Project Admins + CI token |  ✅ **Answered:** Admins and a new **Graph Manager** role. See F-4. |
| G-7 | Typical and largest `graph.json` size (MB, node count)? Can you share one sample zip? | Index design, performance | — |  ✅ **Answered:** the zip can be up to 5 GB, and up to 40 GB or more unzipped. No real graph can be shared (confidential), so we generate our own sample. See F-2. |
| G-8 | Should users see the graph visually (Graphify's `graph.html`, or a "code involved" diagram in reports)? | UI scope | Small path diagram in reports. Full graph viewer later. |  ✅ **Answered:** users don't need to see the graph. When a user selects a project, the UI shows the date the graph was created. The LUMINA Admin enters that date when uploading the graph. See F-5. Changed on 24 Dec: see F-38. |
| G-9 | Which Graphify version produces the graphs, and is the `graph.json` format stable for you? | Validation rules | Support the current format, version-check on upload |  ✅ **Answered:** the latest Graphify version, or up to 2 versions before it. See F-6. |
| G-10 | Should `GRAPH_REPORT.md` from the zip be given to the agent too? | Agent context | Yes, as a skill-like reference file |  ✅ **Answered:** generate a `graph.md` for the agent when a graph is uploaded, showing the folder structure, files and so on. It must stay small, because listing every file name costs too many tokens. Proposal [below](#g-10-what-graphmd-contains). |
| G-11 | Does the graph include docs/requirements (expected behaviour), or only code? | Where "what was supposed to happen" comes from | — |  ✅ **Answered:** only the code graph with log statements (no docs or requirements). So "what was supposed to happen" can't come from the graph. See F-12. |
| G-12 | Which exact Graphify build will be used? | Validation, reproducibility | — | ✅ **Answered:** PR #1875 commit of 30 Oct 2026, `e357907` (based on 0.9.111), with `--enable-logging`. Open: should LUMINA keep a copy (fork/wheel) of it in case the PR branch changes? (proposal: yes) |
| G-13 | Do projects use custom logging calls/macros (e.g. `ALOGE`, `DLT_LOG_*`, `TRACE_*`, wrapper classes)? Who maintains the `logging_config.yaml` per project? | Without matching rules, those log statements are missed | Project admin uploads it with the graph; LUMINA stores it |  ✅ **Answered:** yes, projects use custom logging. When the Graph Manager builds a graph, they update the logging config file (the log-call regex patterns) so those calls end up in `graph.json`. There are many kinds. No real graph can be shared, so the LUMINA team learns the format from Graphify's code and a generated sample. See F-8. |
| G-14 | What languages are the projects' code in? PR #1875 covers Java, Kotlin, C, C++ only. | Python/JS/Go code gets no log nodes | — |  ✅ **Answered:** any language Graphify supports. Note: at the pinned build, log extraction only covers Java, Kotlin, C and C++. See F-7. |
| G-15 | Is Ajith KSR available to the LUMINA team (e.g. to agree the log-node format or to merge PR #1875)? | Format stability | — |  ✅ **Answered:** yes, Ajith KSR has agreed. |

## P. Projects, users, visibility

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| P-1 | How many projects at launch, and later? Names of the first 1–2 pilot projects (Suzuki = Jira or RTC?) | Pilot scope | Suzuki as pilot |  ✅ **Answered:** 8 projects are lined up, and all of them are added on day one. See F-9. |
| P-2 ⭐ | Can **every user see every project's analyses**, or only projects they're members of? | Security, data model | All employees see all (as you described). Restricted projects optional. |  ✅ **Answered:** any user can see every project's analyses for now. Add an option in Admin to lock a project. See F-10. **Changed on 30 Dec:** only while project access is off, see F-56. |
| P-3 | How many users? Roughly how many analyses per day? | Sizing, cost | — |  ✅ **Answered:** at least 30–40 users. Analyses per day still open (F-11). |
| P-4 | Deleting a project: delete all its reports and share links too, or keep them read-only? | Data retention | Soft delete 30 days, then remove everything |  ✅ **Answered:** when a project is deleted in LUMINA Admin, ask the admin at that point whether to delete its reports or keep them. |
| P-5 | Who is LUMINA Admin? Do we need Project Admins as a separate role? | Roles | Yes, both roles |  ✅ **Answered:** yes, separate roles. |
| P-6 | Is a "user" anyone in the company, or a specific AD group? | Access | A specific AD/SSO group |  ✅ **Answered:** anyone in the company. With project access on, each project's Project Admins let them in, see F-56. |

## T. Ticket sources (Jira / RTC / local)

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| T-1 | Is a project tied to **one** tracker (Jira **or** RTC), or can a project use both? | Intake UI | One per project, chosen in Admin |  ✅ **Answered:** each project is tied to one tracker. |
| T-2 ⭐ | Jira: Cloud or Data Center? Version? RTC/EWM: version, URL, auth method (form login / OIDC / JAS)? | Adapter implementation | — |  ✅ **Answered:** both Jira and RTC are cloud. See F-13 for the details still needed. |
| T-3 | Which **custom fields** matter (SW version, steps to reproduce, expected result, vehicle/VIN, ECU, test case ID…)? Different per project? | Fetch + agent context | Configurable field mapping per project |  ✅ **Answered:** for now, fetch summary, description, attachments and comments. Custom fields later. |
| T-4 | Comments: included by default or not? Also internal/restricted comments? | Privacy, quality | Included by default, user can untick; skip restricted |  ✅ **Answered:** comments are **not** included by default. The user can select all comments or pick specific ones. |
| T-5 ⭐ | Credentials: one **service account per project**, or **each user's own** Jira/RTC token? | Security and permission leaks | Service account + check the user's own access to the ticket |  ✅ **Answered:** one service account per project, or maybe one account for all projects. See F-14. |
| T-6 | Archives: can users select individual files *inside* a zip, or only the whole zip? Formats needed: zip, tar.gz, 7z, rar? | UI, extraction | Whole archive in v1; zip/tar/gz/7z |  ✅ **Answered:** all archive formats are needed, and archives can be nested. Letting users select files inside archives would be good. See F-15. |
| T-7 | Are attachments sometimes password-protected archives? | Extraction | Report, don't open |  ✅ **Answered:** no. |
| T-8 | Should linked tickets (duplicates, parent, related) and their attachments also be fetched? | Scope | Not in v1; show links only |  ✅ **Answered:** not in v1. |
| T-9 | Typical number and size of attachments per bug? Largest seen? | Limits, upload design | — |  ✅ **Answered:** attachments up to 1–3 GB, and at least 10 attachments per bug. Logcat zips contain many unnecessary files, which needs a solution. See F-16 and F-17. |
| T-10 | Besides attachments, are logs stored elsewhere and referenced by link (shared drive, Artifactory, S3, test-farm URLs)? | More connectors | Not in v1 |  ✅ **Answered:** no. Logs only come from Jira, RTC or local upload. |
| T-11 | Can the ticket ID be typed without choosing the project first (auto-detect by key prefix)? | UX | Project first (as you said), auto-fill if the key matches |  ✅ **Answered:** no, the project must be selected first. |
| T-12 | "Local only" analysis without any ticket: needed? | Scope | Yes, with a free-text description |  ✅ **Answered:** yes, local-only analysis is possible, but the user must still pick a project (for its graph). |

## A. Analysis behaviour & duplicate check

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| A-1 ⭐ | Popup **"Continue"**: open the old report, or re-run on top of the previous result with new data? | Core flow | Three buttons: *Open report*, *Continue* (new run building on previous), *Start new* |  ✅ **Answered:** *Continue* continues the old **session** (not the old report), and a new report version (v2) is generated. See [Sessions](#sessions-how-the-answers-fit-together). |
| A-2 | Should the duplicate check run at **Fetch details** (earlier) instead of at **Start analysis**? | UX | Show a small banner at fetch, popup at start |  ✅ **Answered:** yes, at fetch show a banner that an analysis exists, with a button to open that session or start a new one. Show its date, model and root cause. See F-18. |
| A-3 | Should two different tickets with the **same attachment files** be detected as duplicates? | Duplicate logic | Show a hint, don't block |  ✅ **Answered:** no. |
| A-4 | Analyse images/PDFs/videos (screenshots, test reports) as well as text logs? | Model choice, cost | Images and PDFs optional; video later |  ✅ **Answered:** not for now, but in future. Plan for it. In the skill builder since 0.34.0: it reads PDFs, and the model gets pictures (Siddhu, 27 Dec). An investigation still reads text only. |
| A-5 | What log types/formats are common? (Android logcat, Linux syslog, DLT, CAN traces, Java/log4j, custom binary?) Can we get samples? | Parsers, skills | — |  ✅ **Answered:** Android logcat, Linux syslog, DLT, CAN traces, Java/log4j, custom binary, and many more. |
| A-6 | Binary logs (e.g. **DLT**, CAN `.blf/.asc`) need decoders. Are such files attached, and do decoders exist? | Tools needed | — |  ✅ **Answered:** not known yet. |
| A-7 | Can several users run analyses of the **same ticket at the same time**? | Concurrency | No: second user joins the running one |  ✅ **Answered:** yes, but tell the user explicitly that an analysis is already running. |
| A-8 | Max acceptable duration and cost per analysis? | Budgets | 15 min, configurable |  ✅ **Answered:** no duration or cost limit. See F-19. |
| A-9 | Should the agent use other LUMINA analyses (similar past bugs) as knowledge? | Quality, privacy | Yes, within visible projects, later phase |  ✅ **Answered:** not in v1, possible in future. |
| A-10 | Who may cancel a run: only the starter, or anyone? | Permissions | Starter + project admin |  ✅ **Answered:** the starter and the project admin. Since 0.25.0 the same people can redirect the working agent, or stop it and get a report ([09](09-analysis-engine.md#redirecting-the-agent)). |
| A-11 | Output language: English only? | Prompts, report | English |  ✅ **Answered:** English or German. See F-20. |
| A-12 | Where should "what was supposed to happen" come from: ticket fields, requirements docs, specs in the graph, or AGENTS.md? | Report quality | Ticket + AGENTS.md + graph docs |  ✅ **Answered:** from the ticket, or from extra information the user types when starting the investigation. |

## R. Reports & sharing

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| R-1 | Is the sample report's content and layout right? Anything missing or not needed? | Template | See sample |  ✅ **Answered:** Siddhu will share their sample report; LUMINA's should be better than it. **22 Dec:** reports should look like the shared RCA + FTA report, in a new window. Built in 0.11.0 as an uploaded template ([19](19-report-template.md)). **23 Dec:** in a new browser tab, not in a window of its own (0.12.1). |
| R-2 | Company branding (logo, colours) for reports? | Template | LUMINA neutral style |  ✅ **Answered:** create a LUMINA style for now; revisit later. |
| R-3 ⭐ | "Anyone can open the link": anyone **in the company after login**, or **without login** (e.g. suppliers/external partners)? | Security | Login required |  ✅ **Answered:** login required. When a user opens the link, they can create their own login. It is remembered (cached), with no automatic logout. See F-21. |
| R-4 | Should share links expire? Can they be revoked? | Security | No expiry by default; revocable |  ✅ **Answered:** no link expiry. |
| R-5 | Download formats: HTML only, or PDF too? Word? | Scope | HTML + PDF |  ✅ **Answered:** HTML only. |
| R-6 | Post a summary + link back to Jira/RTC: automatic, button, or never? | Integration | Button |  ✅ **Answered:** possible, but in v2. |
| R-7 | Can users **edit** a report (correct the root cause), or only comment/verdict? | Collaboration model | Comment + verdict; edits create a "human-corrected" version later |  ✅ **Answered:** no editing of reports. Users chat in the session for doubts or more content, and a new report version is generated. |
| R-8 | Should a report show raw log excerpts if they may contain personal data? | Privacy | Yes, after redaction if enabled |  ✅ **Answered:** no personal data. See F-22. |

## C. Collaboration

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| C-1 | What does "work upon it" include: comments, verdicts, follow-up questions, re-runs, editing, assigning tasks? | Scope | Comments, verdicts, follow-ups, re-runs |  ✅ **Answered:** users can ask questions and upload new data in the session. Uploading is built since 0.23.0 ([06](06-ticket-sources.md#adding-files-later)). |
| C-2 | Should a confirmed root cause feed back into the project's knowledge (e.g. suggested AGENTS.md update for the admin)? | Learning loop | Later: suggestions for admins to approve |  ✅ **Answered:** not in v1. |
| C-3 | Is a dashboard of all analyses (filters, stats) needed at launch? | UI scope | Simple list + search at launch |  ✅ **Answered:** yes, required at launch. See F-25. |
| C-4 | Notifications: in-app, email, Teams/Slack? | Integrations | In-app + email |  ✅ **Answered:** not in v1. |

## AD. LUMINA Admin

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| AD-1 | Do you already have AGENTS.md files and skills for some projects? Can you share one? | Format, migration | — |  ✅ **Answered:** can't be shared for now; Siddhu will check later. ⏳ Waiting. |
| AD-2 | Should there be **global** agent files/skills for all projects plus project-specific ones? | Layering | Yes |  ✅ **Answered:** yes, global plus project-specific. |
| AD-3 ⭐ | "Tools if required": may admins **upload code** (Python tools), or only enable tools from a catalogue built by developers? Or MCP servers per project? | Security | Catalogue only; MCP servers per project later |  ✅ **Answered:** no Python *tools*, but admins can upload **Python scripts** that the agent runs in a sandbox. See F-23. |
| AD-4 | Is config versioning + rollback + test run needed in v1? | Scope | Versioning yes; test run in phase 8 |  ✅ **Answered:** yes, all needed in v1 (versioning, rollback, test run). |
| AD-5 | Per-project model choice (e.g. cheaper model for small projects)? | Cost | Yes, from an approved list |  ✅ **Answered:** yes, several models. The LUMINA Admin manages them centrally and can add new models. See F-24. |
| AD-6 | Should project admins see the full agent trace (tool calls) of runs for debugging? | Debugging, privacy | Yes, for their project |  ✅ **Answered:** both users and admins can see the entire trace. When an admin wants a trace, they are taken to the user's session. |

## M. Models, MCP & AI

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| M-1 ⭐ | Which **LLM provider/model** is approved for sending logs? (Anthropic API, AWS Bedrock, Azure, Google Vertex, on-prem model?) | Architecture, data policy | Claude via an approved enterprise endpoint |  ✅ **Answered:** an internal LLM **proxy**; behind it is Azure AI Foundry. Each call returns its cost. LUMINA adds up cost and tokens (with a breakdown) and shows them to the user in the UI, updated after every call. See F-26. **1 Jan 2027:** there can be several endpoints, see F-64. |
| M-2 | Should admin functions also be available over MCP? | Scope, security | No |  ✅ **Answered:** no. |
| M-3 | MCP auth: OAuth with SSO, or personal access tokens? Which MCP clients will people use (Claude Desktop, Claude Code, VS Code Copilot, others)? | Auth design | OAuth; PAT as fallback |  ✅ **Answered:** the admin creates keys for now. See F-28, and F-59 for the time after company sign-in. |
| M-4 | Is LangSmith (tracing/evaluation) allowed, or must all telemetry stay internal? | Tooling | Internal (OpenTelemetry) unless approved |  ✅ **Answered:** no external tracing. All tracing stays internal. |
| M-5 | Is there a token/cost budget per month? | Budgets | — |  ✅ **Answered:** no budget. |

## D. Deployment & team

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| D-1 ⭐ | Where does LUMINA run: on-prem, AWS, Azure, GCP? Kubernetes available? | Infrastructure | Kubernetes |  ✅ **Answered:** must work on **Windows** and **RHEL** servers. See F-27. |
| D-2 | Which SSO (Azure AD/Entra, Okta, Keycloak, LDAP)? | Auth | — |  ✅ **Answered:** no SSO. See F-21. Changed on 24 Dec: see F-37. |
| D-3 | Network: can servers reach Jira/RTC, the LLM endpoint, and are there proxies? | Connectivity | — |  ✅ **Answered:** yes. |
| D-4 | Preferred frontend framework / company UI library? | Frontend | React + TypeScript |  ✅ **Answered:** React + TypeScript. |
| D-5 | Team size and skills (Python, frontend, DevOps)? Target date for pilot? | Roadmap | — |  ✅ **Answered:** one developer (Siddhu). See F-29. |
| D-6 | Is the repo name `LogAnalysisAgentHarness` final, or rename to `lumina`? Monorepo for backend + frontend + MCP? | Repo setup | Monorepo, rename to `lumina` |  ✅ **Answered:** don't rename the repo to `lumina`; one monorepo. |

## S. Security & compliance

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| S-1 ⭐ | Do logs contain personal data (VIN, location, phone, names) or customer data? Any GDPR/TISAX/ISO constraints? | Data policy | — |  ✅ **Answered:** no. |
| S-2 | Is redaction required before sending to the LLM? Which patterns? | Pipeline | Optional per project |  ✅ **Answered:** no. |
| S-3 | Do you need audit logs of who viewed which report? | Audit | Yes |  ✅ **Answered:** yes. |
| S-4 | Encryption requirements (at rest, in transit, customer-managed keys)? | Infra | TLS + encryption at rest |  ✅ **Answered:** asked what keys this means. Explained [below](#s-4-which-keys); see F-31. |
| S-5 | Retention: how long to keep raw attachments, reports, graphs? | Storage, compliance | See [13](13-security-and-operations.md) |  ✅ **Answered:** keep everything until an admin deletes it. *22 Dec 2026:* bulk delete in LUMINA Admin, and a Delete button for users ([13](13-security-and-operations.md#freeing-the-disk)). |

## NF. Non-functional

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| NF-1 | Acceptable time for a typical analysis? | Model, parallelism | < 10 min |  ✅ **Answered:** no time limit. |
| NF-2 | How many analyses at the same time (peak)? | Worker sizing | 10 |  ✅ **Answered:** 6. |
| NF-3 | Max upload/attachment size per file and per analysis? | Limits | 2 GB per file, 5 GB per analysis |  ✅ **Answered:** 2 GB per file, 5 GB per analysis. See F-30. |
| NF-4 | Availability needs (24/7 or business hours)? | Ops | Business hours |  ✅ **Answered:** 24/7. |

## Notes on your answers (17 Dec 2026)

### G-2: Can we just append the delta?

**Not as a plain append. But LUMINA can store only what changed each week,
which gives the same benefit.**

Why a plain append breaks the graph:

- A week of changes doesn't only add code. It also edits and deletes code. An
  append keeps the old version next to the new one, so the agent would find
  functions and log statements that no longer exist, and cite wrong line numbers.
- A log node's ID is the text of the log calls in one function (all of them
  joined with ` | `). If one message in a function changes, the function gets a
  new log node and the old one has to be removed. The line numbers on
  `PRINTS_LOG` edges also shift whenever code above them changes.
- Graphify recalculates communities and key ("god") nodes over the whole graph
  on every build, so those can't be appended either.
- Graphify doesn't append itself: `graphify update` removes everything that came
  from each changed or deleted file, then extracts those files again.

What works (proposal):

1. Keep uploading the **full** weekly graph, as you do now. It is the only copy
   that is always correct.
2. LUMINA compares it with the previous version, node by node and edge by edge,
   grouped by source file, and finds which files were added, changed or removed.
3. The index stores each node and edge **once**, with "valid from version" and
   "valid to version". A new version only writes rows for what changed and closes
   the rows that were removed. Unchanged code is not stored again.
4. Communities and key-node stats are stored per version (they are small).

Result: weekly indexing only works on changed files, which matters at 40 GB.
The database grows by the size of the change each week, not by a full copy, and
any version can still be opened or rolled back. The raw zips (up to 5 GB each)
are kept in object storage for as long as the admin decides (G-5).

If a weekly delivery ever contains only the changed part, LUMINA can merge it
the same way, but only if it also lists the **deleted** files (F-1).

### G-10: What `graph.md` contains

LUMINA writes `graph.md` automatically when a graph is uploaded. It is a map,
not a full file list. **No fixed size limit for now** (your answer): we see how
big it gets on real graphs, and later the LUMINA Admin can set a limit or depth.
It contains:

- Header: project, graph date (G-8), Graphify build, languages, counts of files,
  functions and log statements per language.
- **Folder tree, 2–3 levels deep, with counts instead of file names**, for example
  `tcu/uplink/  42 files · 610 functions · 388 log statements`. Folders with
  many log statements are marked, because that is where runtime logs come from.
- Main components (key nodes and communities), one line each.
- The logging conventions found: which log calls and macros matched, per language.

The agent then opens only what it needs with tools: `graph_tree(path)` lists
one folder's files on demand, and `graph_search` / `graph_locate` find code and
log statements. File names only enter the context when a folder is relevant.
The Graph Manager can read `graph.md` (and add notes to it) before the graph is
activated.

### T-6 / T-9: Big archives full of unneeded files

A bug can bring 10+ attachments of 1–3 GB each, and a logcat zip holds many
files that don't matter. Proposal, so neither the user nor the agent has to
wade through all of it:

1. **Look inside without extracting everything.** After "Fetch details",
   LUMINA reads each archive's file list (also nested archives) and shows one
   tree: archive → folders → files, with sizes.
2. **Pre-select with project rules.** Each project has include/exclude rules in
   LUMINA Admin (for example include `logcat*`, `*.log`, `dmesg*`; exclude
   images, `*.so`, core dumps, `FS/` copies). Matching files are ticked, the rest
   are greyed out but can still be ticked by hand.
   **Names aren't enough:** some `.txt` files (and files with no extension) are
   logs. So LUMINA also peeks at the first lines of each text file and ticks it
   if most lines look like log lines: a timestamp at the start
   (`12-17 10:15:02.123`, `2026-12-17T10:15:02`, `Dec 17 10:15:02`), a level
   (`V/D/I/W/E/F`, `INFO`, `WARN`, `ERROR`), a process/thread ID or a tag.
   Projects can add their own patterns in Admin. The tree shows why each file
   was ticked ("name rule" or "looks like a log").
3. **Extract only what is ticked**, with limits on nesting depth and unpacked
   size (protection against zip bombs).
4. **Cache downloads per ticket**, so a re-run or a "Continue" doesn't download
   the same gigabytes again.

The agent then sees an index of the selected files (names, sizes, time ranges,
error counts) and reads only the parts it needs.

### Sessions: how the answers fit together

A-1, A-2, A-7, R-7, C-1 and AD-6 together turn an analysis into a **session**:

- A session is one investigation of one ticket (or of local files in a project).
  It holds the inputs, the user's extra information (A-12), the agent's full
  trace, a chat, and the report versions v1, v2, …
- **At fetch**, if the ticket already has sessions, a banner lists them with
  date, starter, model and root-cause summary, and offers *Open session* or
  *Start new* (A-2).
- **Continue** means asking a question or uploading new files in the session.
  The agent runs again with everything before it and writes the next report
  version. Older versions stay readable (A-1, R-7, C-1).
- Several sessions on the same ticket can run at the same time; a running one is
  clearly marked (A-7).
- Reports are never edited by hand; corrections go through the chat (R-7).
- Users and admins see the full trace in the session (AD-6).

This changes the data model in [05](05-data-model.md) (Analysis/Run becomes
Session/Run/Report version). The other docs will be updated once all answers
are in.

### S-4: Which keys?

The question was about **encryption**, which has two parts, plus secrets:

- **In transit:** traffic between browsers and LUMINA, and from LUMINA to Jira,
  RTC and the LLM proxy, goes over HTTPS. The server needs a TLS certificate
  for its name, usually issued by company IT.
- **At rest:** what LUMINA stores on disk (database, attachments, graphs,
  reports) is encrypted. The simple way is to let the server's OS do it: BitLocker
  on Windows, LUKS on RHEL. "Customer-managed keys" means the company keeps the
  encryption keys in its own key vault (for example Azure Key Vault). That is only
  needed if a security policy demands it.
- **Secrets:** LUMINA holds the Jira/RTC service-account tokens, the LLM proxy
  key and the MCP keys. They are stored encrypted in the database with one master
  key from the server's configuration, and are never shown again after saving.

Proposal: HTTPS with a company certificate, OS disk encryption, secrets
encrypted in the database, and no key management of our own (F-31).

### F-6: Graph checks at upload

A verification script runs on every uploaded `graph.json` (reading it as a
stream, so 40 GB+ works). Each check gives **pass**, **warning** or **fail**:

| Area | Checks |
|------|--------|
| File | Zip opens; exactly one `graph.json` (only that is kept, F-2); size; JSON is valid |
| Build | Graphify version/build is on the tested list (F-6), otherwise blocked |
| Structure | Required fields on nodes and edges; duplicate node IDs; edges pointing to missing nodes; self-loops |
| Content | Node counts by type, edge counts by relation, number of source files, languages, `EXTRACTED` / `INFERRED` / `AMBIGUOUS` mix, `built_at_commit` present |
| Logging | Number of log nodes and `PRINTS_LOG` edges, per language and per folder; share of functions that log; log calls attached only to a file (no enclosing function found); **zero log statements = fail** |
| Compared with the live graph | Files, nodes, edges and log statements added, removed and changed. A big drop (for example 20% fewer nodes or log statements) is a warning that needs confirmation |

The upload screen has an option **"Make it live if all checks pass"**. If it is
off, or any check warns or fails, the graph waits for the Graph Manager to
review the results and make it live. The results are kept with the graph
version.

### F-27: Server and Podman questions

> **22 Dec 2026:** whoever sets LUMINA up on the server finds most of these out there
> ([17, step 1](17-setup-guide.md#1-check-the-server)). The guide assumes the most likely answers: RHEL 9, a
> normal user started by systemd, PostgreSQL 16 on the same server, nginx for HTTPS, an own nightly backup.
> Company hostnames and addresses go into the handover note on the server, **not into this public repository**.

| ID | Question | Answer |
|----|----------|--------|
| SV-1 | Will the real server run **RHEL** (version 8 or 9)? Is Windows only for your own development and testing, or must the real install also run on Windows Server? | |
| SV-2 | Is Podman already installed on the server? Can LUMINA's services run as a normal user (rootless), started by systemd (Quadlet) or `podman-compose`? | |
| SV-3 | Can the server download container images and Python/npm packages from the internet, or only from an internal mirror (Artifactory, Nexus, an internal registry)? | |
| SV-4 | Server size: CPU cores, RAM and free disk? Is the disk local or a network share (NFS/SMB)? (6 analyses at once × 5 GB unpacked, plus 40 GB+ per graph version.) | |
| SV-5 | PostgreSQL: run it in a container on the same server, or is there a company-managed PostgreSQL? | |
| SV-6 | Where is the TLS certificate installed today? Is there already a reverse proxy in front (nginx, Apache, IIS), or should LUMINA serve HTTPS itself? | |
| SV-7 | For uploaded Python scripts (AD-3): is it OK for LUMINA to start a short-lived Podman container with no network for each script run? | |
| SV-8 | On Windows: are WSL2 and Podman Desktop allowed? | |
| SV-9 | Is the server's disk already backed up by IT, or should LUMINA make its own nightly backup to another disk? | |

## Follow-up questions (from your answers)

**Still open (22 Dec):** the server questions SV-1 to SV-9 above, F-34
(languages, Siddhu checking), F-16 (logcat files), F-35 (the small model for the
decision model), and three things that can now come out of the setup: a
sample LLM proxy request and response (F-26), the sample report (R-1) and an
`AGENTS.md` (AD-1).


| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| F-1 | (G-2) Will the weekly delivery always be a full graph? If you ever get a delta-only file, does it list the deleted files? | A delta without deletions can't be merged correctly | Always upload the full graph |  ✅ **Answered:** always the full graph. |
| F-2 | (G-7) Of the 40 GB unzipped, how much is `graph.json` itself? The zip may also hold Graphify's cache and other files LUMINA doesn't use. Can the Graph Manager upload just `graph.json` + `logging_config.yaml`? And is a 5 GB upload from the browser OK, or do you also want a command-line/CI upload? | Upload time, storage, indexing design (a 40 GB JSON must be read as a stream) | Accept the full zip but keep only the files we need. Resumable browser upload plus a small CLI |  ✅ **Answered:** take only `graph.json` from the zip. |
| F-3 | (G-5) If an analysis's graph is deleted and it is linked to the new graph, its "Code involved" section may point to code that has since changed. Should each report keep a copy of the code nodes it cited (name, file, lines), so it still reads correctly? | Old reports stay accurate | Yes: reports keep their cited nodes; only new or follow-up runs use the new graph |  ✅ **Answered:** yes. Reports keep their cited nodes; only new or follow-up runs use the new graph. The UI shows that the old graph was replaced by the new one, with its date. |
| F-4 | (G-6) Is the Graph Manager per project? Who assigns it (LUMINA Admin or Project Admin)? Can a Graph Manager also activate and roll back graphs, or only upload? | Roles and permissions | Per project, assigned by the LUMINA Admin. Upload and activate; deleting stays with the LUMINA Admin |  ✅ **Answered:** yes, as proposed. |
| F-5 | (G-8) The date shown to users: should it be the date of the code (commit or software build) rather than the upload date? Should the admin also enter the software version or commit? | Users need to know which software the graph matches | Admin enters the code date and software version. LUMINA also reads `built_at_commit` from the graph when present |  ✅ **Answered:** yes, as proposed. **(30 Dec)** The software version is no longer mandatory; the code date still is (0.39.1). **(1 Jan 2027)** On *New investigation*, below the project, only the number and the date: "we are also showing comments of that graph version, which is not required" (0.46.1). |
| F-6 | (G-9, G-12) Until PR #1875 is merged, only the pinned build has log extraction. After it merges: support the latest Graphify release and the 2 before it, each one tested by us before it is allowed? | Which `graph.json` formats we accept | Yes, and uploads from an untested version are blocked |  ✅ **Answered:** yes, and uploads from an untested version are blocked. Ask for permission before making a graph live, with an option at upload: "make it live if all checks pass". A script verifies each uploaded graph (log lines, nodes and many more checks). See [Graph checks](#f-6-graph-checks-at-upload). |
| F-7 | (G-14) At the pinned build, log statements are only extracted for Java, Kotlin, C and C++ (the file-type list is fixed in the code, so the config can't add more). Do any of the 8 projects have important code in other languages (Python, Go, Rust, C#, JS…)? | Code in other languages gets no log nodes, so its logs can't be matched to code | If yes, ask Ajith to extend PR #1875 for those languages |  ✅ **Answered:** more languages can be added through the config before extracting. ⚠️ At the pinned build this isn't possible yet; see F-34. |
| F-8 | (G-13) The logging config holds, per language, a Tree-sitter query plus a regex for the log call's name. Plain calls such as `ALOGE(...)` or `DLT_LOG(...)` only need the regex. Calls through an object (`logger->info(...)`) or stream style (`LOG(INFO) << "msg"`) need a changed query, and in stream style the message text is not captured at all. Do your projects use those styles? Should the config be uploaded with each graph? | Missed log statements mean logs that can't be matched to code | Config required in every upload; LUMINA shows how many log statements each rule found |  ✅ **Answered:** no need to upload the config. Maybe allow it later. |
| F-9 | (P-1) Which 8 projects, and which tracker does each use (Jira or RTC)? Who are their Project Admins and Graph Managers? | With 8 projects on day one, onboarding (and the RTC adapter, if any use RTC) moves into the first release instead of phase 8 | Update the roadmap once the list is known |  ✅ **Answered:** Siddhu adds the projects through Admin after deploying. |
| F-10 | (P-2) For a locked project: who can see it (named users, an AD group)? Do its share links still open for people outside it? | Access rules for locked projects | Members only; share links of a locked project only open for members |  ✅ **Answered:** only the admin can lock. Locking stops users, but the project's reports still work for users. (Read as: no new sessions in a locked project, existing reports stay readable.) |
| F-11 | (P-3) Roughly how many analyses per day or per week? | Sizing of workers and the LLM budget | — |  ✅ **Answered:** at least 20 per day. |
| F-12 | (G-11, A-12) Since graphs hold no docs or requirements, "what was supposed to happen" can only come from the ticket and `AGENTS.md`. Is that enough, or should admins be able to add specs or requirement docs per project (as skills)? | Quality of the "expected vs. actual" section | Ticket + `AGENTS.md`; specs as skills later |  ✅ **Answered:** a project's agent setup must support adding sub-agents, skills and docs. |
| F-13 | (T-2) Jira Cloud: the site URL(s). RTC: is it IBM-hosted (SaaS) or your company's own cloud? Which version, and how does a service account log in (form login, OIDC/Jazz Authorization Server, app password)? | Needed to build and test the RTC adapter (spike S2) | — |  ✅ **Answered:** Siddhu configures these locally later; they can't be shared here. The adapters must be fully configurable in Admin (URL, auth method). |
| F-14 | (T-5) Since anyone can see every analysis (P-2, P-6), a shared service account could pull in tickets that are restricted in Jira/RTC (security levels, restricted access) and show them to everyone. Do your projects have such tickets? | Leaking restricted tickets to the whole company | Check the ticket's security level: refuse restricted tickets, or lock the analysis to people who can see the ticket |  ✅ **Answered:** later, in v2. |
| F-15 | (T-6) Which formats exactly: zip, tar, tar.gz/tgz, gz, 7z, rar, bz2, xz? Is rar really needed (it needs a separate decoder with its own licence)? How deep can archives be nested? | Extraction tools and limits | All of these; rar only if needed; nesting up to 5 levels |  ✅ **Answered:** yes, as proposed: all of these, rar only if needed, nesting up to 5 levels. |
| F-16 | (T-9) For the unneeded files in logcat zips: can you share just the **file listing** (names and sizes, no content) of one typical logcat zip, and say which files usually matter? | Default include/exclude rules (see note above) | Per-project rules in Admin, pre-filled with defaults for Android logcat/bugreport zips |  ⏳ Siddhu is thinking about it. Note: some `.txt` files are also logs (see the [archive note](#t-6--t-9-big-archives-full-of-unneeded-files)). |
| F-17 | (T-9) Limits: with 10+ attachments of up to 3 GB, one analysis can reach 30 GB. Is 3 GB per file and 30 GB per analysis enough? | Storage, download time, worker disk size | 3 GB per file, 30 GB per analysis, configurable per project |  ✅ **Answered by NF-3:** 2 GB per file, 5 GB per analysis. See F-30 for how that fits T-9. |
| F-18 | (A-1, A-7, C-1) Can **any** user continue someone else's session (chat, upload files), or only the starter? If two people send a message in the same session at once, should the second one wait in a queue? | Sessions are shared, so they need rules for turns | Anyone can continue; messages run one at a time per session and show who sent them |  ✅ **Answered:** yes, anyone can continue the chat. The session shows the starter's name and each message sender's name. |
| F-19 | (A-8) No limit for users. Is it OK to keep a hidden safety cap that stops a run that is stuck in a loop (for example 2 hours, set by the LUMINA Admin), and to show each session's cost to admins? | A stuck run could otherwise burn tokens for hours | Yes to both |  ✅ **Answered:** not needed now; revisit later. |
| F-20 | (A-11) How is the language chosen: the user picks English or German when starting, or LUMINA follows the ticket's language? Can each chat message be in either language? | Prompts, report template | User picks at start (default English); chat in either |  ✅ **Answered:** no language picking; English by default. |
| F-21 | (R-3) Does "create his own login" mean LUMINA accounts with email and password, instead of the company's SSO? If so: limit sign-up to the company email domain with an email check? Is LUMINA only reachable inside the company network or VPN? For "no automatic logout", is a login that lasts 90 days without use OK? | Anyone who reaches the site could otherwise make an account and read every report | No SSO (D-2), so: sign-up only with a company email address, confirmed by an email link (needs a mail server) or approved by an admin. Internal network only. Login lasts 90 days |  ✅ **Answered:** **no login for now**; only record the user's name. See F-33. |
| F-22 | (R-8) "No personal data": does it mean the logs never contain personal data, so log excerpts are shown as they are? Or that reports must never show personal data, so LUMINA must remove it? | Whether redaction is needed (also S-1, S-2) | Logs have none; excerpts shown as they are |  ✅ **Answered by S-1 and S-2:** logs contain no personal data and no redaction is needed, so excerpts are shown as they are. |
| F-23 | (AD-3) Uploaded Python scripts: who may upload them (Project Admin? Graph Manager?), and must a LUMINA Admin approve each one? Do scripts need network access or extra Python libraries? Example scripts would help (e.g. a DLT or CAN decoder, A-6). | Running uploaded code safely | Project Admin uploads, LUMINA Admin approves. Sandbox with no network, read-only access to the session's files, time and memory limits, a fixed set of libraries |  ✅ **Answered:** yes, as proposed. |
| F-24 | (AD-5) Who picks the model for a session: the project's default set by the admin, or the user from a list the admin allows? | Intake screen, cost | Project default; the user can switch to another allowed model |  ✅ **Answered:** yes, as proposed. |
| F-25 | (C-3) What should the dashboard show? | Launch scope | All sessions with filters (project, status, starter, date, model), search by ticket ID or text, and simple stats per project (sessions per week, running now) |  ✅ **Answered:** yes, as proposed. **Changed (31 Dec):** no numbers for the projects, "just give project names as buttons. thats it", and no root cause, agent and inputs in the lists of the dashboard and the page *Investigations*. **Changed again (31 Dec):** there is no dashboard any more, see F-61. **1 Jan 2027:** a project's page has the same short list (0.46.1). |
| F-26 | (M-1) The LLM proxy: what API format does it speak (OpenAI / Azure OpenAI style, Anthropic Messages style, or its own)? Which models are behind it? Does it support **tool calling** and **streaming** (the agent needs both)? How is the cost returned for each call (a field in the response, a header)? Largest context size and rate limits? A sample request and response, with the key removed, would answer most of this. | The agent engine can't be built without it | — |  ✅ **Answered:** Azure OpenAI style API, with streaming and tool calling. ⏳ Siddhu will share a sample request and response. Since 0.48.0 there can be several endpoints, each with its own API format (F-64). |
| F-27 | (D-1) Windows and RHEL: must one install run on either OS, or is it, say, RHEL for the server and Windows for development? May we use containers (Docker or Podman)? How much disk does the server have (one graph version can be 40 GB+)? | Packaging. The sandbox for uploaded scripts (AD-3) needs container isolation, which is much easier on Linux | Containers on RHEL (Podman) as the main target, Windows through Docker Desktop. Keep the stack small for one developer: PostgreSQL + files on disk, no Redis or MinIO |  ✅ **Answered:** Podman containers. Details still to work out: see [server questions](#f-27-server-and-podman-questions). |
| F-28 | (M-3) MCP keys: one key per user (every action is traced to a person, and one key can be revoked on its own), or shared keys? | Audit (S-3), revoking access | One key per user, created and revoked by the admin |  ✅ **Answered:** yes, one key per user, created and revoked by the admin. While company sign-in is on, F-59 replaces this. |
| F-29 | (D-5) You're the only developer: what is the target date for the first release? | Roadmap | v1: Jira + RTC intake, sessions with chat, analysis engine, HTML report and sharing, Graphify, Admin, dashboard. MCP right after (it is a thin layer over the same API) |  ✅ **Answered:** no target date. |
| F-30 | (NF-3, T-9) Attachments can be up to 3 GB and there are often 10+, but the limits are 2 GB per file and 5 GB per analysis. Should the limits count only the files the user selects (after unpacking archives), not the whole downloads? | Otherwise most logcat bugs would be blocked | Download any size; the limits apply to the selected, unpacked files |  ✅ **Answered:** the limits apply after unpacking. |
| F-31 | (S-4) Is the proposal [above](#s-4-which-keys) enough, or does IT have a policy that needs more? Can IT issue a TLS certificate for the server? | Infrastructure | HTTPS + OS disk encryption + encrypted secrets |  ✅ **Answered:** nothing more is needed; a TLS certificate is already issued. |
| F-32 | (NF-4) 24/7 with one developer: who keeps the server running and takes backups, company IT or you? | Operations | IT runs the server; LUMINA has a health page and a nightly database backup |  ✅ **Answered:** Siddhu runs the server and backups. |
| F-33 | (F-21) With no login, who can open **LUMINA Admin**? Anyone who knows the address could change agent files, upload scripts or delete graphs. Also, names are typed by users, so the audit log (S-3) and "who may cancel" (A-10) rely on what people type. | Admin pages are the risky part | Users type their name once (remembered in the browser). Admin pages need a password set by the LUMINA Admin; Project Admins and Graph Managers get their own admin passwords |  ✅ **Answered:** a password is required for LUMINA Admin. Since 0.21.0 each person has their own: F-40. |
| F-34 | (F-7) At the pinned build, log extraction **can't** be extended to other languages through the config. The file types (`generic_logger.py`, line 51) and the Tree-sitter languages (`extract.py`, line 218) are fixed in the code to Java, Kotlin, C and C++. A config entry for another language is skipped. Do any projects need log extraction for other languages? | Logs from that code can't be matched to log statements | If yes, ask Ajith to make languages configurable in PR #1875, then test and pin the new build (F-6) |  ⏳ Siddhu will check. |
| F-35 | (Decision model, 22 Dec) Which small, cheap model is behind the LLM proxy for the [decision model](09-analysis-engine.md#decision-model)? | Its price and speed decide whether checking tool results pays off: it reads up to 100,000 tokens per check and the agent waits for it | The smallest model the proxy offers with a context window of at least 128,000 tokens |  ⏳ Asked 22 Dec. |
| F-36 | (AT-8, 22 Dec) FTA as an agent of its own? On 18 Dec the answer was: only RCA, and RCA + FTA. | Bugs without logs couldn't be investigated at all | - |  ✅ **Answered (22 Dec):** yes. RCA and RCA + FTA need logs, FTA doesn't ([16](16-analysis-types.md#the-agents-before-037)). Replaced by F-52. |
| F-37 | (D-2, F-21, 24 Dec) Company sign-in (SSO) after all? On 17 Dec the answer was: no login for now. | Typed names prove nothing, and anyone on the network can read everything | Build it against the common standard, OpenID Connect, switched off. The company's values are entered in LUMINA Admin later |  ✅ **Answered (24 Dec):** yes, but not used yet: build it now, switched off ([14](14-roadmap.md#company-sign-in-sso-switched-off-between-phases-8-and-9)). After signing in, the name comes from the company account, not from what someone typed. Built in three steps, 0.13.0, 0.16.0 and 0.17.0. |
| F-38 | (G-8, 24 Dec) Questions in plain English about a project's code, like Graphify's `graphify query`? On 17 Dec the answer was: users don't need to see the graph. | People look for code by what it does, not by its name | A page *Ask the code* per project: the model turns the question into names, the graph gives the code, the links and the log texts. Input and output shown first |  ✅ **Answered (24 Dec):** yes, as shown, and the log lines of the code found are filtered out of the log files too. Built in 0.19.0. **26 Dec:** remove it for now; it was meant as a tool of the LUMINA agent. Taken out in 0.31.0, the agent's own tool stays ([08](08-graphify.md#ask-the-code)). |
| F-39 | (T-5, 24 Dec) Where are the Jira and RTC logins kept? Each project had its own, so the same ID and password were typed again for every project. | Typing them again, and changing a password in many places | One list of connections in LUMINA Admin; each project chooses one |  ✅ **Answered (24 Dec):** keep them in one place, and let the admin choose when adding a project. Built in 0.20.0 ([07](07-lumina-admin.md#jira-and-rtc)). |
| F-40 | (F-33, F-4, 25 Dec) Who signs in as LUMINA Admin, Project Admin and Graph Manager? There was one password for each role, shared by everyone who has it. | With several people behind one password nobody knows who did something, and when one leaves, all need a new one | An ID and a password for each person; several people can have the same role |  ✅ **Answered (25 Dec):** an ID and a password for all these roles, because there can be several people per project and several admins. Built in 0.21.0 ([07](07-lumina-admin.md#people)). Its sign-in changed in 0.43.0, see F-58. |
| F-41 | (G-2, 24 Dec) New code graphs from a Jenkins job instead of an upload by hand: who moves the file, does it go live by itself, and is it one job or several? | Someone has to upload every graph by hand today | LUMINA takes the file from a folder on its own server, checks it, and makes it live when every check passes |  ✅ **Answered (24 Dec):** LUMINA moves the file, so it keeps control; the job runs on the same server; a graph goes live by itself; one job per project, run by the Graphify team, who can add the code date and the software version. **25 Dec:** build it, but it isn't used yet. Built in 0.22.0, switched off ([08](08-graphify.md#new-graphs-by-themselves)). |
| F-42 | (24 Dec) Is LUMINA Admin easy to find one's way in? The skills of a project were on a page that no menu entry named, and an uploaded skill was only a draft. | Whoever sets up a project has to find these places without help | A menu in groups with a search box, one page per project, a start page with what needs someone, and one button to upload a skill. Shown as a clickable design first |  ✅ **Answered (24 Dec):** redesign LUMINA Admin. **25 Dec:** expected in the new version. Built in 0.26.0 ([07](07-lumina-admin.md)). Its details are proposals, listed in [14](14-roadmap.md#a-new-lumina-admin-between-phases-8-and-9). |
| F-43 | (25 Dec) Post the summary of a report to the Jira or RTC ticket: with one click at once, or after a look at the comment? | A comment may go out by e-mail at once and can't be taken back | Show the comment first, then *Post* |  ✅ **Answered (25 Dec):** show the comment first, then post it (two clicks). Built in 0.27.0, switched on for each connection in LUMINA Admin ([06](06-ticket-sources.md#comments-that-lumina-writes)). **(27 Dec)** Every comment also says which files and logs were taken for the analysis (0.34.1). |
| F-44 | (25 Dec) Run an investigation again with another model, and compare the two reports: how does it look, and does the second run know what the first one found? | A second answer is worth more when it isn't an echo of the first | The new run starts from zero with the same inputs; a page puts both reports side by side, without scores. Shown as a clickable design first |  ✅ **Answered (25 Dec):** build it as shown. Built in 0.28.0 ([09](09-analysis-engine.md#run-again), [10](10-reports-and-sharing.md#comparing-two-reports)). |
| F-45 | (25 Dec) Compare the log with a good run: who says which log is the good one, and what does LUMINA do with it? | Helps most with bugs that happen only sometimes, where one log alone doesn't show what is unusual | People mark a file as the good run; LUMINA compares, and the agent says which difference comes first. Shown as a clickable design first |  ✅ **Answered (25 Dec):** build it as shown. Built in 0.29.0 ([06](06-ticket-sources.md#good-runs), [09](09-analysis-engine.md#comparing-with-a-good-run)). Its details are proposals, listed in [14](14-roadmap.md#compare-with-a-good-run-between-phases-8-and-9). |
| F-46 | (25 Dec) How do we find out if the agent's root causes are right? | Without it nobody knows how good the agent is, or what its skills are missing | Ask people later, before they start a new investigation; results in LUMINA Admin |  ✅ **Answered (25 Dec):** ask for feedback, not immediately but before a new investigation; the results and the cumulative numbers only for admins, and a Project Admin sees those of their own project; a button in the report as well. Seen as a clickable design first, then: start the implementation. Built in 0.30.0 ([07](07-lumina-admin.md#root-cause-feedback)). |
| F-47 | (26 Dec) How do people see in Jira or RTC that LUMINA has analysed a ticket? | Otherwise they have to look in LUMINA, or someone analyses it once more | A tag on the ticket, added when a report is ready; which one, and whether by itself or with a button, is set in LUMINA Admin |  ✅ **Answered (26 Dec):** yes. If the tag is there already, for example when v2 is ready, it isn't added again. Each project has its own tag, and a stopped or failed analysis gets none. Seen as a clickable design first, then: build it like this. Built in 0.32.0 ([06](06-ticket-sources.md#the-tag-on-analysed-tickets)). |
| F-48 | (26 Dec) Which effort level do the models think with, and who sets it? | LUMINA sent none, so each model used its own default. A higher level costs more and can find more | A level for each model, set by the LUMINA Admin |  ✅ **Answered (26 Dec):** set it in LUMINA Admin; the people who investigate don't need to see it. Built in 0.33.0 ([09](09-analysis-engine.md#effort-level)). |
| F-49 | (26 Dec) How do a project's skills get written, without someone who knows both the code and the agent? | Skills decide how good the agent is, and an empty text field helps nobody | A chat that knows the code graph and the SWAD, writes one skill at a time and shows where each line comes from |  ✅ **Answered (26 and 27 Dec):** a skill builder for everyone, not only in LUMINA Admin. It asks for the project first, lists its components, takes the SWAD, and creates only the skill that was asked for. An admin verifies it before it is one of the project's skills, and turns skills on and off. Pictures go to the model too. Seen as a clickable design first, then: implement it. Built in 0.34.0 ([20](20-skill-builder.md)); its details are proposals, listed in [14](14-roadmap.md#skill-builder-between-phases-8-and-9). |
| F-50 | (27 Dec) How do we see if LUMINA works, what failed and how long everything takes: OpenTelemetry, or something else? | OpenTelemetry only collects; to look at it somebody has to run a second program, such as Grafana | A Health page in LUMINA Admin first; OpenTelemetry later, if the company has a place for it |  ✅ **Answered (27 Dec):** a Health page, also with p95, p99 and the other usual numbers. Seen as a clickable design first, then: implement it. Warnings stay inside LUMINA, no mails. Built in 0.35.0 ([07](07-lumina-admin.md#health)). |
| F-51 | (28 Dec) How do people build a skill with several documents, and who sees what it costs? | The first version took one file at a time and asked about the whole project before it began; nobody saw the calls or the cost | One box for the wish and all files; LUMINA builds first and asks after. Calls, tokens and cost per skill for everyone, of all projects for the LUMINA Admin; the model is chosen per skill |  ✅ **Answered (28 Dec):** several files at once, and think the page over again. Seen as a clickable design, then: good, and show calls, tokens, cost and a choice of the model to users, admins or both. Built in 0.36.0 for both ([20](20-skill-builder.md#calls-tokens-and-cost)); its details are proposals, listed in [14](14-roadmap.md#the-skill-builder-again-between-phases-8-and-9). |
| F-52 | (AT-10, 28 Dec) Why do people choose between RCA, RCA + FTA and FTA, with and without logs? | The choice asks people for something that LUMINA can see from the files, and the three overlap | One flow in stages: the expected path and possible causes, the good run, the logs, the point of divergence, one report. LUMINA picks the stages from the inputs |  ✅ **Answered (28 Dec):** "okay plan and implement". Built in 0.37.0 ([16](16-analysis-types.md)). The older agents can be switched on for a project, to compare. |
| F-53 | (29 Dec) Why does the agent get only the tools that fit its files? | LUMINA left out the log tools without logs, the comparing tools without a good run and the graph tools without a graph, so that the prompt is shorter and the agent doesn't call what finds nothing | The same tools every time; one that has nothing to read says so |  ✅ **Answered (29 Dec):** "no need to divide inside, give all tools everytime". Built in 0.37.2 for the one flow, also for its skills and sub-agents ([09](09-analysis-engine.md#tools)). The stages still follow the files (F-52). |
| F-54 | (H-7, 29 Dec) Should the agent get the source code of a project, not only its code graph? | The graph has names, calls and log statements. Time limits, conditions and errors that nobody logs are only in the code | LUMINA copies the source code from a folder on its server with each version of the graph; a LUMINA Admin turns it on per project; the agent finds the place with the log and the graph and reads only that |  ✅ **Answered (29 Dec):** yes, switched on or off in LUMINA Admin. The lines may go to the models through the LLM proxy ("Yes, fine for now"), and everyone who opens LUMINA may see the lines that the agent read ("Yes, Fine for now"). Source code, graphs and LUMINA are on one server. Folders can stay out, kept by the LUMINA Admin. May code alone confirm a cause? "Finally code will have to tell the implementation gaps, but LLM should understand which code to look for.. as there could be millions of lines of code": so the code confirms an implementation gap, and a cause needs a log, the ticket or an engineer (Claude's reading). Seen as a clickable design first, then: implement it. Built in 0.38.0 ([21](21-source-code.md)); its details are proposals, listed in [14](14-roadmap.md#source-code-for-the-agent-between-phases-8-and-9). |
| F-55 | (29 Dec) What happens when somebody writes "a new way to check", "don't use …" or "don't give the report, just analyse it" into *Additional request*? | The request was a part of the ticket's text. The agent read it, but nothing said that it counts more than the method, and LUMINA asked for a report in any case | The request is an instruction of its own and may change how the agent works; "no report" gives the analysis as an answer, and the report later; the evidence rules stay; the agent first says how it understood the request |  ✅ **Answered (29 Dec):** "Yes build it". Built in 0.39.0 ([09](09-analysis-engine.md#what-people-ask)); its details are proposals, listed in [14](14-roadmap.md#what-people-ask-between-phases-8-and-9). |
| F-56 | (P-2, P-6, 30 Dec) What may people open after signing in with their company account? | Everyone the company's sign-in service lets in could read every ticket, log and report | Nobody opens a project at first. People ask for it in LUMINA, and its Project Admins say yes or no |  ✅ **Answered (30 Dec):** "after user sso login user initially will not have access to lumina they raise a request in lumina and they the project admin will grant access". A yes opens **only that project**, also when somebody sends a report link. Seen as a clickable design, then: "we will implement sso first then after few days these project level access. using both not anytime soon. so implement accordingly". So it has a switch of its own, for some days after company sign-in. Built in 0.40.0, switched off ([07](07-lumina-admin.md#project-access), [13](13-security-and-operations.md#project-access)); its details are proposals, listed in [14](14-roadmap.md#project-access-switched-off-between-phases-8-and-9). |
| F-57 | (30 Dec) Can a project have several code graphs at the same time? | One graph was live, so a ticket of 1.2.2 was analysed with the code of 1.2.3, or an admin had to go back to the older graph for everybody | Several versions of the graph are live, one for each software version, and whoever starts an investigation picks one. LUMINA reads the version from the ticket and picks it first |  ✅ **Answered (30 Dec):** "user can start any version of graph for an analysis, like 1.2.2 can be available and 1.2.3 will be available, and user will select which version to be used for the analysis". A graph for each part of the software was shown first and is not what is wanted. Seen as clickable screens, then: "implement it, turn it off for now. this feature will be used next month." Built in 0.41.0, switched off ([08](08-graphify.md#several-versions-at-the-same-time)); its details are proposals, listed in [14](14-roadmap.md#several-software-versions-between-phases-8-and-9). |
| F-58 | (31 Dec) How do Project Admins get to their pages? | "I just logged in as a project admin, logging in very difficult and confusing". No page led to the sign-in, each part of LUMINA had a form of its own, and a wrong one said only that the ID isn't a LUMINA Admin's | One login page for the three roles, a link that works once instead of a first password, and a button to one's own project |  ✅ **Answered (31 Dec):** "make a central admin login page, based on role it will login", and it says *Admin login*, not *Sign in*. A list of the shared IDs on that page "is not a good idea". "It should work with and with out sso". Seen as clickable screens, then: "and implement it". Built in 0.43.0 ([07](07-lumina-admin.md#people)); its details are proposals, listed in [14](14-roadmap.md#admin-login-between-phases-8-and-9). |
| F-59 | (31 Dec) Who can use LUMINA from an AI assistant once company sign-in is on? | Only a LUMINA Admin could make a key, one for each person, and had to send it to them | Everyone makes their own keys on the page *MCP guide*, without asking; a LUMINA Admin sees all of them, can revoke them, and can take the making back. Keys, no OAuth for now |  ✅ **Answered (31 Dec):** "after sso login is implemented in prod, MCP should be available for all users", and "I think we also have to change the tools in MCP". Seen as a plan and clickable screens, then chosen: "Build it now, hidden until sign-in", with the tool changes at once. Built in 0.44.0 ([11](11-mcp-server.md), [07](07-lumina-admin.md#mcp-keys)); its details are proposals, listed in [14](14-roadmap.md#mcp-for-everyone-between-phases-8-and-9). |
| F-60 | (31 Dec) Where do people see whom to ask about LUMINA? | The guide names only roles, no persons | A button at the bottom of the sidebar opens a window with the names and other information. LUMINA Admins enter them in LUMINA Admin, so that no name is in this public repository |  ✅ **Answered (31 Dec):** "here add a info button or something or contact button where if they click they can see our contact names and some other info". Built in 0.45.0; who enters them, and that everyone who can open LUMINA sees them, are proposals. |
| F-61 | (31 Dec) Why the same list on the dashboard and on *Investigations*? Can something else take the place of the dashboard? | The list was on three pages: Dashboard, *Investigations* and *Active runs* | A page *Home* that says what to do now: the button *New investigation*, one's own investigations, those of others that wait for an answer, and the guides. The list of all is on *Investigations* only |  ✅ **Answered (31 Dec):** "home page contains guides, new investigation button only, and some other details", "my investigations are good one", and yes to the picture. Built in 0.46.0. *Active runs* is the status *Active* on *Investigations*. |
| F-62 | (31 Dec) What does the user guide show as a report, when a LUMINA has a template of its own? | The template is company material and can't be in this repository | An example report with made-up content, drawn by that LUMINA in its live template. The template says which parts get a numbered box, and what stands under it (`data-guide`, [19](19-report-template.md#boxes-in-the-user-guide)) |  ✅ **Answered (31 Dec):** "I have my custom report right, it should show that", and "add bounding boxes here". Built in 0.46.0. |
| F-63 | (1 Jan) What are attachments with the endings .001, .002 and so on? | LUMINA took each for a file of its own, and the .zip for a binary file | The parts of one zip that was split, for example into 20 MB each. All are downloaded, and only the .zip is unpacked |  ✅ **Answered (1 Jan):** "all the zip files have to be downloaded and only file with .zip extension needs to be extracted (it will automatically fetch all other contents)". Built in 0.47.0 ([06](06-ticket-sources.md#split-zips)); one line for all parts, the other endings (`.z01`, `.zip.001`) and the parts from a PC are proposals. |
| F-64 | (1 Jan) Can LUMINA call models at more than one endpoint? | There was one address with one key for all models, so a company with a second gateway, for example for Claude, could use only one of them | Any number of endpoints, each with its own address, key and API style. Each model belongs to one; one investigation can use models of several |  ✅ **Answered (1 Jan):** "currently we can add only one endpoint for llm models right. can we change that? please check and let me know, give ui". Seen as clickable screens, then: "okay implement it". Built in 0.48.0 ([07](07-lumina-admin.md#llm-endpoints), [09](09-analysis-engine.md#llm-endpoints)). **(2 Jan)** "some endpoints dont need api version", and some have the model's name in the middle of the address: both work since 0.48.1. Its details are proposals, listed in [14](14-roadmap.md#several-llm-endpoints-between-phases-8-and-9). |
