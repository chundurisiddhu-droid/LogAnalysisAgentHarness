"""One look at the code graph for a question: find code by words, then follow it.

``graph_explore`` (the investigation agent's tool) and *Ask the code* use it. A look-up

1. finds code by the words of its names, of its log texts and of its ``WHY``/``NOTE``
   comments. Hits that have every word come first, then those with the rarest words;
2. follows it from there: what it calls, who calls it, or what a change of it affects,
   one to six steps, nearest first; or looks for the way from one place to another;
3. says how much it found and how much of that it shows.

Graphify's edges end at the interface when code calls through one. The method that does the
work is one step further, and :data:`DISPATCH` adds that step: from a method of a class or an
interface to the methods of the same name in the classes that implement or extend it. The
graph doesn't say which of them runs, so these links are marked as inferred, like Graphify's
own guesses.
"""

import json
import math
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field

from lumina.graphs.index import LOG_RELATION, words
from lumina.graphs.query import GraphIndex, Node, Statement

FOLLOW = ("calls", "callers", "both", "affected", "none")
MAX_STEPS = 6
MAX_PATH = 10
MAX_NODES = 100  # listed in one answer
MAX_REACHED = 20_000  # counted; beyond it an answer says "more than"
PER_PHRASE = 5  # places to start from, for one phrase
PER_PARTIAL = 3  # the same when no hit has every word
PER_CLICK = 12  # boxes that a click in a drawing adds at once
MAX_STARTS = 12
MOST_HITS = 300  # looked at for one phrase; beyond it an answer says "300+"
OTHERS = 10  # further hits an answer names
MAX_PRINTS = 40  # log statements of one function

DISPATCH = "dispatches_to"  # the name Graphify uses for the same link in C#
OWNS = "method"
COMMENT = "rationale_for"
SUPERTYPES = ("implements", "inherits", "extends", "mixes_in")
# Where a file or a name is, not what the code does.
PLACE = (
    LOG_RELATION,
    "contains",
    OWNS,
    "defines",
    "imports",
    "imports_from",
    "dynamic_import",
    "includes",
    "re_exports",
    "references",
    COMMENT,
)
# What a change can reach, backwards: the relations of Graphify's own `affected`.
AFFECTED = (
    "calls",
    "indirect_call",
    DISPATCH,
    "references",
    "imports",
    "imports_from",
    "dynamic_import",
    "includes",
    "re_exports",
    "uses",
    "instantiates",
    "embeds",
    *SUPERTYPES,
)
_COMMUNITY = re.compile(r"^community[:\s#]*(\d+)$", re.IGNORECASE)


@dataclass
class Searched:
    """What one phrase found. ``complete``: these hits have every word of it."""

    phrase: str
    hits: int
    complete: bool
    picked: list[Node] = field(default_factory=list)
    others: list[Node] = field(default_factory=list)


@dataclass
class Found:
    node: Node
    depth: int = 0
    prints: list[Statement] = field(default_factory=list)
    comments: list[tuple[int | None, str]] = field(default_factory=list)
    signature: str = ""
    calls: int = 0  # how many the graph has, shown here or not
    callers: int = 0


@dataclass
class Link:
    src: Node
    dst: Node
    rel: str
    line: int | None
    inferred: bool


@dataclass
class Way:
    """The way between two places. ``steps`` is empty when the graph has none; ``turned``: it
    only has one in the other direction."""

    start: Node
    end: Node
    steps: list[Node] = field(default_factory=list)
    turned: bool = False


@dataclass
class Explored:
    searched: list[Searched]
    found: list[Found]
    links: list[Link]
    ways: list[Way]
    follow: str
    steps: int
    reached: set[int]  # every node within the steps, shown or not
    more: bool = False  # there are more than were counted

    @property
    def left_out(self) -> int:
        return max(0, len(self.reached) - len(self.found))


