# 09 – Analysis engine

Built on **Deep Agents** (`deepagents`, pinned to a 0.7.x version). Feature
research: [deep-agents-features.md](deep-agents-features.md).

## How a run builds its agent

```python
config  = load_agent_config(run.config_version_id)   # AGENTS.md, skills, tools, model, budgets
graph   = GraphIndex(run.graph_version_id)            # may be None

agent = create_deep_agent(
    model=config.model,                                # always explicit
    system_prompt=GLOBAL_LUMINA_PROMPT,                # evidence rules, report rules, safety
    memory=["/config/AGENTS.global.md", "/config/AGENTS.md"],
    skills=["/skills/global/", "/skills/project/"],
    tools=core_log_tools(ws) + graph_tools(graph) + catalogue_tools(config.tools),
    subagents=[LOG_INVESTIGATOR, CODE_CORRELATOR, TIMELINE_BUILDER],
    middleware=[TodoListMiddleware(), RubricMiddleware(model=config.grader_model), budget_guard(config)],
    backend=CompositeBackend(
        default=FilesystemBackend(root_dir=ws.root, virtual_mode=True),
        routes={"/config/": config_backend, "/skills/": skills_backend},
    ),
    permissions=[
        FilesystemPermission(operations=["write"], paths=["/inputs/**", "/config/**", "/skills/**"], mode="deny"),
    ],
    response_format=AnalysisResult,
    checkpointer=postgres_checkpointer,                # resume + follow-up questions
)
```

(Sketch only. Exact API is checked against the pinned version when coding.)

## Run workspace

```
/inputs/ticket.md          summary, description, (comments if included), metadata
/inputs/attachments/…      selected attachments (read-only)
/inputs/local/…            local uploads (read-only)
/inputs/extracted/…        unpacked archives (read-only)
/inputs/log_index.json     inventory: files, formats, time ranges, error groups
/previous/report.json      previous run's result, when "Continue" was chosen
/notes/…                   agent scratch space
```

## Tools

| Group | Tools |
|-------|-------|
| Built-in (Deep Agents) | `ls`, `read_file` (paged), `glob`, `grep` (literal), `write_file`/`edit_file` (notes only), `write_todos`, `task` |
| Core log tools (LUMINA) | `log_inventory`, `log_search` (regex, time window, context), `log_slice` (merge files by time), `error_groups` (normalised signatures + counts), `stacktraces`, `log_lines` (exact lines for citations) |
| Graph tools | see [08](08-graphify.md#agent-graph-tools) |
| Catalogue tools | per project (e.g. `ticket_history`, parsers) |
| Disabled | `execute` (no shell), `delete`, any network access |

All tools return small, capped outputs. Large results are offloaded to files
automatically by Deep Agents.

## Sub-agents

| Name | Job | Returns (structured) |
|------|-----|----------------------|
| `log-investigator` | Deep-dive into one file/component | Findings with `file:line` evidence |
| `code-correlator` | Map log anchors to graph nodes, explore paths | Code nodes involved, paths, confidence |
| `timeline-builder` | Merge events across files around the failure | Ordered events with evidence |

## Investigation method (global prompt)

1. Restate the problem: **expected behaviour** vs. **actual behaviour**, from the ticket.
2. Inventory logs, find the failure time window.
3. Plan with `write_todos`.
4. Find the **first** significant anomaly before the symptom, not just the loudest error.
5. Separate noise (errors also present in healthy periods) from signal.
6. Correlate with code via the graph. Follow causality across components.
7. Try to disprove the hypothesis. Note alternatives.
8. Produce `AnalysisResult`. Every claim needs evidence (log line or graph node).

## Result schema (`AnalysisResult`, summary)

| Field | Content |
|-------|---------|
| `summary` | 2–4 sentences |
| `expected_behavior` / `actual_behavior` | From ticket + logs |
| `failure_point` | Where and when it failed: component, time, log line(s), code node |
| `root_cause` | Statement + `confidence` (high/medium/low) + reasoning |
| `timeline[]` | time, component, event, evidence refs |
| `findings[]` | id, title, detail, severity, evidence refs |
| `log_evidence[]` | file, line range, excerpt, why it matters |
| `code_involved[]` | graph node id, label, source_file:location, role |
| `ruled_out[]` | what and why |
| `next_steps[]` | recommended actions, owner component |
| `gaps[]` | missing data that would raise confidence |

## Quality gate

`RubricMiddleware` grader checks before the run can finish:
- every finding cites at least one existing log line or graph node
- cited log lines exist and contain the quoted text (also checked in code after the run)
- expected vs. actual and failure point are filled in
- confidence is justified

If the check fails, the agent gets the feedback and revises (max N times).
Then the result is marked "low confidence".

## Continue vs. new (duplicate popup choices)

- **Continue**: new run with `parent_run_id`. The workspace starts with
  `/previous/report.json` and the delta (new attachments/comments). The prompt
  says "verify and extend the previous analysis".
- **New**: clean workspace, no previous result.

## Follow-up questions

Use the run's checkpointed thread plus workspace. The answer is stored as a
`FollowUp`. If it changes the conclusion, the user can turn it into a new run.

## Budgets & safety

Max tokens, max duration and max cost per run (project settings). Partial
results are reported when a budget is hit. Ticket and log text is treated as
**untrusted data**: the agent has no network access, no shell, and cannot post
to trackers. Posting is a separate user action.

## Evaluation

Per project, a set of solved bugs with known root causes ("golden set").
Running the set gives a score per config version and model. This is required
before publishing big config changes (FR-66, NFR-9).
