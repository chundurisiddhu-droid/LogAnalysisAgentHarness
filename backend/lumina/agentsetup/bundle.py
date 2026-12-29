"""What an agent setup bundle holds, and the rules its files follow (phase 6).

A bundle is a set of text files, ``{path: text}``:

- ``AGENTS.md``: instructions that are always in the agent's prompt.
- ``skills/<name>/SKILL.md`` (and helper files next to it): know-how the agent opens when
  its description fits. The header follows the Agent Skills spec (``name``,
  ``description``; ``metadata.pinned: true`` puts the whole skill in every prompt).
- ``subagents/<name>.md``: a sub-agent; the header has ``name``, ``description``, and
  optionally ``model``, ``tools`` and ``skills``; the body is its instructions.
- ``docs/...``: specs and notes the agent reads when it needs them.
- ``scripts/<name>/manifest.yaml`` plus the script: a project script that becomes a tool
  once the LUMINA Admin approves its exact content.

Python files (in ``scripts/`` and ``skills/``) run only in the sandbox, and only after the
LUMINA Admin approved that exact content (F-23).
"""

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

import yaml

from lumina.errors import Invalid

MAX_FILE_BYTES = 1024 * 1024  # 1 MB
MAX_BUNDLE_BYTES = 20 * 1024 * 1024  # 20 MB
MAX_FILES = 1000
MAX_DEPTH = 8
MAX_PATH = 240

TOP_LEVEL = ("skills", "subagents", "docs", "scripts")
NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")  # skills and sub-agents (Agent Skills spec)
TOOL_NAME = re.compile(r"^[a-z][a-z0-9_]{1,62}$")  # scripts become tools
ARG_NAME = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
ARG_TYPES = ("string", "path", "integer", "number", "boolean")
SEGMENT = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9 _.+@-]{0,99}$")
FRONTMATTER = re.compile(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(\r?\n|$)", re.DOTALL)

# Tools a sub-agent never gets: it can't ask the engineers, write the report, hand work to
# another sub-agent or compact the main agent's context.
NEVER_FOR_SUBAGENTS = frozenset(
    {
        "ask_user",
        "report_fill_section",
        "report_clear_section",
        "submit_report",
        "skip_report",
        "task",
        "compact_context",
        "write_todos",
        # What a comparison with the good run shows is for the main agent to say.
        "compare_findings",
        "skip_good_run",
        # RCA + FTA (phase 7): only the main agent changes the fault tree.
        "fault_tree_add_event",
        "fault_tree_update_event",
        "fault_tree_set_status",
        "fault_tree_remove_event",
        "fault_tree_set_path",
        "merge_results",
    }
)
# Always there for every agent (Deep Agents' file tools), so a header may list them.
FILE_TOOLS = frozenset({"ls", "read_file", "write_file", "edit_file", "glob", "grep"})


@dataclass
class Problem:
    path: str
    message: str
    level: str = "error"  # error (blocks publishing) | warning

    def as_dict(self) -> dict[str, str]:
        return {"path": self.path, "message": self.message, "level": self.level}


@dataclass
class Skill:
    name: str
    description: str
    folder: str  # skills/<name>
    pinned: bool = False
    include_tools: list[str] = field(default_factory=list)


@dataclass
class Subagent:
    name: str
    description: str
    path: str
    prompt: str
    model: str | None = None
    tools: list[str] | None = None  # None: every tool a sub-agent may have
    skills: list[str] = field(default_factory=list)


@dataclass
class ScriptArg:
    name: str
    type: str = "string"
    required: bool = False
    description: str = ""


@dataclass
class Script:
    name: str
    description: str
    folder: str  # scripts/<name>
    script: str  # scripts/<name>/<file>.py
    args: list[ScriptArg] = field(default_factory=list)


@dataclass
class Bundle:
    files: dict[str, str]
    agents_md: str = ""
    skills: dict[str, Skill] = field(default_factory=dict)
    subagents: dict[str, Subagent] = field(default_factory=dict)
    scripts: dict[str, Script] = field(default_factory=dict)
    docs: list[str] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)

    @property
    def errors(self) -> list[Problem]:
        return [p for p in self.problems if p.level == "error"]


@dataclass
class CheckContext:
    """What the checks compare against: the tools and models LUMINA has, and the other
    bundle (a project's sub-agents may use global skills and scripts)."""

    tools: frozenset[str] = frozenset()
    models: frozenset[str] = frozenset()
    other_skills: frozenset[str] = frozenset()
    other_scripts: frozenset[str] = frozenset()


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def size(files: dict[str, str]) -> int:
    return sum(len(t.encode("utf-8")) for t in files.values())


def is_python(path: str) -> bool:
    return path.endswith(".py") and path.split("/", 1)[0] in ("scripts", "skills")


