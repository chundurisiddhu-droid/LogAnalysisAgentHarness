"""LUMINA's own tools for the agent: the log tools (H2) and ``ask_user`` (H4).

Deep Agents adds the file tools (``ls``, ``read_file``, ``grep``, ``glob``,
``write_file``, ``edit_file``); LUMINA adds ``write_todos`` for the plan. The log tools
query the investigation's log index, never the files whole, and cite every line as
``/inputs/<file>:<line>`` so the agent can quote it in notes and reports. Results over
the admin's size limit go to a file with a summary written by the tool itself.
"""

import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any

from langchain_core.tools import BaseTool, InjectedToolCallId, StructuredTool, tool
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from lumina.harness import output
from lumina.harness.config import HarnessConfig
from lumina.harness.logindex import (
    LEVEL_ORDER,
    FileInfo,
    Line,
    LogIndex,
    LogQueryError,
    Spans,
    display_ts,
    kind_of_line,
    split_line,
)
from lumina.harness.output import Entry

MAX_MATCHES = 20_000
MAX_SLICE = 50_000
MAX_LINES_CALL = 500
MAX_CONTEXT_MATCHES = 200
MAX_TRACES = 20_000


@dataclass
class ToolContext:
    """What the tools of one turn share with the harness."""

    root: Path
    harness: HarnessConfig
    index_path: Path
    # tool_call_id -> call number (#37), filled in by the trace middleware before the tool runs.
    numbers: dict[str, int] = field(default_factory=dict)
    # Call number -> (what the result is, in one line; whether it has a fatal line), for the
    # decision model.
    about: dict[int, tuple[str, bool]] = field(default_factory=dict)
    # Input files that people marked as a good run: logs of the same steps from a run that worked.
    good_runs: tuple[str, ...] = ()
    new_good_runs: tuple[str, ...] = ()  # those that the agent hears of in this turn
    _index: LogIndex | None = None

    @property
    def index(self) -> LogIndex:
        if self._index is None:
            self._index = LogIndex(self.index_path)
        return self._index

    @property
    def aside(self) -> tuple[str, ...]:
        """The good runs that a search leaves out unless they are named: they show nothing about
        the failure. Without a log of the failure they are all there is to search."""
        if all(f.path in self.good_runs for f in self.index.files()):
            return ()
        return self.good_runs

    def files(self, files: list[str] | None) -> list[str] | None:
        """The files a search looks at."""
        if files or not (aside := self.aside):
            return files
        return [f.path for f in self.index.files() if f.path not in aside]

    def number(self, tool_call_id: str) -> int:
        return self.numbers.get(tool_call_id, 0)

    def fit(self, tool_call_id: str, body: str | list[Entry], **kwargs: Any) -> str:
        n = self.number(tool_call_id)
        if n == 0:
            text = body if isinstance(body, str) else output.compose(body)
            title = kwargs.get("title")
            return f"{title}\n{text}" if title else text
        return output.fit(self.root, n, body, self.harness, **kwargs)

    def describe(self, tool_call_id: str, lines: list[Line]) -> None:
        """Facts about a result that code knows for sure (see harness/decision.py)."""
        files = len({ln.path for ln in lines})
        text = f"{len(lines):,} lines from {files} file{'s' if files != 1 else ''}"
        for first, last in Spans(lines).all():
            text += f", {first.when()} to {last.when()}"
        levels = Counter(ln.level for ln in lines if ln.level)
        if levels:
            order = sorted(levels, key=lambda lv: LEVEL_ORDER.get(lv, 9), reverse=True)
            text += ", levels " + " ".join(f"{lv}:{levels[lv]:,}" for lv in order)
        self.about[self.number(tool_call_id)] = (f"{text}, no crash.", "F" in levels)

    def close(self) -> None:
        if self._index is not None:
            self._index.close()


BINARY_NOTE = (
    "The log tools don't search binary files: nothing in them counts as checked until you read "
    "them another way."
)
DLT_NOTE = (
    "A binary DLT trace needs a decoder first: a project script for it, or run_python, if you "
    "have one. Otherwise list the trace under gaps and ask the engineers for a text export "
    "(DLT Viewer can write one)."
)


