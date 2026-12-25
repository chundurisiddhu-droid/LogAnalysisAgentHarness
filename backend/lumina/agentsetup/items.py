"""The things in a bundle as people see them: a skill, a document, a sub-agent, a script, or the
instructions. A bundle holds each as one file or a folder (:mod:`lumina.agentsetup.bundle`); here
they are found in an uploaded file, listed, and written back.
"""

import ast
import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath
from typing import Any

import yaml

from lumina.agentsetup import bundle as bb
from lumina.errors import Invalid

INSTRUCTIONS = "instructions"
SKILL = "skill"
DOC = "doc"
SUBAGENT = "subagent"
SCRIPT = "script"
SEVERAL = "files"  # an upload that holds more than one of them
KINDS = (INSTRUCTIONS, SKILL, DOC, SUBAGENT, SCRIPT)
WORDS = {
    INSTRUCTIONS: "instructions",
    SKILL: "skill",
    DOC: "document",
    SUBAGENT: "sub-agent",
    SCRIPT: "Python script",
}
FOLDERS = {"skills": SKILL, "docs": DOC, "subagents": SUBAGENT, "scripts": SCRIPT}

# How argparse's type= reads as the type of a script's input.
ARG_TYPES = {"int": "integer", "float": "number", "Path": "path", "str": "string"}
MAX_FOUND_ARGS = 30


# -- where an item is ----------------------------------------------------------------------
def root_of(kind: str, name: str) -> str:
    """The file of an item, or its folder with a / at the end."""
    match kind:
        case "instructions":
            return "AGENTS.md"
        case "skill":
            return f"skills/{name}/"
        case "subagent":
            return f"subagents/{name}.md"
        case "script":
            return f"scripts/{name}/"
        case "doc":
            return f"docs/{name}"
    raise Invalid("That is not a kind of thing an agent setup has.")


def main_of(kind: str, name: str) -> str:
    """The file that says what the item is."""
    root = root_of(kind, name)
    return root + {SKILL: "SKILL.md", SCRIPT: "manifest.yaml"}.get(kind, "")


def paths_of(files: Iterable[str], kind: str, name: str) -> list[str]:
    root = root_of(kind, name)
    return sorted(p for p in files if p == root or (root.endswith("/") and p.startswith(root)))


def item_of(path: str) -> tuple[str, str]:
    """(kind, name) of the item that a file of a bundle belongs to."""
    if path == "AGENTS.md":
        return INSTRUCTIONS, ""
    top, _, rest = path.partition("/")
    kind = FOLDERS[top]
    if kind == DOC:
        return DOC, rest
    return kind, rest.split("/")[0].removesuffix(".md" if kind == SUBAGENT else "")


# -- the list ------------------------------------------------------------------------------
@dataclass
class Item:
    kind: str
    name: str
    description: str
    state: str  # live | new | changed | removed
    files: list[str]  # paths in the bundle
    pinned: bool = False
    problems: int = 0  # errors: it can't go live like this
    approval: str | None = None  # of its Python files: approved | pending | rejected


def _head(text: str) -> dict[str, Any]:
    head, _, _ = bb.frontmatter(text)
    return head or {}


def _first_line(text: str) -> str:
    """What a document is about, as far as its first lines say."""
    for line in text.splitlines()[:40]:
        said = line.strip().lstrip("#").strip()
        if said and said != "---":
            return said[:200]
    return ""


def describe(kind: str, name: str, files: dict[str, str]) -> str:
    text = files.get(main_of(kind, name), "")
    if kind == DOC:
        return _first_line(text)
    if kind == SCRIPT:
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError:
            return ""
        return str(data.get("description") or "").strip() if isinstance(data, dict) else ""
    return str(_head(text).get("description") or "").strip()


def _approval(paths: list[str], statuses: dict[str, str]) -> str | None:
    said = {statuses[p] for p in paths if p in statuses}
    return next((s for s in ("rejected", "pending", "approved") if s in said), None)


def list_items(
    files: dict[str, str],
    live: dict[str, str],
    problems: Iterable[bb.Problem] = (),
    approvals: dict[str, str] | None = None,
) -> list[Item]:
    """Everything in ``files`` (with the changes that are not live yet), and what they take away."""
    errors = [p.path for p in problems if p.level == "error"]
    out = []
    for kind, name in sorted({item_of(p) for p in (*files, *live)}):
        now, before = paths_of(files, kind, name), paths_of(live, kind, name)
        same = now == before and all(files[p] == live[p] for p in now)
        state = "live" if same else "new" if not before else "changed" if now else "removed"
        source = files if now else live
        root = root_of(kind, name)
        out.append(
            Item(
                kind=kind,
                name=name,
                description=describe(kind, name, source),
                state=state,
                files=now or before,
                pinned=kind == SKILL and _truthy_pinned(_head(source.get(main_of(kind, name), ""))),
                problems=sum(p == root or p.startswith(root) for p in errors) if now else 0,
                approval=_approval(now, approvals or {}),
            )
        )
    return out


