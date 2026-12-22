# Deep Agents: feature reference (researched 17 Dec 2026)

This is a review of everything the **Deep Agents** Python library (`deepagents`)
can do as of its latest release, written so we can decide which features the
Log Analysis Agent should use.

| | |
|---|---|
| **Package** | `deepagents` on PyPI (MIT licence) |
| **Latest version** | **0.7.53**, released 14 Dec 2026 (0.7.50–0.7.53 all shipped on 14 Dec) |
| **Python** | 3.11 – 3.x (`>=3.11,<4.0`) |
| **Built on** | LangChain `create_agent` (`langchain>=1.6`) → LangGraph (`langgraph>=1.3.3`) |
| **Core deps** | `langchain-core`, `langchain-anthropic`, `langchain-google-genai`, `langgraph`, `langsmith`, `wcmatch` |
| **Optional extras** | `deepagents[aws]` (Bedrock prompt caching), `deepagents[quickjs]` (code interpreter), `deepagents[video]` (video frame extraction) |
| **JS/TS version** | Separate project: `deepagentsjs` |
| **Status** | Pre-1.0 and fast-moving: 50+ patch releases since 0.7.0 (29 Jul 2026). **Pin the exact version.** |

**How this was checked:** the 0.7.53 source distribution was downloaded from
PyPI and read directly (public API, `create_deep_agent` signature and
docstrings, every middleware and backend module), together with the official
`CHANGELOG.md` and LangChain's docs, blog and release posts. Sources are listed
at the end. Items marked **beta** or **experimental** are labelled that way in
the library itself.

---

## 1. What Deep Agents is

An "agent harness": a ready-made agent loop with tools and behaviours for
long, multi-step tasks. LangChain says it was inspired by Claude Code. The
three layers relate like this:

| Layer | What it gives you |
|-------|-------------------|
| **LangGraph** | Graph runtime: state, streaming, checkpointing, persistence |
| **LangChain `create_agent`** | A minimal agent loop plus a middleware system |
| **Deep Agents `create_deep_agent`** | `create_agent` with a filesystem, sub-agents, context management, skills, memory, permissions and model profiles already set up |

A Deep Agent is a normal LangGraph `CompiledStateGraph`. You can `invoke`,
`stream`, checkpoint it, deploy it, or use it as a node or sub-agent inside
another graph.

```python
from deepagents import create_deep_agent

agent = create_deep_agent(
    model="anthropic:claude-sonnet-4-6",   # any "provider:model" string or a BaseChatModel
    tools=[my_tool],
    system_prompt="You are a log analyst.",
)
result = agent.invoke({"messages": [{"role": "user", "content": "Why did the job fail?"}]})
```

---

## 2. `create_deep_agent` at a glance (0.7.53)

| Parameter | What it does |
|-----------|--------------|
| `model` | `"provider:model"` string or a `BaseChatModel`. **Pass it explicitly.** `model=None` (default Claude Sonnet 4.6) is deprecated and goes away in 1.0. |
| `tools` | Your own tools (functions, `BaseTool`s, or dicts). Added on top of the built-ins. |
| `system_prompt` | Your instructions. Since 0.7 there is **no default prompt**: with no prompt and no profile, the model gets no system message. |
| `middleware` | Extra middleware. A middleware with the same `.name` as a default **replaces** it. |
| `subagents` | `SubAgent`, `CompiledSubAgent`, or `AsyncSubAgent` specs (section 5). |
| `skills` | Paths of skill folders (section 7). |
| `memory` | Paths of `AGENTS.md` memory files (section 8). |
| `permissions` | Filesystem allow/deny/interrupt rules (section 9). |
| `backend` | Where files live and where commands run (section 4). |
| `interrupt_on` | Pause before chosen tool calls for human approval (section 10). |
| `response_format` | Structured output (Pydantic model / schema) for the final answer. |
| `state_schema` | Extra state fields (subclass of `DeepAgentState`). |
| `context_schema` | Immutable per-run context (e.g. run ID, user). |
| `checkpointer`, `store` | LangGraph persistence: thread state, and long-term store. |
| `debug`, `name`, `cache` | Passed through to `create_agent`. |

---

## 3. Built-in tools

