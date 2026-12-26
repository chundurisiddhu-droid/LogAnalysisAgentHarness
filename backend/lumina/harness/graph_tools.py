"""The agent's graph tools (H7): the project's code graph, from the version the
investigation uses, read-only.

Every answer names nodes the way reports cite them: ``graph:<node id>`` for code and
``graph:<node id>:L<line>`` for a log statement (the function that prints it, and its
line), with ``file:line``. Edges that Graphify only inferred are marked, because they are
never enough on their own.

A node id already holds the path of its file, so lists show the file's name and line only;
``graph_node`` shows the whole path and name. The saved copy of a result has everything.

What the tools find is also kept for the people who read along (:mod:`lumina.harness.code_seen`).
"""

from collections import Counter
from collections.abc import Callable
from typing import TYPE_CHECKING, Annotated

from langchain_core.tools import BaseTool, InjectedToolCallId, tool

from lumina.graphs import explore
from lumina.graphs.query import Edge, GraphIndex, Node, Statement, neighbours_bfs
from lumina.harness import codelines
from lumina.harness.logindex import LogQueryError
from lumina.harness.output import Entry
from lumina.harness.tools import ToolContext, entry, left_out

if TYPE_CHECKING:
    from lumina.harness.code_seen import CodeSeen

MAX_RESULTS = 50
MAX_LOG_LINES = 20_000
MOST_STATEMENTS = 60  # listed above the log lines of some code


def _full(node: Node) -> str:
    return f"{node.ref} · {node.kind} {node.title} · {node.where}"


def _short(node: Node) -> str:
    """The node without its package and folders: its id says them."""
    return f"{node.ref} · {node.kind} {short_name(node)} · {_place(node.where)}"


def short_name(node: Node) -> str:
    """``UplinkScheduler.onWake()`` of ``com.acme.uplink.UplinkScheduler.onWake()``."""
    if node.kind == "file" or "(" in node.title.removesuffix("()"):  # arguments may have dots
        return node.title
    parts = node.title.split(".")
    keep = 2 if node.kind == "function" else 1  # a function keeps its class
    while len(parts) > keep and parts[0][:1].islower():
        parts.pop(0)
    return ".".join(parts)


def _place(where: str) -> str:
    return where.rsplit("/", 1)[-1]


def _count(what: str, n: int) -> str:
    more = ", the first 40" if n > 40 else ""
    return f"{what} ({n}{'+' if n >= 80 else ''}{more}):"


def _node(node: Node, before: str = "", after: str = "") -> Entry:
    return Entry(f"{before}{_short(node)}{after}", full=f"{before}{_full(node)}{after}", level="")


def _edge(edge: Edge, here: Node) -> Entry:
    if edge.src.n == here.n:
        arrow, other = f"─{edge.rel}→", edge.dst
    else:
        arrow, other = f"←{edge.rel}─", edge.src
    at = f" (line {edge.line})" if edge.line else ""
    return _node(other, f"  {arrow} ", f"{at}{edge.flag}")


def _plain(text: str) -> Entry:
    return Entry(text, level="")


def _missing(ref: str) -> str:
    return (
        f"Error: no node {ref!r} in the graph. Use a reference exactly as the graph tools "
        "print it (graph:<node id>), or find it with graph_search or graph_locate."
    )


# -- graph_explore ---------------------------------------------------------------------------
PRINTS_SHOWN = 8  # log statements of one function in a look-up
FOLLOWED = {
    "calls": "what they call",
    "callers": "what calls them",
    "both": "what they call and what calls them",
    "affected": "what a change of them can affect",
}
NO_WAY = (
    "The graph can miss calls made through callbacks, interfaces, reflection or messages "
    "between processes, so this doesn't show that there is no connection."
)


def plural(n: int, word: str) -> str:
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def searched_text(s: explore.Searched) -> str:
    if not s.hits:
        return f'"{s.phrase}": nothing'
    many = f"{s.hits}+" if s.hits >= explore.MOST_HITS else str(s.hits)
    return f'"{s.phrase}": {many}' + ("" if s.complete else " with only some of the words")


def counted_text(c: codelines.Counted) -> str:
    if c.count is None:
        return "too little fixed text to look for"
    spans = "; ".join(a if a == b else f"{a} to {b}" for a, b in c.spans)
    good = f"; in the good run: {plural(c.good, 'line')}" if c.good else ""
    return plural(c.count, "line") + (f", {spans}" if spans else "") + good


