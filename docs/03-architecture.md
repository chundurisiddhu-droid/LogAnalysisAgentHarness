# 03 – Architecture

## High-level view

```
 ┌─────────────┐   ┌───────────────────────────────┐
 │  CLI         │──▶│ Ingestion                     │
 │ (typer)      │   │  ├─ JiraSource                │
 └─────────────┘   │  ├─ RtcSource                 │
        │          │  └─ LocalSource               │
        │          │  → downloads + extracts into  │
        │          │    a per-run Workspace        │
        │          └──────────────┬────────────────┘
        │                         ▼
        │          ┌───────────────────────────────┐
        │          │ Indexer (no LLM)              │
        │          │  inventory, format detection, │
        │          │  time ranges, error counts    │
        │          └──────────────┬────────────────┘
        ▼                         ▼
 ┌───────────────────────────────────────────────────┐
 │ Deep Agent (deepagents.create_deep_agent)          │
 │  ├─ planning (write_todos)                         │
 │  ├─ filesystem tools, rooted at the Workspace      │
 │  ├─ custom log tools (search, slice, signatures…)  │
 │  └─ sub-agents: log-investigator, timeline-builder │
 └──────────────────────────┬────────────────────────┘
                            ▼
 ┌───────────────────────────────────────────────────┐
 │ Reporter: report.md + report.json                  │
 │ (optional) Publisher: comment back to Jira / RTC   │
 └───────────────────────────────────────────────────┘
```

## Components

| Component | Responsibility | LLM? |
|-----------|----------------|------|
| **CLI** | Parse arguments, load config, start a run, print/save the report. | No |
| **Sources** (`JiraSource`, `RtcSource`, `LocalSource`) | Common `LogSource` interface: fetch ticket context and log files into the workspace. Details in [04](04-log-sources.md). | No |
| **Workspace** | Per-run directory (`runs/<run-id>/`) holding `raw/`, `extracted/`, `context/ticket.md`, `index.json`, and the agent's scratch notes. | No |
| **Extractor** | Safe recursive archive extraction with limits (zip-slip protection, max size, max depth). | No |
| **Indexer** | Deterministic pre-pass: file inventory, format and timestamp detection, per-file time range, error/warning counts, top message signatures. Gives the agent a cheap map before it reads anything. | No |
| **Agent** | Deep Agent that plans and investigates, using tools that return small excerpts. Details in [05](05-agent-design.md). | Yes |
| **Reporter** | Validates the agent's structured result and renders Markdown + JSON. | No |
| **Publisher** | Posts the report back to the ticket when `--post` is set. | No |

Keeping ingestion, indexing and reporting deterministic (no LLM) makes them
cheap, fast and unit-testable; the LLM is used only for reasoning.

## Run lifecycle

1. CLI resolves the source (`--jira`, `--rtc` or `--path`) and creates a run ID.
2. Source fetches ticket context → `context/ticket.md`; downloads attachments → `raw/`.
3. Extractor unpacks archives → `extracted/`.
4. Indexer writes `index.json` (inventory + stats).
5. Agent is invoked with: the user question (or a default one), the ticket
   context, and the index summary. It works only inside the workspace.
6. Agent returns a structured `AnalysisResult`; the Reporter writes
   `report.md` / `report.json`.
7. Optional: Publisher posts to the ticket.

## Proposed project layout

```
loganalyst/
  cli.py                 # typer entry point
  config.py              # pydantic-settings config
  sources/
    base.py              # LogSource protocol, TicketContext, Attachment
    jira.py
    rtc.py
    local.py
  ingest/
    extract.py           # safe archive extraction
    index.py             # inventory, format/timestamp detection, signatures
  tools/
    log_tools.py         # custom agent tools (search, slice, signatures, ...)
  agent/
    build.py             # create_deep_agent(...) wiring
    prompts.py
    subagents.py
    schema.py            # AnalysisResult pydantic model
  report/
    render.py            # Markdown / JSON
    publish.py           # post back to Jira / RTC
tests/
  fixtures/              # sample logs, recorded Jira/RTC responses
  eval/                  # known incidents + expected root causes
docs/
pyproject.toml
```

## Technology choices

| Concern | Choice | Notes |
|---------|--------|-------|
| Language | Python 3.11+ | |
| Agent harness | `deepagents` (LangChain) | Planning, filesystem, sub-agents built in. |
| LLM | Any LangChain chat model, set in config | Defaults to a Claude model; see [06](06-security-and-operations.md#configuration). |
| HTTP | `httpx` | Jira and RTC REST calls. |
| CLI | `typer` | |
| Config | `pydantic-settings` | Env vars + `.env` / TOML file. |
| Validation | `pydantic` | Structured agent output. |
| Tests | `pytest`, `respx` (HTTP mocking) | |
| Tracing | LangSmith (optional) | |
