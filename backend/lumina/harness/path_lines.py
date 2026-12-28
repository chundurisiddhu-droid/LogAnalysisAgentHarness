"""The expected path and the logs: which lines each step should print, and who has them.

A step of the expected path (``fault_tree_set_path``) names a function of the code graph. LUMINA
takes the log statements of that function, or the ones the agent names, and counts the lines that
each can have printed: in the logs with the problem, and apart from them in the good run. The
agent, the page and the report get the same numbers, so nobody has to search line by line whether
a step can be seen at all.

A line shows that the code ran, not that it worked; a missing one proves nothing. So the counts are
pointers next to a step's status, and never set it.
"""

from collections.abc import Callable, Collection
from typing import Any

from lumina.fta import tree as ft
from lumina.graphs import logcalls
from lumina.graphs.query import GraphIndex, Statement, parse_ref
from lumina.harness import codelines
from lumina.harness.logindex import LogIndex

MOST_LINES = 12  # expected lines of one step


class PathLines:
    """Fills the expected lines of a path. ``logs`` is None when there are no log files."""

    def __init__(
        self,
        graph: GraphIndex | None,
        logs: Callable[[], LogIndex] | None,
        good_runs: Callable[[], Collection[str]] = tuple,
    ) -> None:
        self.graph, self.logs, self.good_runs = graph, logs, good_runs
        self._counted: dict[tuple[str, tuple[str, ...]], codelines.Counted] = {}
        self._marks: frozenset[str] | None = None

    # -- which lines ------------------------------------------------------------------------
    def expected(self, stage: dict[str, Any]) -> tuple[list[ft.ExpectedLine], str]:
        """The lines this step should print, or what is wrong with the ones the agent named."""
        named = stage.get("lines")
        if named is None or named == []:
            return self._of_function(str(stage.get("graph_ref") or "")), ""
        if not isinstance(named, list):
            return [], 'lines is a list: ["graph:<node id>:L<line>", or the text of the line]'
        out = []
        for item in named[:MOST_LINES]:
            if isinstance(item, dict):  # as /notes/fault-tree.json has it
                item = item.get("statement") or item.get("text")
            text = str(item or "").strip()
            if not text:
                continue
            if not text.startswith("graph:"):
                out.append(ft.ExpectedLine(text=text[:600]))
                continue
            if self.graph is None:
                return [], f"{text} is a code node, and there is no code graph. Give the text."
            _, statement, problem = self.graph.resolve(text)
            if statement is None:
                return [], problem or f"{text} is no log statement: cite one as graph:<id>:L<line>"
            out.append(_line(statement))
        return out, ""

    def _of_function(self, ref: str) -> list[ft.ExpectedLine]:
        if self.graph is None or not ref:
            return []
        _, at = parse_ref(ref)
        if at is not None:
            _, statement, _ = self.graph.resolve(ref)
            return [_line(statement)] if statement else []
        node = self.graph.node(ref)
        return [_line(s) for s in self.graph.statements_of(node, MOST_LINES)] if node else []

    # -- counting ---------------------------------------------------------------------------
    def count(self, lines: list[ft.ExpectedLine]) -> None:
        """How many lines the logs have of each expected line."""
        if not lines:
            return
        if self.logs is None:
            for ln in lines:
                ln.found, ln.good, ln.when = None, None, ""
            return
        index = self.logs()
        marks = frozenset(self.good_runs())
        if marks != self._marks:
            self._counted, self._marks = {}, marks
        failed = any(f.path not in marks for f in index.files())
        keys = [_key(ln, self.graph) for ln in lines]
        new = [k for k in dict.fromkeys(keys) if k not in self._counted]
        if new:
            found = codelines.count(index, [(text, list(pieces)) for text, pieces in new], marks)
            self._counted.update(zip(new, found, strict=True))
        for ln, key in zip(lines, keys, strict=True):
            c = self._counted[key]
            ln.found = c.count if failed else None
            ln.good = c.good if marks and c.count is not None else None
            ln.when = "; ".join(a if a == b else f"{a} to {b}" for a, b in c.spans)[:200]

    def refresh(self, tree: ft.Tree) -> bool:
        """Count again, for example after new files. Says whether something changed."""
        lines = [ln for s in tree.stages for ln in s.lines]
        before = [ln.model_dump() for ln in lines]
        self.count(lines)
        return before != [ln.model_dump() for ln in lines]


def _line(s: Statement) -> ft.ExpectedLine:
    return ft.ExpectedLine(text=s.text[:600], statement=s.ref, level=s.level[:8])


def _key(line: ft.ExpectedLine, graph: GraphIndex | None) -> tuple[str, tuple[str, ...]]:
    """What :func:`codelines.count` looks for."""
    if line.statement and graph is not None:
        _, statement, _ = graph.resolve(line.statement)
        if statement is not None:
            return statement.text, tuple(statement.pieces)
    parts = (" ".join(p.split()) for p in logcalls.PLACEHOLDER.split(line.text))
    return "", tuple(p for p in parts if p)


# -- for the agent ------------------------------------------------------------------------------
def _many(n: int | None) -> str:
    return "not counted" if n is None else f"{n:,} line" + ("" if n == 1 else "s")


def told(tree: ft.Tree) -> str:
    """The path with its lines, as the agent reads it after setting the path."""
    out = []
    for s in tree.stages:
        if not s.lines:
            continue
        out.append(f"{s.id} {s.component}.{s.function}")
        for ln in s.lines:
            counts = []
            if ln.found is not None:
                counts.append(_many(ln.found) + (f", {ln.when}" if ln.when else ""))
            if ln.good is not None:
                counts.append(f"in the good run: {_many(ln.good)}")
            name = f"{ln.statement} · " if ln.statement else ""
            level = f"{ln.level} · " if ln.level else ""
            out.append(f"   {name}{level}{ln.text[:200]}")
            if counts:
                out.append(f"     in the logs: {'; '.join(counts)}")
    if not out:
        return ""
    head = "What each step should print, and how many lines of the logs it can have printed:"
    if all(ln.found is None and ln.good is None for s in tree.stages for ln in s.lines):
        head = "What each step should print (the engineers can look for these lines):"
    tail = []
    if gone := ft.gone(tree):
        tail.append(
            f"In the good run and not in the logs with the problem: {', '.join(gone)}. The first "
            "of them is where to look."
        )
    if any(ln.found is not None for s in tree.stages for ln in s.lines):
        tail.append(
            "A line shows that the code ran, not that it worked; a missing line proves nothing. "
            "Read the lines before you set a step's status."
        )
    return "\n".join(["", head, *out, *tail])
