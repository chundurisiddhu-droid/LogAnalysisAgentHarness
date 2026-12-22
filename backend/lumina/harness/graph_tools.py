"""The agent's graph tools (H7): the project's code graph, from the version the
investigation uses, read-only.

Every answer names nodes the way reports cite them: ``graph:<node id>`` for code and
``graph:<node id>:L<line>`` for a log statement (the function that prints it, and its
line), with ``file:line``. Edges that Graphify only inferred are marked, because they are
never enough on their own.
"""

from collections.abc import Callable
from typing import Annotated

from langchain_core.tools import BaseTool, InjectedToolCallId, tool

from lumina.graphs.query import Edge, GraphIndex, Node, neighbours_bfs

Fit = Callable[..., str]
MAX_RESULTS = 50


def _node_line(node: Node, extra: str = "") -> str:
    return f"{node.ref} · {node.kind} {node.title} · {node.where}{extra}"


def _edge_line(edge: Edge, here: Node) -> str:
    if edge.src.n == here.n:
        arrow, other = f"─{edge.rel}→", edge.dst
    else:
        arrow, other = f"←{edge.rel}─", edge.src
    at = f" (line {edge.line})" if edge.line else ""
    return f"  {arrow} {_node_line(other)}{at}{edge.flag}"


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
        parts: list[str] = [f"Graph {version_label}"]
        if found.statements:
            parts.append("Log statements that can print this line:")
            for i, m in enumerate(found.statements, 1):
                s = m.statement
                how = (
                    "all text pieces match in order"
                    if m.complete
                    else f"{m.got} of {m.total} literal characters match"
                )
                same = f"; {m.same_text} statements share this text" if m.same_text > 1 else ""
                parts.append(
                    f"{i}. {s.ref} · {s.level or '?'} {s.call} in {s.node.title} · {s.where}\n"
                    f"   {s.text[:300]}\n   match: {how}{same}"
                )
        for label, node, note in found.frames:
            if node is None:
                parts.append(f"Frame {label}: no file of that name in the graph.")
            else:
                parts.append(
                    f"Frame {label} → {_node_line(node)}"
                    + (" (nearest function that starts before that line)" if node.line else "")
                    + (f"; {note}" if note else "")
                )
        for name, nodes in found.names:
            parts.append(f"Name {name}: " + "; ".join(_node_line(n) for n in nodes[:5]))
        if len(parts) == 1:
            parts.append(
                "Nothing in the graph matches. The text may be built at runtime, come from code "
                "in a language without log extraction, or from outside this code base. That "
                "doesn't show anything about what ran."
            )
        return fit(tool_call_id, "\n".join(parts), what="lines")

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
        lines = [f"{len(nodes)} nodes (best first):"]
        lines += [_node_line(n, f" · degree {graph.degree(n.n)}") for n in nodes]
        return fit(tool_call_id, "\n".join(lines), what="nodes")

    @tool(parse_docstring=True)
    def graph_node(ref: str, tool_call_id: Annotated[str, InjectedToolCallId] = "") -> str:
        """Show one node: what it is, where, the log statements it prints, and its edges.

        Args:
            ref: The node, as graph:<node id> (a log statement's :L<line> is ignored here).
        """
        node = graph.node(ref)
        if node is None:
            return _missing(ref)
        lines = [
            _node_line(node),
            f"  name: {node.qual or node.name}; language: {node.lang or '?'}",
        ]
        if node.community is not None:
            lines.append(f"  community {node.community}")
        stmts = graph.statements_of(node, 60)
        if stmts:
            lines.append(f"Log statements ({len(stmts)}):")
            lines += [
                f"  {s.ref} · {s.level or '?'} · line {s.line} · {s.text[:240]}" for s in stmts
            ]
        edges = graph.edges_of(node, "both", None, limit=80)
        out = [e for e in edges if e.src.n == node.n]
        inc = [e for e in edges if e.dst.n == node.n]
        if out:
            lines.append(f"Outgoing ({len(out)}{'+' if len(out) >= 80 else ''}):")
            lines += [_edge_line(e, node) for e in out[:40]]
        if inc:
            lines.append(f"Incoming ({len(inc)}{'+' if len(inc) >= 80 else ''}):")
            lines += [_edge_line(e, node) for e in inc[:40]]
        return fit(tool_call_id, "\n".join(lines), what="lines")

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
        lines = [f"From {_node_line(node)}:"]
        for d, edge in rows:
            if d == 1:
                lines.append(_edge_line(edge, node))
            else:
                lines.append(
                    f"    step 2: {edge.src.ref} ─{edge.rel}→ {_node_line(edge.dst)}{edge.flag}"
                )
        return fit(tool_call_id, "\n".join(lines), what="edges")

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
        lines = [f"Path, {len(path)} steps:", _node_line(a)]
        arrow = "→" if directed else "─ (direction ignored)"
        for edge in path:
            lines.append(f"  ─{edge.rel}{arrow} {_node_line(edge.dst)}{edge.flag}")
        if any(e.conf != "EXTRACTED" for e in path):
            lines.append(
                "Some steps were inferred by Graphify: check them in other evidence before "
                "relying on this path."
            )
        return fit(tool_call_id, "\n".join(lines), what="lines")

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
        return fit(tool_call_id, "\n".join(lines), what="entries")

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
        lines = [f"Community {community}: {name}, {size:,} nodes. Most connected:"]
        lines += [_node_line(n) for n in nodes]
        return fit(tool_call_id, "\n".join(lines), what="nodes")

    return [
        graph_locate,
        graph_search,
        graph_node,
        graph_neighbors,
        graph_path,
        graph_tree,
        graph_community,
    ]