# -- finding ---------------------------------------------------------------------------------
def _forms(word: str) -> set[str]:
    """The word and its simple forms: ``wakes`` also finds ``wake``, ``send`` finds ``sending``."""
    out = {word}
    if len(word) < 4 or not word.isalpha():
        return out
    for end in ("ing", "ed", "es", "s"):
        if word.endswith(end) and len(word) - len(end) >= 3:
            stem = word[: -len(end)]
            out |= {stem, stem + "e"} if end in ("ing", "ed") else {stem}
    base = word.removesuffix("e")
    return out | {word + "s", base + "ing", base + "ed"}


def _marks(values: Iterable[object]) -> str:
    return ",".join("?" * len(list(values)))


def _chunks(values: list[int], size: int = 500) -> Iterable[list[int]]:
    for i in range(0, len(values), size):
        yield values[i : i + size]


def _hits(graph: GraphIndex, table: str, key: str, terms: list[str]) -> list[tuple[int, int]]:
    """(row, how many of the words it has), those with every word first, then by how rare
    their words are."""
    total = max(1, graph.count("nodes" if table == "node_tokens" else "logs"))
    group: list[object] = []
    for i, term in enumerate(terms):
        forms = sorted(_forms(term))
        df = graph.rows(f"SELECT count(*) FROM {table} WHERE token IN ({_marks(forms)})", forms)
        weight = math.log(1 + total / max(1, df[0][0]))
        for f in forms:
            group += [f, i, weight]
    return [
        (int(row[0]), int(row[1]))
        for row in graph.rows(
            f"WITH q(token, g, w) AS (VALUES {','.join(['(?,?,?)'] * (len(group) // 3))}) "
            "SELECT x, count(*) AS hits, sum(w) AS score FROM "
            f"(SELECT t.{key} AS x, q.g AS g, max(q.w) AS w FROM q JOIN {table} t "
            f"ON t.token = q.token GROUP BY t.{key}, q.g) "
            "GROUP BY x ORDER BY hits = ? DESC, score DESC LIMIT ?",
            [*group, len(terms), MOST_HITS],
        )
    ]


def _comment_targets(graph: GraphIndex, ns: list[int]) -> dict[int, int]:
    """The code each WHY/NOTE comment stands at."""
    out: dict[int, int] = {}
    for chunk in _chunks(ns):
        for src, dst in graph.rows(
            f"SELECT src, dst FROM edges WHERE rel = ? AND src IN ({_marks(chunk)})",
            [COMMENT, *chunk],
        ):
            out.setdefault(int(src), int(dst))
    return out


def search(graph: GraphIndex, phrase: str) -> Searched:
    """The code whose name, log text or comment has the words of the phrase."""
    phrase = phrase.strip()
    if phrase.startswith("graph:"):
        node = graph.node(phrase)
        return Searched(phrase, 1 if node else 0, True, [node] if node else [])
    if m := _COMMUNITY.match(phrase):
        found = graph.community(int(m[1]), 60)
        nodes = [n for n in found[2] if n.kind in ("class", "function")] if found else []
        return Searched(phrase, len(nodes), True, nodes[:MAX_STARTS], nodes[MAX_STARTS:][:OTHERS])
    terms = sorted(words(phrase))
    # "UplinkScheduler" is one word and two parts: ask for the parts, a name has those as well.
    parts = [t for t in terms if not any(t != o and o in t for o in terms)] or terms
    if not parts:
        return Searched(phrase, 0, False)

    best: dict[int, int] = {}
    order: list[int] = []
    for n, hits in _hits(graph, "node_tokens", "n", parts):
        best[n] = hits
        order.append(n)
    nodes_by = graph.nodes_by_n(order)
    comments = _comment_targets(graph, [n for n, x in nodes_by.items() if x.kind == "rationale"])
    stmts = _hits(graph, "log_tokens", "s", [p for p in parts if len(p) >= 3] or parts)
    printers: dict[int, int] = {}
    for chunk in _chunks([s for s, _ in stmts]):
        printers |= {
            int(s): int(n)
            for s, n in graph.rows(
                f"SELECT s, node FROM logs WHERE s IN ({_marks(chunk)})", list(chunk)
            )
        }
    for n, target in comments.items():
        order.append(target)
        best[target] = max(best.get(target, 0), best[n])
    for s, hits in stmts:
        if (n := printers.get(s)) is not None:
            order.append(n)
            best[n] = max(best.get(n, 0), hits)
    nodes_by |= graph.nodes_by_n([n for n in order if n not in nodes_by])

    q = phrase.lower().removesuffix("()")
    rank = {"function": 2, "class": 3, "file": 1}
    place = {n: i for i, n in reversed(list(enumerate(order)))}

    def score(node: Node) -> tuple[int, int, int, int, int]:
        named = words(node.name)
        in_name = sum(1 for p in parts if _forms(p) & named)
        exact = q in (node.name.lower(), (node.qual or "").lower())
        return (exact, best[node.n], in_name, rank.get(node.kind, 0), -place[node.n])

    nodes = [n for n in nodes_by.values() if n.kind not in ("log", "external", "rationale")]
    nodes.sort(key=score, reverse=True)
    complete = [n for n in nodes if best[n.n] >= len(parts)]
    hits = complete or nodes
    # A class brings its methods, so they aren't places to start from as well.
    # A file counts only when nothing in it was found: its name says the same as its class.
    files = {n.file for n in hits if n.kind != "file"}
    hits = [n for n in hits if n.kind != "file" or n.file not in files]
    picked: list[Node] = []
    others: list[Node] = []
    for n in hits:
        if any(p.kind == "class" and (n.qual or "").startswith(f"{_name(p)}.") for p in picked):
            continue
        (picked if len(picked) < (PER_PHRASE if complete else PER_PARTIAL) else others).append(n)
        if len(others) >= OTHERS:
            break
    return Searched(phrase, len(hits), bool(complete), picked, others)


