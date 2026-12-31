"""What the agent setup gives a turn (phase 6): the bundle files in the workspace, the
prompt sections for AGENTS.md, skills and docs, ``run_python`` and the project script
tools, and the sub-agents.

Skills are listed in LUMINA's own prompt section (name, description, path), not with Deep
Agents' skills middleware: that one keeps the list it read in the first turn, and a new
version must apply from the next turn on. The agent opens a ``SKILL.md`` with read_file.
"""

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.tools import BaseTool, InjectedToolCallId, StructuredTool, tool
from pydantic import Field, create_model

from lumina.agentsetup import bundle as bb
from lumina.agentsetup.service import TurnSetup
from lumina.harness import fta_tools, prompt, sandbox
from lumina.harness.middleware import LuminaHurry, LuminaTrace, TurnState
from lumina.harness.thinking import LuminaThinking
from lumina.harness.tools import ToolContext

LOG_TOOLS = (
    "log_inventory",
    "log_search",
    "log_slice",
    "error_groups",
    "stacktraces",
    "log_lines",
    "compare_runs",
)
GRAPH_TOOLS = (
    "graph_explore",
    "graph_locate",
    "graph_search",
    "graph_node",
    "graph_neighbors",
    "graph_path",
    "graph_tree",
    "graph_community",
)
CODE_TOOLS = ("code_read", "code_search")
# What a sub-agent without a tools list in its header gets (besides the file tools and
# project scripts).
DEFAULT_SUBAGENT_TOOLS = frozenset(
    {*LOG_TOOLS, *GRAPH_TOOLS, *CODE_TOOLS, "run_python", fta_tools.VIEW}
)
# Tool names a sub-agent header may list: also the result tools of RCA + FTA (phase 7).
SUBAGENT_TOOLS = frozenset({*DEFAULT_SUBAGENT_TOOLS, *fta_tools.SUBAGENT_ONLY})
# Every tool name LUMINA has; a script can't take one of them.
ALL_TOOLS = frozenset(
    {
        *SUBAGENT_TOOLS,
        *bb.NEVER_FOR_SUBAGENTS,
        *bb.FILE_TOOLS,
        "execute",
    }
)

SETUP_DIRS = ("config", "skills", "subagents", "docs", "scripts/global", "scripts/project")


# -- files in the workspace ----------------------------------------------------------------
def materialize(root: Path, setup: TurnSetup) -> None:
    """Write the turn's bundles into the workspace (read-only for the agent):
    /config/AGENTS.global.md and AGENTS.md, /skills/{global,project}/<name>/...,
    /docs/{global,project}/..., /scripts/{global,project}/<name>/...
    """
    for sub in SETUP_DIRS:
        target = root / sub
        if target.exists():
            shutil.rmtree(target)
    for scope, b in setup.layers():
        for path, text in b.files.items():
            if path == "AGENTS.md":
                dest = root / "config" / ("AGENTS.global.md" if scope == "global" else "AGENTS.md")
            else:
                top, rest = path.split("/", 1)
                dest = root / top / scope / rest
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding="utf-8")
    scripts_dir = root / "scripts"
    if scripts_dir.is_dir() and not any(scripts_dir.iterdir()):
        scripts_dir.rmdir()


def workspace_path(scope: str, path: str) -> str:
    """Where a bundle file is in the workspace."""
    if path == "AGENTS.md":
        return "/config/AGENTS.global.md" if scope == "global" else "/config/AGENTS.md"
    top, rest = path.split("/", 1)
    return f"/{top}/{scope}/{rest}"


def approved_paths(setup: TurnSetup) -> dict[str, str]:
    """Workspace path -> approved sha256 of every approved Python file."""
    return {workspace_path(scope, path): sha for (scope, path), sha in setup.approved.items()}


# -- skills, docs, scripts as the agent sees them -----------------------------------------
def skills(setup: TurnSetup) -> dict[str, tuple[str, bb.Skill]]:
    """name -> (scope, skill). A project skill replaces a global one of the same name."""
    out: dict[str, tuple[str, bb.Skill]] = {}
    for scope, b in setup.layers():
        for name, skill in b.skills.items():
            out[name] = (scope, skill)
    return out


def scripts(setup: TurnSetup) -> dict[str, tuple[str, bb.Script]]:
    out: dict[str, tuple[str, bb.Script]] = {}
    for scope, b in setup.layers():
        for name, script in b.scripts.items():
            out[name] = (scope, script)
    return out


def subagents(setup: TurnSetup) -> dict[str, tuple[str, bb.Subagent]]:
    out: dict[str, tuple[str, bb.Subagent]] = {}
    for scope, b in setup.layers():
        for name, sub in b.subagents.items():
            out[name] = (scope, sub)
    return out


