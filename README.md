# LogAnalysisAgentHarness

An AI agent that investigates logs and explains what went wrong. Point it at a
**Jira issue**, an **RTC work item**, or a **local folder of logs**, and it
fetches the attached logs, triages them, finds the errors that matter, and
writes a root-cause report.

Built in **Python** on **[Deep Agents](https://github.com/langchain-ai/deepagents)**
(LangChain / LangGraph), which provides planning, a virtual filesystem, and
sub-agents out of the box.

> **Status:** Design phase. No code yet: this repository currently contains
> documentation only. See the [roadmap](docs/07-roadmap.md).

## Example (target experience)

```bash
# Analyze the logs attached to a Jira ticket
loganalyst analyze --jira PROJ-1234

# Analyze the logs attached to an RTC work item
loganalyst analyze --rtc 98765

# Analyze a local directory or archive
loganalyst analyze --path ./incident-logs/ --question "Why did the nightly job fail?"
```

Output: a Markdown report with a summary, timeline, key errors (with file and
line citations), probable root cause, confidence, and suggested next steps.
Optionally posted back to the ticket as a comment.

## Documentation

| Doc | What it covers |
|-----|----------------|
| [01 – Overview](docs/01-overview.md) | Problem, goals, non-goals, users, use cases |
| [02 – Requirements](docs/02-requirements.md) | Functional and non-functional requirements |
| [03 – Architecture](docs/03-architecture.md) | Components, data flow, project layout |
| [04 – Log sources](docs/04-log-sources.md) | Jira, RTC and local connectors |
| [05 – Agent design](docs/05-agent-design.md) | Deep Agent setup, tools, sub-agents, prompts, report format |
| [06 – Security & operations](docs/06-security-and-operations.md) | Credentials, data handling, config, observability |
| [07 – Roadmap](docs/07-roadmap.md) | Milestones and open questions |
| [Deep Agents features](docs/deep-agents-features.md) | Research: everything `deepagents` 0.7.53 can do, and what we should use |
