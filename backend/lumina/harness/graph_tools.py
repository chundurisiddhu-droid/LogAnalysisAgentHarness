"""The agent's graph tools (H7): the project's code graph, from the version the
investigation uses, read-only.

Every answer names nodes the way reports cite them: ``graph:<node id>`` for code and
``graph:<node id>:L<line>`` for a log statement (the function that prints it, and its
line), with ``file:line``. Edges that Graphify only inferred are marked, because they are
never enough on their own.

A node id already holds the path of its file, so lists show the file's name and line only;
``graph_node`` shows the whole path and name. The saved copy of a result has everything.
"""

from collections.abc import Callable
from typing import Annotated

from langchain_core.tools import BaseTool, InjectedToolCallId, tool

from lumina.graphs.query import Edge, GraphIndex, Node, neighbours_bfs
from lumina.harness.output import Entry

Fit = Callable[..., str]
MAX_RESULTS = 50


def _full(node: Node) -> str:
    return f"{node.ref} · {node.kind} {node.title} · {node.where}"


def _short(node: Node) -> str:
    """The node without its package and folders: its id says them."""
    return f"{node.ref} · {node.kind} {_name(node)} · {_place(node.where)}"


def _name(node: Node) -> str:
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


def make_graph_tools(graph: GraphIndex, fit: Fit, version_label: str) -> list[BaseTool]:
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
        lines: list[Entry] = []
        for d, edge in rows:
            if d == 1:
                lines.append(_edge(edge, node))
                continue
            # The first node of a second step is in the list above, with its id.
            short = f"    step 2: {_name(edge.src)} ─{edge.rel}→ "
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

    return [
        graph_locate,
        graph_search,
        graph_node,
        graph_neighbors,
        graph_path,
        graph_tree,
        graph_community,
    ]
