"""Read-only queries on a graph version's index: what the agent's graph tools use.

References: a code node is ``graph:<node id>``; a log statement is
``graph:<node id>:L<line>`` (the function that prints it, and its line).
"""

import json
import re
import sqlite3
import threading
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lumina.graphs import logcalls
from lumina.graphs.index import LOG_RELATION, STRUCTURAL, words

REF = re.compile(r"^graph:(?P<id>.+?)(?::L(?P<line>\d+))?$")
JAVA_FRAME = re.compile(r"\bat\s+([\w$.]+)\.([\w$<>]+)\(([\w$.\-]+):(\d+)\)")
FILE_LINE = re.compile(
    r"([\w./\\$-]+\.(?:java|kt|c|cc|cpp|cxx|h|hh|hpp|py|go|rs|js|ts|cs|swift|m|mm|scala))"
    r"(?:\s*[:(]\s*|\s+line\s+)(\d+)",
    re.IGNORECASE,
)
QUALIFIED = re.compile(r"\b[A-Za-z_][\w$]*(?:\.[A-Za-z_][\w$]*){1,12}\b")
CAMEL = re.compile(r"\b[A-Z][a-z0-9]+(?:[A-Z][A-Za-z0-9]*)+\b")
MAX_DF = 50_000
MAX_CANDIDATES = 2_000
MAX_FRONTIER = 20_000
NODE_COLS = "n, id, label, name, qual, kind, file, line, community, lang"


class GraphQueryError(Exception):
    pass


class PathTooWide(GraphQueryError):
    """The search for a path reached too many nodes to go on: whether there is one isn't known."""


@dataclass
class Node:
    n: int
    id: str
    label: str
    name: str
    qual: str | None
    kind: str
    file: str
    line: int | None
    community: int | None
    lang: str

    @property
    def ref(self) -> str:
        return f"graph:{self.id}"

    @property
    def title(self) -> str:
        if self.kind == "function" and not (self.qual or self.name).endswith(")"):
            return f"{self.qual or self.name}()"
        return self.qual or self.name

    @property
    def where(self) -> str:
        if not self.file:
            return "(no file)"
        return f"{self.file}:{self.line}" if self.line else self.file

    def brief(self) -> dict[str, Any]:
        return {
            "ref": self.ref,
            "id": self.id,
            "name": self.title,
            "kind": self.kind,
            "file": self.file,
            "line": self.line,
            "lang": self.lang,
        }


@dataclass
class Statement:
    s: int
    node: Node
    file: str
    line: int | None
    lang: str
    call: str
    level: str
    tag: str
    text: str
    pieces: list[str]

    @property
    def ref(self) -> str:
        return f"{self.node.ref}:L{self.line}" if self.line else self.node.ref

    @property
    def where(self) -> str:
        return f"{self.file}:{self.line}" if self.line else self.file

    def brief(self) -> dict[str, Any]:
        return {
            "ref": self.ref,
            "function": self.node.title,
            "function_ref": self.node.ref,
            "file": self.file,
            "line": self.line,
            "level": self.level,
            "call": self.call,
            "text": self.text,
        }


@dataclass
class Edge:
    src: Node
    dst: Node
    rel: str
    conf: str
    line: int | None

    @property
    def flag(self) -> str:
        return "" if self.conf == "EXTRACTED" else f" [{self.conf}]"


@dataclass
class Match:
    statement: Statement
    got: int
    total: int
    same_text: int = 1

    @property
    def complete(self) -> bool:
        return self.got >= self.total


@dataclass
class Located:
    frames: list[tuple[str, Node | None, str]] = field(default_factory=list)
    statements: list[Match] = field(default_factory=list)
    names: list[tuple[str, list[Node]]] = field(default_factory=list)


def parse_ref(ref: str) -> tuple[str, int | None]:
    ref = ref.strip()
    m = REF.match(ref)
    if m:
        return m["id"], int(m["line"]) if m["line"] else None
    return ref, None