def _truthy_pinned(head: dict[str, Any]) -> bool:
    meta = head.get("metadata")
    return isinstance(meta, dict) and meta.get("pinned") in (True, "true", "yes")


# -- what an uploaded file is --------------------------------------------------------------
@dataclass
class Found:
    kind: str
    sure: bool  # False: LUMINA guessed, so the person should look
    name: str = ""
    description: str = ""
    text: str = ""  # what the agent reads, without the header
    files: dict[str, str] = field(default_factory=dict)  # by their path inside the item
    args: list[bb.ScriptArg] = field(default_factory=list)
    note: str = ""


def clean_name(kind: str, raw: str) -> str:
    """A name the bundle accepts, as near as possible to what someone typed."""
    raw = raw.strip()
    if kind == DOC:
        return re.sub(r"[^A-Za-z0-9 _.+@/-]+", "-", raw).strip(" ./-")
    if kind == SCRIPT:
        return re.sub(r"[^a-z0-9_]+", "_", raw.lower()).strip("_")[:63]
    return re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")[:64]


def recognize(filename: str, data: bytes, hint: str = "") -> Found:
    """What someone is uploading, found in the file itself. ``hint`` is what they are looking at,
    for a file that doesn't say."""
    name = PurePosixPath(filename.replace("\\", "/")).name or "file"
    if name.lower().endswith(".zip"):
        return _recognize_zip(name, data)
    return _recognize_file(name, bb.decode_text(data, name), hint)


def _recognize_file(name: str, text: str, hint: str = "") -> Found:
    path = PurePosixPath(name)
    stem, ext = path.stem, path.suffix.lower()
    files = {name: text}
    if ext == ".py":
        return _recognize_script(stem, text, files)
    if name.upper() in ("AGENTS.MD", "CLAUDE.MD"):
        return Found(INSTRUCTIONS, True, text=text, files=files)
    head, body, problem = bb.frontmatter(text)
    if problem:
        return Found(
            hint if hint in (SKILL, SUBAGENT) else SKILL,
            False,
            name=clean_name(SKILL, "" if stem.lower() == "skill" else stem),
            text=body,
            files=files,
            note=f"LUMINA can't read the lines at its top: {problem}.",
        )
    if head and (head.get("name") or head.get("description")):
        kind = SUBAGENT if "tools" in head else SKILL
        return Found(
            kind,
            bool(head.get("name") and head.get("description")),
            name=clean_name(kind, str(head.get("name") or "") or stem),
            description=str(head.get("description") or "").strip(),
            text=body.strip("\n"),
            files=files,
        )
    kind = hint if hint in (SKILL, DOC, SUBAGENT) else SKILL if "skill" in stem.lower() else DOC
    raw = name if kind == DOC else "" if stem.lower() == "skill" else stem
    return Found(
        kind, False, name=clean_name(kind, raw), text=text if kind == DOC else body, files=files
    )


def _recognize_script(stem: str, text: str, files: dict[str, str]) -> Found:
    found = Found(SCRIPT, True, name=clean_name(SCRIPT, stem), text=text, files=files)
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError) as exc:
        line = getattr(exc, "lineno", None)
        found.note = "Python can't read this script" + (f" (line {line})." if line else ".")
        return found
    doc = (ast.get_docstring(tree) or "").strip()
    found.description = " ".join(doc.split("\n\n")[0].split())[:1000]
    found.args = _argparse_args(tree)
    return found


def _argparse_args(tree: ast.AST) -> list[bb.ScriptArg]:
    """The ``--options`` a script asks argparse for. LUMINA passes inputs the same way."""
    out: dict[str, bb.ScriptArg] = {}
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_argument"
        ):
            continue
        said = [a.value for a in node.args if isinstance(a, ast.Constant)]
        name = next((v[2:] for v in said if isinstance(v, str) and v.startswith("--")), "")
        if not bb.ARG_NAME.match(name) or name in out or len(out) >= MAX_FOUND_ARGS:
            continue
        given = {k.arg: k.value for k in node.keywords if k.arg}
        kind = given.get("type")
        typed = kind.id if isinstance(kind, ast.Name) else getattr(kind, "attr", "")
        out[name] = bb.ScriptArg(
            name=name,
            type="boolean"
            if _constant(given.get("action")) in ("store_true", "store_false")
            else ARG_TYPES.get(typed, "string"),
            required=_constant(given.get("required")) is True,
            description=str(_constant(given.get("help")) or ""),
        )
    return list(out.values())


