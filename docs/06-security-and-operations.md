# 06 – Security & operations

## Credentials

- Read from environment variables or a local `.env` file (git-ignored).
  Never from CLI arguments (they end up in shell history).
- Required: model API key (e.g. `ANTHROPIC_API_KEY`), and the Jira/RTC
  variables from [04](04-log-sources.md) for the sources you use.
- Use least-privilege accounts: read access to issues/work items is enough
  unless `--post` is used.
- Credentials and auth headers are redacted from the tool's own debug logs.

## Data handling

- Logs can contain secrets, tokens, customer data and PII, and they are sent
  to the configured LLM provider. Before production use, confirm this is
  allowed by your organization's data policy.
- Optional **redaction pass** (`--redact`) before the agent runs: masks
  emails, IP addresses, bearer tokens/API keys, and configurable regexes.
- Workspaces (`runs/`) are local and git-ignored; a `--cleanup` flag (or a
  retention setting) deletes them after the run.
- Option to use a self-hosted or enterprise model endpoint via config.

## Prompt-injection

Ticket text and log lines are untrusted. Mitigations: the agent has no
network or write access outside its scratch area, cannot post to tickets
itself (posting is a separate deterministic step gated by `--post`), and the
system prompt marks all log/ticket content as data.

## Configuration

Precedence: CLI flags > environment variables > `loganalyst.toml` > defaults.

```toml
[model]
name = "anthropic:claude-sonnet-5-5"   # any LangChain-supported model string
max_tokens_per_run = 400_000
max_steps = 60

[ingest]
max_download_mb = 1024
max_extracted_mb = 2048
include_globs = ["*.log", "*.txt", "*.out", "*.err", "*.json", "*.zip", "*.gz", "*.tgz", "*.tar"]

[jira]
base_url = "https://yourcompany.atlassian.net"
api_version = 3

[rtc]
base_url = "https://rtc.example.com:9443"
ccm_context = "ccm"
ca_bundle = ""          # path to a custom CA, instead of disabling TLS checks
```

## Observability

- Each run writes `runs/<run-id>/trace.jsonl`: plan updates, tool calls
  (args + output size), token usage and cost estimate, duration.
- Optional LangSmith tracing via the standard `LANGSMITH_*` environment variables.
- Exit codes: `0` report produced, `2` partial report (budget hit),
  `1` failure (with a clear message: auth failed, ticket not found, no logs found…).