def _name(node: Node) -> str:
    return node.qual or node.name


# -- following -------------------------------------------------------------------------------
def dispatch(graph: GraphIndex, ns: list[int], forward: bool) -> list[tuple[int, int]]:
    """(method, method of the same name in a class that implements or extends its class), for
    the methods ``ns``; backwards the other way round."""
    out: list[tuple[int, int]] = []
    near, far = ("dst", "src") if forward else ("src", "dst")
    for chunk in _chunks(ns):
        out += [
            (int(a), int(b))
            for a, b in graph.rows(
                f"SELECT DISTINCT m.n, i.n FROM nodes m "
                "JOIN edges o ON o.dst = m.n AND o.rel = ? "
                f"JOIN edges t ON t.{near} = o.src AND t.rel IN ({_marks(SUPERTYPES)}) "
                f"JOIN edges oi ON oi.src = t.{far} AND oi.rel = ? "
                "JOIN nodes i ON i.n = oi.dst AND i.name = m.name AND i.n != m.n "
                f"WHERE m.n IN ({_marks(chunk)}) AND m.kind = 'function'",
                [OWNS, *SUPERTYPES, OWNS, *chunk],
            )
        ]
    return out


def _members(graph: GraphIndex, ns: list[int]) -> list[int]:
    """The methods of classes and the functions of files."""
    out: list[int] = []
    for chunk in _chunks(ns):
        out += [
            int(r[0])
            for r in graph.rows(
                "SELECT e.dst FROM edges e JOIN nodes a ON a.n = e.src JOIN nodes b ON b.n = e.dst "
                f"WHERE e.src IN ({_marks(chunk)}) AND ((a.kind != 'file' AND e.rel = ?) OR "
                "(a.kind = 'file' AND e.rel = 'contains')) AND b.kind IN ('function', 'class') "
                "ORDER BY e.src, b.line",
                [*chunk, OWNS],
            )
        ]
    return out


def _next(
    graph: GraphIndex, front: list[int], forward: bool, only: tuple[str, ...]
) -> list[tuple[int, int]]:
    """(from, to) one step on, in the order of the front and of the lines of the calls."""
    a, b = ("src", "dst") if forward else ("dst", "src")
    rel = f"rel IN ({_marks(only)})" if only else f"rel NOT IN ({_marks(PLACE)})"
    place = {n: i for i, n in enumerate(front)}
    rows: list[tuple[int, int, int, int]] = []
    for chunk in _chunks(front):
        rows += [
            (place[h], line if line is not None else 1 << 30, h, t)
            for h, t, line in graph.rows(
                f"SELECT {a}, {b}, line FROM edges WHERE {a} IN ({_marks(chunk)}) AND {rel}",
                [*chunk, *(only or PLACE)],
            )
        ]
    rows += [(place[h], 1 << 31, h, t) for h, t in dispatch(graph, front, forward)]
    rows.sort()
    return [(h, t) for _, _, h, t in rows]


