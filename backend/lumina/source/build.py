"""Making LUMINA's copy of a folder, and comparing it with a version of the code graph.

The graph knows on which line each log statement is. When nearly all of them are on that line in
the folder too, both are the same code. That also works where there is no commit to compare.
"""

import json
import re
import sqlite3
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from lumina.source import folder as fd
from lumina.source.store import Writer, count_lines

# Shares are only for this decision; people see the two numbers. A few statements are never found:
# Graphify gives some calls that go over several lines another line.
SAME_COMMIT = 0.90  # of the log statements, when folder and graph name the same commit
NO_COMMIT = 0.98  # when one of them names none; with two different commits it has to be all of them
FEW = 20  # with fewer log statements the functions are compared too
AHEAD = 8  # lines a log call may go on for
SHOWN_LEFT = 200  # names in the list of files that stay out
TREE_DEPTH = 6
TREE_MOST = 4_000
TICK_SECONDS = 1.5

_IDENT = re.compile(r"[A-Za-z_]\w*")


class Stopped(Exception):
    """Somebody started another check, or the project is gone."""


@dataclass
class Found:
    """What a look at the folder showed. Kept with the copy, and shown to admins."""

    files: int = 0  # text files, without the folders that stay out
    lines: int = 0
    size: int = 0  # bytes of the copy
    all_files: int = 0  # everything in the folder
    statements: int = 0  # of the graph
    on_line: int = 0  # those that are on their line in the folder
    what: str = "log statements"  # what was compared
    graph_files: int = 0
    graph_files_here: int = 0
    commit: str = ""
    commit_day: str = ""
    graph_commit: str = ""
    same_commit: bool | None = None  # None: one of them isn't known
    fits: bool = False
    hint: str = ""  # a folder that would fit better
    digest: str = ""
    # Folder -> [files, lines, bytes in the copy] of the text files in it and below. The bytes are
    # an estimate for folders that aren't copied.
    tree: dict[str, list[int]] = field(default_factory=dict)
    left: dict[str, int] = field(default_factory=dict)  # reason -> files that always stay out
    left_names: list[list[Any]] = field(default_factory=list)  # [path, reason, size]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


Tick = Callable[[str, int, int], None]


def make(
    source: Path,
    graph_index: Path,
    copy: Path,
    *,
    graph_commit: str = "",
    left_out: frozenset[str] = frozenset(),
    tick: Tick = lambda stage, done, total: None,
) -> Found:
    """Read the folder, compare it with the graph and write the copy to ``copy``. Raises
    :class:`folder.CantRead` when LUMINA can't read the folder. ``tick`` may raise to stop it."""
    fd.look(source)
    tick("read", 0, 0)
    found = Found(graph_commit=graph_commit)
    commit = fd.commit_of(source)
    found.commit, found.commit_day = commit.id, commit.day
    if commit.id and graph_commit:
        n = min(len(commit.id), len(graph_commit))
        found.same_commit = commit.id[:n].lower() == graph_commit[:n].lower()
    wanted = _Wanted(graph_index)
    found.graph_files = len(wanted.files)
    writer = Writer(copy)
    tree: dict[str, list[int]] = {}
    left: Counter[str] = Counter()
    names: dict[str, list[list[Any]]] = {}
    told = time.monotonic()
    try:
        for f in fd.files(source):
            found.all_files += 1
            if time.monotonic() - told > TICK_SECONDS:
                told = time.monotonic()
                tick("compare" if found.files else "read", found.all_files, 0)
            data = fd.read(f)
            if data is None:
                left[f.left_out] += 1
                if len(rows := names.setdefault(f.left_out, [])) < SHOWN_LEFT:
                    rows.append([f.path or "/", f.left_out, f.size])
                continue
            wanted.look(f.path, data)
            lines = count_lines(data)
            out = fd.is_out(f.path, left_out)
            packed = len(data) // 4 if out else writer.add(f.path, data)
            if not out:
                found.files += 1
                found.lines += lines
                found.size += packed
            _count(tree, f.path, lines, packed)
        tick("finish", found.all_files, 0)
        found.statements, found.on_line, found.what = wanted.result()
        found.graph_files_here = wanted.here
        found.fits = _fits(found)
        if not found.fits and wanted.here * 2 < len(wanted.files):
            found.hint = _hint(source, wanted)
        found.tree = _small_tree(tree)
        found.left = dict(left)
        # First the ones somebody may want to know about.
        order = (fd.KEY, fd.CERTIFICATE, fd.NO_RIGHT, fd.TOO_BIG, fd.LINK, fd.NOT_TEXT)
        found.left_names = [row for r in order for row in names.get(r, [])][:SHOWN_LEFT]
        found.digest = writer.finish(
            {"commit": found.commit, "commit_day": found.commit_day, "fits": found.fits}
        )
        found.size = copy.stat().st_size
    except BaseException:
        writer.abort()
        raise
    finally:
        wanted.close()
    return found


