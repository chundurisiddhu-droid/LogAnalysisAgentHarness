# 15 – Open questions

Please answer in the **Answer** column, or reply with the IDs. Where I have a
proposal, it is what I'll assume if you don't change it. ⭐ = blocking: we
can't build that part without it.

## G. Graphify

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| G-1 ⭐ | Confirmed: Graphify with Ajith KSR's log-extraction feature ([PR #1875](https://github.com/Graphify-Labs/graphify/pull/1875), open). Will project graphs be built from **that PR branch / a fork**, or only once it's merged into an official release? | Which `graph.json` format we support | — | ✅ **Answered:** all projects build graphs with Graphify + PR #1875 log extraction. Remaining: which build. See G-12. |
| G-2 ⭐ | What does "delta update" mean: re-upload the full new zip (we compute the diff), or upload only the changed part? | Upload/merge design | Full zip, LUMINA computes the diff | |
| G-3 | Should a bug be analysed against the graph of the **software version it was found in** (older graph), or always the latest? | Version selection, retention | Latest by default; user can pick an older version | |
| G-4 | Does one project have **one graph** or several (several repos/ECUs/components)? | Data model, tools | Several, each tagged with a repo/component name | |
| G-5 | How many old graph versions should we keep? | Storage | Last 10 + any used by a report | |
| G-6 | Who may upload graphs: Project Admins only, or also normal users / CI? | Permissions | Project Admins + CI token | |
| G-7 | Typical and largest `graph.json` size (MB, node count)? Can you share one sample zip? | Index design, performance | — | |
| G-8 | Should users see the graph visually (Graphify's `graph.html`, or a "code involved" diagram in reports)? | UI scope | Small path diagram in reports. Full graph viewer later. | |
| G-9 | Which Graphify version produces the graphs, and is the `graph.json` format stable for you? | Validation rules | Support the current format, version-check on upload | |
| G-10 | Should `GRAPH_REPORT.md` from the zip be given to the agent too? | Agent context | Yes, as a skill-like reference file | |
| G-11 | Does the graph include docs/requirements (expected behaviour), or only code? | Where "what was supposed to happen" comes from | — | |
| G-12 | Which exact Graphify build (commit of PR #1875 or fork) will be used? (All graphs use `--enable-logging`, confirmed.) Do projects build from the PR branch, a company fork, or wait for the merge? | Validation, reproducibility | Record the build in the zip (e.g. a small manifest); warn if no log nodes | |
| G-13 | Do projects use custom logging calls/macros (e.g. `ALOGE`, `DLT_LOG_*`, `TRACE_*`, wrapper classes)? Who maintains the `logging_config.yaml` per project? | Without matching rules, those log statements are missed | Project admin uploads it with the graph; LUMINA stores it | |
| G-14 | What languages are the projects' code in? PR #1875 covers Java, Kotlin, C, C++ only. | Python/JS/Go code gets no log nodes | — | |
| G-15 | Is Ajith KSR available to the LUMINA team (e.g. to agree the log-node format or to merge PR #1875)? | Format stability | — | |

## P. Projects, users, visibility

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| P-1 | How many projects at launch, and later? Names of the first 1–2 pilot projects (Suzuki = Jira or RTC?) | Pilot scope | Suzuki as pilot | |
| P-2 ⭐ | Can **every user see every project's analyses**, or only projects they're members of? | Security, data model | All employees see all (as you described). Restricted projects optional. | |
| P-3 | How many users? Roughly how many analyses per day? | Sizing, cost | — | |
| P-4 | Deleting a project: delete all its reports and share links too, or keep them read-only? | Data retention | Soft delete 30 days, then remove everything | |
| P-5 | Who is LUMINA Admin? Do we need Project Admins as a separate role? | Roles | Yes, both roles | |
| P-6 | Is a "user" anyone in the company, or a specific AD group? | Access | A specific AD/SSO group | |

## T. Ticket sources (Jira / RTC / local)

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| T-1 | Is a project tied to **one** tracker (Jira **or** RTC), or can a project use both? | Intake UI | One per project, chosen in Admin | |
| T-2 ⭐ | Jira: Cloud or Data Center? Version? RTC/EWM: version, URL, auth method (form login / OIDC / JAS)? | Adapter implementation | — | |
| T-3 | Which **custom fields** matter (SW version, steps to reproduce, expected result, vehicle/VIN, ECU, test case ID…)? Different per project? | Fetch + agent context | Configurable field mapping per project | |
| T-4 | Comments: included by default or not? Also internal/restricted comments? | Privacy, quality | Included by default, user can untick; skip restricted | |
| T-5 ⭐ | Credentials: one **service account per project**, or **each user's own** Jira/RTC token? | Security and permission leaks | Service account + check the user's own access to the ticket | |
| T-6 | Archives: can users select individual files *inside* a zip, or only the whole zip? Formats needed: zip, tar.gz, 7z, rar? | UI, extraction | Whole archive in v1; zip/tar/gz/7z | |
| T-7 | Are attachments sometimes password-protected archives? | Extraction | Report, don't open | |
| T-8 | Should linked tickets (duplicates, parent, related) and their attachments also be fetched? | Scope | Not in v1; show links only | |
| T-9 | Typical number and size of attachments per bug? Largest seen? | Limits, upload design | — | |
| T-10 | Besides attachments, are logs stored elsewhere and referenced by link (shared drive, Artifactory, S3, test-farm URLs)? | More connectors | Not in v1 | |
| T-11 | Can the ticket ID be typed without choosing the project first (auto-detect by key prefix)? | UX | Project first (as you said), auto-fill if the key matches | |
| T-12 | "Local only" analysis without any ticket: needed? | Scope | Yes, with a free-text description | |

## A. Analysis behaviour & duplicate check

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| A-1 ⭐ | Popup **"Continue"**: open the old report, or re-run on top of the previous result with new data? | Core flow | Three buttons: *Open report*, *Continue* (new run building on previous), *Start new* | |
| A-2 | Should the duplicate check run at **Fetch details** (earlier) instead of at **Start analysis**? | UX | Show a small banner at fetch, popup at start | |
| A-3 | Should two different tickets with the **same attachment files** be detected as duplicates? | Duplicate logic | Show a hint, don't block | |
| A-4 | Analyse images/PDFs/videos (screenshots, test reports) as well as text logs? | Model choice, cost | Images and PDFs optional; video later | |
| A-5 | What log types/formats are common? (Android logcat, Linux syslog, DLT, CAN traces, Java/log4j, custom binary?) Can we get samples? | Parsers, skills | — | |
| A-6 | Binary logs (e.g. **DLT**, CAN `.blf/.asc`) need decoders. Are such files attached, and do decoders exist? | Tools needed | — | |
| A-7 | Can several users run analyses of the **same ticket at the same time**? | Concurrency | No: second user joins the running one | |
| A-8 | Max acceptable duration and cost per analysis? | Budgets | 15 min, configurable | |
| A-9 | Should the agent use other LUMINA analyses (similar past bugs) as knowledge? | Quality, privacy | Yes, within visible projects, later phase | |
| A-10 | Who may cancel a run: only the starter, or anyone? | Permissions | Starter + project admin | |
| A-11 | Output language: English only? | Prompts, report | English | |
| A-12 | Where should "what was supposed to happen" come from: ticket fields, requirements docs, specs in the graph, or AGENTS.md? | Report quality | Ticket + AGENTS.md + graph docs | |

## R. Reports & sharing

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| R-1 | Is the sample report's content and layout right? Anything missing or not needed? | Template | See sample | |
| R-2 | Company branding (logo, colours) for reports? | Template | LUMINA neutral style | |
| R-3 ⭐ | "Anyone can open the link": anyone **in the company after login**, or **without login** (e.g. suppliers/external partners)? | Security | Login required | |
| R-4 | Should share links expire? Can they be revoked? | Security | No expiry by default; revocable | |
| R-5 | Download formats: HTML only, or PDF too? Word? | Scope | HTML + PDF | |
| R-6 | Post a summary + link back to Jira/RTC: automatic, button, or never? | Integration | Button | |
| R-7 | Can users **edit** a report (correct the root cause), or only comment/verdict? | Collaboration model | Comment + verdict; edits create a "human-corrected" version later | |
| R-8 | Should a report show raw log excerpts if they may contain personal data? | Privacy | Yes, after redaction if enabled | |

## C. Collaboration

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| C-1 | What does "work upon it" include: comments, verdicts, follow-up questions, re-runs, editing, assigning tasks? | Scope | Comments, verdicts, follow-ups, re-runs | |
| C-2 | Should a confirmed root cause feed back into the project's knowledge (e.g. suggested AGENTS.md update for the admin)? | Learning loop | Later: suggestions for admins to approve | |
| C-3 | Is a dashboard of all analyses (filters, stats) needed at launch? | UI scope | Simple list + search at launch | |
| C-4 | Notifications: in-app, email, Teams/Slack? | Integrations | In-app + email | |

## AD. LUMINA Admin

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| AD-1 | Do you already have AGENTS.md files and skills for some projects? Can you share one? | Format, migration | — | |
| AD-2 | Should there be **global** agent files/skills for all projects plus project-specific ones? | Layering | Yes | |
| AD-3 ⭐ | "Tools if required": may admins **upload code** (Python tools), or only enable tools from a catalogue built by developers? Or MCP servers per project? | Security | Catalogue only; MCP servers per project later | |
| AD-4 | Is config versioning + rollback + test run needed in v1? | Scope | Versioning yes; test run in phase 8 | |
| AD-5 | Per-project model choice (e.g. cheaper model for small projects)? | Cost | Yes, from an approved list | |
| AD-6 | Should project admins see the full agent trace (tool calls) of runs for debugging? | Debugging, privacy | Yes, for their project | |

## M. Models, MCP & AI

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| M-1 ⭐ | Which **LLM provider/model** is approved for sending logs? (Anthropic API, AWS Bedrock, Azure, Google Vertex, on-prem model?) | Architecture, data policy | Claude via an approved enterprise endpoint | |
| M-2 | Should admin functions also be available over MCP? | Scope, security | No | |
| M-3 | MCP auth: OAuth with SSO, or personal access tokens? Which MCP clients will people use (Claude Desktop, Claude Code, VS Code Copilot, others)? | Auth design | OAuth; PAT as fallback | |
| M-4 | Is LangSmith (tracing/evaluation) allowed, or must all telemetry stay internal? | Tooling | Internal (OpenTelemetry) unless approved | |
| M-5 | Is there a token/cost budget per month? | Budgets | — | |

## D. Deployment & team

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| D-1 ⭐ | Where does LUMINA run: on-prem, AWS, Azure, GCP? Kubernetes available? | Infrastructure | Kubernetes | |
| D-2 | Which SSO (Azure AD/Entra, Okta, Keycloak, LDAP)? | Auth | — | |
| D-3 | Network: can servers reach Jira/RTC, the LLM endpoint, and are there proxies? | Connectivity | — | |
| D-4 | Preferred frontend framework / company UI library? | Frontend | React + TypeScript | |
| D-5 | Team size and skills (Python, frontend, DevOps)? Target date for pilot? | Roadmap | — | |
| D-6 | Is the repo name `LogAnalysisAgentHarness` final, or rename to `lumina`? Monorepo for backend + frontend + MCP? | Repo setup | Monorepo, rename to `lumina` | |

## S. Security & compliance

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| S-1 ⭐ | Do logs contain personal data (VIN, location, phone, names) or customer data? Any GDPR/TISAX/ISO constraints? | Data policy | — | |
| S-2 | Is redaction required before sending to the LLM? Which patterns? | Pipeline | Optional per project | |
| S-3 | Do you need audit logs of who viewed which report? | Audit | Yes | |
| S-4 | Encryption requirements (at rest, in transit, customer-managed keys)? | Infra | TLS + encryption at rest | |
| S-5 | Retention: how long to keep raw attachments, reports, graphs? | Storage, compliance | See [13](13-security-and-operations.md) | |

## NF. Non-functional

| ID | Question | Why it matters | Proposal | Answer |
|----|----------|----------------|----------|--------|
| NF-1 | Acceptable time for a typical analysis? | Model, parallelism | < 10 min | |
| NF-2 | How many analyses at the same time (peak)? | Worker sizing | 10 | |
| NF-3 | Max upload/attachment size per file and per analysis? | Limits | 2 GB per file, 5 GB per analysis | |
| NF-4 | Availability needs (24/7 or business hours)? | Ops | Business hours | |