def undecodable(path: str, kind: str | None) -> str:
    """What read_file says about a file that isn't UTF-8 text; ``kind`` is the index's."""
    if kind == "text":
        return (
            f"Error: {path} is text, but not in UTF-8, so read_file can't open it. The log tools "
            "can: log_lines for its exact lines, log_search, log_slice."
        )
    if kind == "dlt-binary":
        return f"Error: {path} is a binary DLT trace, not text. {DLT_NOTE}"
    return f"Error: {path} is a binary file, not text. {BINARY_NOTE}"


def _err(exc: Exception) -> str:
    return f"Error: {exc}"


def _hour(line: Line, year: bool) -> str:
    """The hour a line falls in, without the year when some of the lines don't have one."""
    if line.ts is None:
        return f"{int(line.uptime // 3600)}h after boot" if line.uptime is not None else "no time"
    if line.ts_kind == "t":
        return line.ts[11:13] + "h"
    return line.ts[0 if year else 5 : 13] + "h"


def _kind_of(ts: str) -> str:
    if ts.startswith("0000-00-00"):
        return "t"
    return "md" if ts.startswith("0000-") else "f"


def _most(items: list[tuple[str, int]], limit: int, what: str) -> str:
    more = f" · {len(items) - limit:,} more {what}" if len(items) > limit else ""
    return " · ".join(f"{name} {n:,}" for name, n in items[:limit]) + more


def _search_summary(lines: list[Line]) -> str:
    per_file = Counter(ln.path for ln in lines)
    year = not any(ln.ts_kind == "md" for ln in lines)
    per_hour = Counter(_hour(ln, year) for ln in lines)
    parts = [
        "matches per file: " + _most(per_file.most_common(), 8, "files"),
        "matches per hour: " + _most(sorted(per_hour.items()), 24, "hours"),
    ]
    parts += [
        f"first {first.when()} ({first.path}:{first.line_no}) · "
        f"last {last.when()} ({last.path}:{last.line_no})"
        for first, last in Spans(lines).all()
    ]
    return "\n".join(parts)


def _entry(line: Line, context: bool = False) -> Entry:
    return Entry(line.body(), line.path, line.line_no, line.level, context)


def _left_out(
    ctx: ToolContext,
    files: list[str] | None,
    start: str | None,
    end: str | None,
    *,
    min_level: str | None = None,
    empty: bool = False,
) -> str:
    """A line on the files a call couldn't look at, so silence about them isn't read as
    "nothing there"."""
    left = ctx.index.left_out(files, start, end, min_level=min_level, empty=empty)
    note = ""
    if not files and (aside := ctx.aside):
        left = [x for x in left if not x.startswith(tuple(f"{g} (" for g in aside))]
        named = ", ".join(aside[:5]) + (" and more" if len(aside) > 5 else "")
        note = f"\nWithout the good run ({named}): name it in files to look there."
    if not left:
        return note
    more = f"; and {len(left) - 5} more files" if len(left) > 5 else ""
    return "\nNot searched: " + "; ".join(left[:5]) + more + "." + note


def describe(f: FileInfo) -> str:
    """One input file: size, lines, log format, time range, boot sessions, levels."""
    if f.kind != "text":
        return f"{f.path} · {f.size:,} bytes · {f.kind}, not indexed"
    if f.first_ts and f.last_ts:
        when = (
            f"{display_ts(f.first_ts, _kind_of(f.first_ts))} → "
            f"{display_ts(f.last_ts, _kind_of(f.last_ts))}"
        )
    elif f.first_up is not None and f.last_up is not None:
        when = f"{f.first_up:.3f}s → {f.last_up:.3f}s since boot"
    else:
        when = "no time stamps"
    levels = " ".join(
        f"{k}:{v:,}" for k, v in sorted(f.levels.items(), key=lambda kv: LEVEL_ORDER.get(kv[0], 9))
    )
    return (
        f"{f.path} · {f.lines:,} lines · {f.format or 'unknown format'} · {when}"
        + (f" · {f.sessions} boot sessions" if f.sessions > 1 else "")
        + (f" · levels {levels}" if levels else "")
    )