def skill_lines(setup: TurnSetup, only: list[str] | None = None) -> tuple[list[str], list[str]]:
    """(listing lines, pinned skill texts)."""
    lines: list[str] = []
    pinned: list[str] = []
    bundles = dict(setup.layers())
    for name, (scope, skill) in sorted(skills(setup).items()):
        if only is not None and name not in only and not skill.pinned:
            continue
        b = bundles[scope]
        path = workspace_path(scope, f"{skill.folder}/SKILL.md")
        if skill.pinned:
            _, body, _ = bb.frontmatter(b.files.get(f"{skill.folder}/SKILL.md", ""))
            pinned.append(f"## Skill {name} (always applies; {path})\n{body.strip()}")
        else:
            lines.append(f"- {name} ({scope}): {skill.description} Read {path}")
    return lines, pinned


def docs_lines(setup: TurnSetup, limit: int = 200) -> list[str]:
    paths = [workspace_path("global", p) for p in setup.global_bundle.docs] + [
        workspace_path("project", p) for p in setup.project_bundle.docs
    ]
    lines = [f"- {p}" for p in paths[:limit]]
    if len(paths) > limit:
        lines.append(f"- … and {len(paths) - limit} more: ls /docs/global/ and /docs/project/")
    return lines


def setup_prompt(
    setup: TurnSetup,
    *,
    python_on: bool,
    script_tools: list[str],
    has_subagents: bool,
) -> str:
    """The prompt sections for the agent setup (after LUMINA's own rules)."""
    parts: list[str] = []
    g, p = setup.global_bundle.agents_md.strip(), setup.project_bundle.agents_md.strip()
    if g or p:
        parts.append(
            "# The team's instructions (AGENTS.md)\nFollow these unless they conflict with "
            "the evidence rules or the safety rules above."
        )
        if g:
            parts.append(f"## For every project\n{g}")
        if p:
            parts.append(f"## For this project\n{p}")
    lines, pinned = skill_lines(setup)
    if lines or pinned:
        parts.append(
            "# Skills\nThe team's know-how for this kind of investigation. When a skill's "
            "description fits what you are doing, read its SKILL.md with read_file before "
            "you go on, and the files next to it when it points to them. Don't read skills "
            "that don't fit." + ("\n" + "\n".join(lines) if lines else "")
        )
        parts.extend(pinned)
    docs = docs_lines(setup)
    if docs:
        parts.append(
            "# Reference docs\nSpecs and notes from the team, read-only. Read one with "
            "read_file (or grep them) when you need it; they describe how the software "
            "should behave, not what happened.\n" + "\n".join(docs)
        )
    parts.append(prompt.python_rules(python_on, script_tools))
    if has_subagents:
        parts.append(prompt.SUBAGENT_RULES)
    return "\n\n".join(x for x in parts if x)


# -- run_python and the script tools -------------------------------------------------------
def _allowed_script(
    root: Path, script: str, approved: dict[str, str]
) -> tuple[str | None, str | None]:
    """(normalised path, problem)."""
    path = "/" + script.strip().lstrip("/")
    if not path.endswith(".py"):
        return None, "run_python runs .py files."
    target = (root / path.lstrip("/")).resolve()
    if not target.is_relative_to(root.resolve()) or ".." in path.split("/"):
        return None, "That path is outside the workspace."
    if path.startswith("/scripts/session/"):
        if not target.is_file():
            return None, f"There is no {path}. Write it with write_file first."
        return path, None
    if path in approved:
        if not target.is_file() or bb.sha256(target.read_text(encoding="utf-8")) != approved[path]:
            return None, f"{path} changed since it was approved."
        return path, None
    if path.startswith(("/scripts/", "/skills/")):
        return None, (
            f"{path} isn't approved by the LUMINA Admin yet, so it can't run. Tell the "
            "engineers in your reply; work without it."
        )
    return None, "run_python runs scripts in /scripts/session/ (yours) or approved ones."


