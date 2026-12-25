"""``graph.md``: the map of a graph version that the agent reads first (G-10).

A header, a folder tree with counts instead of file names (single-child folder chains
are joined, so ``app/src/main/java/com/acme`` is one line), the main components, and the
logging calls found. No fixed size cap for now; the tree goes two levels below the
first folder that branches, three when that stays short.
"""

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from lumina.graphs.query import GraphIndex

MANY_LOGS = 0.15  # a folder with this share of all log statements is marked
MAX_TREE_LINES = 300


@dataclass
class Header:
    project: str
    number: int
    code_date: str
    software_version: str
    graphify_version: str
    built_at_commit: str
    notes: str = ""


@dataclass
class _Dir:
    files: int = 0
    functions: int = 0
    logs: int = 0


def _tree(files: list[tuple[str, str, int, int, int]], depth: int) -> list[tuple[str, _Dir, int]]:
    dirs: dict[str, _Dir] = defaultdict(_Dir)
    children: dict[str, set[str]] = defaultdict(set)
    for path, _lang, _nodes, functions, logs in files:
        parts = path.split("/")[:-1]
        for i in range(len(parts) + 1):
            key = "/".join(parts[:i])
            d = dirs[key]
            d.files += 1
            d.functions += functions
            d.logs += logs
            if i < len(parts):
                children[key].add("/".join(parts[: i + 1]))
    out: list[tuple[str, _Dir, int]] = []

    def walk(key: str, parent: str, level: int) -> None:
        name = key
        # Join single-child chains: a/b/c with no files of its own in a and b.
        while (
            len(children[name]) == 1 and dirs[name].files == dirs[next(iter(children[name]))].files
        ):
            name = next(iter(children[name]))
        if name:
            shown = name[len(parent) + 1 :] if parent else name
            out.append((shown, dirs[name], level))
        if level >= depth:
            return
        for child in sorted(children[name]):
            walk(child, name, level + 1)

    walk("", "", 0)
    return out


def _count(n: int, word: str) -> str:
    return f"{n:,} {word}" if n == 1 else f"{n:,} {word}s"


def render(graph: GraphIndex, head: Header) -> str:
    meta = graph.meta()
    st: dict[str, Any] = meta.get("stats", {})
    files = graph.all_files()
    total_logs = st.get("log_statements", 0) or 0
    lines = [
        f"# Code graph: {head.project}, v{head.number}",
        "",
        f"- Code date: {head.code_date}; software version: {head.software_version or 'not given'}",
        f"- Built by Graphify {head.graphify_version or '?'}"
        + (f" at commit {head.built_at_commit[:12]}" if head.built_at_commit else ""),
        f"- {st.get('files', 0):,} files, {st.get('functions', 0):,} functions, "
        f"{total_logs:,} log statements",
    ]
    langs = st.get("langs", {})
    log_langs = st.get("log_langs", {})
    if langs:
        lines.append(
            "- Languages (nodes · log statements): "
            + "; ".join(
                f"{lang} {n:,} · {log_langs.get(lang, 0):,}"
                for lang, n in sorted(langs.items(), key=lambda kv: -kv[1])
            )
        )
    lines += [
        "",
        "The graph holds code and log statements only (no docs). It shows what the code can",
        "do and what it would log; only the logs show what ran.",
        "",
        "## Folders",
        "",
        "Files · functions · log statements. ★ = many log statements (where runtime logs",
        "come from). Open a folder with graph_tree(path).",
        "",
    ]
    tree = _tree(files, 3)
    if len(tree) > MAX_TREE_LINES:
        tree = _tree(files, 2)
    for name, d, level in tree:
        star = " ★" if total_logs and d.logs >= total_logs * MANY_LOGS else ""
        lines.append(
            f"{'  ' * (level - 1)}- {name}/  {_count(d.files, 'file')} · "
            f"{_count(d.functions, 'function')} · {_count(d.logs, 'log')}{star}"
        )
    lines += ["", "## Main components", ""]
    for c, name, size in graph.top_communities(15):
        top = ", ".join(n.title for n, _ in graph.top_nodes(3, community=c))
        lines.append(f"- {name} ({size:,} nodes; community {c}): {top}")
    lines += ["", "## Logging calls found", ""]
    for lang, calls in sorted(st.get("log_calls", {}).items()):
        top = ", ".join(f"`{call}` {n:,}" for call, n in list(calls.items())[:12])
        lines.append(f"- {lang}: {top}")
    if not st.get("log_calls"):
        lines.append("- none")
    if head.notes.strip():
        lines += ["", "## Notes from the Graph Manager", "", head.notes.strip()]
    return "\n".join(lines) + "\n"