def _walk(
    graph: GraphIndex, starts: list[int], forward: bool, only: tuple[str, ...], steps: int
) -> tuple[list[tuple[int, int]], bool]:
    """(steps, node), nearest first, without the starts; and whether it stopped counting."""
    seen, front = set(starts), list(starts)
    out: list[tuple[int, int]] = []
    for depth in range(1, steps + 1):
        new: list[int] = []
        for _, there in _next(graph, front, forward, only):
            if there not in seen:
                seen.add(there)
                new.append(there)
        out += [(depth, n) for n in new]
        if len(out) > MAX_REACHED:
            return out[:MAX_REACHED], True
        if not new:
            break
        front = new
    return out, False


def way(graph: GraphIndex, starts: list[Node], ends: list[Node], most: int = MAX_PATH) -> Way:
    """The shortest way from any of the starts to any of the ends; else the way back."""
    for turned, a, b in ((False, starts, ends), (True, ends, starts)):
        goal = {n.n for n in b} | set(_members(graph, [n.n for n in b]))
        front = list(dict.fromkeys([n.n for n in a] + _members(graph, [n.n for n in a])))
        parent: dict[int, int] = dict.fromkeys(front, -1)
        meet = next((n for n in front if n in goal), None)
        for _ in range(most):
            if meet is not None or not front:
                break
            new: list[int] = []
            for here, there in _next(graph, front, True, ()):
                if there in parent:
                    continue
                parent[there] = here
                new.append(there)
                if there in goal:
                    meet = there
                    break
            front = new
            if len(parent) > MAX_REACHED * 10:
                break
        if meet is None:
            continue
        chain = [meet]
        while parent[chain[-1]] != -1:
            chain.append(parent[chain[-1]])
        nodes = graph.nodes_by_n(chain)
        steps = [nodes[n] for n in reversed(chain)]
        return Way(steps[0], steps[-1], steps, turned)
    return Way(starts[0], ends[0])


# -- describing ------------------------------------------------------------------------------
def describe(graph: GraphIndex, depths: dict[int, int]) -> list[Found]:
    """What the graph knows of these nodes, in their order: log statements, comments, how many
    calls and callers they have."""
    ns = list(depths)
    nodes = graph.nodes_by_n(ns)
    out = {n: Found(nodes[n], d) for n, d in depths.items() if n in nodes}
    for f in out.values():
        f.prints = graph.statements_of(f.node, MAX_PRINTS)
    for chunk in _chunks(ns):
        marks = _marks(chunk)
        for dst, label, line in graph.rows(
            "SELECT e.dst, c.label, c.line FROM edges e JOIN nodes c ON c.n = e.src "
            f"WHERE e.rel = ? AND e.dst IN ({marks}) ORDER BY c.line",
            [COMMENT, *chunk],
        ):
            out[dst].comments.append((line, label))
        for n, extra in graph.rows(
            f"SELECT n, extra FROM nodes WHERE extra IS NOT NULL AND n IN ({marks})", list(chunk)
        ):
            signature = json.loads(extra).get("signature")
            out[n].signature = signature if isinstance(signature, str) else ""
        for col, name in (("src", "calls"), ("dst", "callers")):
            other = "dst" if col == "src" else "src"
            for n, count in graph.rows(
                f"SELECT {col}, count(DISTINCT {other}) FROM edges WHERE {col} IN ({marks}) "
                f"AND src != dst AND rel NOT IN ({_marks(PLACE)}) GROUP BY {col}",
                [*chunk, *PLACE],
            ):
                setattr(out[n], name, int(count))
    return list(out.values())


