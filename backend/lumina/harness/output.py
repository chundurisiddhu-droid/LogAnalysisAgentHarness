"""What the agent sees of a tool's output, and the full copy that is kept (H-6).

Every result is written to ``/history/tool-results/<call>.<ext>`` in the investigation's
folder, and starts with its call number when the agent gets it (:func:`numbered`), because
that number is how a result is cited (``#12``).

A result within the admin's limit (5,000 tokens by default) reaches the agent whole. A
bigger one becomes a preview of about 3,000 tokens: a header (size, lines, where it is), the
tool's own summary, the first lines, the first of each kind of warning and error in the part
that isn't shown, the last lines, and how to read the rest. Lines that only repeat what is
already shown are counted, not printed. A long ``read_file`` is cut at one place instead, so
that the agent can read on from there (:func:`fit_read`).

Log lines are printed under their file's name, as grep does, so the path isn't repeated on
every line. In the saved file every line carries its full ``path:line``.
"""

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from lumina.harness.config import HarnessConfig
from lumina.harness.logindex import guess_level, is_frame, kind_of_line

RESULTS_DIR = "history/tool-results"
MAX_LINE = 600  # characters of one log line the agent sees; the saved file has all of it
MAX_PLAIN_LINE = 1000  # the same for other output, in a preview
REPEATS = 3  # a preview shows a kind of line this often, then counts it


def estimate_tokens(text: str) -> int:
    """About four characters per token, like Deep Agents' own estimate."""
    return (len(text) + 3) // 4


def numbered(call_no: int, text: str) -> str:
    """The result as the agent gets it: its number first."""
    return f"[tool result #{call_no}]\n{text}"


def number_of(result: str) -> int:
    """The number at the start of a result (:func:`numbered`), or 0."""
    found = re.match(r"\[tool result #(\d+)\]", result)
    return int(found.group(1)) if found else 0


def result_path(root: Path, call_no: int, ext: str = "txt") -> Path:
    return root / RESULTS_DIR / f"{call_no}.{ext}"


def save(root: Path, call_no: int, text: str, ext: str = "txt") -> str:
    """Write the full result; returns the path the agent uses."""
    path = result_path(root, call_no, ext)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return f"/{RESULTS_DIR}/{call_no}.{ext}"


def _size(n: int) -> str:
    if n >= 1024**2:
        return f"{n / 1024**2:.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n} B"


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[:limit]}… (+{len(text) - limit:,} characters)"


@dataclass
class Entry:
    """One line of a result. With a ``path`` it is a line of that file, and the agent sees
    the path once, above the file's lines."""

    text: str
    path: str = ""
    line_no: int = 0
    level: str | None = None  # None: read it from the text if it is needed; "": it has none
    context: bool = False  # a line around a match
    full: str = ""  # the line in the saved file, when the agent sees a shorter form

    def shown(self, limit: int = MAX_PLAIN_LINE) -> str:
        if not self.path:
            return _cut(self.text, limit)
        return f"  {self.line_no}{'-' if self.context else ':'} {_cut(self.text, MAX_LINE)}"

    def saved(self) -> str:
        if self.full or not self.path:
            return self.full or self.text
        return f"{self.path}:{self.line_no} {'┆' if self.context else '│'} {self.text}"

    @cached_property
    def severity(self) -> str:
        level = guess_level(self.text) if self.level is None else self.level
        return level if level in ("W", "E", "F") and not is_frame(self.text) else ""

    @cached_property
    def kind(self) -> str:
        """Lines of one kind say the same thing. Only log lines are compared without their
        numbers: in other output (a table, code) the numbers are the content."""
        if self.path.startswith("/inputs/"):
            return kind_of_line(self.text)
        return self.text.strip()


def compose(entries: Iterable[Entry]) -> str:
    """The entries as the agent reads them, whole."""
    out: list[str] = []
    here = ""
    for e in entries:
        if e.path and e.path != here:
            out.append(f"{e.path}:")
        if e.path or e.text != "--":  # grep's "--" stands between two matches in one file
            here = e.path
        out.append(e.shown() if e.path else e.text)
    return "\n".join(out)


