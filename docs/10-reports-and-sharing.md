# 10 – Reports & sharing

See the **[sample report](samples/sample-report.html)**: open it in a browser.

> **Analysis types (18 Dec 2026):** a report's sections come from the
> **template of its analysis type**: RCA, FTA or RCA + FTA. The table below is
> LUMINA's default RCA template. The FTA and combined layouts, including the
> fault tree diagram, are in [16](16-analysis-types.md#reports). Admins can
> replace any type's template ([16](16-analysis-types.md#report-templates)).
> Templates can be interactive (for example a fault-tree viewer), and engineers
> can review events and **send their feedback to the agent** from the report
> ([16](16-analysis-types.md#engineer-review-in-the-report)).

## Report sections

| # | Section | Content |
|---|---------|---------|
| 1 | Header | Project, ticket ID + link, title, status, analysed by, date, run #, **analysis type badge**, confidence badge |
| 2 | Summary | 2–4 sentences anyone can understand |
| 3 | **Expected behaviour** | What should have happened (from the ticket and requirements) |
| 4 | **Actual behaviour** | What happened, according to the logs |
| 5 | **Failure point** | Component, time, the exact log line(s), code location |
| 6 | **Root cause** | Explanation, confidence, reasoning; alternative causes |
| 7 | Timeline | Ordered events across components with evidence links |
| 8 | **Log lines involved** | Highlighted excerpts with file:line, grouped by finding |
| 9 | **Code involved** (Graphify) | Nodes, files, relations; small path diagram |
| 10 | Ruled out | Errors seen but unrelated, and why |
| 11 | Recommended next steps | Actions and the component/team that owns them |
| 12 | Gaps | Missing logs/data that would raise confidence |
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

Button "Post to Jira/RTC" adds a comment: summary, root cause, confidence and
the report link (Q R-6). Never automatic in the first release (proposal).