# -- paths and text ------------------------------------------------------------------------
def clean_path(raw: str) -> str:
    """A bundle path, or :class:`Invalid` saying why it can't be one."""
    path = raw.replace("\\", "/").strip().strip("/")
    if not path:
        raise Invalid("Give the file a name.")
    if len(path) > MAX_PATH:
        raise Invalid(f"{path[:60]}…: the path is longer than {MAX_PATH} characters.")
    parts = path.split("/")
    if len(parts) > MAX_DEPTH:
        raise Invalid(f"{path}: folders go at most {MAX_DEPTH} levels deep.")
    for part in parts:
        if part in ("", ".", "..") or not SEGMENT.match(part) or part != part.strip():
            raise Invalid(
                f"{path}: use letters, digits, spaces and . _ - + @ in names "
                "(no hidden files, no '..')."
            )
    if path == "AGENTS.md":
        return path
    top = parts[0]
    if top not in TOP_LEVEL or len(parts) < 2:
        raise Invalid(f"{path}: files go in AGENTS.md, skills/, subagents/, docs/ or scripts/.")
    if top == "subagents" and (len(parts) != 2 or not path.endswith(".md")):
        raise Invalid(f"{path}: a sub-agent is one file, subagents/<name>.md.")
    if top in ("skills", "scripts") and len(parts) < 3:
        raise Invalid(f"{path}: put it in a folder of its own, {top}/<name>/{parts[-1]}.")
    if top == "scripts" and len(parts) != 3:
        raise Invalid(f"{path}: a script's files sit directly in scripts/<name>/.")
    return path


