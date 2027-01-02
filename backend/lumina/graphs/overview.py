"""The code graph by folders and by log messages: where the parts of the software are."""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from lumina.graphs.query import GraphIndex, Statement

SEVERITY = ("F", "E", "W", "I", "D", "V")
TAGS = 6  # named for one folder
FOLDERS = 150  # listed at once
STATEMENTS = 20_000  # read at once, to look for texts in all of them
# The name of a constant: the graph doesn't say which tag it stands for.
CONSTANTS = ("TAG", "LOG_TAG", "LOGTAG", "mTag", "tag")
# Folders that say how code is stored and not what it is about.
PLACES = re.compile(
    r"^(src|sources?|inc|includes?|libs?|java|kotlin|cpp|c|main|app|code|impl|internal|private|"
    r"public|modules?|packages?|components?|com|org|net|de|core|common|base|utils?|api|"
    r"interfaces?|hal|services?|client|server|models?|views?|ui|data|domain|config|res)$",
    re.IGNORECASE,
)
# Folders whose code isn't the project's own work, or doesn't run in the product.
OTHERS = re.compile(
    r"^(\..*|third[_-]?party|3rd[_-]?party|external|extern|vendor|node_modules|deps|tests?|testing|"
    r"unittests?|mocks?|stubs?|examples?|samples?|docs?|tools?|scripts?|build|out|gen|generated)$",
    re.IGNORECASE,
)
PARTS = 30  # at most, that people start from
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

    def _below(self, path: str) -> list[str]:
        """The folders right below it that have code of the project."""
        level = path.count("/") + 1
        return [
            name
            for name in self.folders
            if name.startswith(path)
            and name.count("/") == level
            and not OTHERS.match(name.rstrip("/").rsplit("/", 1)[-1])
        ]

    def parts(self) -> list[tuple[str, Folder]]:
        """The parts of the software as its folders have them, each with a name for people. The
        biggest folder is split again and again, as long as the folders below it say what they
        are about. Nobody has checked this: it is what a skill can start from."""
        own = Counter("/".join(p.split("/")[:-1]) + "/" for p in self.files if "/" in p)

        def split(path: str) -> list[str]:
            below = self._below(path)
            while len(below) == 1 and not own[path]:  # only a place on the way
                path, below = below[0], self._below(below[0])
            said = [n for n in below if not PLACES.match(n.rstrip("/").rsplit("/", 1)[-1])]
            if len(said) < 2 or own[path] * 3 > self.folders[path].files:
                return [path]
            return below

        total = self.folders[""].files if self.folders else 0
        found = split("") if total else []
        whole: set[str] = set()  # looked at, and not split
        while todo := [p for p in found if p not in whole]:
            path = max(todo, key=lambda p: self.folders[p].files)
            into = split(path)
            small = own[path] and self.folders[path].files * 12 < total
            if small or into == [path] or len(found) + len(into) - 1 > PARTS:
                whole.add(path)
            else:
                found.remove(path)
                found += into
        named = [(_part_name(p), self.folders[p]) for p in sorted(found) if p]
        twice = Counter(name.casefold() for name, _ in named)
        return [
            (name if twice[name.casefold()] == 1 else f"{name} ({f.path.rstrip('/')})", f)
            for name, f in named
        ]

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

    def in_messages(self, texts: Iterable[str]) -> set[str]:
        """Which of these texts are in a log statement or its tag, in capitals or not. Reads the
        statements once, however many texts there are."""
        left = {t: t.lower() for t in texts}
        found: set[str] = set()
        last = -1
        while left:
            rows = self.graph.rows(
                "SELECT s, tag, text FROM logs WHERE s > ? ORDER BY s LIMIT ?", (last, STATEMENTS)
            )
            if not rows:
                break
            last = rows[-1][0]
            here = "\n".join(f"{tag}\n{text}" for _, tag, text in rows).lower()
            found |= {t for t, plain in left.items() if plain in here}
            left = {t: plain for t, plain in left.items() if t not in found}
        return found


def _escaped(text: str) -> str:
    """For LIKE."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _part_name(path: str) -> str:
    """The last folder that says what it is about: Detect of perception/detect/src/."""
    steps = path.rstrip("/").split("/")
    said = next((s for s in reversed(steps) if not PLACES.match(s)), steps[-1])
    text = re.sub(r"[_\-.]+", " ", said).strip()
    return text[:1].upper() + text[1:]


def _line(f: Folder, name: str) -> str:
    out = f"{name} · {f.files:,} files, {f.functions:,} functions"
    if f.logs:
        out += f", {f.logs:,} log statements"
    if f.tags:
        said = ", ".join(t for t, _ in f.tags.most_common(TAGS))
        more = f" and {len(f.tags) - TAGS} more" if len(f.tags) > TAGS else ""
        out += f" · tags {said}{more}"
    return out