| Tool | Purpose | Notes (0.7.53) |
|------|---------|----------------|
| `ls` | List a directory | Empty result shows "No files found". |
| `read_file` | Read a file | `file_path`, `offset`, `limit`. Defaults to **1,000 lines** per page and reports the next `offset`. Images, audio, video and **PDFs** come back as multimodal content. With `[video]`, videos are sampled into frames (offset/limit in seconds). |
| `write_file` | Create or **overwrite** a file | Since 0.7 it overwrites without complaint. |
| `edit_file` | Exact string replacement | Rejects parallel edits to the same file and text edits to binary files. |
| `delete` | **Recursive** delete | New in 0.7. Shown only if the backend supports it. Counts as a *write* for permissions. |
| `glob` | Find files by pattern | Supports brace expansion `*.{log,txt}`. May return a `truncated` partial result. |
| `grep` | Search file contents | Pattern is a **literal string, not a regex**. Options: `path`, `glob`, `output_mode` (`files_with_matches` / `content` / `count`), `max_count` (default cap 1,000), `ignore_case` (added 0.7.47). Uses ripgrep when available. |
| `execute` | Run a shell command | Only with a sandbox-capable backend; otherwise it returns an error. Per-call `timeout` (max 1 h by default). Keeps output from timed-out commands. |
| `task` | Delegate to a synchronous sub-agent | Present when at least one sync sub-agent exists (a `general-purpose` one is added by default). |
| `start/check/update/cancel_async_task`, `list_async_tasks` | Manage background sub-agents | Only when `AsyncSubAgent`s are configured. |
| `compact_conversation` | Agent-triggered summarisation | Opt-in via `SummarizationToolMiddleware`. |
| `write_todos` | Planning / to-do list | **Not included by default since 0.7.0.** Add `TodoListMiddleware()` from `langchain.agents.middleware` to turn it on. |

Tool control:
- `FilesystemMiddleware(tools=[...])` allowlists built-in tools (`read_file` must stay).
- A harness profile's `excluded_tools` hides any tool from the model.
- `custom_tool_descriptions` rewrites tool descriptions.

---

## 4. Backends: where files live and where commands run

Every filesystem tool goes through a **backend**. Backends can be mixed.

| Backend | Storage | Persistence | `execute`? |
|---------|---------|-------------|-----------|
| `StateBackend` (default) | In agent state (virtual files) | Per thread, via checkpointer | No |
| `FilesystemBackend(root_dir, virtual_mode=True, max_file_size_mb)` | Real local disk | Yes | No |
| `LocalShellBackend(root_dir, timeout, max_output_bytes, env, inherit_env)` | Real disk + **local shell** | Yes | Yes, **with no sandboxing**: full access to the host |
| `StoreBackend(namespace, store)` | LangGraph `BaseStore` (e.g. Postgres) | Across threads and sessions | No |
| `CompositeBackend(default, routes, artifacts_root)` | Sends paths to different backends by prefix, e.g. `/memories/` → Store, everything else → State | Mixed | If the default backend can |
| `ContextHubBackend(identifier)` | A LangSmith Hub agent repository | Yes | No |
| `LangSmithSandbox` | LangSmith-hosted sandbox | Sandbox lifetime | Yes |
| `BaseSandbox` subclasses | Any remote sandbox | Sandbox lifetime | Yes |