def _count(tree: dict[str, list[int]], path: str, lines: int, size: int) -> None:
    at, depth = path.find("/"), 0
    while at >= 0 and depth < TREE_DEPTH:
        row = tree.setdefault(path[: at + 1], [0, 0, 0])
        row[0] += 1
        row[1] += lines
        row[2] += size
        at = path.find("/", at + 1)
        depth += 1
    if depth == 0:
        row = tree.setdefault("", [0, 0, 0])  # the files that are in no folder
        row[0] += 1
        row[1] += lines
        row[2] += size


def _small_tree(tree: dict[str, list[int]]) -> dict[str, list[int]]:
    """The folders for the ticks, the deepest ones left away when there are too many."""
    for depth in range(TREE_DEPTH, 0, -1):
        if len(tree) <= TREE_MOST or depth == 1:
            break
        tree = {k: v for k, v in tree.items() if k.count("/") < depth}
    return dict(sorted(tree.items()))


def _fits(found: Found) -> bool:
    if not found.statements:
        return bool(found.same_commit)
    if found.same_commit is False:
        return found.on_line == found.statements
    share = found.on_line / found.statements
    return share >= (SAME_COMMIT if found.same_commit else NO_COMMIT)


class _Wanted:
    """What the graph says is on which line."""

    def __init__(self, index: Path) -> None:
        self.db = sqlite3.connect(f"file:{index}?mode=ro", uri=True)
        self.files = {
            p for (p,) in self.db.execute("SELECT path FROM files WHERE lang != '' OR logs > 0")
        }
        self.statements = self._count("logs WHERE line IS NOT NULL")
        self.functions = self._count("nodes WHERE kind = 'function' AND line IS NOT NULL")
        self.on_line = self.functions_on_line = self.here = 0

    def _count(self, what: str) -> int:
        return int(self.db.execute(f"SELECT count(*) FROM {what}").fetchone()[0])

    def close(self) -> None:
        self.db.close()

    def look(self, path: str, data: bytes) -> None:
        if path not in self.files:
            return
        self.here += 1
        lines = data.decode("utf-8", "replace").split("\n")
        for line, call, pieces in self.db.execute(
            "SELECT line, call, pieces FROM logs WHERE file = ? AND line IS NOT NULL", (path,)
        ):
            self.on_line += _is_there(lines, line, call, json.loads(pieces))
        for line, name in self.db.execute(
            "SELECT line, name FROM nodes WHERE file = ? AND kind = 'function' "
            "AND line IS NOT NULL",
            (path,),
        ):
            short = name.rsplit("::", 1)[-1].rsplit(".", 1)[-1]
            near = "\n".join(lines[max(line - 1, 0) : line + 3])
            self.functions_on_line += short in near

    def result(self) -> tuple[int, int, str]:
        if self.statements >= FEW or not self.functions:
            return self.statements, self.on_line, "log statements"
        if not self.statements:
            return self.functions, self.functions_on_line, "functions"
        return (
            self.statements + self.functions,
            self.on_line + self.functions_on_line,
            "log statements and functions",
        )


def _is_there(lines: list[str], line: int, call: str, pieces: list[str]) -> bool:
    if not 1 <= line <= len(lines):
        return False
    first = lines[line - 1]
    names = _IDENT.findall(call)
    if names and names[0] not in first and names[-1] not in first:
        return False
    words = [w for p in pieces for w in re.findall(r"\w{3,}", p)]
    if not words:
        return bool(names) or bool(first.strip())
    around = "\n".join(lines[line - 1 : line - 1 + AHEAD])
    return max(words, key=len) in around


def _hint(source: Path, wanted: _Wanted) -> str:
    """The graph's paths start one folder higher or lower than this one: which one would fit?"""
    paths = sorted(wanted.files)[:: max(len(wanted.files) // 20, 1)][:20]
    tries: list[Path] = [source.parent, source.parent.parent]
    try:
        tries += sorted(p for p in source.iterdir() if p.is_dir() and not p.is_symlink())[:200]
    except OSError:
        return ""
    best, most = "", max(sum((source / p).is_file() for p in paths), len(paths) // 2)
    for folder in tries:
        try:
            here = sum((folder / p).is_file() for p in paths)
        except OSError:
            continue
        if here > most:
            best, most = str(folder), here
    return best
