"""The agent's two tools for the source code (docs/21): read a place, and search. Read-only.

The code graph says where to look: a code base has millions of lines, so the agent reads the few
functions that the log and the graph lead to. Lines are printed with their number under
``code:<path>``, the way a report cites them: ``code:<path>:<line>``.
"""

from collections.abc import Callable
from typing import Annotated, Any

from langchain_core.tools import BaseTool, InjectedToolCallId, tool

from lumina.graphs.query import Node
from lumina.harness.graph_tools import short_name
from lumina.harness.output import MAX_LINE, Entry
from lumina.source.reading import TURNED_OFF, NoPlace, Place, SourceCode
from lumina.source.store import Hits

Fit = Callable[..., str]
# What the tab Code of the investigation shows: called with the call's id and what was read.
Tell = Callable[[str, dict[str, Any]], None]
MOST_LINES = 300  # of one code_read
MOST_HITS = 200  # of one code_search
FUNCTIONS = 20  # that a search names
FOLDERS = 12
OTHER_CODE = (
    "NOT THE GRAPH'S CODE: this source code is of another commit than the graph. Lines and "
    "content may differ from the software in the ticket, so nothing is ruled out with it."
)


def _plain(text: str) -> Entry:
    return Entry(text, level="")


def _line(path: str, number: int, text: str) -> Entry:
    return Entry(text, f"code:{path}", number, level="")


def _cut(place: Place, room: int) -> int:
    """The last line that fits."""
    used = 0
    for n in range(place.first, place.last + 1):
        used += min(len(place.lines[n - 1]), MAX_LINE) + 10
        if n - place.first >= MOST_LINES or (used > room and n > place.first):
            return n - 1
    return place.last


def _which(node: Node) -> str:
    return f"{node.ref} · {node.kind} {short_name(node)}"


