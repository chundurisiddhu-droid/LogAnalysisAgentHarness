# 10 – Reports & sharing

See the **[sample report](samples/sample-report.html)**: open it in a browser.

> **Analysis types (18 Dec 2026):** a report's sections come from the
> **template of its analysis type**: RCA, or RCA + FTA. The table below is
> LUMINA's default RCA template. The RCA + FTA layout, including the
> fault tree diagram, is in [16](16-analysis-types.md#reports). Admins can
> replace any type's template ([16](16-analysis-types.md#report-templates)).
> Templates can be interactive (for example a fault-tree viewer), and engineers
> can review events and **send their feedback to the agent** from the report
> ([16](16-analysis-types.md#engineer-review-in-the-report)).

> **As built in phase 4 (20 Dec 2026):** the RCA template is in code, version
> `lumina-rca` 1 (admin HTML templates come later; the RCA + FTA template
> `lumina-rca-fta` 1 came in phase 7, with the fault tree as an inline SVG, its events,
> cut sets and open points, and a download in the team's fault-tree format). Reports are HTML only. The share link is the report page in LUMINA,
> `/investigations/<id>/report/<n>`, not a `/r/<token>` address: there is no login
> yet (F-33), so anyone who can open LUMINA can open it, and it never expires.
> Views and downloads are recorded with the typed name. Details in
> [14](14-roadmap.md#phase-4-in-detail).

> **Phase 5 (21 Dec 2026):** `lumina-rca` version 2 adds the optional section
> **Code involved**: each cited function or log statement (`graph:<node id>`,
> `graph:<node id>:L<line>`) with its role and why it matters, and a call path
> whose every step must be an edge in the graph (inferred edges are marked). The
> cited nodes are copied into the report, the appendix names the graph version,
> and the report page says so when that version was deleted later.

## Evidence labels, not confidence

**Decision (Siddhu, 18 Dec 2026):** reports never show a confidence score: no
percentage and no high / medium / low. A score biases the reader. Instead, the
root cause and every finding carry an **evidence label** that says what the
evidence shows, not how sure the agent feels:

| Label | When (checked by `submit_report`) |
|-------|-----------------------------------|
| **Confirmed** | Direct proof is cited: a log line that shows it happening, a good-run log diff at the failure fence, code that decides it, or an engineer's review |
| **Hypothesis** | It fits the evidence but isn't proven. The report says what would confirm it or rule it out |
| **Ruled out** | Cited evidence that it didn't happen: an explicit success line, a matching good-run milestone, code proof, or an engineer's review. **A missing log line never rules anything out** |

Each root cause also lists **evidence for**, **evidence against** and **how to
confirm** it (for example a bench test, or a log to collect). In the fault tree
of an RCA + FTA report, events use the same labels, plus *no data* for events
the logs can't show ([16](16-analysis-types.md#fta-in-detail)). Engineers can
change a label in the report review, and "Send to agent" starts the next turn
with that feedback. Nothing anywhere in LUMINA shows a confidence score: not
the report, the "already analysed" banner, the dashboard or MCP results.

## Report sections

| # | Section | Content |
|---|---------|---------|
| 1 | Header | Project, ticket ID + link, title, status, analysed by, date, run #, **analysis type badge**, root-cause status badge (Confirmed / Hypothesis) |
| 2 | Summary | 2–4 sentences anyone can understand |
| 3 | **Expected behaviour** | What should have happened (from the ticket and requirements) |
| 4 | **Actual behaviour** | What happened, according to the logs |
| 5 | **Failure point** | Component, time, the exact log line(s), code location |
| 6 | **Root cause** | Explanation and its **status** (Confirmed / Hypothesis), evidence for, evidence against, how to confirm; other hypotheses and those ruled out |
| 7 | Timeline | Ordered events across components with evidence links |
| 8 | **Log lines involved** | Highlighted excerpts with file:line, grouped by finding |
| 9 | **Code involved** (Graphify) | Nodes, files, relations; small path diagram |
| 10 | Ruled out | Errors seen but unrelated, and why |
| 11 | Recommended next steps | Actions and the component/team that owns them |
| 12 | Gaps | Missing logs or data that would confirm or rule out a hypothesis |
| 13 | Appendix | Inputs analysed (files, sizes, hashes), agent config version, analysis type and template version, graph version, model, duration, cost |
| — | Collaboration (in app only) | Comments, verdicts, follow-ups |

## Format

- **Single self-contained HTML file**: CSS and images inline, no external
  requests, works offline and as an email attachment. Rendered from a template
  using the `AnalysisResult` JSON (AD-6). All text is escaped, so log content
  can't inject HTML or script.
- **Download options**: HTML (M), PDF (S, print of the same HTML), JSON (S).
- **Long evidence** is collapsed by default (details/summary), with search on the page.

## Share links

- Every report has a stable link: `https://lumina.<company>/r/<token>`.
- Also an analysis-level link that always shows the **latest** run's report: `/a/<analysis-id>`.
- **Access rule** (Q R-3, proposal): link works for **any signed-in
  employee**. Optional per-link setting "public within network, no login" only
  if you approve it.
- Links can be revoked and can have an expiry (Q R-4).
- Opening a link is logged (who, when).

## Posting back to the ticket

Button "Post to Jira/RTC" adds a comment: summary, root cause, its status and
the report link (Q R-6). Never automatic in the first release (proposal).
