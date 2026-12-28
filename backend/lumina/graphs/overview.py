"""The code graph by folders and by log messages: where the parts of the software are."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from lumina.graphs.query import GraphIndex, Statement

SEVERITY = ("F", "E", "W", "I", "D", "V")
TAGS = 6  # named for one folder
FOLDERS = 150  # listed at once
# The name of a constant: the graph doesn't say which tag it stands for.
CONSTANTS = ("TAG", "LOG_TAG", "LOGTAG", "mTag", "tag")
# A macro of the project's own that takes the tag first: LOGE("NPU", "infer timeout ...").
OWN_TAG = re.compile(r'^\w+\(\s*"([A-Za-z][\w.\-]{1,30})"\s*,\s*"')


@dataclass
class Folder:
    path: str  # with a / at the end; "" is the whole project
    files: int = 0
    functions: int = 0
    logs: int = 0
    tags: Counter[str] = field(default_factory=Counter)


def _parents(path: str) -> list[str]:
    parts = path.split("/")[:-1]
    return ["", *("/".join(parts[: i + 1]) + "/" for i in range(len(parts)))]


class Overview:
    """Read once for a graph; a graph has at most tens of thousands of files."""

    def __init__(self, graph: GraphIndex) -> None:
        self.graph = graph
        self.folders: dict[str, Folder] = {}
        self.files: set[str] = set()
        for path, _, _, functions, logs in graph.all_files():
            if not path:
                continue
            self.files.add(path)
            for name in _parents(path):
                here = self.folders.setdefault(name, Folder(name))
                here.files += 1
                here.functions += functions
                here.logs += logs
        self.tags: dict[str, Counter[str]] = defaultdict(Counter)  # tag -> folder of its files
        found = graph.rows(
            "SELECT tag, file, count(*) FROM logs WHERE tag != '' GROUP BY tag, file"
        )
        own = graph.rows(
            "SELECT text, file FROM logs WHERE tag = '' AND text LIKE '%(%\"%\"%,%\"%'"
        )
        found += [(m[1], path, 1) for text, path in own if (m := OWN_TAG.match(text))]
        for tag, path, n in found:
            if tag in CONSTANTS:
                continue
            for name in _parents(path):
                if name in self.folders:
                    self.folders[name].tags[tag] += n
            self.tags[tag][path] += n

    def clean(self, path: str) -> str | None:
        """The folder (or file) as the graph writes it, or None when it isn't there."""
        path = path.strip().replace("\\", "/").removeprefix("./").strip("/")
        if path in self.files:
            return path
        return f"{path}/" if f"{path}/" in self.folders else None

    def sizes(self, paths: list[str]) -> Folder:
        """Some folders and files together."""
        out = Folder("")
        for path, _, _, functions, logs in self.graph.all_files():
            if any(path == p or (p.endswith("/") and path.startswith(p)) for p in paths):
                out.files += 1
                out.functions += functions
                out.logs += logs
        return out

    def listed(self, path: str, depth: int) -> str:
        top = "" if path.strip("/ .") == "" else self.clean(path)
        if top is None or top not in self.folders:
            return f"Error: there is no folder {path!r} in the graph."
        level = top.count("/")
        below = [
            f
            for name, f in self.folders.items()
            if name != top and name.startswith(top) and name.count("/") - level <= depth
        ]
        below.sort(key=lambda f: f.path)
        out = [_line(self.folders[top], top or "The whole project")]
        if len(below) > FOLDERS:  # the ones with the most code, still in their order
            kept = sorted(below, key=lambda f: -f.files)[:FOLDERS]
            out += [_line(f, f.path) for f in below if f in kept]
            out.append(
                f"and {len(below) - FOLDERS} smaller folders: ask for one folder, or less depth"
            )
        else:
            out += [_line(f, f.path) for f in below]
        here = [p for p in self.files if p.startswith(top) and "/" not in p[len(top) :]]
        if here:
            names = sorted(p[len(top) :] for p in here)
            more = f" and {len(names) - 40} more" if len(names) > 40 else ""
            out.append(f"Files in {top or 'the top folder'}: {', '.join(names[:40])}{more}")
        return "\n".join(out)

    def messages(
        self, folders: list[str], tags: list[str], text: str = "", limit: int = 80
    ) -> tuple[list[Statement], int]:
        """The log statements there, errors first, and how many there are. Folders and tags
        both count: a statement in one of the folders or with one of the tags."""
        where, args = [], []
        for path in folders:
            if path.endswith("/"):
                where.append("file LIKE ? ESCAPE '\\'")
                args.append(_escaped(path) + "%")
            else:
                where.append("file = ?")
                args.append(path)
        for tag in tags:
            where.append("(tag = ? OR (tag = '' AND text LIKE ? ESCAPE '\\'))")
            args += [tag, f'%("{_escaped(tag)}",%']
        sql = f"({' OR '.join(where)})" if where else "1 = 1"
        if text.strip():
            sql += " AND (text LIKE ? OR tag LIKE ?)"
            args += [f"%{text.strip()}%"] * 2
        rank = " ".join(f"WHEN '{s}' THEN {i}" for i, s in enumerate(SEVERITY))
        order = f"CASE level {rank} ELSE {len(SEVERITY)} END, file, line"
        total = self.graph.rows(f"SELECT count(*) FROM logs WHERE {sql}", args)[0][0]  # noqa: S608
        rows = self.graph.rows(
            "SELECT s, node, file, line, lang, call, level, tag, text, pieces FROM logs "
            f"WHERE {sql} ORDER BY {order} LIMIT ?",  # noqa: S608 (only fixed parts)
            [*args, limit],
        )
        return [self.graph._stmt(r) for r in rows], int(total)


def _escaped(text: str) -> str:
    """For LIKE."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _line(f: Folder, name: str) -> str:
    out = f"{name} · {f.files:,} files, {f.functions:,} functions"
    if f.logs:
        out += f", {f.logs:,} log statements"
    if f.tags:
        said = ", ".join(t for t, _ in f.tags.most_common(TAGS))
        more = f" and {len(f.tags) - TAGS} more" if len(f.tags) > TAGS else ""
        out += f" · tags {said}{more}"
    return out