def make_log_tools(ctx: ToolContext) -> list[BaseTool]:
    @tool
    def log_inventory(tool_call_id: Annotated[str, InjectedToolCallId] = "") -> str:
        """List the input files: size, lines, log format, clock, time range, boot sessions, levels.

        Call this before the other log tools. Paths are what the other log tools and read_file take.
        """
        try:
            files = ctx.index.files()
        except LogQueryError as exc:
            return _err(exc)
        rows = [
            describe(f) + (" · good run: it worked there" if f.path in ctx.good_runs else "")
            for f in files
        ]
        binary = [f.kind for f in files if f.kind != "text"]
        if binary:
            rows.append(BINARY_NOTE + (f" {DLT_NOTE}" if "dlt-binary" in binary else ""))
        return ctx.fit(
            tool_call_id, "\n".join(rows), title=f"{len(files)} input files", what="files"
        )

    @tool(parse_docstring=True)
    def log_search(
        pattern: str,
        files: list[str] | None = None,
        start: str | None = None,
        end: str | None = None,
        min_level: str | None = None,
        context: int = 0,
        ignore_case: bool = True,
        looking_for: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Search the logs with a regular expression; returns the matching lines under their
        file's path, each with its line number (cite one as <path>:<line>).

        Args:
            pattern: Python regular expression, matched anywhere in the line.
            files: Only these files: paths, names or glob patterns (e.g. "*logcat*"). Default all.
            start: Start of a time window: "HH:MM[:SS]", "MM-DD HH:MM[:SS]",
                "YYYY-MM-DD HH:MM[:SS]", or seconds since boot for kernel logs.
            end: End of the time window, in the same form as start. "10:00" includes that
                whole minute.
            min_level: Only lines at this level or above: V, D, I, W, E or F.
            context: Lines of context before and after each match (up to 200 matches get context).
            ignore_case: Match without regard to case (default true).
            looking_for: One sentence: what you hope to find or settle with this call.
        """
        try:
            lines = ctx.index.search(
                pattern,
                files=ctx.files(files),
                start=start,
                end=end,
                min_level=min_level,
                ignore_case=ignore_case,
                limit=MAX_MATCHES + 1,
            )
            left = _left_out(ctx, files, start, end, min_level=min_level, empty=not lines)
        except LogQueryError as exc:
            return _err(exc)
        capped = len(lines) > MAX_MATCHES
        lines = lines[:MAX_MATCHES]
        if not lines:
            where = f" in {', '.join(files)}" if files else ""
            win = f" between {start or 'the start'} and {end or 'the end'}" if start or end else ""
            return (
                f"No line matches {pattern!r}{where}{win}. A missing line doesn't prove "
                "something didn't happen: check that the log covers the time and the component."
                + left
            )
        head = f"{len(lines):,} matching lines"
        if capped:
            head += f" (only the first {MAX_MATCHES:,}: narrow the search)"
        body: list[Entry] = []
        if context > 0 and len(lines) <= MAX_CONTEXT_MATCHES:
            ctx_n = min(context, 20)
            shown: set[tuple[str, int]] = set()
            hits = {(ln.path, ln.line_no) for ln in lines}
            for ln in lines:
                if (ln.path, ln.line_no) in shown:
                    continue
                if body:
                    body.append(Entry("--"))
                for c in ctx.index.around(ln, ctx_n, ctx_n):
                    if (c.path, c.line_no) in shown:
                        continue
                    shown.add((c.path, c.line_no))
                    body.append(_entry(c, context=(c.path, c.line_no) not in hits))
        else:
            body = [_entry(ln) for ln in lines]
        ctx.describe(tool_call_id, lines)
        return ctx.fit(
            tool_call_id,
            body,
            title=head + left,
            summary=_search_summary(lines),
            narrow="narrow files, start and end, min_level or the pattern",
        )

    @tool(parse_docstring=True)
    def log_slice(
        start: str,
        end: str,
        files: list[str] | None = None,
        min_level: str | None = None,
        looking_for: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """All lines in a time window, from several files merged by time. The lines stand
        under their file's path, each with its line number (cite one as <path>:<line>).

        Args:
            start: Start: "HH:MM[:SS]", "MM-DD HH:MM[:SS]", "YYYY-MM-DD HH:MM[:SS]",
                or seconds since boot.
            end: End, in the same form as start. "10:00" includes that whole minute.
            files: Only these files (paths, names or glob patterns). Default all.
            min_level: Only lines at this level or above: V, D, I, W, E or F.
            looking_for: One sentence: what you hope to find or settle with this call.
        """
        try:
            lines = ctx.index.slice(
                files=ctx.files(files),
                start=start,
                end=end,
                min_level=min_level,
                limit=MAX_SLICE + 1,
            )
            left = _left_out(ctx, files, start, end, min_level=min_level, empty=not lines)
        except LogQueryError as exc:
            return _err(exc)
        capped = len(lines) > MAX_SLICE
        lines = lines[:MAX_SLICE]
        if not lines:
            return (
                f"No lines between {start} and {end}. "
                "Check the files' time ranges with log_inventory." + left
            )
        head = f"{len(lines):,} lines from {start} to {end}, merged by time"
        if capped:
            head += f" (only the first {MAX_SLICE:,}: narrow the window)"
        ctx.describe(tool_call_id, lines)
        return ctx.fit(
            tool_call_id,
            [_entry(ln) for ln in lines],
            title=head + left,
            summary=_search_summary(lines),
            narrow="a shorter window, fewer files or a higher min_level",
        )

    @tool(parse_docstring=True)
    def error_groups(
        files: list[str] | None = None,
        start: str | None = None,
        end: str | None = None,
        min_level: str = "W",
        top: int = 40,
        looking_for: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Group warnings and errors by component and message, with counts. Numbers and ids are
        taken out of the message; status and error codes (HTTP 401, errno=110) stay.

        Shows what repeats and when it first appears. The first significant anomaly before
        the symptom matters more than the loudest one; errors that also occur in healthy
        periods are likely noise.

        Args:
            files: Only these files (paths, names or glob patterns). Default all.
            start: Start of a time window (see log_search).
            end: End of the time window.
            min_level: Lowest level to include: W (default), E or F.
            top: How many groups to show, most frequent first (the file has all).
            looking_for: One sentence: what you hope to find or settle with this call.
        """
        groups: dict[str, dict[str, Any]] = {}
        times: dict[str, Spans] = defaultdict(Spans)
        try:
            for ln in ctx.index.leveled(
                files=ctx.files(files), start=start, end=end, min_level=min_level
            ):
                sig = f"[{ln.level}] {kind_of_line(ln.text)}"
                g = groups.get(sig)
                if g is None:
                    g = groups[sig] = {
                        "signature": sig,
                        "count": 0,
                        "first": ln.when(),
                        "first_at": f"{ln.path}:{ln.line_no}",
                        "last": ln.when(),
                        "last_at": f"{ln.path}:{ln.line_no}",
                        "example": ln.text[:300],
                        "files": Counter(),
                    }
                g["count"] += 1
                g["files"][ln.path] += 1
                times[sig].add(ln)
            left = _left_out(ctx, files, start, end, min_level=min_level, empty=not groups)
        except LogQueryError as exc:
            return _err(exc)
        if not groups:
            return "No warnings or errors in that range." + left
        for sig, g in groups.items():
            # In time, not in the order of the files: a rotated log's older part comes later.
            for first, last in times[sig].all()[:1]:
                g["first"], g["first_at"] = first.when(), f"{first.path}:{first.line_no}"
                g["last"], g["last_at"] = last.when(), f"{last.path}:{last.line_no}"
        ordered = sorted(groups.values(), key=lambda g: -g["count"])
        records = [{**g, "files": dict(g["files"].most_common(5))} for g in ordered]
        n = ctx.number(tool_call_id)
        total = sum(g["count"] for g in ordered)
        ctx.about[n] = (
            f"{len(groups):,} groups of {total:,} lines, the most frequent: "
            f"{ordered[0]['signature'][:120]}",
            any(g["signature"].startswith("[F]") for g in ordered),
        )
        full_note = ""
        if n and len(records) > top:
            path = output.save(ctx.root, n, "\n".join(json.dumps(r) for r in records), "jsonl")
            full_note = f"\nAll {len(records):,} groups: {path} (one JSON object per line)."
        rows = [
            f"{g['count']:>6,} × {g['signature']}\n"
            f"         first {g['first']} ({g['first_at']}) · last {g['last']} ({g['last_at']})\n"
            f"         e.g. {g['example']}"
            for g in ordered[:top]
        ]
        return ctx.fit(
            tool_call_id,
            [Entry(row, level="") for row in rows],
            title=f"{len(groups):,} groups of {total:,} lines" + full_note + left,
            narrow="a lower top, fewer files, a time window or a higher min_level",
        )

    @tool(parse_docstring=True)
    def stacktraces(
        files: list[str] | None = None,
        contains: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Find Java/Kotlin exceptions and native crash backtraces, with their frames.

        Args:
            files: Only these files (paths, names or glob patterns). Default all.
            contains: Only traces whose text contains this (case-insensitive).
        """
        try:
            blocks = _stacktraces(ctx.index, ctx.files(files))
            left = _left_out(ctx, files, None, None) if ctx.aside else ""
        except LogQueryError as exc:
            return _err(exc)
        capped = (
            f" (only the first {MAX_TRACES:,}: name fewer files)"
            if len(blocks) == MAX_TRACES
            else ""
        )
        if contains:
            blocks = [
                b for b in blocks if contains.lower() in "\n".join(ln.text for ln in b).lower()
            ]
        if not blocks:
            return f"No stack traces found{capped}." + left
        by_sig: dict[str, list[list[Line]]] = defaultdict(list)
        for b in blocks:
            by_sig["|".join(kind_of_line(ln.text) for ln in b[:4])].append(b)
        for same in by_sig.values():  # the earliest first, whatever the order of the files
            same.sort(key=lambda b: (b[0].ts or "")[5:])
        out: list[Entry] = []
        for _sig, same in sorted(by_sig.items(), key=lambda kv: -len(kv[1])):
            first = same[0]
            also = ", ".join(f"{b[0].path}:{b[0].line_no}" for b in same[1:4])
            more = f" and {len(same) - 4} more" if len(same) > 4 else ""
            out.append(
                Entry(
                    f"\n× {len(same)} · first at {first[0].when()}"
                    + (f" · also at {also}{more}" if also else ""),
                    level="",
                )
            )
            out += [_entry(ln) for ln in first[:40]]
            if len(first) > 40:
                out.append(Entry(f"  … {len(first) - 40} more frames", level=""))
        return ctx.fit(
            tool_call_id,
            out,
            title=f"{len(blocks):,} stack traces, {len(by_sig):,} different" + capped + left,
            narrow="fewer files, or contains",
        )

    @tool(parse_docstring=True)
    def log_lines(
        file: str,
        first_line: int,
        last_line: int,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """The exact lines of one file, for reading around a match and for citations. The
        path comes first, then the lines with their numbers (cite one as <path>:<line>).

        Args:
            file: Path or unique name of the file.
            first_line: First line number (1-based).
            last_line: Last line number (at most 500 lines per call).
        """
        if last_line < first_line:
            return "Error: last_line is before first_line."
        last_line = min(last_line, first_line + MAX_LINES_CALL - 1)
        try:
            lines = ctx.index.lines(file, first_line, last_line)
        except LogQueryError as exc:
            return _err(exc)
        if not lines:
            return f"No lines {first_line}–{last_line} in {file}." + _left_out(
                ctx, [file], None, None, empty=True
            )
        return ctx.fit(tool_call_id, [_entry(ln) for ln in lines], narrow="ask for fewer lines")

    return [log_inventory, log_search, log_slice, error_groups, stacktraces, log_lines]


NO_LOGS = (
    "this investigation has no log files, so there is nothing to read. That shows nothing about "
    "what ran."
)
NO_GRAPH = "this project has no code graph, so there is nothing to look up."


def idle(tools: list[BaseTool], why: str) -> list[BaseTool]:
    """The same tools, by name, description and arguments, for an investigation that has nothing
    for them to read: each only says why. So the one flow has the same tools every time."""

    def says_why(**_: Any) -> str:
        return f"Error: {why}"

    return [
        StructuredTool(
            name=t.name, description=t.description, args_schema=t.args_schema, func=says_why
        )
        for t in tools
    ]


def _message(text: str) -> str:
    """The message part of a log line, without its time stamp and prefix."""
    return split_line(text)[1]


_TRACE_START = re.compile(
    r"(FATAL EXCEPTION|Exception\b|Error:|^\s*\*\*\* \*\*\* \*\*\*|backtrace:|Process crashed|"
    r"Fatal signal \d+)"
)
_TRACE_CONT = re.compile(
    r"^\s*(at [\w$.<>/]+\(|Caused by:|\.\.\. \d+ more|#\d+\s+pc\s+[0-9a-fA-F]+|Suppressed:|"
    r"[\w.$]+(Exception|Error)\b|backtrace:|pid: \d+|signal \d+|Abort message|Process: )"
)


def _stacktraces(index: LogIndex, files: list[str] | None) -> list[list[Line]]:
    """Every stack trace, each with its lines; at most ``MAX_TRACES`` of them."""
    starts = index.candidates(
        files,
        ["exception", "error:", "*** *** ***", "backtrace:", "fatal signal", "process crashed"],
    )
    blocks: list[list[Line]] = []
    path, covered = "", 0  # the last line of this file that is in a trace already
    for s in starts:
        if s.path != path:
            path, covered = s.path, 0
        if s.line_no <= covered or not _TRACE_START.search(_message(s.text)):
            continue
        # Most of these lines stand alone, so look at one more line before reading on.
        block = [s]
        fatal = "FATAL EXCEPTION" in s.text
        for ln in index.around(s, 0, 1)[1:]:
            if _goes_on(ln, block):
                block = _block(index.around(s, 0, 120))
        if len(block) < 2 and not fatal:
            continue
        covered = block[-1].line_no
        blocks.append(block)
        if len(blocks) == MAX_TRACES:
            break
    return blocks


def _block(following: list[Line]) -> list[Line]:
    block = [following[0]]
    for ln in following[1:]:
        if not _goes_on(ln, block):
            break
        block.append(ln)
    return block


def _goes_on(line: Line, block: list[Line]) -> bool:
    """Is this line, right after the block, a part of the same trace?"""
    text = _message(line.text)
    if _TRACE_CONT.search(text):
        return True
    return len(block) < 3 and _TRACE_START.search(text) is not None


class Question(BaseModel):
    text: str = Field(description="The question, short and specific.")
    why: str = Field(description="Why you need the answer: what it changes in the investigation.")
    options: list[str] = Field(
        default_factory=list, description="2 to 6 choices; leave empty for a text answer."
    )
    multi_select: bool = Field(default=False, description="True if several choices may be picked.")
    allow_text: bool = Field(default=True, description="Offer a text box next to the choices.")
    assumption: str = Field(description="What you will assume if the question is skipped.")


def format_answer(questions: list[dict[str, Any]], answer: dict[str, Any]) -> str:
    """The answer as the agent reads it. ``note``: what LUMINA adds to it, such as the files that
    came with the answer (``files`` is true then)."""
    who = answer.get("by") or "someone"
    note = f"\n\n{answer['note']}" if answer.get("note") else ""
    if answer.get("skipped"):
        lines = [f"{who} skipped the questions. Go on with your assumptions:"]
        lines += [f"- {q['text']} → assume: {q.get('assumption', '')}" for q in questions]
        return "\n".join(lines) + note
    given = answer.get("answers") or []
    files = bool(answer.get("files"))
    lines = [f"{who} answered{' and added files' if files else ''}:"]
    for i, q in enumerate(questions):
        a = given[i] if i < len(given) else {}
        picked = ", ".join(a.get("choices") or [])
        text = (a.get("text") or "").strip()
        reply = " — ".join(x for x in (picked, text) if x) or (
            "(nothing written: look in the new files; if they don't answer it, assume: "
            f"{q.get('assumption', '')})"
            if files
            else f"(no answer; assume: {q.get('assumption', '')})"
        )
        lines.append(f"- {q['text']} → {reply}")
    return "\n".join(lines) + note


def make_ask_user(on_ask: Callable[[str, list[dict[str, Any]]], None] | None = None) -> BaseTool:
    @tool(parse_docstring=True)
    def ask_user(
        questions: list[Question], tool_call_id: Annotated[str, InjectedToolCallId] = ""
    ) -> str:
        """Ask the people working on this investigation 1 to 4 questions at once, then wait.

        Only when the answer would change the direction of the investigation and it can't
        be found in the ticket, the logs, the notes or the project docs. Put all questions
        in one call. Every question needs the assumption you will make if it's skipped.

        Args:
            questions: 1 to 4 questions.
        """
        items = [q.model_dump() if isinstance(q, BaseModel) else dict(q) for q in questions][:4]
        if not items:
            return "Error: give at least one question."
        if on_ask is not None:
            on_ask(tool_call_id, items)
        answer = interrupt({"type": "questions", "questions": items})
        return format_answer(items, answer if isinstance(answer, dict) else {"answers": []})

    return ask_user