Third-party sandbox packages (per LangChain's docs): **Daytona**
(`langchain-daytona`), **Modal** (`langchain-modal`), **Runloop**
(`langchain-runloop`), **E2B**, plus AgentCore and Vercel in the CLI.

Safety defaults:
- Since 0.7, `FilesystemBackend` and `LocalShellBackend` default to
  `virtual_mode=True`: paths are anchored under `root_dir`, `..` is rejected,
  and paths that resolve outside raise an error.
- `ls`, `grep` and `glob` drop results whose symlinks point outside the allowed scope.
- Permission rules check both the requested path and the symlink-resolved path (fixed in 0.7.25).

---

## 5. Sub-agents

### 5.1 Synchronous sub-agents (`task` tool)

The main agent hands a task to a sub-agent with its **own, isolated context
window**. Only the sub-agent's final answer returns to the parent, which keeps
the parent's context small. Several `task` calls can run in parallel.

`SubAgent` fields: `name`, `description` (required); `system_prompt`, `tools`,
`model` (can be a different, cheaper model), `middleware`, `interrupt_on`,
`skills`, `permissions`, `response_format` (structured result, since 0.6.9),
`mode`.

- **`mode="isolated"`** (default): the sub-agent sees only the task description.
- **`mode="fork"`** (*experimental*, 0.7.12): continues the parent's
  conversation and reuses its prompt cache.
- **`CompiledSubAgent`**: plug in any pre-built LangGraph/LangChain agent as a sub-agent.
- A default **`general-purpose`** sub-agent is added unless a profile turns it off.
- If a sub-agent's model refuses, the refusal is reported to the parent (0.7.33).

### 5.2 Async (background) sub-agents: `AsyncSubAgent`

Added in v0.5. These run on a remote **Agent Protocol** server (LangSmith
Deployment / LangGraph Platform, or self-hosted). They return a task ID
straight away so the main agent keeps working.

Fields: `name`, `description`, `graph_id`, `url`, `headers`, `webhook`,
`update_strategy`, `notify_parent`, `mode`.

- Tools: start, check, update (send follow-up instructions), cancel, list.
- Follow-ups can queue without interrupting active work (0.7.30).
- `notify_parent` / `webhook`: the sub-agent wakes the parent when done.
- Reports when it is waiting for a human; appears under the parent's trace.
- Fork mode supported (0.7.24).

---

## 6. Context management (for long tasks and big outputs)

| Feature | What it does |
|---------|--------------|
| **Large tool-result offload** | When a tool result exceeds a token threshold (`tool_token_limit_before_evict`), the full result goes to a file and the model sees a head + tail preview with the path. Same for very large user messages. |
| **Automatic summarisation** | `SummarizationMiddleware` is on by default. When the conversation reaches about **85%** of the model's context window, older messages are summarised by an LLM, about **10%** of recent context is kept as-is, and the full history is saved to the backend so it can be read back. For models without a known context size the fallback is message counts. |
| **Context-overflow recovery** | If the provider still rejects a request as too long, the agent summarises, clips the oversized tool results, and retries. |
| **On-demand compaction** | Optional `compact_conversation` tool so the agent (or a human) can compact when it chooses. |
| **Binary/media offload** | `offload_binary_content=True` stores images and other media as content-addressed blobs instead of in message history. |
| **DeltaChannel checkpoints** | Messages and files are stored as deltas with periodic snapshots, so checkpoint storage grows linearly rather than quadratically. LangChain claims up to 100× less storage for long runs (v0.6). |
| **Prompt caching** | Applied automatically for Anthropic (including via LangSmith Gateway), Bedrock (with `[aws]`) and Fireworks. Has no effect on other providers. |
| **Lean prompts** | v0.7 removed the default base prompt and shortened tool descriptions. LangChain reports about 65% fewer base input tokens. |

---

## 7. Skills

Skills follow the **Agent Skills** spec (agentskills.io), the same
`SKILL.md` format Anthropic uses.

- A skill is a folder with `SKILL.md` (YAML frontmatter: `name` (max 64
  characters), `description` (max 1,024), optional `license`,
  `compatibility`, `allowed-tools`, `metadata`) plus any helper files.
- **Progressive disclosure:** only names and descriptions go into the
  system prompt. The agent reads the full `SKILL.md` only when it needs that skill.
- **Layering:** `skills=["/skills/base/", "/skills/project/"]`. Later
  sources override earlier ones with the same name.
- **Skill-scoped tools** (0.7.22): tools listed in a skill's
  `metadata.include_tools` are revealed only once that skill is read, in a
  way that keeps the prompt cache valid.
- `pinned_skills` (0.7.23) always loads chosen skills. Hooks to customise the skill listing (0.7.48).
- Sub-agents can have their own skills.

---

## 8. Memory

- **`AGENTS.md` memory** (`memory=[...]`): always loaded into the system
  prompt at start-up (follows the agents.md convention). Good for standing
  instructions and project facts.
- **Long-term memory across sessions:** route a path such as `/memories/` to a
  `StoreBackend` with `CompositeBackend`. Anything the agent writes there
  persists across threads.
- **Thread memory:** a LangGraph `checkpointer` keeps conversation and files
  per thread, so a run can be resumed or asked follow-up questions.

---

## 9. Filesystem permissions (since 0.5.2)

```python
from deepagents import FilesystemPermission

permissions = [
    FilesystemPermission(operations=["write"], paths=["/logs/**"], mode="deny"),
    FilesystemPermission(operations=["write"], paths=["/notes/**"], mode="allow"),
]
```

- Rules are checked in order and the **first match wins**. If no rule matches, the call is **allowed**.
- `mode`: `"allow"`, `"deny"` (tool returns permission denied), or
  `"interrupt"` (pause for human approval, since 0.6.8).
- Sub-agents inherit the rules unless they define their own.
- Rules are enforced by the built-in filesystem tools, **not** by the backend
  itself, and they don't cover your custom tools or `execute`.

---

## 10. Human-in-the-loop

- `interrupt_on={"edit_file": True, "execute": True}` pauses before those tool
  calls. A human can **approve, edit, or reject** the call, and the run then
  resumes. This requires a `checkpointer`.
- Sub-agents inherit the setting (declarative ones) or set their own.
- Async sub-agents report when they are waiting for a human.

---

## 11. Self-checking with a rubric: `RubricMiddleware`

Added in 0.6.5; out of beta since 0.7.33.

- You pass a **rubric** (what "done" looks like) when you invoke the agent.
- Each time the agent tries to finish, a separate **grader** sub-agent
  (which can use its own model and tools) scores the transcript against the rubric.
- If the grader says `needs_revision`, its feedback goes back to the agent
  and the agent keeps working, until `satisfied`, `failed`, or `max_iterations`.
- The outcome is available in state (`_rubric_status`), via an `on_evaluation`
  callback, or as stream events.

---

## 12. Models and profiles

- **Any tool-calling LangChain chat model:** Anthropic, OpenAI (Responses API
  by default), Google, Bedrock, OpenRouter, Fireworks, NVIDIA, and local models
  through Ollama, vLLM or llama.cpp.
- **Provider profiles** (*beta*, 0.5.4): control how the model client is
  built (kwargs, base URL, headers).
- **Harness profiles** (*beta*): per provider or model, adjust the system
  prompt prefix/suffix, tool descriptions, excluded tools and middleware,
  extra middleware, and the default sub-agent. Built-in profiles cover Claude
  (Haiku 4.5, Sonnet 4.6, Opus 4.7), OpenAI Codex and GPT-6.1 Sol, Kimi K3.1
  Pro and NVIDIA Nemotron 3 Ultra. LangChain reports a 10–20 point gain on a
  tau2-bench subset from these profiles.
- Third-party profiles can be registered through Python entry points.
- **Unsupported content filtering:** media the chosen model can't accept is
  replaced automatically instead of causing an error.
- **Model refusals** raise errors by default (0.7.33).

---

## 13. Code interpreter (*experimental*, 0.6.0)

`deepagents[quickjs]` adds `CodeInterpreterMiddleware`: a sandboxed **QuickJS**
(JavaScript) runtime where the agent can run code and call tools from code
("programmatic tool calling"). Intermediate data stays out of the model's
context.

---

## 14. Streaming, persistence and production

| Feature | Details |
|---------|---------|
| Streaming | All LangGraph stream modes (`values`, `updates`, `messages`, custom). `stream_events(version="v3")` (*beta*, 0.6.0) streams sub-agent events too. |
| Persistence | Any LangGraph checkpointer (memory, SQLite, Postgres…) and store. |
| Durable / resumable runs | Resume after interrupts or crashes from the last checkpoint. |
| Fault tolerance | Works with LangChain's `ModelRetryMiddleware`, `ToolRetryMiddleware`, `ToolErrorMiddleware`, and refusal handling. |
| Tracing | LangSmith tracing out of the box (`LANGSMITH_*` env vars), including sub-agents and async runs. |
| Evaluation | LangSmith datasets and evaluators; plus `RubricMiddleware` at run time. |
| Deployment | LangSmith Deployment / LangGraph Agent Server, or self-host. Required for async sub-agents. |
| Custom state | `state_schema` (subclass of `DeepAgentState`) and `context_schema`. |
| Any LangGraph middleware | e.g. PII redaction, model fallback, call limits, from `langchain.agents.middleware`. |
| MCP tools | MCP servers can be used as tools through `langchain-mcp-adapters`. |

---

## 15. Related products in the same family

| Product | What it is |
|---------|-----------|
| **Deep Agents Code** (formerly Deep Agents CLI) | A ready-made terminal coding agent built on the SDK, works with any LLM, and supports remote sandboxes. |
| **deepagentsjs** | The TypeScript/JavaScript version. |
| **LangSmith** | Tracing, evaluation, sandboxes, Context Hub, deployment. |

---

## 16. Breaking changes to know about (0.7.0, 29 Jul 2026)

1. `write_todos` / `TodoListMiddleware` are **no longer on by default**.
2. **No default system prompt** (the old one is still available as the deprecated `BASE_AGENT_PROMPT`, removed in 0.9).
3. `FilesystemBackend` / `LocalShellBackend` default to `virtual_mode=True` (sandboxed to `root_dir`).
4. A new recursive **`delete`** tool appears whenever the backend supports it.
5. `write_file` now **overwrites** existing files.
6. `read_file` output format changed (no more `cat -n` gutter).
7. Old backend APIs and shims were removed.

---

## 17. What this means for the Log Analysis Agent

These are proposals for us to discuss. Nothing is decided yet.

| Feature | Use it? | Why |
|---------|---------|-----|
| `FilesystemBackend(root_dir=runs/<id>, virtual_mode=True)` | **Yes** | Lets the agent read downloaded logs on disk, confined to the run folder. |
| Permissions: deny writes and deletes on `/raw/**` and `/extracted/**`, allow `/notes/**` | **Yes** | Logs must stay read-only (the new `delete` tool makes this important). |
| `read_file` paging + `grep` with `max_count` | **Yes** | Lets the agent work through large logs page by page. Note that built-in `grep` is **literal only**, so we still need our own regex and time-window tools. |
| Large tool-result offload + summarisation | **Yes** (defaults) | Covers our requirement NFR-1, keeping big logs out of the model's context. |
| `TodoListMiddleware` (`write_todos`) | **Yes, add explicitly** | Our design relies on a written investigation plan, and it is now opt-in. |
| Sync sub-agents (`log-investigator`, `timeline-builder`) with `response_format` | **Yes** | Investigate each file in isolation and get structured findings back. |
| `response_format` on the main agent | **Yes** | Gives us the validated `AnalysisResult` our reporter needs. |
| `RubricMiddleware` | **Probably** | A grader can check "every finding has a valid citation" and "a root cause and its evidence label are given" before the report is accepted. |
| Skills (e.g. `java-stacktraces`, `log4j-format`, `rtc-build-logs`) | **Later (M5)** | Domain know-how loaded only when relevant, so it doesn't bloat the prompt. |
| `AGENTS.md` memory | **Maybe** | Team-wide facts such as known noisy errors or component names. |
| `checkpointer` | **Yes (M5+)** | Needed for interactive follow-up questions and human approval. |
| `interrupt_on` / HITL | **Later** | Only if the agent itself ever posts to Jira/RTC. In the current design, posting stays a separate, non-agent step. |
| `execute`, `LocalShellBackend`, sandboxes | **No (v1)** | We don't need a shell, and `LocalShellBackend` has no isolation. |
| Async sub-agents, code interpreter, `delete` | **No (v1)** | Need a server, are experimental, or are unnecessary. `execute` and `delete` are off for the agent and its sub-agents: `excluded_tools` in the harness profile (`harness/runner.py`). |
| Profiles | **Default** | Built-in Claude profiles apply automatically when we use Claude. |
| LangSmith tracing | **Optional** | Useful for tracing, but it sends log data to LangSmith, so it's subject to the data policy. |

**Version policy:** pin `deepagents==0.7.53` (or whatever is latest when coding
starts) and read the changelog before each upgrade. The project ships several
releases a week.

---

## Sources

Primary (read directly):
- PyPI package metadata and `deepagents-0.7.53` source distribution: <https://pypi.org/project/deepagents/>
- Official changelog: <https://github.com/langchain-ai/deepagents/blob/main/libs/deepagents/CHANGELOG.md>
- Repository and README: <https://github.com/langchain-ai/deepagents>

Official docs and posts (via web search):
- Docs overview: <https://docs.langchain.com/oss/python/deepagents/overview>
- Harness, customization, backends: <https://docs.langchain.com/oss/python/deepagents/harness>, <https://docs.langchain.com/oss/python/deepagents/customization>, <https://docs.langchain.com/oss/python/deepagents/backends>
- Sandboxes: <https://docs.langchain.com/oss/python/deepagents/sandboxes.md>, <https://docs.langchain.com/oss/python/integrations/sandboxes/index.md>
- Release posts: [Deep Agents v0.5](https://www.langchain.com/blog/deep-agents-v0-5), [New in Deep Agents v0.6](https://www.langchain.com/blog/deep-agents-0-6), [Sandboxes for Deep Agents](https://www.langchain.com/blog/execute-code-with-sandboxes-for-deepagents)

Third-party (used only to cross-check):
- [Deep Agents v0.7 summary (explainx)](https://www.explainx.ai/blog/langchain-deep-agents-0-7-leaner-harness-july-2026)
- [LangChain Deep Agents review (Wavect)](https://wavect.io/blog/langchain-deep-agents-review/)