def _constant(node: ast.AST | None) -> Any:
    return node.value if isinstance(node, ast.Constant) else None


def _main_name(files: dict[str, str]) -> dict[str, str]:
    """``skill.md`` is a SKILL.md too: the agent looks for that name."""
    if "SKILL.md" in files:
        return files
    return {("SKILL.md" if p.lower() == "skill.md" else p): t for p, t in files.items()}


def _recognize_zip(name: str, data: bytes) -> Found:
    texts, folder = bb.zip_texts(data)
    texts = _main_name(texts)
    stem = folder or PurePosixPath(name).stem
    if "SKILL.md" in texts:
        found = _recognize_file("SKILL.md", texts["SKILL.md"], SKILL)
        found = replace(found, kind=SKILL, files=texts)
        found.name = found.name or clean_name(SKILL, stem)
        return found
    if len(texts) == 1:
        [(path, text)] = texts.items()
        return _recognize_file(PurePosixPath(path).name, text)
    if "manifest.yaml" in texts and any(p.endswith(".py") for p in texts):
        return _recognize_manifest(stem, texts)
    return _recognize_several(texts)


def _recognize_manifest(stem: str, texts: dict[str, str]) -> Found:
    problems: list[bb.Problem] = []
    try:
        head = yaml.safe_load(texts["manifest.yaml"])
    except yaml.YAMLError:
        head = None
    name = str(head.get("name") or "") if isinstance(head, dict) else ""
    name = name or clean_name(SCRIPT, stem)
    folder = f"scripts/{name}"
    script = bb.parse_script({f"{folder}/{p}": t for p, t in texts.items()}, folder, problems)
    main = next(iter(sorted(p for p in texts if p.endswith(".py"))))
    if script is None:
        found = _recognize_script(PurePosixPath(main).stem, texts[main], texts)
        return replace(found, name=name, sure=False, note=problems[0].message + ".")
    main = script.script.rsplit("/", 1)[1]
    return Found(
        SCRIPT,
        True,
        name=script.name,
        description=script.description,
        text=texts[main],
        files=texts,
        args=script.args,
    )


def _recognize_several(texts: dict[str, str]) -> Found:
    """A zip of a whole setup, of several skills in a folder each, or of documents."""
    out: dict[str, str] = {}
    skills = {p.rsplit("/", 1)[0] for p in texts if p.lower().endswith("/skill.md")}
    skills = {s for s in skills if s.split("/")[0] not in bb.TOP_LEVEL}
    known = any(p == "AGENTS.md" or p.split("/")[0] in bb.TOP_LEVEL for p in texts)
    for path, text in texts.items():
        folder = next((s for s in skills if path.startswith(s + "/")), None)
        if folder is not None:
            main = next(p for p in texts if p.lower() == f"{folder}/skill.md".lower())
            called = str(_head(texts[main]).get("name") or "") or folder.rsplit("/", 1)[-1]
            rel = path[len(folder) + 1 :]
            rel = "SKILL.md" if rel.lower() == "skill.md" else rel
            out[bb.clean_path(f"skills/{clean_name(SKILL, called)}/{rel}")] = text
        elif path == "AGENTS.md" or path.split("/")[0] in bb.TOP_LEVEL:
            out[bb.clean_path(path)] = text
        else:
            out[bb.clean_path(f"docs/{path}")] = text
    return Found(SEVERAL, known or bool(skills), files=out)


# -- writing one ---------------------------------------------------------------------------
@dataclass
class Spec:
    """What someone wants an item to be. What is None stays as it is now."""

    kind: str
    name: str = ""
    description: str | None = None
    text: str | None = None  # what the agent reads, without the header
    files: dict[str, str] | None = None  # replaces all files of the item
    args: list[bb.ScriptArg] | None = None


def check_name(kind: str, raw: str) -> str:
    name = raw.strip()
    if kind == INSTRUCTIONS:
        return ""
    if not name:
        raise Invalid("Give it a name.")
    if kind == DOC:
        path = bb.clean_path(f"docs/{name}")
        return path.removeprefix("docs/")
    if kind == SCRIPT:
        if not bb.TOOL_NAME.match(name):
            raise Invalid(
                "The name of a script has small letters, digits and _, and starts with a letter, "
                "such as decode_dlt."
            )
        return name
    if not bb.NAME.match(name) or len(name) > 64:
        raise Invalid("The name has small letters, digits and single -, such as uplink-sessions.")
    if kind == SUBAGENT and name == "general-purpose":
        raise Invalid("The name general-purpose is taken. Choose another one.")
    return name