def explored_lines(
    x: explore.Explored,
    number: Callable[[Node], str],
    name: Callable[[Node], Entry],
    counted: dict[int, codelines.Counted] | None = None,
) -> list[Entry]:
    """A look-up as the agent, or the model of a question, reads it. ``number`` is how the
    other lines point at a node, ``counted`` what each log statement has in the logs."""
    out: list[Entry] = []
    out.append(_plain("Searched: " + "; ".join(searched_text(s) for s in x.searched)))
    for s in x.searched:
        if s.others:
            names = ", ".join(short_name(n) for n in s.others)
            out.append(_plain(f'  "{s.phrase}" also fits, not followed: {names}'))
    if not x.found:
        return out
    out.append(_plain(""))
    links: dict[int, list[explore.Link]] = {}
    for link in x.links:
        links.setdefault(link.src.n, []).append(link)
    for f in x.found:
        entry = name(f.node)
        away = f" · {plural(f.depth, 'step')} away" if f.depth else ""
        entry.text += away
        entry.full += away if entry.full else ""
        out.append(entry)
        if f.signature:
            out.append(_plain(f"   signature: {f.signature[:300]}"))
        for line, text in f.comments[:5]:
            out.append(_plain(f"   comment{f' L{line}' if line else ''}: {text[:300]}"))
        for p in f.prints[:PRINTS_SHOWN]:
            out.append(_plain(f"   prints L{p.line or '?'} · {p.level or '?'} · {p.text[:240]}"))
            if counted is not None and p.s in counted:
                out.append(_plain(f"     in the logs: {counted_text(counted[p.s])}"))
        if len(f.prints) > PRINTS_SHOWN:
            out.append(_plain(f"   and {len(f.prints) - PRINTS_SHOWN} more log statements"))
        mine = links.get(f.node.n, [])
        for link in mine:
            at = f" (line {link.line})" if link.line else ""
            flag = " [INFERRED]" if link.inferred else ""
            out.append(_plain(f"   ─{link.rel}→ {number(link.dst)}{at}{flag}"))
        here = sum(1 for link in mine if link.rel != explore.OWNS)
        there = sum(1 for link in x.links if link.dst.n == f.node.n and link.rel != explore.OWNS)
        rest = [
            plural(n, f"more {what}")
            for n, what in ((f.calls - here, "call"), (f.callers - there, "caller"))
            if n > 0
        ]
        if rest:
            out.append(_plain(f"   not listed here: {', '.join(rest)}"))
    out.append(_plain(""))
    for w in x.ways:
        if not w.steps:
            out.append(
                _plain(
                    f"No way from {number(w.start)} to {number(w.end)}, or back, within "
                    f"{explore.MAX_PATH} steps. {NO_WAY}"
                )
            )
            continue
        turned = " (only this way round)" if w.turned else ""
        out.append(_plain("Way" + turned + ": " + " → ".join(number(n) for n in w.steps)))
    if x.left_out:
        total = f"more than {len(x.reached):,}" if x.more else f"{len(x.reached):,}"
        out.append(
            _plain(
                f"{len(x.found)} of {total} within {plural(x.steps, 'step')}, the nearest first. "
                "For the others, start from one of these, or use a higher limit."
            )
        )
    return out


def statements(x: explore.Explored) -> list[Statement]:
    return [p for f in x.found for p in f.prints]


def in_logs(ctx: ToolContext, those: list[Statement]) -> dict[int, codelines.Counted]:
    """How many lines of the log files each log statement can have printed."""
    store = codelines.LineStore(ctx.root)
    logged = [(p.text, p.pieces) for p in those]
    store.fill(ctx.index, logged)
    counts = store.counted(ctx.index, logged, ctx.good_runs)
    return {p.s: c for p, c in zip(those, counts, strict=True)}


