# 01 – Overview

## Problem

When something fails, the evidence usually lives in logs attached to a defect
ticket (Jira or IBM RTC / EWM) or sitting in a local folder. Engineers spend a
lot of time downloading attachments, unzipping archives, grepping through
thousands of lines, lining up timestamps across components, and separating
the real failure from routine noise.

## Vision

A command-line agent that does that first pass of triage automatically. Given a
ticket ID or a path, it gathers the logs, investigates them the way an
experienced engineer would, and produces a concise, evidence-backed report.

## Goals

1. **Ingest** logs from Jira issues, RTC work items, and the local filesystem,
   including compressed archives (`.zip`, `.tar.gz`, `.gz`).
2. **Investigate** large logs without loading them whole into the model's
   context: search, filter, slice by time window, and aggregate.
3. **Explain** the failure: timeline, key errors, probable root cause, and
   confidence, with every claim citing the file and line it came from.
4. **Use ticket context** (summary, description, comments) to focus the
   investigation on what the reporter actually saw.
5. **Deliver** the result as a Markdown/JSON report, and optionally as a
   comment on the originating ticket.

## Non-goals (for v1)

- Live log streaming or real-time monitoring/alerting.
- Replacing a log platform (Splunk, ELK, Datadog). We read logs; we do not
  index or store them long-term.
- Automatically fixing code or changing ticket status/assignment.
- A web UI. CLI first; a UI may come later.

## Users

| User | Need |
|------|------|
| Developer triaging a defect | "Why did this fail?" without reading 50 MB of logs |
| QA / test engineer | Quickly attach a root-cause summary to a bug they filed |
| Support / L2 engineer | Decide which team owns an issue, and what to ask the customer for |

## Key use cases

1. **Ticket triage**: `--jira PROJ-1234` → fetch attachments + ticket text →
   report → (optional) post as a comment.
2. **RTC defect triage**: same flow for an RTC work item ID.
3. **Local investigation**: `--path ./logs --question "..."` for logs that
   never went into a tracker.
4. **Follow-up questions**: interactive mode where the user asks further
   questions against the same, already-loaded log set.

## Glossary

| Term | Meaning |
|------|---------|
| **Deep Agents** | LangChain's `deepagents` Python library: an agent harness on LangGraph with a planning tool, a virtual filesystem, and sub-agents. |
| **RTC / EWM** | IBM Rational Team Concert, now IBM Engineering Workflow Management. Work items are its tickets. |
| **Log set** | All log files collected for one analysis run. |
| **Workspace** | The per-run directory where logs are downloaded, extracted and read by the agent. |
| **Finding** | One evidence-backed observation (e.g. an exception) with citations. |