def make_code_tools(
    code: SourceCode | None, fit: Fit, tokens: int, tell: Tell = lambda _id, _data: None
) -> list[BaseTool]:
    """``code``: None only when ``tools.idle`` replaces what the tools do. ``tokens``: how long a
    result may be."""

    def title(*more: str) -> str:
        lines = [f"Source code of graph {code.label}", *more]
        if not code.fits:
            lines.append(OTHER_CODE)
        return "\n".join(x for x in lines if x)

    @tool(parse_docstring=True)
    def code_read(
        where: str,
        looking_for: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Read the source code of one function, or lines of one file.

        Find the place first, with graph_locate or the other graph tools: they give the
        reference of the function. It comes with the comments above it, which often say what it
        should do. Cite a line as code:<path>:<line>, or code:<path>:<first>-<last>.

        Args:
            where: graph:<node id> for a function or class; or "<path>:<line>" for the function
                around a line, "<path>:<first>-<last>" for lines, "<path>" for a file from its
                start. At most 300 lines come at once; the answer says how to read on.
            looking_for: One sentence: what you hope to find or settle with this call.
        """
        if not code.allowed():
            return f"Error: {TURNED_OFF}."
        try:
            place = code.place(where)
        except NoPlace as exc:
            return f"Error: {exc}"
        if not place.lines:
            return f"{place.path} is empty."
        last = _cut(place, tokens * 4 - 1200)
        about = f"lines {place.first:,}-{last:,} of {len(place.lines):,}"
        if place.node is not None:
            about = f"{_which(place.node)} · {about}"
        body = [_line(place.path, n, place.lines[n - 1]) for n in range(place.first, last + 1)]
        if last < place.last:
            body.append(
                _plain(
                    f"NOT ALL: lines {last + 1:,}-{place.last:,} follow. Read on with "
                    f'code_read("{place.path}:{last + 1}-{place.last}").'
                )
            )
        node = place.node
        tell(
            tool_call_id,
            {
                "what": "read",
                "path": place.path,
                "first": place.first,
                "last": last,
                "name": short_name(node) if node is not None and node.kind != "file" else "",
                "node": node.id if node is not None else "",
            },
        )
        return fit(tool_call_id, body, title=title(about, place.note), narrow="fewer lines")

    @tool(parse_docstring=True)
    def code_search(
        pattern: str,
        folder: str = "",
        ignore_case: bool = False,
        limit: int = 60,
        looking_for: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Search the lines of the source code with a regular expression.

        For what the code graph doesn't know: where a constant, a setting, a message id or a
        property is written, set or read. Name a folder that the graph led you to; search the
        whole code only when the graph leads nowhere.

        Args:
            pattern: A regular expression for one line, e.g. "TIMEOUT_MS\\s*=" or
                "setMuted\\(". Text that is no regular expression is searched as it stands.
            folder: Only this folder or file, e.g. "audio/service/". Empty = the whole code.
            ignore_case: True when upper and lower case don't matter.
            limit: List at most this many lines (default 60, at most 200). All are counted.
            looking_for: One sentence: what you hope to find or settle with this call.
        """
        if not code.allowed():
            return f"Error: {TURNED_OFF}."
        if not pattern.strip():
            return "Error: give a pattern."
        inside = folder.replace("\\", "/").removeprefix("code:").removeprefix("./").strip("/ ")
        if inside and code.store.has_folder(inside + "/"):
            inside += "/"
        elif inside and code.store.text(inside) is None:
            named = code.store.named(inside)
            return f"Error: there is no folder or file {folder!r} that you may read." + (
                f" Files with that name: {', '.join(named)}." if named else ""
            )
        most = min(max(limit, 1), MOST_HITS)
        found = code.store.search(pattern, inside=inside, ignore_case=ignore_case, limit=most)
        if found.too_slow:
            return (
                "Error: this pattern tries far too many ways to match (seen in "
                f"{found.too_slow}). Write it without repeats inside repeats, such as (a+)+."
            )
        tell(
            tool_call_id,
            {
                "what": "searched",
                "pattern": pattern[:300],
                "inside": inside,
                "hits": found.total,
                "files": found.files,
                "searched": found.searched,
            },
        )
        body: list[Entry] = []
        for hit in found.hits:
            body.append(_line(hit.path, hit.line, hit.text))
        body += _functions(code, found)
        return fit(
            tool_call_id,
            body,
            title=title(*_says(found, pattern, inside, most)),
            what="lines",
            narrow="a folder, or a longer pattern",
        )

    return [code_read, code_search]


def _says(found: Hits, pattern: str, inside: str, most: int) -> list[str]:
    """What a search did, for the lines above its hits."""

    def n(many: int, word: str) -> str:
        return f"{many:,} {word}" + ("" if many == 1 else "s")

    where = f"in {inside}" if inside else "in the whole code"
    out = [
        f"{pattern!r} {where}: {n(found.total, 'line')} in {n(found.files, 'file')}, "
        f"{n(found.searched, 'file')} searched."
    ]
    if found.plain:
        out.append(f"Searched as plain text, not as a regular expression: {found.plain}.")
    if found.stopped:
        out.append(
            "NOT ALL FILES: the search took too long and stopped, so there can be more. Name a "
            "folder."
        )
    if found.total > len(found.hits):
        ways = "a folder or a longer pattern" + (
            f", or a higher limit (at most {MOST_HITS})" if most < MOST_HITS else ""
        )
        out.append(f"NOT ALL HITS: the first {len(found.hits)} are listed. To get closer: {ways}.")
        top = sorted(found.per_folder.items(), key=lambda x: (-x[1], x[0]))
        more = f" and {len(top) - FOLDERS} more" if len(top) > FOLDERS else ""
        out.append("Lines in: " + ", ".join(f"{f} {c:,}" for f, c in top[:FOLDERS]) + more)
    if not found.total:
        out.append(
            "That proves nothing: a text can be put together at runtime, and folders can be left "
            "out. Try a shorter pattern, or the graph tools."
        )
    return out


def _functions(code: SourceCode, found: Hits) -> list[Entry]:
    """The functions with a hit, so that the next step is to read one of them."""
    inside: dict[str, tuple[Node, list[int]]] = {}
    files: dict[str, list[str]] = {}
    for hit in found.hits:
        if hit.path not in files:
            file = code.store.file(hit.path)
            files[hit.path] = file.lines if file is not None else []
        node = code.function_of(hit.path, files[hit.path], hit.line)[0]
        if node is not None:
            inside.setdefault(node.id, (node, []))[1].append(hit.line)
    if not inside:
        return []
    out = [_plain("In these functions:")]
    for node, lines in list(inside.values())[:FUNCTIONS]:
        at = ", ".join(str(x) for x in lines[:5]) + (" and more" if len(lines) > 5 else "")
        out.append(_plain(f"  {_which(node)} · line {at}"))
    if len(inside) > FUNCTIONS:
        out.append(_plain(f"  and {len(inside) - FUNCTIONS} more functions"))
    return out