def links_among(graph: GraphIndex, nodes: list[Node]) -> list[Link]:
    """Every link between these nodes, one per pair and direction: a call before anything else,
    and what Graphify read in the code before what was inferred."""
    by = {n.n: n for n in nodes}
    order = {n: i for i, n in enumerate(by)}
    best: dict[tuple[int, int], tuple[int, int, str, int | None, bool]] = {}
    skip = [r for r in PLACE if r != OWNS]
    for chunk in _chunks(list(by)):
        for src, dst, rel, conf, line in graph.rows(
            f"SELECT src, dst, rel, conf, line FROM edges WHERE src IN ({_marks(chunk)}) "
            f"AND src != dst AND rel NOT IN ({_marks(skip)})",
            [*chunk, *skip],
        ):
            if dst not in by:
                continue
            row = (int(rel != "calls"), int(conf != "EXTRACTED"), rel, line, conf != "EXTRACTED")
            if (src, dst) not in best or row[:2] < best[src, dst][:2]:
                best[src, dst] = row
    for a, b in dispatch(graph, list(by), True):
        if b in by:
            best.setdefault((a, b), (2, 1, DISPATCH, None, True))
    return [
        Link(by[a], by[b], rel, line, inferred)
        for (a, b), (_, _, rel, line, inferred) in sorted(
            best.items(), key=lambda x: (order[x[0][0]], x[1][3] or 1 << 30, order[x[0][1]])
        )
    ]


def around(
    graph: GraphIndex, node: Node, follow: str, steps: int = 1, skip: Collection[int] = ()
) -> Explored:
    """The next code around one node that a drawing doesn't show yet: a click on it."""
    return explore(graph, [node.ref], follow, steps=steps, limit=PER_CLICK, skip=skip)


def explore(
    graph: GraphIndex,
    find: list[str],
    follow: str = "",
    to: list[str] | None = None,
    steps: int = 2,
    limit: int = MAX_NODES,
    skip: Collection[int] = (),
) -> Explored:
    """Find code by words and follow it; with ``to``, the way from what ``find`` finds."""
    follow = follow or ("none" if to else "calls")
    if follow not in FOLLOW:
        raise ValueError(f"follow is one of {', '.join(FOLLOW)}.")
    steps = min(max(steps, 1), MAX_STEPS)
    limit = min(max(limit, 1), MAX_NODES)
    searched = [search(graph, p) for p in dict.fromkeys(p.strip() for p in find) if p]
    ends = [search(graph, p) for p in dict.fromkeys(p.strip() for p in to or []) if p]
    starts = _starts(searched)
    depths: dict[int, int] = {}
    ways: list[Way] = []
    for end in ends:
        if starts and end.picked:
            found = way(graph, starts, end.picked)
            ways.append(found)
            for n in found.steps or [found.start, found.end]:
                depths.setdefault(n.n, 0)
    if not ends or follow != "none":
        for n in starts:
            depths.setdefault(n.n, 0)
    more = False
    if follow != "none" and starts:
        # The best hits' own methods come before the code that is a step away.
        first = list(dict.fromkeys([n.n for n in starts] + _members(graph, [n.n for n in starts])))
        for n in first:
            depths.setdefault(n, 0)
        reached: list[tuple[int, int, int]] = []
        for forward in (True, False):
            if follow == "both" or (follow == "calls") == forward:
                only = AFFECTED if follow == "affected" else ()
                got, cut = _walk(graph, first, forward, only, steps)
                more = more or cut
                reached += [(d, i, n) for i, (d, n) in enumerate(got)]
        for depth, _, n in sorted(reached):
            depths.setdefault(n, depth)
    for n in skip:
        depths.pop(n, None)
    shown = dict(list(depths.items())[:limit])
    found_nodes = describe(graph, shown)
    return Explored(
        searched=[*searched, *ends],
        found=found_nodes,
        links=links_among(graph, [f.node for f in found_nodes]),
        ways=ways,
        follow=follow,
        steps=steps,
        reached=set(depths),
        more=more,
    )


def _starts(searched: list[Searched]) -> list[Node]:
    """The best hit of every phrase, then the second best of every phrase, and so on."""
    out: dict[int, Node] = {}
    for i in range(MAX_STARTS):
        for s in searched:
            if i < len(s.picked) and len(out) < MAX_STARTS:
                out.setdefault(s.picked[i].n, s.picked[i])
    return list(out.values())
