"""The source code as one turn of the agent sees it: places in it by a reference of the code graph
or by path and line, and the lines that a report cites.

LUMINA asks before every step if the agent may still read it and which folders stay out, so what a
LUMINA Admin changes counts at once.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

from lumina.graphs.query import GraphIndex, Node, parse_ref
from lumina.source import extent
from lumina.source.folder import is_out
from lumina.source.store import SourceStore

AROUND = 30  # lines before and after a line that belongs to no function
MOVED = 400  # lines around its place in the graph where a function is looked for by name
_PLACE = re.compile(r"^(?P<path>.+?)(?::L?(?P<a>\d+)(?:\s*-\s*L?(?P<b>\d+))?)?$")
CODE_REF = re.compile(r"^code:(?P<path>[^:\n][^\n]*?):(?P<a>\d+)(?:-(?P<b>\d+))?$")
TURNED_OFF = "a LUMINA Admin has turned the source code off, so nothing of it can be read any more"


class NoPlace(Exception):
    """Nothing to show there; the text says why and what to do."""


@dataclass
class Place:
    path: str
    lines: list[str]  # of the whole file
    first: int
    last: int
    node: Node | None = None  # the function or class it shows
    line: int = 0  # the line that was asked for, inside it
    note: str = ""


class SourceCode:
    """``may_read``: the folders that stay out now, or None when the source code is off."""

    def __init__(
        self,
        store: SourceStore,
        graph: GraphIndex,
        label: str,
        fits: bool,
        may_read: Callable[[], frozenset[str] | None],
    ) -> None:
        self.store, self.graph, self.label, self.fits = store, graph, label, fits
        self.may_read = may_read
        self._out: frozenset[str] = frozenset()
        store.left_out = lambda: self._out

    def allowed(self) -> bool:
        out = self.may_read()
        if out is None:
            return False
        self._out = out
        return True

    def close(self) -> None:
        self.store.close()

    # -- finding a place ----------------------------------------------------------------------
    def place(self, where: str) -> Place:
        """``graph:<node id>``, or ``<path>``, ``<path>:<line>``, ``<path>:<first>-<last>``."""
        where = where.strip().strip("`\"'").strip()
        if where.startswith("graph:"):
            return self._node(where)
        m = _PLACE.match(where.removeprefix("code:"))
        if m is None:
            raise NoPlace("Give a reference of the code graph, or a path with lines.")
        path, lines = self._file(m["path"])
        many = len(lines)
        if m["a"] is None:
            return Place(path, lines, 1, many)
        a = int(m["a"])
        if a < 1 or a > many:
            raise NoPlace(f"{path} has {many:,} lines, so there is no line {a:,}.")
        if m["b"] is not None:
            b = int(m["b"])
            if b < a:
                raise NoPlace(f"{a}-{b}: the first line comes first.")
            return Place(path, lines, a, min(b, many))
        node, first, last = self.function_of(path, lines, a)
        if node is not None:
            return Place(path, lines, first, last, node, a)
        return Place(path, lines, max(a - AROUND, 1), min(a + AROUND, many), line=a)

    def _file(self, path: str) -> tuple[str, list[str]]:
        path = path.replace("\\", "/").removeprefix("./").strip("/ ")
        if (file := self.store.file(path)) is not None:
            return file.path, file.lines
        if is_out(path, self._out):
            raise NoPlace(
                f"A LUMINA Admin keeps the folder of {path} from the agent. You can't read it: "
                "say so under gaps if it matters."
            )
        found = self.store.named(path)
        if len(found) == 1 and (file := self.store.file(found[0])) is not None:
            return file.path, file.lines
        if found:
            raise NoPlace(f"{path} can be any of these: " + ", ".join(found))
        if path and self.store.has_folder(path + "/"):
            raise NoPlace(
                f"{path} is a folder. graph_tree lists its files; code_search looks inside it."
            )
        same = self.store.named(path.rsplit("/", 1)[-1])
        raise NoPlace(
            f"There is no file {path!r} in the source code."
            + (f" Files with that name: {', '.join(same)}." if same else "")
            + " LUMINA copies no pictures, no other binary files and no keys."
        )

    def _node(self, ref: str) -> Place:
        node_id, line = parse_ref(ref)
        node = self.graph.node(node_id)
        if node is None:
            raise NoPlace(
                f"There is no node {ref!r} in the graph. Use a reference exactly as the graph "
                "tools print it, or a path with lines."
            )
        if not node.file:
            raise NoPlace(f"{node.title} is not part of this code base, so there is no source.")
        path, lines = self._file(node.file)
        if node.kind == "file" or node.line is None:
            return Place(path, lines, 1, len(lines), node, line or 0)
        start = self._starts(node, lines)
        if start is None:
            raise NoPlace(
                f"{node.title} isn't at line {node.line} of {path}, nor near it: this source code "
                f'is of other code than the graph. Look for it: code_search("{node.name}").'
            )
        note = ""
        if start != node.line:
            note = f"The graph has it at line {node.line}; here it is at line {start}."
        first, last = self._extent(node, lines, start)
        return Place(path, lines, first, last, node, line or 0, note)

    def _starts(self, node: Node, lines: list[str]) -> int | None:
        """Where the function is. Only in code that isn't the graph's it can be somewhere else."""
        at = node.line or 1
        name = re.compile(rf"\b{re.escape(node.name.removesuffix('()'))}\b")
        if self.fits or any(name.search(x) for x in lines[at - 1 : at + 3]):
            return at if at <= len(lines) else None
        near = [
            n
            for n in range(max(at - MOVED, 1), min(at + MOVED, len(lines)) + 1)
            if (m := name.search(lines[n - 1])) and lines[n - 1][m.end() :].lstrip()[:1] in "(:{"
        ]
        return min(near, key=lambda n: abs(n - at)) if near else None

    def _extent(self, node: Node, lines: list[str], start: int) -> tuple[int, int]:
        after = self.graph.start_after(node.file, start) if node.kind == "function" else None
        return extent.start_of(lines, start), extent.end_of(lines, start, node.lang, after)

    def function_of(self, path: str, lines: list[str], line: int) -> tuple[Node | None, int, int]:
        """The function that a line is in, with its first and last line."""
        node = self.graph.function_at(path, line) if self.fits else None
        if node is None or node.kind != "function" or node.line is None:
            return None, 0, 0
        first, last = self._extent(node, lines, node.line)
        return (node, first, last) if line <= last else (None, 0, 0)

    # -- what a report cites -------------------------------------------------------------------
    def cited(
        self, path: str, first: int, last: int, line: int
    ) -> tuple[list[str], int, Node | None]:
        """Lines of a file, how many it has, and the function that ``line`` is in."""
        file = self.store.file(path)
        if file is None:
            raise NoPlace(
                "no such file in the source code that you may read. Give the path as code_read "
                "prints it"
            )
        many = len(file.lines)
        node = self.function_of(path, file.lines, line)[0] if line <= many else None
        return file.lines[first - 1 : last], many, node