def decode_text(data: bytes, path: str) -> str:
    """The file as text, or :class:`Invalid` for binary files and files over the limit."""
    if len(data) > MAX_FILE_BYTES:
        raise Invalid(f"{path} is {len(data):,} bytes; a file can have at most 1 MB.")
    if b"\x00" in data:
        raise Invalid(f"{path} is not a text file. Bundles hold text files only.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Invalid(f"{path} is not UTF-8 text. Bundles hold text files only.") from None
    return text.replace("\r\n", "\n")


def check_sizes(files: dict[str, str]) -> None:
    if len(files) > MAX_FILES:
        raise Invalid(f"A bundle can have at most {MAX_FILES} files.")
    total = size(files)
    if total > MAX_BUNDLE_BYTES:
        raise Invalid(f"The bundle would be {total / 1024**2:.1f} MB; the limit is 20 MB.")


def zip_texts(data: bytes) -> tuple[dict[str, str], str]:
    """The text files of a zip by their path in it, and the single top folder that was dropped
    from the paths (``my-setup/AGENTS.md``), unless it is a bundle's own folder."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise Invalid("That isn't a zip file.") from None
    entries = []
    total = 0
    for info in archive.infolist():
        name = info.filename.replace("\\", "/")
        if info.is_dir() or name.startswith("__MACOSX/"):
            continue
        parts = [p for p in name.split("/") if p]
        if any(p.startswith(".") for p in parts):
            continue  # .DS_Store, .git and the like
        if info.file_size > MAX_FILE_BYTES:
            raise Invalid(f"{name} is {info.file_size:,} bytes; a file can have at most 1 MB.")
        total += info.file_size
        if total > MAX_BUNDLE_BYTES or len(entries) >= MAX_FILES:
            raise Invalid("The zip holds more than a bundle can (20 MB, 1,000 files).")
        entries.append((parts, info))
    if not entries:
        raise Invalid("The zip has no files.")
    tops = {parts[0] for parts, _ in entries}
    top = next(iter(tops))
    strip = len(tops) == 1 and all(len(p) > 1 for p, _ in entries) and top not in TOP_LEVEL
    out: dict[str, str] = {}
    for parts, info in entries:
        path = "/".join(parts[1:] if strip else parts)
        with archive.open(info) as fh:
            raw = fh.read(MAX_FILE_BYTES + 1)
        out[path] = decode_text(raw, path)
    return out, top if strip else ""


def read_zip(data: bytes, prefix: str = "") -> dict[str, str]:
    """The text files of a zip, as bundle paths (under ``prefix`` when given)."""
    texts, dropped = zip_texts(data)
    prefix = prefix.strip("/")
    if prefix and dropped:
        prefix = f"{prefix}/{dropped}"
    return {clean_path(f"{prefix}/{p}" if prefix else p): t for p, t in texts.items()}


# -- headers -------------------------------------------------------------------------------
def _yaml_hint(exc: yaml.YAMLError) -> str:
    """The usual mistake: a value with ': ' in it, such as a description."""
    if "mapping values are not allowed" in str(getattr(exc, "problem", "") or exc):
        return "; a value with a colon in it needs quotes around it"
    return ""


def frontmatter(text: str) -> tuple[dict[str, Any] | None, str, str | None]:
    """(header, body, problem). No header gives (None, text, None)."""
    m = FRONTMATTER.match(text)
    if not m:
        return None, text, None
    try:
        data = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as exc:
        where = getattr(exc, "problem_mark", None)
        line = f" (line {where.line + 2})" if where is not None else ""
        return None, text[m.end() :], f"the header is not valid YAML{line}{_yaml_hint(exc)}"
    if not isinstance(data, dict):
        return None, text[m.end() :], "the header must be 'key: value' lines"
    return data, text[m.end() :], None


def _names(value: Any) -> list[str] | None:
    """A list of names from a YAML list or a space/comma separated string."""
    if value is None:
        return None
    if isinstance(value, str):
        return [v for v in re.split(r"[\s,]+", value) if v]
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return [v.strip() for v in value if v.strip()]
    return []


def _truthy(value: Any) -> bool:
    return value is True or (isinstance(value, str) and value.strip().lower() in ("true", "yes"))


# -- parsing and checks --------------------------------------------------------------------
def parse(files: dict[str, str], ctx: CheckContext | None = None) -> Bundle:
    """Read a bundle and check it. Problems are listed, not raised."""
    ctx = ctx or CheckContext()
    b = Bundle(files=dict(files))
    problems = b.problems
    b.agents_md = files.get("AGENTS.md", "")

    skill_folders = sorted({"/".join(p.split("/")[:2]) for p in files if p.startswith("skills/")})
    for folder in skill_folders:
        skill = _parse_skill(files, folder, problems)
        if skill is not None:
            b.skills[skill.name] = skill

    for path in sorted(p for p in files if p.startswith("subagents/")):
        sub = _parse_subagent(files[path], path, problems)
        if sub is not None:
            b.subagents[sub.name] = sub

    script_folders = sorted({"/".join(p.split("/")[:2]) for p in files if p.startswith("scripts/")})
    for folder in script_folders:
        script = parse_script(files, folder, problems)
        if script is not None:
            b.scripts[script.name] = script

    b.docs = sorted(p for p in files if p.startswith("docs/"))

    # Cross-checks: names a header uses must exist.
    script_tools = set(b.scripts) | set(ctx.other_scripts)
    known_tools = set(ctx.tools) | script_tools | FILE_TOOLS | {"run_python"}
    skills = set(b.skills) | set(ctx.other_skills)
    for name in b.scripts:
        if name in ctx.tools or name in FILE_TOOLS or name in NEVER_FOR_SUBAGENTS:
            problems.append(
                Problem(f"scripts/{name}/manifest.yaml", f"'{name}' is the name of a LUMINA tool")
            )
    for sub in b.subagents.values():
        for tool in sub.tools or []:
            if tool in NEVER_FOR_SUBAGENTS:
                problems.append(Problem(sub.path, f"a sub-agent can't have the tool '{tool}'"))
            elif ctx.tools and tool not in known_tools:
                problems.append(Problem(sub.path, f"there is no tool '{tool}'"))
        for skill in sub.skills:
            if skill not in skills:
                problems.append(Problem(sub.path, f"there is no skill '{skill}'"))
        if sub.model and ctx.models and sub.model not in ctx.models:
            problems.append(
                Problem(
                    sub.path,
                    f"there is no enabled model '{sub.model}' (see the page Models); "
                    "until there is, it runs with the investigation's model",
                    "warning",
                )
            )
    for skill in b.skills.values():
        for tool in skill.include_tools:
            if ctx.tools and tool not in known_tools:
                problems.append(
                    Problem(f"{skill.folder}/SKILL.md", f"there is no tool '{tool}'", "warning")
                )
    for path, text in files.items():
        if not text.strip():
            problems.append(Problem(path, "the file is empty", "warning"))
    return b


def _parse_skill(files: dict[str, str], folder: str, problems: list[Problem]) -> Skill | None:
    path = f"{folder}/SKILL.md"
    dirname = folder.split("/")[1]
    if path not in files:
        problems.append(Problem(folder + "/", "a skill folder needs a SKILL.md"))
        return None
    head, body, problem = frontmatter(files[path])
    if problem:
        problems.append(Problem(path, problem))
        return None
    if head is None:
        problems.append(Problem(path, "SKILL.md starts with a header: ---, name:, description:"))
        return None
    name = str(head.get("name") or "").strip()
    description = str(head.get("description") or "").strip()
    ok = True
    if not name:
        problems.append(Problem(path, "the header has no name"))
        ok = False
    elif not NAME.match(name) or len(name) > 64:
        problems.append(
            Problem(path, f"name '{name}': lowercase letters, digits and single hyphens")
        )
        ok = False
    elif name != dirname:
        problems.append(Problem(path, f"name '{name}' must match its folder '{dirname}'"))
        ok = False
    if not description:
        problems.append(Problem(path, "the header has no description (when to use the skill)"))
        ok = False
    elif len(description) > 1024:
        problems.append(Problem(path, "the description is longer than 1,024 characters"))
        ok = False
    if not body.strip():
        problems.append(Problem(path, "the skill has no instructions below the header"))
    if not ok:
        return None
    meta = head.get("metadata") if isinstance(head.get("metadata"), dict) else {}
    return Skill(
        name=name,
        description=description,
        folder=folder,
        pinned=_truthy(meta.get("pinned")),
        include_tools=_names(meta.get("include_tools")) or [],
    )


def _parse_subagent(text: str, path: str, problems: list[Problem]) -> Subagent | None:
    stem = PurePosixPath(path).stem
    head, body, problem = frontmatter(text)
    if problem:
        problems.append(Problem(path, problem))
        return None
    if head is None:
        problems.append(Problem(path, "a sub-agent starts with a header: ---, name:, description:"))
        return None
    name = str(head.get("name") or "").strip()
    description = str(head.get("description") or "").strip()
    ok = True
    if not NAME.match(name) or len(name) > 64:
        problems.append(Problem(path, "name: lowercase letters, digits and single hyphens"))
        ok = False
    elif name != stem:
        problems.append(Problem(path, f"name '{name}' must match the file name '{stem}.md'"))
        ok = False
    if name == "general-purpose":
        problems.append(Problem(path, "'general-purpose' is taken"))
        ok = False
    if not description:
        problems.append(Problem(path, "the header has no description (when to use it)"))
        ok = False
    if not body.strip():
        problems.append(Problem(path, "the sub-agent has no instructions below the header"))
        ok = False
    tools = _names(head.get("tools"))
    if tools == [] and head.get("tools") not in (None, [], ""):
        problems.append(Problem(path, "tools: a list of tool names"))
        ok = False
    skills = _names(head.get("skills")) or []
    model = head.get("model")
    if model is not None and not isinstance(model, str):
        problems.append(Problem(path, "model: the name of a model"))
        ok = False
    if not ok:
        return None
    return Subagent(
        name=name,
        description=description,
        path=path,
        prompt=body.strip(),
        model=(model or "").strip() or None,
        tools=tools,
        skills=skills,
    )


def parse_script(files: dict[str, str], folder: str, problems: list[Problem]) -> Script | None:
    path = f"{folder}/manifest.yaml"
    dirname = folder.split("/")[1]
    if path not in files:
        problems.append(Problem(folder + "/", "a script folder needs a manifest.yaml"))
        return None
    try:
        data = yaml.safe_load(files[path]) or {}
    except yaml.YAMLError as exc:
        problems.append(Problem(path, f"the manifest is not valid YAML{_yaml_hint(exc)}"))
        return None
    if not isinstance(data, dict):
        problems.append(Problem(path, "the manifest must be 'key: value' lines"))
        return None
    name = str(data.get("name") or "").strip()
    description = str(data.get("description") or "").strip()
    script = str(data.get("script") or "").strip()
    ok = True
    if not TOOL_NAME.match(name):
        problems.append(
            Problem(path, "name: lowercase letters, digits and _ (it becomes the tool's name)")
        )
        ok = False
    elif name != dirname:
        problems.append(Problem(path, f"name '{name}' must match its folder '{dirname}'"))
        ok = False
    if not description:
        problems.append(Problem(path, "description: what the tool does, for the agent"))
        ok = False
    target = f"{folder}/{script}"
    if not script.endswith(".py") or "/" in script:
        problems.append(Problem(path, "script: the .py file next to the manifest"))
        ok = False
    elif target not in files:
        problems.append(Problem(path, f"script: there is no {target}"))
        ok = False
    args: list[ScriptArg] = []
    raw_args = data.get("args") or []
    if not isinstance(raw_args, list):
        problems.append(Problem(path, "args: a list of {name, type, required}"))
        ok = False
        raw_args = []
    seen: set[str] = set()
    for i, raw in enumerate(raw_args, start=1):
        if not isinstance(raw, dict):
            problems.append(Problem(path, f"args #{i}: name, type, required, description"))
            ok = False
            continue
        arg = ScriptArg(
            name=str(raw.get("name") or "").strip(),
            type=str(raw.get("type") or "string").strip(),
            required=_truthy(raw.get("required")),
            description=str(raw.get("description") or "").strip(),
        )
        if not ARG_NAME.match(arg.name) or arg.name in seen:
            problems.append(Problem(path, f"args #{i}: a new name, lowercase with _"))
            ok = False
        if arg.type not in ARG_TYPES:
            problems.append(Problem(path, f"args #{i}: type is one of {', '.join(ARG_TYPES)}"))
            ok = False
        seen.add(arg.name)
        args.append(arg)
    if not ok:
        return None
    return Script(name=name, description=description, folder=folder, script=target, args=args)