class GraphIndex:
    def __init__(self, path: Path) -> None:
        if not path.is_file():
            raise GraphQueryError("The graph index is missing.")
        self.file = path
        self.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self.lock = threading.Lock()
        self._meta: dict[str, Any] | None = None

    def close(self) -> None:
        self.db.close()

    def _all(self, sql: str, args: tuple[Any, ...] | list[Any] = ()) -> list[tuple[Any, ...]]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def _one(self, sql: str, args: tuple[Any, ...] | list[Any] = ()) -> tuple[Any, ...] | None:
        with self.lock:
            return self.db.execute(sql, args).fetchone()

    def rows(self, sql: str, args: tuple[Any, ...] | list[Any] = ()) -> list[tuple[Any, ...]]:
        """Read-only SQL for the other modules of this package (:mod:`lumina.graphs.explore`)."""
        return self._all(sql, args)

    # -- basics --------------------------------------------------------------------------
    def meta(self) -> dict[str, Any]:
        if self._meta is None:
            self._meta = {k: json.loads(v) for k, v in self._all("SELECT key, value FROM meta")}
        return self._meta

    def count(self, table: str) -> int:
        row = self._one(f"SELECT count(*) FROM {table}")  # noqa: S608 (fixed table names)
        return int(row[0]) if row else 0

    @staticmethod
    def _node(row: tuple[Any, ...]) -> Node:
        return Node(*row)

    def nodes_by_n(self, ns: list[int]) -> dict[int, Node]:
        out: dict[int, Node] = {}
        for i in range(0, len(ns), 500):
            chunk = ns[i : i + 500]
            for row in self._all(
                f"SELECT {NODE_COLS} FROM nodes WHERE n IN ({','.join('?' * len(chunk))})", chunk
            ):
                out[row[0]] = self._node(row)
        return out

    def node_by_n(self, n: int) -> Node | None:
        row = self._one(f"SELECT {NODE_COLS} FROM nodes WHERE n = ?", (n,))
        return self._node(row) if row else None

    def node(self, ref_or_id: str) -> Node | None:
        node_id, _ = parse_ref(ref_or_id)
        row = self._one(f"SELECT {NODE_COLS} FROM nodes WHERE id = ?", (node_id,))
        return self._node(row) if row else None

    def resolve(self, ref: str) -> tuple[Node | None, Statement | None, str | None]:
        """A reference's node and, for ``:L<line>``, its log statement; or a problem."""
        node_id, line = parse_ref(ref)
        node = self.node(node_id)
        if node is None:
            return None, None, f"no node {node_id!r} in the graph"
        if line is None:
            return node, None, None
        stmt = next((s for s in self.statements_of(node) if s.line == line), None)
        if stmt is None:
            return node, None, f"{node.title} has no log statement at line {line}"
        return node, stmt, None

    def degree(self, n: int) -> int:
        row = self._one("SELECT d FROM degree WHERE n = ?", (n,))
        return int(row[0]) if row else 0

    def _stmt(self, row: tuple[Any, ...], node: Node | None = None) -> Statement:
        s, node_n, file, line, lang, call, level, tag, text, pieces = row
        if node is None:
            node = self.node_by_n(node_n)
            assert node is not None
        return Statement(s, node, file, line, lang, call, level, tag, text, json.loads(pieces))

    def statements_of(self, node: Node, limit: int = 200) -> list[Statement]:
        rows = self._all(
            "SELECT s, node, file, line, lang, call, level, tag, text, pieces FROM logs "
            "WHERE node = ? ORDER BY line, s LIMIT ?",
            (node.n, limit),
        )
        return [self._stmt(r, node) for r in rows]

    # -- search --------------------------------------------------------------------------
    def search(self, query: str, kind: str | None = None, limit: int = 20) -> list[Node]:
        terms = sorted(words(query))
        if not terms:
            return []
        marks = ",".join("?" * len(terms))
        q = query.strip().lower()
        rows = self._all(
            f"SELECT {', '.join('x.' + c.strip() for c in NODE_COLS.split(','))} "
            f"FROM (SELECT n, count(DISTINCT token) AS hits FROM node_tokens "
            f"WHERE token IN ({marks}) GROUP BY n) t JOIN nodes x ON x.n = t.n "
            f"WHERE {'x.kind = ?' if kind else "x.kind <> 'log'"} "
            "ORDER BY lower(x.name) = ? OR lower(coalesce(x.qual, '')) = ? DESC, t.hits DESC, "
            "CASE x.kind WHEN 'function' THEN 3 WHEN 'class' THEN 2 WHEN 'file' THEN 1 ELSE 0 END "
            "DESC, length(x.name), x.n LIMIT ?",
            [*terms, *([kind] if kind else []), q, q, limit],
        )
        return [self._node(r) for r in rows]

    def by_name(self, name: str, limit: int = 10) -> list[Node]:
        if "." in name.strip("."):
            rows = self._all(f"SELECT {NODE_COLS} FROM nodes WHERE qual = ? LIMIT ?", (name, limit))
            if rows:
                return [self._node(r) for r in rows]
            name = name.rsplit(".", 1)[-1]
        rows = self._all(
            f"SELECT {NODE_COLS} FROM nodes WHERE name = ? COLLATE NOCASE "
            "AND kind NOT IN ('log', 'external') LIMIT ?",
            (name, limit),
        )
        return [self._node(r) for r in rows]

    def files_named(self, path: str, limit: int = 20) -> list[str]:
        path = path.replace("\\", "/").lstrip("./")
        rows = self._all(
            "SELECT path FROM files WHERE path = ? OR path LIKE ? ESCAPE '\\' LIMIT ?",
            (path, "%/" + path.replace("%", "\\%").replace("_", "\\_"), limit),
        )
        return [r[0] for r in rows]

    def _files_of(self, path: str, folders: list[str]) -> tuple[str | None, str]:
        """The file that a line of a stack trace means, and a note when it isn't sure. Several
        files can have one name: the best is the one whose folders fit the package or the path."""
        named = self.files_named(path, 500)
        name = path.replace("\\", "/").rsplit("/", 1)[-1]
        anywhere = not named and name != path
        if anywhere:  # the folder of the build machine stands before the one of the repository
            named = self.files_named(name, 500)

        def fit(file: str) -> int:
            n = 0
            for a, b in zip(reversed(file.split("/")[:-1]), reversed(folders), strict=False):
                if a != b:
                    break
                n += 1
            return n

        fits = {file: fit(file) for file in named}
        best = max(fits.values(), default=0)
        if not named or (anywhere and best == 0):
            return None, ""
        same = [file for file in named if fits[file] == best]
        return same[0], f"{len(same)} files are named {name}" if len(same) > 1 else ""

    def function_at(self, file: str, line: int, name: str | None = None) -> Node | None:
        """The function in ``file`` that starts at or before ``line`` (nearest first)."""
        if name:
            row = self._one(
                f"SELECT {NODE_COLS} FROM nodes WHERE file = ? AND kind = 'function' "
                "AND name = ? AND (line IS NULL OR line <= ?) ORDER BY line DESC LIMIT 1",
                (file, name, line),
            )
            if row:
                return self._node(row)
        row = self._one(
            f"SELECT {NODE_COLS} FROM nodes WHERE file = ? AND kind IN ('function', 'class') "
            "AND line <= ? ORDER BY line DESC, kind = 'function' DESC LIMIT 1",
            (file, line),
        )
        return self._node(row) if row else None

    def start_after(self, file: str, line: int) -> int | None:
        """The line at which the next function or class of the file starts."""
        row = self._one(
            "SELECT min(line) FROM nodes WHERE file = ? AND kind IN ('function', 'class') "
            "AND line > ?",
            (file, line),
        )
        return int(row[0]) if row and row[0] is not None else None

    def locate(self, text: str, limit: int = 10) -> Located:
        out = Located()
        seen: set[tuple[str, str]] = set()
        for m in JAVA_FRAME.finditer(text):
            method, file, line = m[2], m[3], int(m[4])
            if ("f", f"{file}:{line}") in seen:
                continue
            seen.add(("f", f"{file}:{line}"))
            found, note = self._files_of(file, m[1].split(".")[:-1])
            node = self.function_at(found, line, method) if found else None
            out.frames.append((f"{m[1]}.{method} ({file}:{line})", node, note))
        for m in FILE_LINE.finditer(text):
            file, line = m[1], int(m[2])
            if ("f", f"{file.rsplit('/', 1)[-1]}:{line}") in seen or (
                "f",
                f"{file}:{line}",
            ) in seen:
                continue
            seen.add(("f", f"{file}:{line}"))
            found, note = self._files_of(file, file.replace("\\", "/").split("/")[:-1])
            node = self.function_at(found, line) if found else None
            out.frames.append((f"{file}:{line}", node, note))
        out.statements = self.match_statements(text, limit)
        names: list[str] = []
        for m in QUALIFIED.finditer(text):
            if not re.fullmatch(r"[\d.]+", m[0]) and m[0] not in names:
                names.append(m[0])
        for m in CAMEL.finditer(text):
            if m[0] not in names and not any(m[0] in n for n in names):
                names.append(m[0])
        for name in names[:8]:
            found = self.by_name(name, 5)
            if found:
                out.names.append((name, found))
        return out

    def match_statements(self, line: str, limit: int = 10) -> list[Match]:
        terms = sorted(logcalls.tokens(line), key=len, reverse=True)
        if not terms:
            return []
        dfs: list[tuple[int, str]] = []
        for t in terms[:60]:
            row = self._one("SELECT count(*) FROM log_tokens WHERE token = ?", (t,))
            df = int(row[0]) if row else 0
            if df:
                dfs.append((df, t))
        dfs.sort()
        # The rarest words first; very common ones only when nothing else matches.
        picked = [t for df, t in dfs if df <= MAX_DF][:8] or [t for _, t in dfs[:8]]
        if not picked:
            return []
        marks = ",".join("?" * len(picked))
        cands = self._all(
            "SELECT l.s, l.node, l.file, l.line, l.lang, l.call, l.level, l.tag, l.text, l.pieces "
            f"FROM (SELECT s, count(*) AS c FROM log_tokens WHERE token IN ({marks}) "
            "GROUP BY s ORDER BY c DESC LIMIT ?) t JOIN logs l ON l.s = t.s",
            [*picked, MAX_CANDIDATES],
        )
        matches: list[Match] = []
        for row in cands:
            pieces = json.loads(row[9])
            got, total = logcalls.match(pieces, line)
            if total == 0 or got < 4 or got * 2 < total:
                continue
            matches.append(Match(self._stmt(row), got, total))
        matches.sort(key=lambda m: (m.complete, m.got, -m.total), reverse=True)
        texts: dict[str, int] = {}
        for m in matches:
            key = " … ".join(m.statement.pieces)
            texts[key] = texts.get(key, 0) + 1
        for m in matches:
            m.same_text = texts[" … ".join(m.statement.pieces)]
        return matches[:limit]

    # -- edges ---------------------------------------------------------------------------
    def edges_of(
        self,
        node: Node,
        direction: str = "both",
        relations: list[str] | None = None,
        limit: int = 200,
    ) -> list[Edge]:
        out: list[Edge] = []
        rel_sql, rel_args = _relations(relations)
        cols = ", ".join("o." + c.strip() for c in NODE_COLS.split(","))
        if direction in ("out", "both"):
            for row in self._all(
                f"SELECT e.rel, e.conf, e.line, {cols} FROM edges e JOIN nodes o ON o.n = e.dst "
                f"WHERE e.src = ?{rel_sql} LIMIT ?",
                [node.n, *rel_args, limit],
            ):
                out.append(Edge(node, self._node(row[3:]), row[0], row[1], row[2]))
        if direction in ("in", "both"):
            for row in self._all(
                f"SELECT e.rel, e.conf, e.line, {cols} FROM edges e JOIN nodes o ON o.n = e.src "
                f"WHERE e.dst = ?{rel_sql} LIMIT ?",
                [node.n, *rel_args, limit],
            ):
                out.append(Edge(self._node(row[3:]), node, row[0], row[1], row[2]))
        return out

    def count_edges(
        self, node: Node, direction: str = "both", relations: list[str] | None = None
    ) -> tuple[int, int]:
        """How many edges ``edges_of`` finds without a limit: (outgoing, incoming)."""
        rel_sql, rel_args = _relations(relations)

        def count(col: str) -> int:
            row = self._one(
                f"SELECT count(*) FROM edges e WHERE e.{col} = ?{rel_sql}", [node.n, *rel_args]
            )
            return int(row[0]) if row else 0

        return (
            count("src") if direction in ("out", "both") else 0,
            count("dst") if direction in ("in", "both") else 0,
        )

    def edge_between(self, a: Node, b: Node) -> Edge | None:
        """An edge a → b, or else b → a (the direction is in the result)."""
        for src, dst in ((a, b), (b, a)):
            row = self._one(
                "SELECT rel, conf, line FROM edges WHERE src = ? AND dst = ? AND rel != ? "
                "ORDER BY rel = 'calls' DESC, conf = 'EXTRACTED' DESC LIMIT 1",
                (src.n, dst.n, LOG_RELATION),
            )
            if row:
                return Edge(src, dst, row[0], row[1], row[2])
        return None

    def _step(
        self, frontier: list[int], forward: bool, rels: list[str] | None, skip: tuple[str, ...]
    ) -> list[tuple[int, int, str, str]]:
        out: list[tuple[int, int, str, str]] = []
        a, b = ("src", "dst") if forward else ("dst", "src")
        for i in range(0, len(frontier), 500):
            chunk = frontier[i : i + 500]
            marks = ",".join("?" * len(chunk))
            if rels:
                rel_sql = f" AND rel IN ({','.join('?' * len(rels))})"
                args: list[Any] = [*chunk, *rels]
            else:
                rel_sql = f" AND rel NOT IN ({','.join('?' * len(skip))})"
                args = [*chunk, *skip]
            out.extend(
                self._all(
                    f"SELECT {a}, {b}, rel, conf FROM edges WHERE {a} IN ({marks}){rel_sql}", args
                )
            )
        return out

    def path(
        self,
        a: Node,
        b: Node,
        max_depth: int = 6,
        relations: list[str] | None = None,
        directed: bool = True,
    ) -> list[Edge] | None:
        """A shortest path a → b (bidirectional search). None if none within max_depth;
        ``PathTooWide`` if the search had to stop before that was clear."""
        if a.n == b.n:
            return []
        skip = (LOG_RELATION, *STRUCTURAL) if not relations else ()
        parents_f: dict[int, tuple[int, str, str, bool]] = {a.n: (-1, "", "", True)}
        parents_b: dict[int, tuple[int, str, str, bool]] = {b.n: (-1, "", "", True)}
        front_f, front_b = [a.n], [b.n]
        meet = None
        for _ in range(max_depth):
            expand_f = len(front_f) <= len(front_b)
            front = front_f if expand_f else front_b
            if len(front) > MAX_FRONTIER:  # and the other side has even more
                raise PathTooWide
            parents = parents_f if expand_f else parents_b
            other = parents_b if expand_f else parents_f
            steps = self._step(front, expand_f, relations, skip)
            if not directed:
                steps += [
                    (x, y, r, c) for x, y, r, c in self._step(front, not expand_f, relations, skip)
                ]
            nxt: list[int] = []
            for here, there, rel, conf in steps:
                if there in parents:
                    continue
                parents[there] = (here, rel, conf, expand_f)
                nxt.append(there)
                if there in other:
                    meet = there
                    break
            if meet is not None:
                break
            if not nxt:
                return None
            if expand_f:
                front_f = nxt
            else:
                front_b = nxt
        if meet is None:
            return None
        chain_f: list[tuple[int, int, str, str]] = []
        x = meet
        while parents_f[x][0] != -1:
            p, rel, conf, _ = parents_f[x]
            chain_f.append((p, x, rel, conf))
            x = p
        chain_f.reverse()
        chain_b: list[tuple[int, int, str, str]] = []
        x = meet
        while parents_b[x][0] != -1:
            p, rel, conf, _ = parents_b[x]
            chain_b.append((x, p, rel, conf))
            x = p
        out: list[Edge] = []
        for src, dst, rel, conf in chain_f + chain_b:
            s, d = self.node_by_n(src), self.node_by_n(dst)
            assert s is not None and d is not None
            out.append(Edge(s, d, rel, conf, None))
        return out

    # -- structure -----------------------------------------------------------------------
    def tree(self, path: str = "") -> tuple[list[tuple[str, int, int, int]], list[tuple[Any, ...]]]:
        """Sub-folders (name, files, functions, logs) and files directly in ``path``."""
        prefix = path.strip("/")
        prefix = f"{prefix}/" if prefix else ""
        like = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        rows = self._all(
            "SELECT path, lang, nodes, functions, logs FROM files WHERE path LIKE ? ESCAPE '\\'",
            (like,),
        )
        folders: dict[str, list[int]] = {}
        files: list[tuple[Any, ...]] = []
        for p, lang, nodes, functions, logs in rows:
            rest = p[len(prefix) :]
            if "/" in rest:
                top = rest.split("/", 1)[0]
                agg = folders.setdefault(top, [0, 0, 0])
                agg[0] += 1
                agg[1] += functions or 0
                agg[2] += logs or 0
            else:
                files.append((rest, lang, nodes, functions or 0, logs or 0))
        return (
            sorted((k, v[0], v[1], v[2]) for k, v in folders.items()),
            sorted(files),
        )

    def community(self, c: int, limit: int = 40) -> tuple[str, int, list[Node]] | None:
        row = self._one("SELECT name, size FROM communities WHERE c = ?", (c,))
        if row is None:
            return None
        rows = self._all(
            f"SELECT {', '.join('x.' + c.strip() for c in NODE_COLS.split(','))} FROM nodes x "
            "LEFT JOIN degree d ON d.n = x.n WHERE x.community = ? AND x.kind != 'log' "
            "ORDER BY coalesce(d.d, 0) DESC LIMIT ?",
            (c, limit),
        )
        return row[0], int(row[1]), [self._node(r) for r in rows]

    def top_communities(self, limit: int = 15) -> list[tuple[int, str, int]]:
        return [
            (int(c), name, int(size))
            for c, name, size in self._all(
                "SELECT c, name, size FROM communities ORDER BY size DESC LIMIT ?", (limit,)
            )
        ]

    def top_nodes(self, limit: int = 15, community: int | None = None) -> list[tuple[Node, int]]:
        cols = ", ".join("x." + c.strip() for c in NODE_COLS.split(","))
        where = "x.kind IN ('class', 'function')"
        args: list[Any] = []
        if community is not None:
            where += " AND x.community = ?"
            args.append(community)
        rows = self._all(
            f"SELECT {cols}, d.d FROM degree d JOIN nodes x ON x.n = d.n WHERE {where} "
            "ORDER BY d.d DESC LIMIT ?",
            [*args, limit],
        )
        return [(self._node(r[:-1]), int(r[-1])) for r in rows]

    def all_files(self) -> list[tuple[str, str, int, int, int]]:
        return [
            (p, lang or "", int(n or 0), int(f or 0), int(lg or 0))
            for p, lang, n, f, lg in self._all(
                "SELECT path, lang, nodes, functions, logs FROM files ORDER BY path"
            )
        ]


