# 02 – Requirements

Priority: **M** = must (v1), **S** = should, **C** = could (later).

## Functional

### Input and ingestion

| ID | Requirement | Pri |
|----|-------------|-----|
| F-1 | Accept a Jira issue key and download its log attachments. | M |
| F-2 | Accept an RTC work item ID and download its log attachments. | M |
| F-3 | Accept a local file, directory, or archive path. | M |
| F-4 | Extract `.zip`, `.tar`, `.tar.gz`, `.tgz`, `.gz` recursively (nested archives included), with size and depth limits. | M |
| F-5 | Pull ticket summary, description and comments as context for the agent. | M |
| F-6 | Filter attachments by name pattern / extension (default: likely log files only; skip images, binaries). | S |
| F-7 | Accept a free-text `--question` to steer the analysis. | M |

### Analysis

| ID | Requirement | Pri |
|----|-------------|-----|
| F-10 | Inventory the log set: files, sizes, detected format, time range. | M |
| F-11 | Search logs by regex/keyword with context lines. | M |
| F-12 | Read a file by line range (never whole multi-MB files into context). | M |
| F-13 | Detect and parse timestamps in common formats; slice by time window. | M |
| F-14 | Summarize error/warning counts and group repeated messages into signatures (numbers, IDs and hex masked). | M |
| F-15 | Extract stack traces (Java, Python, .NET, JS) as single units. | S |
| F-16 | Build a cross-file timeline around the failure. | S |
| F-17 | Parse JSON-lines logs into fields. | S |

### Output

| ID | Requirement | Pri |
|----|-------------|-----|
| F-20 | Produce a Markdown report (see [agent design](05-agent-design.md#report-format)). | M |
| F-21 | Produce a machine-readable JSON version of the same report. | S |
| F-22 | Every finding cites `file:line` (or line range). | M |
| F-23 | Post the report as a comment on the source Jira issue / RTC work item, only with an explicit `--post` flag. | S |
| F-24 | Interactive follow-up Q&A over the same log set. | C |

## Non-functional

| ID | Requirement |
|----|-------------|
| N-1 | **Scale:** handle a log set of at least 500 MB / 200 files without exceeding model context; the model only ever sees excerpts. |
| N-2 | **Latency:** a typical ticket (< 50 MB of logs) is analyzed in under 5 minutes. |
| N-3 | **Cost:** a configurable token/cost budget per run; the agent stops and reports partial results when it is hit. |
| N-4 | **Grounding:** no claim without evidence; the report states confidence and what is unknown. |
| N-5 | **Read-only by default:** no writes to Jira/RTC unless `--post` is given. |
| N-6 | **Security:** credentials only from environment variables or a secrets file, never logged; optional redaction of secrets/PII before log text reaches the model. See [security](06-security-and-operations.md). |
| N-7 | **Model-agnostic:** the LLM is configurable (any LangChain chat model); default documented in config. |
| N-8 | **Testability:** connectors and tools are testable offline with recorded fixtures; the agent has a small evaluation set of known incidents. |
| N-9 | **Observability:** each run records the agent's plan, tool calls and token usage (LangSmith optional). |