def build(spec: Spec, files: dict[str, str]) -> dict[str, str]:
    """All files of the item, as they will be in the bundle. ``files`` is the bundle now."""
    if spec.kind not in KINDS:
        raise Invalid("That is not a kind of thing an agent setup has.")
    name = check_name(spec.kind, spec.name)
    root = root_of(spec.kind, name)
    given = {bb.clean_path(p): bb.decode_text(t.encode(), p) for p, t in _given(spec, root)}
    now = given or {p: files[p] for p in paths_of(files, spec.kind, name)}
    match spec.kind:
        case "instructions":
            text = spec.text if spec.text is not None else now.get(root, "")
            now = {root: text} if text.strip() else {}
        case "doc":
            now = {root: spec.text if spec.text is not None else now.get(root, "")}
        case "script":
            now = _build_script(spec, name, root, now)
        case _:
            now = _build_with_header(spec, name, main_of(spec.kind, name), now)
    return {p: bb.decode_text(t.encode(), p) for p, t in now.items()}


def _given(spec: Spec, root: str) -> Iterable[tuple[str, str]]:
    """The uploaded files, at the place the kind has for them."""
    if not spec.files:
        return []
    if spec.kind in (SKILL, SCRIPT):
        named = _main_name(spec.files) if spec.kind == SKILL else spec.files
        if spec.kind == SKILL and "SKILL.md" not in named:
            if len(named) > 1:
                raise Invalid("A skill of more than one file needs a SKILL.md at the top.")
            named = {"SKILL.md": next(iter(named.values()))}
        return [(root + p, t) for p, t in named.items()]
    if len(spec.files) > 1:
        raise Invalid(f"One {WORDS[spec.kind]} is one file. This upload has {len(spec.files)}.")
    return [(root, next(iter(spec.files.values())))]


def _build_with_header(spec: Spec, name: str, main: str, now: dict[str, str]) -> dict[str, str]:
    old = now.get(main, "")
    head, body, problem = bb.frontmatter(old)
    head = dict(head or {})
    text = body.strip("\n") if spec.text is None else spec.text.strip("\n")
    description = (
        str(head.get("description") or "") if spec.description is None else spec.description
    ).strip()
    if not description:
        raise Invalid("Say when the agent uses it: it decides by that line.")
    if len(description) > 1024:
        raise Invalid("Say when the agent uses it in at most 1,024 characters.")
    if not text.strip():
        raise Invalid("Write what the agent should do or know. There is no text yet.")
    same = (
        not problem
        and head.get("name") == name
        and str(head.get("description") or "").strip() == description
        and text == body.strip("\n")
    )
    if same:  # an uploaded file stays exactly as it was
        return now
    head = {"name": name, "description": description} | {
        k: v for k, v in head.items() if k not in ("name", "description")
    }
    return {**now, main: f"---\n{_yaml(head)}---\n{text}\n"}


def _build_script(spec: Spec, name: str, root: str, now: dict[str, str]) -> dict[str, str]:
    path = root + "manifest.yaml"
    try:
        head = yaml.safe_load(now.get(path, "")) or {}
    except yaml.YAMLError:
        head = {}
    head = dict(head) if isinstance(head, dict) else {}
    scripts = sorted(p.removeprefix(root) for p in now if p.endswith(".py"))
    script = str(head.get("script") or "")
    if script not in scripts:
        if len(scripts) > 1:
            raise Invalid("Several Python files: the manifest.yaml has to say which one to start.")
        script = scripts[0] if scripts else f"{name}.py"
    text = now.get(root + script, "") if spec.text is None else spec.text
    if not text.strip():
        raise Invalid("There is no Python in it yet.")
    description = (
        str(head.get("description") or "") if spec.description is None else spec.description
    )
    if not description.strip():
        raise Invalid("Say what the script does: the agent decides by that line.")
    args = head.get("args") or [] if spec.args is None else [_arg(a) for a in spec.args]
    new = {
        **head,
        "name": name,
        "description": description.strip(),
        "script": script,
        "args": args,
    }
    if not args:
        del new["args"]
    changed = new != head
    return {
        **now,
        root + script: text,
        path: _yaml(new) if changed or path not in now else now[path],
    }


def _arg(a: bb.ScriptArg) -> dict[str, Any]:
    out: dict[str, Any] = {"name": a.name, "type": a.type, "required": a.required}
    return out | ({"description": a.description} if a.description else {})


def _yaml(data: dict[str, Any]) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=1000)