def make_graph_tools(
    graph: GraphIndex, ctx: ToolContext, version_label: str, seen: "CodeSeen", *, logs: bool
) -> list[BaseTool]:
    """``logs``: the investigation has log files. ``seen`` keeps what the tools find."""
    fit = ctx.fit

    @tool(parse_docstring=True)
    def graph_locate(
        text: str, limit: int = 10, tool_call_id: Annotated[str, InjectedToolCallId] = ""
    ) -> str:
        """Find the code behind a runtime log line, a stack frame, a file:line, or a name.

        Matches the fixed text of the line to the log statements in the code (variables
        may differ), maps stack frames and file:line to the function there, and looks up
        class, logger and function names. Several functions can print the same text: check
        the candidates against the timeline and the call paths before you pick one.

        Args:
            text: A log line as it appears in the log (paste it whole), a stack frame such
                as "at com.acme.Foo.bar(Foo.java:42)", "Foo.java:42", or a name.
            limit: How many log statements to list at most (default 10).
        """
        found = graph.locate(text, min(max(limit, 1), MAX_RESULTS))
        parts: list[Entry] = []
        if found.statements:
            parts.append(_plain("Log statements that can print this line:"))
            for i, m in enumerate(found.statements, 1):
                s = m.statement
                how = (
                    "all text pieces match in order"
                    if m.complete
                    else f"{m.got} of {m.total} literal characters match"
                )
                same = f"; {m.same_text} statements share this text" if m.same_text > 1 else ""
                start = f"{i}. {s.ref} · {s.level or '?'} {s.call} in {s.node.title} · "
                rest = f"\n   {s.text[:300]}\n   match: {how}{same}"
                parts.append(
                    Entry(
                        f"{start}{_place(s.where)}{rest}",
                        full=f"{start}{s.where}{rest}",
                        level="",
                    )
                )
        listed: set[int] = set()
        for label, node, note in found.frames:
            if node is None:
                parts.append(_plain(f"Frame {label}: no file of that name in the graph."))
                continue
            listed.add(node.n)
            nearest = " (nearest function that starts before that line)" if node.line else ""
            parts.append(_node(node, f"Frame {label} → ", nearest + (f"; {note}" if note else "")))
        for name, nodes in found.names:
            new = [n for n in nodes[:5] if n.n not in listed]
            parts += [_node(n, f"Name {name}: ") for n in new]
        hit = [m.statement.node for m in found.statements if m.complete]
        hit += [node for _, node, _ in found.frames if node]
        hit += [n for _, nodes in found.names for n in nodes[:5]]
        seen.add(ctx.number(tool_call_id), [m.statement.node for m in found.statements], hit)
        if not parts:
            parts.append(
                _plain(
                    "Nothing in the graph matches. The text may be built at runtime, come from "
                    "code in a language without log extraction, or from outside this code base. "
                    "That doesn't show anything about what ran."
                )
            )
        return fit(tool_call_id, parts, title=f"Graph {version_label}", narrow="a lower limit")

    @tool(parse_docstring=True)
    def graph_search(
        query: str,
        kind: str | None = None,
        limit: int = 20,
        looking_for: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Find code nodes by name: classes, functions, files (camelCase and snake_case
        parts match too).

        Args:
            query: Words of the name, e.g. "token refresh", "UplinkScheduler", "can_gateway".
            kind: Only this kind: function, class, file.
            limit: At most this many (default 20, at most 50).
            looking_for: One sentence: what you hope to find or settle with this call.
        """
        nodes = graph.search(query, kind, min(max(limit, 1), MAX_RESULTS))
        if not nodes:
            return f"No node matches {query!r}. Try fewer or other words, or graph_locate."
        return fit(
            tool_call_id,
            [_node(n, after=f" · degree {graph.degree(n.n)}") for n in nodes],
            title=f"{len(nodes)} nodes (best first):",
            narrow="a lower limit, a kind, or more words",
        )

    @tool(parse_docstring=True)
    def graph_node(ref: str, tool_call_id: Annotated[str, InjectedToolCallId] = "") -> str:
        """Show one node: what it is, where, the log statements it prints, and its edges.

        Args:
            ref: The node, as graph:<node id> (a log statement's :L<line> is ignored here).
        """
        node = graph.node(ref)
        if node is None:
            return _missing(ref)
        about = f"  language: {node.lang or '?'}"
        if node.community is not None:
            about += f"; community {node.community}"
        lines: list[Entry] = []
        stmts = graph.statements_of(node, 60)
        if stmts:
            lines.append(_plain(f"Log statements ({len(stmts)}; cite one as {node.ref}:L<line>):"))
            for s in stmts:
                text = f"{s.level or '?'} · {s.text[:240]}"
                lines.append(
                    Entry(f"  L{s.line or '?'} · {text}", full=f"  {s.ref} · {text}", level="")
                )
        edges = graph.edges_of(node, "both", None, limit=80)
        out = [e for e in edges if e.src.n == node.n]
        inc = [e for e in edges if e.dst.n == node.n]
        seen.add(ctx.number(tool_call_id), [], [node])
        if out:
            lines.append(_plain(_count("Outgoing", len(out))))
            lines += [_edge(e, node) for e in out[:40]]
        if inc:
            lines.append(_plain(_count("Incoming", len(inc))))
            lines += [_edge(e, node) for e in inc[:40]]
        return fit(
            tool_call_id,
            lines,
            title=f"{_full(node)}\n{about}",
            narrow="graph_neighbors with a direction and relations",
        )

    @tool(parse_docstring=True)
    def graph_neighbors(
        ref: str,
        direction: str = "both",
        relations: list[str] | None = None,
        depth: int = 1,
        limit: int = 50,
        looking_for: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """List the nodes connected to a node: callers (in), callees (out), or both.

        Args:
            ref: The node, as graph:<node id>.
            direction: "in" (who calls or uses it), "out" (what it calls or uses), or "both".
            relations: Only these relations, e.g. ["calls"]. Default: all but PRINTS_LOG.
            depth: 1 or 2 steps (default 1).
            limit: At most this many edges (default 50, at most 200).
            looking_for: One sentence: what you hope to find or settle with this call.
        """
        node = graph.node(ref)
        if node is None:
            return _missing(ref)
        if direction not in ("in", "out", "both"):
            return 'Error: direction is "in", "out" or "both".'
        rows = neighbours_bfs(
            graph, node, direction, relations, min(max(depth, 1), 2), min(max(limit, 1), 200)
        )
        if not rows:
            return f"{node.title} has no {direction} edges" + (
                f" with relations {', '.join(relations)}." if relations else "."
            )
        around = [n for _, edge in rows for n in (edge.src, edge.dst)]
        seen.add(ctx.number(tool_call_id), around, [node])
        lines: list[Entry] = []
        for d, edge in rows:
            if d == 1:
                lines.append(_edge(edge, node))
                continue
            # The first node of a second step is in the list above, with its id.
            short = f"    step 2: {short_name(edge.src)} ─{edge.rel}→ "
            lines.append(
                Entry(
                    f"{short}{_short(edge.dst)}{edge.flag}",
                    full=f"    step 2: {edge.src.ref} ─{edge.rel}→ {_full(edge.dst)}{edge.flag}",
                    level="",
                )
            )
        return fit(
            tool_call_id,
            lines,
            title=f"From {_short(node)}:",
            narrow="one direction, fewer relations, depth 1 or a lower limit",
        )

    @tool(parse_docstring=True)
    def graph_path(
        from_ref: str,
        to_ref: str,
        relations: list[str] | None = None,
        max_steps: int = 6,
        directed: bool = True,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Find a shortest path between two nodes, e.g. how a caller reaches a failing function.

        Args:
            from_ref: Start node, as graph:<node id>.
            to_ref: End node, as graph:<node id>.
            relations: Only these relations. Default: calls and other behaviour edges
                (not contains, method, imports, references or PRINTS_LOG).
            max_steps: Longest path to look for (default 6, at most 10).
            directed: Follow edges only in their direction (default). False ignores direction.
        """
        a, b = graph.node(from_ref), graph.node(to_ref)
        if a is None:
            return _missing(from_ref)
        if b is None:
            return _missing(to_ref)
        path = graph.path(a, b, min(max(max_steps, 1), 10), relations, directed)
        if path is None:
            return (
                f"No {'directed ' if directed else ''}path from {a.title} to {b.title} within "
                f"{max_steps} steps"
                + (" (try directed=false, other relations or more steps)." if directed else ".")
                + " The graph may miss calls made through interfaces, callbacks or IPC."
            )
        if not path:
            return "The two references are the same node."
        steps_on_it = [a, *(edge.dst for edge in path)]
        found = explore.Way(a, b, steps_on_it)
        seen.add(ctx.number(tool_call_id), steps_on_it, [a, b], [found])
        lines = [_node(a)]
        arrow = "→" if directed else "─ (direction ignored)"
        for edge in path:
            lines.append(_node(edge.dst, f"  ─{edge.rel}{arrow} ", edge.flag))
        if any(e.conf != "EXTRACTED" for e in path):
            lines.append(
                _plain(
                    "Some steps were inferred by Graphify: check them in other evidence before "
                    "relying on this path."
                )
            )
        steps = f"{len(path)} step{'s' if len(path) != 1 else ''}"
        return fit(tool_call_id, lines, title=f"Path, {steps}:")

    @tool(parse_docstring=True)
    def graph_tree(
        path: str = "",
        looking_for: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """List one folder of the code: its sub-folders and files with counts of
        functions and log statements.

        Args:
            path: The folder, e.g. "app/src/main/java/com/acme/uplink". Empty = the top.
            looking_for: One sentence: what you hope to find or settle with this call.
        """
        folders, files = graph.tree(path)
        if not folders and not files:
            return f"No folder {path!r} in the graph. See /graph/graph.md for the folders."
        lines = [f"/{path.strip('/')}" if path.strip("/") else "(top)"]
        lines += [
            f"  {name}/ · {n:,} files · {fn:,} functions · {lg:,} log statements"
            for name, n, fn, lg in folders
        ]
        lines += [
            f"  {name} · {lang or '?'} · {fn:,} functions · {lg:,} log statements"
            for name, lang, _nodes, fn, lg in files
        ]
        return fit(
            tool_call_id,
            [_plain(line) for line in lines[1:]],
            title=lines[0],
            narrow="a folder further down",
        )

    @tool(parse_docstring=True)
    def graph_community(
        community: int,
        looking_for: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """List the main members of a community (a cluster of closely connected code).

        Args:
            community: The community number, as graph.md or graph_node show it.
            looking_for: One sentence: what you hope to find or settle with this call.
        """
        found = graph.community(community)
        if found is None:
            return f"No community {community}."
        name, size, nodes = found
        return fit(
            tool_call_id,
            [_node(n) for n in nodes],
            title=f"Community {community}: {name}, {size:,} nodes. Most connected:",
        )

    @tool(parse_docstring=True)
    def graph_explore(
        find: list[str],
        follow: str = "",
        to: list[str] | None = None,
        steps: int = 2,
        limit: int = 40,
        count_logs: bool = True,
        looking_for: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Answer "what happens in the code when…", "how does A reach B" or "what does a change
        of X affect" in one call: find code by words and follow it from there.

        It searches names, the fixed text of log statements and WHY/NOTE comments, takes the
        best hits, and follows them. Each function comes with its log statements and how many
        lines of the log files they can have printed. Calls through an interface go on to the
        methods that implement it, marked [INFERRED].

        Args:
            find: One to six phrases of words the code would use, e.g. ["wake received",
                "on wake", "power state"], or references (graph:<node id>).
            follow: "calls" (what the hits call; the default), "callers", "both", "affected"
                (what a change can reach: callers, sub-classes, users) or "none".
            to: Phrases or references of a second place: also find the way from the hits there.
            steps: How far to follow, 1 to 6 (default 2).
            limit: At most this many functions, nearest first (default 40, at most 100).
            count_logs: False leaves the log files out, when you only need the code.
            looking_for: One sentence: what you hope to find or settle with this call.
        """
        if follow and follow not in explore.FOLLOW:
            return f"Error: follow is one of {', '.join(explore.FOLLOW)}."
        if not any(p.strip() for p in find):
            return "Error: give at least one phrase or reference in find."
        x = explore.explore(graph, find, follow, to, steps, limit)
        if not x.found:
            tried = "; ".join(searched_text(s) for s in x.searched)
            return (
                f"Nothing in the graph fits ({tried}). Try other words the code may use, or "
                "graph_tree for the folders. That doesn't show anything about what ran."
            )
        counted = in_logs(ctx, statements(x)) if logs and count_logs else None
        there = {f.node.n for f in x.found}
        call = ctx.number(tool_call_id)
        seen.add(
            call,
            [f.node for f in x.found],
            [n for s in x.searched for n in s.picked if n.n in there],
            x.ways,
            x.searched,
            x.more or x.left_out > 0,
        )
        numbers = {f.node.n: str(i) for i, f in enumerate(x.found, 1)}

        def number(node: Node) -> str:
            return numbers.get(node.n, node.ref)

        def name(node: Node) -> Entry:
            return _node(node, f"{number(node)}. ")

        what = f", {FOLLOWED[x.follow]}" if x.follow in FOLLOWED else ""
        lines = explored_lines(x, number, name, counted)
        if counted and any(c.count or c.good for c in counted.values()):
            lines.append(_plain(f"To read those log lines in time order: graph_log_lines({call})."))
        return fit(
            tool_call_id,
            lines,
            title=f"Graph {version_label}{what}:",
            narrow="fewer steps, a lower limit, or one phrase",
        )

    @tool(parse_docstring=True)
    def graph_log_lines(
        look_up: int | None = None,
        code: list[str] | None = None,
        start: str | None = None,
        end: str | None = None,
        files: list[str] | None = None,
        looking_for: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Filter the log files by code: the lines that the log statements of some functions
        can have printed, from all files, merged by time. It shows what of the code ran, in
        which order, and which of its log texts never came.

        Args:
            look_up: The number of a graph tool's result: all functions that it found.
            code: Or these functions, as references (graph:<node id>).
            start: Start of a time window, as in log_search. Default: all of the logs.
            end: End of the time window.
            files: Only these files: paths, names or glob patterns. Default all.
            looking_for: One sentence: what you hope to find or settle with this call.
        """
        refs = list(code or [])
        if look_up is not None:
            found = seen.found_by(look_up)
            if found is None:
                return f"Error: #{look_up} is not a result of a graph tool that found code."
            refs += found
        nodes = {ref: graph.node(ref) for ref in dict.fromkeys(refs)}
        if not nodes:
            return "Error: give look_up, the number of a graph result, or references in code."
        if missing := next((ref for ref, node in nodes.items() if node is None), None):
            return _missing(missing)
        chosen = {n.n: n for n in nodes.values() if n}
        prints = [p for n in chosen.values() for p in graph.statements_of(n, explore.MAX_PRINTS)]
        seen.add(
            ctx.number(tool_call_id), chosen.values(), [n for r in code or [] if (n := nodes[r])]
        )
        if not prints:
            return (
                f"The {plural(len(chosen), 'place')} in the code have no log statements in the "
                "graph, so no line can be found by them. That doesn't show whether they ran."
            )
        logged = [(p.text, p.pieces) for p in prints]
        store = codelines.LineStore(ctx.root)
        try:
            store.fill(ctx.index, logged)
            lines, total = store.read(
                ctx.index,
                logged,
                files=ctx.files(files),
                start=start,
                end=end,
                limit=MAX_LOG_LINES,
            )
            left = left_out(ctx, files, start, end, empty=not lines)
        except LogQueryError as exc:
            return f"Error: {exc}"
        per = Counter(i for _, fits in lines for i in fits)
        legend = [
            f"{i + 1}. {short_name(p.node)} L{p.line or '?'} · {p.level or '?'} · {p.text[:160]} · "
            + (plural(per[i], "line") if per[i] else "no line")
            for i, p in enumerate(prints)
            if per[i] or codelines.literal(p.pieces) >= codelines.MIN_LITERAL
        ]
        short = sum(codelines.literal(p.pieces) < codelines.MIN_LITERAL for p in prints)
        about = [
            "Log statements, and how many lines each can have printed here:",
            *legend[:MOST_STATEMENTS],
        ]
        if len(legend) > MOST_STATEMENTS:
            about.append(f"and {len(legend) - MOST_STATEMENTS} more statements")
        if short:
            about.append(f"{plural(short, 'statement')} with too little fixed text to look for")
        about.append("No line doesn't show that the code didn't run: the level can be off.")
        head = (
            f"{plural(total, 'line')} fit the log statements of {plural(len(chosen), 'place')} in "
            "the code, merged by time; ← says which statement"
            + (f" (only the first {len(lines):,}: narrow the window)" if total > len(lines) else "")
        )
        if lines:
            ctx.describe(tool_call_id, [line for line, _ in lines])
        out = [_plain(x) for x in (*about, "")]
        for line, fits in lines:
            row = entry(line)
            row.text += "  ← " + ", ".join(str(i + 1) for i in fits)
            out.append(row)
        return fit(
            tool_call_id,
            out,
            title=head + left,
            narrow="a time window, fewer files, or only some of the functions in code",
        )

    return [
        graph_explore,
        *([graph_log_lines] if logs else []),
        graph_locate,
        graph_search,
        graph_node,
        graph_neighbors,
        graph_path,
        graph_tree,
        graph_community,
    ]
