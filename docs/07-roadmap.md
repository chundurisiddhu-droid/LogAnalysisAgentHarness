# 07 – Roadmap

## Milestones

| # | Milestone | Scope | Done when |
|---|-----------|-------|-----------|
| M0 | Docs | This documentation agreed. | Open questions below answered. |
| M1 | Skeleton + local source | Project setup, config, CLI, `LocalSource`, extractor, indexer. | `loganalyst index --path X` prints an inventory. |
| M2 | Agent MVP | Deep Agent with log tools, main prompt, Markdown report. | Correct root cause on 3 sample incidents from local logs. |
| M3 | Jira | `JiraSource` (Cloud + Server/DC), ticket context, attachment download. | `--jira KEY` works end to end against a test project. |
| M4 | RTC | `RtcSource` with our server's auth flow. | `--rtc ID` works end to end. |
| M5 | Quality | Sub-agents, stack-trace extraction, timeline, JSON output, eval set + scoring. | Eval suite runs in CI with recorded fixtures. |
| M6 | Publishing & hardening | `--post`, redaction, budgets, tracing, retention. | Safe to use on real tickets. |
| Later | | Interactive follow-up mode, linked-issue logs, `.7z`, other sources (Splunk/ELK, S3), web UI. | |

## Open questions

1. **Jira flavour:** Cloud, Server/Data Center, or both? Which API version?
2. **RTC/EWM:** server version, context root, and auth method (form-based vs.
   Jazz Authorization Server / OIDC)? Is there a test server or account?
3. **Model:** which LLM provider and model are approved for sending log data?
   Any requirement for a self-hosted/enterprise endpoint?
4. **Data policy:** is redaction mandatory before logs reach the model?
5. **Log formats:** which applications/log formats matter most (Java/log4j,
   Python, syslog, JSON, vendor-specific)? Can we get anonymized samples for
   the eval set?
6. **Posting back:** should reports be posted as a comment automatically, on
   request, or never in v1?
7. **Deployment:** local CLI only, or also a CI job / service that runs when a
   ticket is labeled (e.g. `needs-log-analysis`)?
8. **Typical size:** usual and worst-case log volume per ticket?