def entries_of(text: str) -> list[Entry]:
    """The lines of a plain result; those of a grep keep their file and line number."""
    out: list[Entry] = []
    path = ""
    for line in text.splitlines():
        if m := _GREP_FILE.match(line):
            path = m.group(1)
        elif path and (m := _GREP_LINE.match(line)):
            out.append(Entry(m.group(3), path, int(m.group(1)), context=m.group(2) == "-"))
        else:
            path = path if line == "--" else ""
            out.append(Entry(line))
    return out


_GREP_FILE = re.compile(r"^(/[^\n]+):$")
_GREP_LINE = re.compile(r"^\s*(\d+)([:-]) ?(.*)$")


def fit(
    root: Path,
    call_no: int,
    body: str | list[Entry],
    cfg: HarnessConfig,
    *,
    title: str = "",
    summary: str = "",
    what: str = "lines",
    narrow: str = "",
    ext: str = "txt",
) -> str:
    """Save the full result and return what the agent gets: all of it, or a preview.

    ``title`` is what the result says about itself; it is never left out. ``narrow`` says how
    to make this call return less, in this tool's own arguments.
    """
    entries = entries_of(body) if isinstance(body, str) else body
    whole = body if isinstance(body, str) else compose(entries)
    if title:
        whole = f"{title}\n{whole}"
    full = [body] if isinstance(body, str) else [e.saved() for e in entries]
    text = "\n".join([title, *full] if title else full)
    virtual = save(root, call_no, text, ext)
    if estimate_tokens(whole) <= cfg.large_output_tokens:
        return whole

    lines = text.count("\n") + 1
    budget = cfg.preview_tokens * 4 - len(title)
    summary = summary.strip()
    if len(summary) > budget // 3:
        summary = summary[: budget // 3].rsplit("\n", 1)[0] + "\n  …"
    parts = [
        f"Result too large ({lines:,} {what}, about {estimate_tokens(text):,} tokens, "
        f"{_size(len(text.encode('utf-8')))}). Saved to {virtual} ({lines:,} lines).",
        *([title] if title else []),
        "",
        *(["Summary:", summary, ""] if summary else []),
        *_preview(entries, budget - len(summary), title.count("\n") + 1 if title else 0),
        "",
        f'To see more: read_file("{virtual}", offset=..., limit=...), or '
        f'grep("<text>", path="{virtual}", output_mode="content")'
        + (f". To get less: {narrow}." if narrow else "."),
    ]
    return "\n".join(parts)


# -- the preview ---------------------------------------------------------------------------
def _preview(entries: list[Entry], budget: int, title_lines: int) -> list[str]:
    """The start, the first of each kind of warning and error in between, and the end."""
    total = len(entries)
    head, covered, tail = _ends(entries, budget * 2 // 3, budget // 3)
    problems = _problems(entries, range(covered, tail[0] if tail else total), head + tail)
    if problems.groups:  # make room for them
        head, covered, tail = _ends(entries, budget * 45 // 100, budget // 5)
        problems = _problems(entries, range(covered, tail[0] if tail else total), head + tail)
    first_hidden, end_hidden = covered, tail[0] if tail else total
    out = [
        "First lines:" if end_hidden > first_hidden else "All lines, with repeats counted:",
        *_section(entries, head, covered, budget * 2 // 3),
    ]
    if end_hidden > first_hidden:
        starts = _line_numbers(entries, title_lines)
        a, b = starts[first_hidden], starts[end_hidden] - 1
        out.append(f"… lines {a:,}–{b:,} of the saved file not shown{problems.counts} …")
        out += problems.lines(entries, starts, budget * 35 // 100)
    if tail:
        out += ["Last lines:", *_section(entries, tail, total, MAX_PLAIN_LINE)]
    return out


def _line_numbers(entries: list[Entry], title_lines: int) -> list[int]:
    """The line of the saved file each entry starts at, and the one after the last."""
    out = [title_lines + 1]
    for e in entries:
        out.append(out[-1] + 1 + e.saved().count("\n"))
    return out


def _ends(
    entries: list[Entry], head_budget: int, tail_budget: int
) -> tuple[list[int], int, list[int]]:
    """(entries shown at the start, how far the start reaches, entries shown at the end)."""
    head, covered = _walk(entries, range(len(entries)), head_budget)
    back = range(len(entries) - 1, covered - 1, -1)
    tail = _walk(entries, back, tail_budget)[0] if tail_budget > 0 else []
    return head, covered, sorted(tail)


def _walk(entries: list[Entry], order: range, budget: int) -> tuple[list[int], int]:
    """Entries from one end until the budget is used, without the ones that repeat what was
    shown :data:`REPEATS` times; and how many entries that accounts for."""
    seen: Counter[str] = Counter()
    shown: list[int] = []
    used = done = 0
    here, skipped = "", False
    for done, i in enumerate(order):
        e = entries[i]
        if e.kind and seen[e.kind] >= REPEATS:
            used += 0 if skipped else 40  # the note that counts them
            skipped = True
            continue
        cost = len(e.shown()) + 1 + (len(e.path) + 2 if e.path and e.path != here else 0)
        if used + cost > budget and (shown or order.step < 0):
            return shown, done
        used += cost
        here, skipped = e.path, False
        seen[e.kind] += 1
        shown.append(i)
    return shown, len(order)


def _section(entries: list[Entry], shown: list[int], end: int, first_limit: int) -> list[str]:
    """The shown entries, with a note wherever repeats were left out between them."""
    out: list[str] = []
    here = ""
    for k, i in enumerate(shown):
        e = entries[i]
        if e.path and e.path != here:
            out.append(f"{e.path}:")
        here = e.path or here
        # One very long line may take all the room; the others may not.
        out.append(e.shown(first_limit if k == 0 else MAX_PLAIN_LINE))
        gap = (shown[k + 1] if k + 1 < len(shown) else end) - i - 1
        if gap > 0:
            last = entries[i + gap]
            to = f", to line {last.line_no}" if last.path and last.path == here else ""
            out.append(f"  ⋮ {gap:,} more like the lines above{to}")
    return out


@dataclass
class _Group:
    first: int
    last: int
    count: int
    level: str


@dataclass
class _Problems:
    """The warnings and errors in the part of a result that a preview leaves out."""

    groups: list[_Group]
    counts: str  # ", with 12 errors and 88 warnings"

    def lines(self, entries: list[Entry], starts: list[int], budget: int) -> list[str]:
        """The first line of each kind, rare ones first when there isn't room for all."""
        if not self.groups:
            return []
        serious = sorted(
            (g for g in self.groups if g.level != "W"),
            key=lambda g: (g.level != "F", g.count, g.first),
        )
        warnings = sorted(
            (g for g in self.groups if g.level == "W"), key=lambda g: (g.count, g.first)
        )
        picked: list[_Group] = []
        used = 0
        # Errors get most of the room, but a warning is often the cause: it gets some too.
        for groups, room in ((serious, budget * 3 // 5), (warnings, budget), (serious, budget)):
            for g in groups:
                if g in picked:
                    continue
                cost = len(self._line(entries, g, starts)) + 1
                if used + cost > room:
                    break
                picked.append(g)
                used += cost
        picked.sort(key=lambda g: g.first)
        plain = not any(entries[g.first].path for g in picked)
        out = [
            "Warnings and errors in that part, the first of each kind"
            + (" (with its line in the saved file):" if plain else ":")
        ]
        here = ""
        for g in picked:
            path = entries[g.first].path
            if path and path != here:
                out.append(f"{path}:")
            here = path
            out.append(self._line(entries, g, starts))
        if len(picked) < len(self.groups):
            out.append(f"  … and {len(self.groups) - len(picked):,} more kinds")
        return out

    def _line(self, entries: list[Entry], g: _Group, starts: list[int]) -> str:
        first, last = entries[g.first], entries[g.last]
        text = first.shown() if first.path else f"  {starts[g.first]}: {_cut(first.text, MAX_LINE)}"
        if g.count == 1:
            return text
        if not last.path:
            at = f"line {starts[g.last]}"
        elif last.path == first.path:
            at = f"line {last.line_no}"
        else:
            at = f"{last.path}:{last.line_no}"
        return f"{text}  (+{g.count - 1:,} like it, the last at {at})"


def _problems(entries: list[Entry], hidden: range, shown: list[int]) -> _Problems:
    known = {entries[i].kind for i in shown}
    groups: dict[str, _Group] = {}
    counts: Counter[str] = Counter()
    for i in hidden:
        e = entries[i]
        if not e.severity:
            continue
        counts["warnings" if e.severity == "W" else "errors"] += 1
        if e.kind in known:
            continue
        g = groups.get(e.kind)
        if g is None:
            groups[e.kind] = _Group(i, i, 1, e.severity)
        else:
            g.last, g.count = i, g.count + 1
    found = [f"{what} {counts[what]:,}" for what in ("errors", "warnings") if counts[what]]
    return _Problems(list(groups.values()), f" ({', '.join(found)})" if found else "")


# -- read_file -----------------------------------------------------------------------------
_READ_HEAD = re.compile(r"^@@ lines (\d+)-(\d+)(?: of (\d+))?((?: \| [^\n]*?)?) @@\n", re.MULTILINE)
# Deep Agents' note on a read over its own limit: it suggests a shell, which LUMINA hasn't got.
_READ_NOTE = re.compile(
    r"\[Output was truncated due to size limits\..*?long lines\.\]\s*", re.DOTALL
)
_LONG_LINE = (
    "[This line is longer than one result can show, and no offset reaches the rest of it. "
    "Use a script (run_python) if you have one.]\n"
)


def fit_read(root: Path, call_no: int, content: str, path: str, cfg: HarnessConfig) -> str:
    """A ``read_file`` result: whole, or its first lines with the offset to go on from. The
    file itself is there to read, so the agent isn't sent to the saved copy."""
    content = _READ_NOTE.sub("", content)
    m = _READ_HEAD.search(content)
    if m is None:
        return fit(root, call_no, content, cfg)
    long_line = "truncated mid-line" in m.group(4)
    if long_line:
        content = _LONG_LINE + content
        m = _READ_HEAD.search(content) or m
    save(root, call_no, content)
    if estimate_tokens(content) <= cfg.large_output_tokens:
        return content

    before, first, total = content[: m.start()], int(m.group(1)), m.group(3)
    rows = content[m.end() :].split("\n")
    budget = cfg.preview_tokens * 4 - len(before)
    entries = [Entry(row, path, n) for n, row in enumerate(rows, start=first)]

    def fitting(room: int) -> int:
        used = 0
        for n, row in enumerate(rows):
            used += len(row) + 1
            if used > room:
                return max(n, 1)
        return len(rows)

    keep = fitting(budget)
    problems = _problems(entries, range(keep, len(rows)), [])
    if problems.groups:
        keep = fitting(budget * 65 // 100)
        problems = _problems(entries, range(keep, len(rows)), [])
    last = first + keep - 1
    of = f" of {total}" if total else ""
    if len(rows) == 1:  # one line that is too long by itself
        shown = f"@@ lines {first}-{first}{of} | truncated mid-line @@\n{_cut(rows[0], budget)}"
        return before + ("" if long_line else _LONG_LINE) + shown
    body = "\n".join(_cut(row, budget) for row in rows[:keep])
    out = [
        f"{before}@@ lines {first}-{last}{of} | next offset {last} | shortened to fit @@\n{body}",
        "",
        f"… lines {last + 1:,}–{first + len(rows) - 1:,} left out of this result"
        f"{problems.counts} …",
        *problems.lines(entries, [], budget * 35 // 100),
        f'To read on: read_file("{path}", offset={last}, limit={keep}), or '
        f'grep("<text>", path="{path}", output_mode="content")'
        + (", or the log tools." if path.startswith("/inputs/") else "."),
    ]
    return "\n".join(out)
