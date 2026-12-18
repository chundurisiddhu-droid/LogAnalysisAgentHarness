# 02 – User workflows & screens

Wireframes are low-fidelity sketches to agree on flow and content, not visual design.

## W1. Run a new analysis (main flow)

```
Select project ─▶ Enter bug ID ─▶ Fetch details ─▶ Review ticket
      ─▶ Select attachments (+ add local files, include comments?)
      ─▶ Start analysis ─▶ Duplicate check popup (if analysed before)
      ─▶ Analysis running (live progress) ─▶ Report ready ─▶ Share
```

### Step 1–3: Project, bug ID, fetch

```
┌──────────────────────────────────────────────────────────────────────┐
│ LUMINA                                   [Search reports…]   👤 Siddhu │
├──────────────────────────────────────────────────────────────────────┤
│ New analysis                                                         │
│                                                                      │
│ Project      [ Suzuki                         ▼ ]                    │
│ Source       (•) Jira   ( ) RTC   ( ) Local only                     │
│ Bug ID       [ SUZ-4821              ]   [ Fetch details ]           │
└──────────────────────────────────────────────────────────────────────┘
```

- The project decides which tracker connection, agent config and graph are used.
- The source may be fixed per project (see question T-1).
- "Local only" skips fetching and goes straight to uploads with a free-text description.
- Errors are shown clearly: ticket not found, no permission, tracker unreachable.

### Step 4–5: Review ticket, choose inputs

```
┌──────────────────────────────────────────────────────────────────────┐
│ SUZ-4821 · Telematics upload stops after ignition cycle   [Open ↗]   │
│ Status: Open · Priority: High · Component: TCU-Uplink · Reporter: …  │
├──────────────────────────────────────────────────────────────────────┤
│ Description                                               [expand]   │
│ After an ignition off/on cycle the TCU no longer uploads trip data…  │
│                                                                      │
│ Attachments (5)                              Select: [All] [Logs only]│
│ [x] tcu_main_2026-12-10.log          12.4 MB   log                    │
│ [x] uplink_debug.zip                 48.0 MB   archive (8 files)      │
│ [ ] screenshot_dashboard.png          0.6 MB   image                  │
│ [x] can_trace.txt                     3.1 MB   text                   │
│ [ ] test_report.pdf                   0.2 MB   pdf                    │
│                                                                      │
│ Comments (7)   [x] Include comments in analysis   [preview]           │
│                                                                      │
│ Add local files  [ Drag & drop or browse… ]                           │
│   + adb_logcat_local.txt  2.2 MB  [remove]                            │
│                                                                      │
│ Question for the agent (optional)                                     │
│ [ Why does upload not resume after the ignition cycle?          ]    │
│                                                                      │
│ Analysis type                                                        │
│ (•) Root cause analysis (RCA)   Why did it fail?                     │
│ ( ) Fault tree analysis (FTA)   All possible causes, each checked    │
│ ( ) RCA + FTA                   Both, linked to each other           │
│                                                                      │
│                                            [ Start analysis ]         │
└──────────────────────────────────────────────────────────────────────┘
```

- Likely log files are pre-selected. Images and PDFs can be analysed too (the model can read them) but are off by default (question A-4).
- Archives show their file count. Users choose the whole archive (question T-6).
- Size limits are shown before starting (question NF-3).
- Each selected log can be marked **failure log** (default) or **good-run
  reference log** (a healthy run of the same scenario). With a reference log,
  the agent compares the two runs to find where the failure diverges.
- **Analysis type** decides which agent runs and which report template it
  fills: RCA, FTA or RCA + FTA. The project's default is preselected, and only
  the types the project has enabled are shown. See [16](16-analysis-types.md).

### Step 6: Duplicate check popup

Shown when LUMINA already has analyses for the same **project + ticket**.

```
┌──────────────── This bug has already been analysed ────────────────┐
│ SUZ-4821 has 2 previous analyses:                                   │
│                                                                     │
│  ● 12 Dec 2026 · RCA · by A. Rao · ✅ Completed · High              │
│    Root cause: session token not refreshed after CAN wake-up        │
│    Verdict: 👍 Confirmed by 2 people          [Open report]          │
│  ○  9 Dec 2026 · FTA · by K. Lee · ❌ Failed (tracker timeout)       │
│                                                                     │
│ Since the last analysis: 1 new attachment, 3 new comments            │
│                                                                     │
│ [ Open latest report ]  [ Continue latest analysis ]  [ Start new ] │
└─────────────────────────────────────────────────────────────────────┘
```

| Choice | What happens (proposal; see question A-1) |
|--------|---------------------------------------------|
| **Open latest report** | Go to the existing report. No agent run. |
| **Continue latest analysis** | New *run* inside the same analysis: the agent starts from the previous findings plus the new/changed inputs. Keeps history together. |
| **Start new** | New, independent analysis from scratch. The old one stays visible. |