@dataclass
class Neighbours:
    """Edges around a node, nearest first, and what the limit left out."""

    rows: list[tuple[int, Edge]] = field(default_factory=list)  # (step, edge)
    out: tuple[int, int] = (0, 0)  # outgoing edges of the node itself: (shown, all)
    into: tuple[int, int] = (0, 0)  # the same for the incoming ones
    more_steps: bool = False  # the limit left out edges of the second step

    @property
    def cut(self) -> bool:
        return self.out[0] < self.out[1] or self.into[0] < self.into[1]


def _relations(relations: list[str] | None) -> tuple[str, list[str]]:
    """The condition for these relations, or for all but the log statements."""
    if relations:
        return f" AND e.rel IN ({','.join('?' * len(relations))})", list(relations)
    return " AND e.rel != ?", [LOG_RELATION]


def _shares(out: int, into: int, limit: int) -> tuple[int, int]:
    """How many of the outgoing and the incoming edges fit. Each side gets half, and what the
    other side doesn't need, so many callees never push out the callers."""
    if out + into <= limit:
        return out, into
    half = limit // 2
    first = min(out, max(limit - half, limit - into))
    return first, min(into, limit - first)


def neighbours_bfs(
    graph: GraphIndex,
    node: Node,
    direction: str,
    relations: list[str] | None,
    depth: int,
    limit: int,
) -> Neighbours:
    """Edges reached within ``depth`` steps, nearest first, at most ``limit``."""
    found = Neighbours()
    seen = {node.n}
    queue: deque[tuple[Node, int]] = deque([(node, 1)])
    while queue:
        here, step = queue.popleft()
        out, into = graph.count_edges(here, direction, relations)
        some_out, some_in = _shares(out, into, limit - len(found.rows))
        edges = graph.edges_of(here, "out", relations, some_out) if some_out else []
        edges += graph.edges_of(here, "in", relations, some_in) if some_in else []
        found.rows += [(step, e) for e in edges]
        if here.n == node.n:
            found.out, found.into = (some_out, out), (some_in, into)
        if some_out + some_in < out + into:  # the limit is used up
            found.more_steps = depth > 1
            break
        for edge in edges:
            other = edge.dst if edge.src.n == here.n else edge.src
            if other.n not in seen and step < depth:
                seen.add(other.n)
                queue.append((other, step + 1))
    return found