def make_python_tools(
    ctx: ToolContext,
    cfg: sandbox.SandboxConfig,
    setup: TurnSetup,
) -> list[BaseTool]:
    """run_python, and one tool per approved project (or global) script."""
    root = ctx.root
    approved = approved_paths(setup)

    @tool(parse_docstring=True)
    def run_python(
        script: str,
        arguments: list[str] | None = None,
        timeout_s: int | None = None,
        looking_for: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Run a Python script in the sandbox (no network, workspace read-only).

        Output files go only to $LUMINA_OUT (/out/<this call's number>/). Write the
        script first with write_file into /scripts/session/. Use it for heavy parsing,
        decoding or counting that the log tools can't do. Libraries: pandas, numpy, regex,
        python-dateutil, pyyaml, python-can. Read inputs at their workspace paths
        (/inputs/..., /history/tool-results/...). Print a short summary; write big results
        to files in $LUMINA_OUT and read them with read_file.

        Args:
            script: /scripts/session/<name>.py, or an approved one under /scripts/ or /skills/.
            arguments: Command-line arguments for the script.
            timeout_s: Time limit in seconds (at most the limit the LUMINA Admin set).
            looking_for: One sentence: what you hope to find or settle with this call.
        """
        path, problem = _allowed_script(root, script, approved)
        if problem:
            return f"Error: {problem}"
        result = sandbox.run(
            cfg, root, ctx.number(tool_call_id), [str(path), *(arguments or [])], timeout_s
        )
        return ctx.fit(tool_call_id, result.text())

    tools: list[BaseTool] = [run_python]
    for name, (scope, script) in sorted(scripts(setup).items()):
        path = workspace_path(scope, script.script)
        if path not in approved:
            continue
        tools.append(_script_tool(ctx, cfg, name, script, path, approved))
    return tools


_TYPES: dict[str, Any] = {
    "string": str,
    "path": str,
    "integer": int,
    "number": float,
    "boolean": bool,
}


def _script_tool(
    ctx: ToolContext,
    cfg: sandbox.SandboxConfig,
    name: str,
    script: bb.Script,
    path: str,
    approved: dict[str, str],
) -> BaseTool:
    fields: dict[str, Any] = {}
    for arg in script.args:
        kind = _TYPES[arg.type]
        desc = arg.description or (
            "A workspace path, e.g. /inputs/<file>" if arg.type == "path" else arg.name
        )
        if arg.required:
            fields[arg.name] = (kind, Field(description=desc))
        else:
            fields[arg.name] = (kind | None, Field(default=None, description=desc))
    if "looking_for" not in fields:  # for the decision model; the script doesn't get it
        fields["looking_for"] = (
            str | None,
            Field(
                default=None,
                description="One sentence: what you hope to find or settle with this call.",
            ),
        )
    schema = create_model(f"{name}_args", **fields)
    root = ctx.root

    def call(tool_call_id: str = "", **values: Any) -> str:
        _, problem = _allowed_script(root, path, approved)
        if problem:
            return f"Error: {problem}"
        argv = [path]
        for arg in script.args:
            value = values.get(arg.name)
            if value is None or value is False:
                continue
            if arg.type == "boolean":
                argv.append(f"--{arg.name}")
            else:
                argv.extend([f"--{arg.name}", str(value)])
        result = sandbox.run(cfg, root, ctx.number(tool_call_id), argv)
        return ctx.fit(tool_call_id, result.text())

    class _Args(schema):  # type: ignore[valid-type, misc]
        tool_call_id: Annotated[str, InjectedToolCallId] = ""

    _Args.__name__ = f"{name}_args"
    return StructuredTool.from_function(
        func=call,
        name=name,
        description=(
            f"{script.description} (A project script; it runs in the sandbox and writes "
            "files to /out/<call>/.)"
        ),
        args_schema=_Args,
    )


# -- sub-agents ----------------------------------------------------------------------------
def subagent_specs(
    setup: TurnSetup,
    tools: list[BaseTool],
    st: TurnState,
    model_for: Callable[[str | None], tuple[BaseChatModel | None, str | None, str]],
    *,
    graph_label: str | None,
    extra_tools: list[BaseTool] | None = None,
    checks: str = "",
    logs: bool = True,
    failure: bool = True,
    good_run: bool = False,
    source: dict[str, Any] | None = None,
    versions: tuple[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Deep Agents sub-agent specs. Each gets only the tools its header lists (never
    ask_user, the report tools or task), its skills, and the trace under its own name.
    ``extra_tools`` are tools only sub-agents get (the result tools of a fault tree);
    ``checks`` is what they are told about the decision model; ``logs`` whether the
    investigation has log files, ``failure`` whether one is from the run with the problem, and
    ``good_run`` whether one is from a run that worked, ``source`` the source code they can read,
    ``versions`` the software of the logs and of the code, when these are not the same."""
    by_name = {
        t.name: t for t in [*tools, *(extra_tools or [])] if t.name not in bb.NEVER_FOR_SUBAGENTS
    }
    script_names = set(scripts(setup))
    specs: list[dict[str, Any]] = []
    for name, (_scope, sub) in sorted(subagents(setup).items()):
        wanted = sub.tools if sub.tools is not None else [*DEFAULT_SUBAGENT_TOOLS, *script_names]
        chosen = [by_name[t] for t in wanted if t in by_name]
        # The older agents have compare_runs only with a good run, and the code tools only with the
        # source code: nothing to miss without.
        known = {*by_name, *bb.FILE_TOOLS, *CODE_TOOLS, "compare_runs"}
        missing = [t for t in wanted if t not in known and sub.tools]
        lines, pinned = skill_lines(setup, only=sub.skills)
        chat, chat_name, note = model_for(sub.model)
        if note:
            st.event("status", {"text": note})
        spec: dict[str, Any] = {
            "name": name,
            "description": sub.description,
            "system_prompt": prompt.subagent_prompt(
                name,
                sub.prompt,
                agents_md=(setup.global_bundle.agents_md, setup.project_bundle.agents_md),
                skills=lines,
                pinned=pinned,
                tools=[t.name for t in chosen],
                missing=missing,
                graph=graph_label,
                checks=checks,
                logs=logs,
                failure=failure,
                good_run=good_run,
                source=source,
                versions=versions,
            ),
            "tools": chosen,
            "middleware": [
                LuminaHurry(st, name),
                LuminaTrace(st, agent_name=name, model_name=chat_name),
                LuminaThinking(st, name),
            ],
        }
        if chat is not None:
            spec["model"] = chat
        specs.append(spec)
    return specs
