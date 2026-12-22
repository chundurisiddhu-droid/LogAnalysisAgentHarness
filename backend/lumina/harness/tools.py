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

from langchain_core.tools import BaseTool, InjectedToolCallId, tool
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from lumina.harness import output
from lumina.harness.config import HarnessConfig
from lumina.harness.logindex import (
    LEVEL_ORDER,
    Line,
    LogIndex,
    LogQueryError,
    display_ts,
    signature,
)

MAX_MATCHES = 20_000
MAX_SLICE = 50_000
MAX_LINES_CALL = 500
MAX_CONTEXT_MATCHES = 200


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
    _index: LogIndex | None = None

    @property
    def index(self) -> LogIndex:
        if self._index is None:
            self._index = LogIndex(self.index_path)
        return self._index

    def number(self, tool_call_id: str) -> int:
        return self.numbers.get(tool_call_id, 0)

    def fit(self, tool_call_id: str, text: str, **kwargs: Any) -> str:
        n = self.number(tool_call_id)
        if n == 0:
            return text
        return output.fit(self.root, n, text, self.harness, **kwargs)

    def describe(self, tool_call_id: str, lines: list[Line]) -> None:
        """Facts about a result that code knows for sure (see harness/decision.py)."""
        files = len({ln.path for ln in lines})
        text = f"{len(lines):,} lines from {files} file{'s' if files != 1 else ''}"
        timed = [ln for ln in lines if ln.ts is not None]
        if timed:
            first = min(timed, key=lambda ln: ln.ts or "")
            last = max(timed, key=lambda ln: ln.ts or "")
            text += f", {first.when()} to {last.when()}"
        levels = Counter(ln.level for ln in lines if ln.level)
        if levels:
            order = sorted(levels, key=lambda lv: LEVEL_ORDER.get(lv, 9), reverse=True)
            text += ", levels " + " ".join(f"{lv}:{levels[lv]:,}" for lv in order)
        self.about[self.number(tool_call_id)] = (f"{text}, no crash.", "F" in levels)

    def close(self) -> None:
        if self._index is not None:
            self._index.close()


def _err(exc: Exception) -> str:
    return f"Error: {exc}"


def _hour(line: Line) -> str:
    if line.ts is None:
        return "no time"
    if line.ts_kind == "t":
        return line.ts[11:13] + "h"
    if line.ts_kind == "md":
        return line.ts[5:13] + "h"
    return line.ts[:13] + "h"


def _kind_of(ts: str) -> str:
    if ts.startswith("0000-00-00"):
        return "t"
    return "md" if ts.startswith("0000-") else "f"


def _search_summary(lines: list[Line]) -> str:
    per_file = Counter(ln.path for ln in lines)
    per_hour = Counter(_hour(ln) for ln in lines)
    parts = [
        "matches per file: " + " · ".join(f"{p} {n:,}" for p, n in per_file.most_common(8)),
        "matches per hour: " + " · ".join(f"{h} {n:,}" for h, n in sorted(per_hour.items())[:24]),
    ]
    timed = [ln for ln in lines if ln.ts is not None]
    if timed:
        first = min(timed, key=lambda ln: ln.ts or "")
        last = max(timed, key=lambda ln: ln.ts or "")
        parts.append(
            f"first {first.when()} ({first.path}:{first.line_no}) · "
            f"last {last.when()} ({last.path}:{last.line_no})"
        )
    return "\n".join(parts)