If an analysis for the same ticket is **running right now**, the popup says so
and offers to watch it instead of starting a second one.

Each previous analysis shows its **analysis type** (RCA, FTA, RCA + FTA), so
the user can see whether, say, an FTA already exists. Inside a session the user
can add the other type for the next turn ([16](16-analysis-types.md#choosing-the-type)).

### Step 7: Analysis running

```
┌──────────────────────────────────────────────────────────────────────┐
│ Analysing SUZ-4821                          ⏱ 03:12   [Cancel]       │
├──────────────────────────────────────────────────────────────────────┤
│ ✔ Fetched ticket and 3 attachments (63.7 MB)                          │
│ ✔ Extracted uplink_debug.zip (8 files)                                │
│ ✔ Indexed logs: 14 files · 2.1 M lines · 10 Dec 08:02 – 11:47         │
│ ▶ Investigating                                                       │
│    ✔ Found 412 errors in 23 groups                                    │
│    ▶ Correlating "TokenExpiredException" with code graph…             │
│    ○ Building timeline                                                │
│ ○ Writing report                                                      │
└──────────────────────────────────────────────────────────────────────┘
```

- Progress is streamed live (the agent's plan and current step).
- Users can leave the page. They get a notification when the run finishes (question C-4).
- Other users who open the ticket see "analysis in progress".

### Step 8: Report

The HTML report opens in LUMINA (see [10](10-reports-and-sharing.md) and the
[sample](samples/sample-report.html)). Actions: **Share link**, **Download**,
**Comment**, **Verdict (👍 / 👎)**, **Ask a follow-up**, **Re-run**, **Post
summary to ticket** (question R-6).

## W2. Find and reuse existing work

- **Home / dashboard:** recent analyses across all projects (or the user's projects), filters for project, status, date, person, verdict, **analysis type**.
- **Search:** by ticket ID, words in the summary or root cause, error message, component.
- **Similar bugs (later):** "3 other analysed bugs mention `TokenExpiredException` in TCU-Uplink."

## W3. Build on someone else's analysis

1. Open a shared report.
2. Comment on the whole report or on a specific finding or log line.
3. Mark a verdict: *Confirmed*, *Partially right*, *Wrong* (+ reason).
4. Ask a follow-up ("Does the same happen on firmware 3.2?"). The agent answers using the same workspace and the answer is added to the analysis.
5. Re-run with extra attachments, which creates a new run in the same analysis.

## W4. Use LUMINA from an AI assistant (MCP)

```
User (in Claude/IDE): "Analyse SUZ-4821 in LUMINA, only the uplink logs."
Assistant → lumina.fetch_ticket(project="suzuki", ticket_id="SUZ-4821")
Assistant → lumina.find_analyses(...)  → already analysed 12 Dec → asks user
Assistant → lumina.start_analysis(..., analysis_type="rca_fta", attachments=[...]) → run_id
Assistant → lumina.get_run_status(run_id) … → completed
Assistant → lumina.get_report(run_id, format="summary") → shows summary + share link
```

The duplicate check becomes a question the assistant asks the user. Details are in [11](11-mcp-server.md).

## W5. Admin: create a project

LUMINA Admin → **Projects** → **New project** → name, key, description, tracker
(Jira/RTC + connection), project admins → **Agent config** (upload or edit
`AGENTS.md`, add skills, enable tools) → **Graphify** (upload first graph) →
**Test** (run the agent on a known bug) → **Activate**.

## W6. Admin: update a project's Graphify graph

```
┌──────────────────────────────────────────────────────────────────────┐
│ LUMINA Admin › Suzuki › Graphify                                      │
├──────────────────────────────────────────────────────────────────────┤
│ Active graph: v7 · uploaded 02 Dec 2026 by P. Shah                    │
│   Source commit: a1b2c3d · 18,422 nodes · 51,903 edges · indexed ✔    │
│   Log statements: 6,310 (Java 4,902 · Kotlin 1,121 · C++ 287) ✔       │
│                                                                      │
│ [ Upload new graph (.zip) ]                                           │
│                                                                      │
│ Version history                                                       │
│  v8  17 Dec  ⏳ Indexing… 64%                                          │
│  v7  02 Dec  ● Active                                    [Download]   │
│  v6  15 Nov  ○ Archived    [Activate] [Compare with active]           │
└──────────────────────────────────────────────────────────────────────┘
```

After indexing, the admin sees a **change summary** compared with the active
version (+1,204 nodes, −310, ~95 changed; changed files list). Then they click
**Activate**. New analyses use the new version. Old reports keep the version
they were made with. See [08](08-graphify.md).