def make_log_tools(ctx: ToolContext) -> list[BaseTool]:
    @tool
    def log_inventory(tool_call_id: Annotated[str, InjectedToolCallId] = "") -> str:
        """List the input files: size, lines, log format, clock, time range, boot sessions, levels.

        Call this first. Paths are what the other log tools and read_file take.
        """
        try:
            files = ctx.index.files()
        except LogQueryError as exc:
            return _err(exc)
        rows = []
        for f in files:
            if f.kind != "text":
                rows.append(f"{f.path} · {f.size:,} bytes · {f.kind}, not indexed")
                continue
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
                f"{k}:{v:,}"
                for k, v in sorted(f.levels.items(), key=lambda kv: LEVEL_ORDER.get(kv[0], 9))
            )
            rows.append(
                f"{f.path} · {f.lines:,} lines · {f.format or 'unknown format'} · {when}"
                + (f" · {f.sessions} boot sessions" if f.sessions > 1 else "")
                + (f" · levels {levels}" if levels else "")
            )
        text = f"{len(files)} input files\n" + "\n".join(rows)
        return ctx.fit(tool_call_id, text, what="files")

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
        """Search the logs with a regular expression; returns cited lines (path:line │ text).

        Args:
            pattern: Python regular expression, matched anywhere in the line.
            files: Only these files: paths, names or glob patterns (e.g. "*logcat*"). Default all.
            start: Start of a time window: "HH:MM[:SS]", "MM-DD HH:MM[:SS]",
                "YYYY-MM-DD HH:MM[:SS]", or seconds since boot for kernel logs.
            end: End of the time window, in the same form as start.
            min_level: Only lines at this level or above: V, D, I, W, E or F.
            context: Lines of context before and after each match (up to 200 matches get context).
            ignore_case: Match without regard to case (default true).
            looking_for: One sentence: what you hope to find or settle with this call.
        """
        try:
            lines = ctx.index.search(
                pattern,
                files=files,
                start=start,
                end=end,
                min_level=min_level,
                ignore_case=ignore_case,
                limit=MAX_MATCHES + 1,
            )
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
            )
        head = f"{len(lines):,} matching lines"
        if capped:
            head += f" (only the first {MAX_MATCHES:,}: narrow the search)"
        body: list[str] = []
        if context > 0 and len(lines) <= MAX_CONTEXT_MATCHES:
            ctx_n = min(context, 20)
            shown: set[tuple[str, int]] = set()
            hits = {(ln.path, ln.line_no) for ln in lines}
            for ln in lines:
                if (ln.path, ln.line_no) in shown:
                    continue
                if body:
                    body.append("--")
                for c in ctx.index.around(ln, ctx_n, ctx_n):
                    if (c.path, c.line_no) in shown:
                        continue
                    shown.add((c.path, c.line_no))
                    mark = "│" if (c.path, c.line_no) in hits else "┆"
                    body.append(f"{c.path}:{c.line_no} {mark} {c.text[:600]}")
        else:
            body = [ln.cite() for ln in lines]
        text = head + "\n" + "\n".join(body)
        ctx.describe(tool_call_id, lines)
        return ctx.fit(tool_call_id, text, summary=_search_summary(lines))

    @tool(parse_docstring=True)
    def log_slice(
        start: str,
        end: str,
        files: list[str] | None = None,
        min_level: str | None = None,
        looking_for: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """All lines in a time window, from several files merged by time.

        Args:
            start: Start: "HH:MM[:SS]", "MM-DD HH:MM[:SS]", "YYYY-MM-DD HH:MM[:SS]",
                or seconds since boot.
            end: End, in the same form as start.
            files: Only these files (paths, names or glob patterns). Default all.
            min_level: Only lines at this level or above: V, D, I, W, E or F.
            looking_for: One sentence: what you hope to find or settle with this call.
        """
        try:
            lines = ctx.index.slice(
                files=files, start=start, end=end, min_level=min_level, limit=MAX_SLICE + 1
            )
        except LogQueryError as exc:
            return _err(exc)
        capped = len(lines) > MAX_SLICE
        lines = lines[:MAX_SLICE]
        if not lines:
            return (
                f"No lines between {start} and {end}. "
                "Check the files' time ranges with log_inventory."
            )
        head = f"{len(lines):,} lines from {start} to {end}, merged by time"
        if capped:
            head += f" (only the first {MAX_SLICE:,}: narrow the window)"
        text = head + "\n" + "\n".join(f"{ln.when()} {ln.cite()}" for ln in lines)
        ctx.describe(tool_call_id, lines)
        return ctx.fit(tool_call_id, text, summary=_search_summary(lines))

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
        """Group warnings and errors by their message with numbers and ids taken out, with counts.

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
        try:
            for ln in ctx.index.leveled(files=files, start=start, end=end, min_level=min_level):
                sig = f"[{ln.level}] {signature(_message(ln.text))}"
                g = groups.get(sig)
                if g is None:
                    g = groups[sig] = {
                        "signature": sig,
                        "count": 0,
                        "first": ln.when(),
                        "first_at": f"{ln.path}:{ln.line_no}",
                        "example": ln.text[:300],
                        "files": Counter(),
                    }
                g["count"] += 1
                g["last"] = ln.when()
                g["last_at"] = f"{ln.path}:{ln.line_no}"
                g["files"][ln.path] += 1
        except LogQueryError as exc:
            return _err(exc)
        if not groups:
            return "No warnings or errors in that range."
        ordered = sorted(groups.values(), key=lambda g: (-g["count"], g["first"]))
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
        text = f"{len(groups):,} groups of {total:,} lines" + full_note + "\n" + "\n".join(rows)
        return ctx.fit(tool_call_id, text, what="lines")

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
            blocks = _stacktraces(ctx.index, files)
        except LogQueryError as exc:
            return _err(exc)
        if contains:
            blocks = [
                b for b in blocks if contains.lower() in "\n".join(ln.text for ln in b).lower()
            ]
        if not blocks:
            return "No stack traces found."
        by_sig: dict[str, list[list[Line]]] = defaultdict(list)
        for b in blocks:
            by_sig[
                signature(_message(b[0].text))
                + "|"
                + "|".join(signature(_message(x.text)) for x in b[1:4])
            ].append(b)
        out = [f"{len(blocks):,} stack traces, {len(by_sig):,} different"]
        for _sig, same in sorted(by_sig.items(), key=lambda kv: -len(kv[1])):
            first = same[0]
            out.append(
                f"\n× {len(same)} · first at {first[0].path}:{first[0].line_no} ({first[0].when()})"
                + (
                    f" · also {', '.join(f'{b[0].path}:{b[0].line_no}' for b in same[1:4])}"
                    if len(same) > 1
                    else ""
                )
            )
            out += [f"  {ln.cite()}" for ln in first[:40]]
            if len(first) > 40:
                out.append(f"  … {len(first) - 40} more frames")
        return ctx.fit(tool_call_id, "\n".join(out))

    @tool(parse_docstring=True)
    def log_lines(
        file: str,
        first_line: int,
        last_line: int,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """The exact lines of one file, for reading around a match and for citations.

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
            return f"No lines {first_line}–{last_line} in {file}."
        return ctx.fit(tool_call_id, "\n".join(ln.cite() for ln in lines))

    return [log_inventory, log_search, log_slice, error_groups, stacktraces, log_lines]


_LOGCAT_PREFIX = re.compile(r"^\d{2}-\d{2}\s+[\d:.]+\s+\d+\s+\d+\s+[VDIWEFA]\s+[^:]*:\s?")
_GENERIC_PREFIX = re.compile(r"^\S*\d{2}:\d{2}:\d{2}\S*\s+")


def _message(text: str) -> str:
    """The message part of a log line, without its time stamp and prefix."""
    m = _LOGCAT_PREFIX.match(text)
    if m:
        return text[m.end() :]
    return _GENERIC_PREFIX.sub("", text, count=1)


_TRACE_START = re.compile(
    r"(FATAL EXCEPTION|Exception\b|Error:|^\s*\*\*\* \*\*\* \*\*\*|backtrace:|Process crashed|"
    r"Fatal signal \d+)"
)
_TRACE_CONT = re.compile(
    r"^\s*(at [\w$.<>/]+\(|Caused by:|\.\.\. \d+ more|#\d+\s+pc\s+[0-9a-fA-F]+|Suppressed:|"
    r"[\w.$]+(Exception|Error)\b|backtrace:|pid: \d+|signal \d+|Abort message|Process: )"
)


def _stacktraces(index: LogIndex, files: list[str] | None) -> list[list[Line]]:
    starts = index.candidates(
        files,
        ["exception", "error:", "*** *** ***", "backtrace:", "fatal signal", "process crashed"],
        limit=5000,
    )
    blocks: list[list[Line]] = []
    covered: set[tuple[str, int]] = set()
    for s in starts:
        if (s.path, s.line_no) in covered or not _TRACE_START.search(_message(s.text)):
            continue
        following = index.around(s, 0, 120)
        block = [following[0]]
        for ln in following[1:]:
            if (
                _TRACE_CONT.search(_message(ln.text))
                or _TRACE_START.search(_message(ln.text))
                and len(block) < 3
            ):
                block.append(ln)
            else:
                break
        if len(block) < 2 and "FATAL EXCEPTION" not in s.text:
            continue
        covered.update((ln.path, ln.line_no) for ln in block)
        blocks.append(block)
    return blocks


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
    who = answer.get("by") or "someone"
    if answer.get("skipped"):
        lines = [f"{who} skipped the questions. Go on with your assumptions:"]
        lines += [f"- {q['text']} → assume: {q.get('assumption', '')}" for q in questions]
        return "\n".join(lines)
    given = answer.get("answers") or []
    lines = [f"{who} answered:"]
    for i, q in enumerate(questions):
        a = given[i] if i < len(given) else {}
        picked = ", ".join(a.get("choices") or [])
        text = (a.get("text") or "").strip()
        reply = (
            " — ".join(x for x in (picked, text) if x)
            or f"(no answer; assume: {q.get('assumption', '')})"
        )
        lines.append(f"- {q['text']} → {reply}")
    return "\n".join(lines)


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
