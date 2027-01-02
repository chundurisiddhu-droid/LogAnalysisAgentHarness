"""Comparing a log with a good run: a log of the same steps from a run that worked (docs/09).

No model is needed for this. Both logs are lined up at a step that both have. From there on,
times count from that step, and the lines of both are put side by side by what they say, without
their numbers and ids (:func:`logindex.kind_of_line`). Kinds of lines that come all the time in
both logs are left out, because they say nothing about the steps. What remains different gets a
number: another order, only in one of the logs, later or earlier, or much more often.

The same call gives the same result, so the page with both logs side by side asks again instead of
reading a stored one. Which difference matters is for the agent to say (``good_run.py``).
"""

import difflib
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from lumina.harness.logindex import (
    FileInfo,
    LogIndex,
    LogQueryError,
    display_ts,
    kind_of_line,
    split_line,
)

BEFORE, AFTER = 1.0, 60.0  # seconds compared around the step, unless the call says otherwise
MAX_SECONDS = 3600.0
NO_CLOCK_LINES = 2_000  # lines compared after the step in a log without times
MAX_WINDOW = 40_000  # lines read of each log after the step
MAX_KEPT = 3_000  # lines of each log that are compared, once the frequent ones are out
MAX_TEXT = 1_000  # characters of a line in a result
DAY = 86_400.0
DAY_ONE = datetime(2000, 1, 1).toordinal()

SLICES = 20  # to see what comes all the time, both logs are looked at in so many slices
SLICE_LINES = 1_000  # of a slice, when they are spread over the whole file
NEAR = (4_000, 15_000)  # lines before and after the window that are looked at too
REPEATS = 4  # a kind that comes this often in both windows has no order worth a difference
MORE = 5  # lines more, and
TIMES = 3  # times as many, before "how often" is a difference
LATER = 0.1  # seconds, and half of the longer time: then a step took longer


@dataclass
class Step:
    """A line of one log, with its time from the step where both logs are lined up."""

    line: int
    at: float | None
    level: str
    text: str  # component and message, without the time stamp
    kind: str
    tag: str = ""


@dataclass
class Row:
    """One row of the side-by-side view. ``same``: both. ``good`` or ``problem``: a line that has no
    match here; ``other`` is where the other log has it, if it does. ``gap``: lines left out,
    as first and last line of each log."""

    what: str
    good: Step | None = None
    problem: Step | None = None
    other: Step | None = None
    good_gap: tuple[int, int] | None = None
    problem_gap: tuple[int, int] | None = None
    often: bool = False  # the gap has only lines that come all the time
    difference: str = ""


KINDS = {
    "order": "Other order",
    "problem": "Only with the problem",
    "good": "Only in the good run",
    "time": "Later or earlier",
    "often": "How often",
}


@dataclass
class Difference:
    id: str
    kind: str
    good: list[Step] = field(default_factory=list)
    problem: list[Step] = field(default_factory=list)
    note: str = ""

    @property
    def at(self) -> tuple[int, int]:
        return (
            self.problem[0].line if self.problem else 0,
            self.good[0].line if self.good else 0,
        )


@dataclass
class Side:
    """One of the two logs, from a little before the step to the end of what is compared."""

    file: FileInfo
    line: int  # of the step
    steps: list[Step]
    parts: set[int]  # lines that belong to the one before them (stack frames)
    clock: bool
    starts: str = ""  # the time of the step, as the log has it
    ends: float | None = None  # when the log ends before the window does
    notes: list[str] = field(default_factory=list)

    @property
    def path(self) -> str:
        return self.file.path

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]

    @property
    def step(self) -> Step:
        return next(s for s in self.steps if s.line == self.line)


@dataclass
class Comparison:
    good: Side
    problem: Side
    before: float
    after: float
    only: str
    rows: list[Row]
    differences: list[Difference]
    often: int  # kinds of lines that come all the time in both
    kept: tuple[int, int]  # lines compared of each log
    same: int  # lines that are the same step in both
    until: float | None  # what was compared ends here
    notes: list[str]


def cited(place: str) -> tuple[str, int]:
    """``/inputs/<file>:<line>`` as path and line."""
    m = re.fullmatch(r"\s*(/.+?):(\d+)(?:-\d+)?\s*", place or "")
    if m is None:
        raise LogQueryError(f"{place!r} is not a line of a log. Give it as /inputs/<file>:<line>.")
    return m.group(1), int(m.group(2))


def clock_text(seconds: float | None) -> str:
    """+0.402, −0.258: seconds from the step where the logs are lined up."""
    if seconds is None:
        return ""
    return f"{'−' if round(seconds, 3) < 0 else '+'}{abs(seconds):.3f}"


def compare(
    index: LogIndex,
    good: str,
    problem: str,
    *,
    before: float = BEFORE,
    after: float = AFTER,
    only: str = "",
) -> Comparison:
    """``good`` and ``problem``: the line of the same step in each log. ``only``: a regular
    expression; other lines are left out."""
    if not 0 <= before <= MAX_SECONDS or not 0 < after <= MAX_SECONDS:
        raise LogQueryError(f"Compare up to {MAX_SECONDS:.0f} seconds before and after the step.")
    try:
        wanted = re.compile(only, re.I) if only else None
    except (re.error, OverflowError, RecursionError) as exc:
        raise LogQueryError(f"only is not a valid regular expression: {exc}") from exc
    sides = [_side(index, place, before, after) for place in (good, problem)]
    until = _common_end(sides, after)
    often = _often(index, sides)

    def keep(side: Side) -> list[Step]:
        return [
            s
            for s in side.steps
            if s.line == side.line
            or (
                s.line not in side.parts
                and s.kind not in often
                and (wanted is None or wanted.search(s.text))
            )
        ]

    kept = [keep(s) for s in sides]
    notes = [n for s in sides for n in s.notes]
    if any(len(k) > MAX_KEPT for k in kept):
        until = _shorten(sides, kept, until)
        kept = [[s for s in k if s.line <= side.steps[-1].line] for side, k in zip(sides, kept)]  # noqa: B905
        end = f"{clock_text(until)} s" if until is not None else f"line {kept[1][-1].line}"
        notes.append(
            f"These are too many lines for one comparison: compared only until {end}. "
            "To go on, line the logs up at a later step, or compare only some lines (only)."
        )
    if sides[0].step.kind != sides[1].step.kind:
        notes.append(
            "The two lines where the logs are lined up don't say the same: "
            f"{sides[0].step.text[:160]!r} and {sides[1].step.text[:160]!r}. Check that they are "
            "the same step."
        )
    return _result(sides, kept, often, notes, before, after, only, until)


# --- Reading both logs -----------------------------------------------------------------------

_COLUMNS = "line_no, ts, ts_kind, uptime, level, tag, boot, cont, text"


def _seconds(ts: str | None, kind: str | None, uptime: float | None) -> float | None:
    if ts is None:
        return uptime
    h, m, s = int(ts[11:13]), int(ts[14:16]), float(ts[17:])
    of_day = h * 3600 + m * 60 + s
    if kind == "t":
        return of_day
    year = int(ts[:4]) or 2000
    try:
        # From 2000 on: with smaller numbers, milliseconds stay exact.
        return (datetime(year, int(ts[5:7]), int(ts[8:10])).toordinal() - DAY_ONE) * DAY + of_day
    except ValueError:  # a day that doesn't exist
        return None


def _step(line: int, at: float | None, level: str | None, text: str) -> Step:
    tag, message = split_line(text)
    return Step(
        line=line,
        at=None if at is None else round(at, 6),
        level=level or "",
        text=(f"{tag}: {message}" if tag else message)[:MAX_TEXT],
        kind=kind_of_line(text),
        tag=tag,
    )


def _side(index: LogIndex, place: str, before: float, after: float) -> Side:
    path, number = cited(place)
    ids = index.file_ids(path) or []
    file = next((f for f in index.files() if len(ids) == 1 and f.id == ids[0]), None)
    if file is None:
        raise LogQueryError(f"{path!r} matches {len(ids)} files; give one file.")
    if file.kind != "text":
        raise LogQueryError(f"{file.path} is not text, so its lines can't be compared.")
    start = index.conn.execute(
        f"SELECT {_COLUMNS} FROM lines WHERE file_id = ? AND line_no = ?", (file.id, number)
    ).fetchone()
    if start is None:
        raise LogQueryError(f"{file.path} has {file.lines:,} lines, so there is no line {number}.")
    zero, boot = _seconds(*start[1:4]), start[6]
    side = Side(file, number, [], set(), clock=zero is not None, starts=display_ts(*start[1:4]))
    name = side.name

    def at(row: Sequence[Any]) -> float | None:
        return _gone(_seconds(*row[1:4]), zero, row[2])

    first: list[Step] = []
    rows = index.conn.execute(
        f"SELECT {_COLUMNS} FROM lines WHERE file_id = ? AND line_no < ? "
        "ORDER BY line_no DESC LIMIT ?",
        (file.id, number, MAX_WINDOW if zero is not None else 0),
    )
    now: float | None = 0.0 if zero is not None else None
    for row in rows:
        t = at(row)
        if t is not None and (t < -before or t > 5 or row[6] != boot):
            break
        now = t if t is not None else now
        first.append(_step(row[0], now, row[4], row[8]))
        if row[7] and side.clock:  # without times, every line is one
            side.parts.add(row[0])
    side.steps = [*reversed(first), _step(number, now if zero is None else 0.0, start[4], start[8])]

    rows = index.conn.execute(
        f"SELECT {_COLUMNS} FROM lines WHERE file_id = ? AND line_no > ? ORDER BY line_no LIMIT ?",
        (file.id, number, MAX_WINDOW if zero is not None else NO_CLOCK_LINES),
    )
    last, done, count = 0.0, False, 0
    for row in rows:
        count += 1
        t = at(row)
        if row[6] != boot:
            side.notes.append(
                f"{name}: the device started again, or its clock was set back, at line {row[0]}."
            )
            side.ends, done = last, True
            break
        if t is not None and (t < last - 60 or t > max(after, last + DAY)):
            side.notes.append(f"{name}: the clock was set to another time at line {row[0]}.")
            side.ends, done = last, True
            break
        if t is not None and t > after:
            done = True
            break
        last = max(last, t) if t is not None else last
        side.steps.append(_step(row[0], last if t is None and side.clock else t, row[4], row[8]))
        if row[7] and side.clock:  # without times, every line is one
            side.parts.add(row[0])
    if not done and side.clock:
        side.ends = last
        side.notes.append(
            f"{name}: {MAX_WINDOW:,} lines after the step end at {clock_text(last)} s."
            if count == MAX_WINDOW
            else f"{name} ends {clock_text(last)} s after the step."
        )
    return side


def _common_end(sides: list[Side], after: float) -> float | None:
    """What one log can't show any more isn't missing in it: both are compared to the same time."""
    if not all(s.clock for s in sides):
        return None
    until = min([after, *(s.ends for s in sides if s.ends is not None)])
    for s in sides:
        s.steps = [x for x in s.steps if x.line <= s.line or x.at is None or x.at <= until]
    return until


def _shorten(sides: list[Side], kept: list[list[Step]], until: float | None) -> float | None:
    if until is None:
        for side, k in zip(sides, kept, strict=True):
            last = k[min(len(k), MAX_KEPT) - 1].line
            side.steps = [s for s in side.steps if s.line <= last]
        return None
    ends = [k[MAX_KEPT - 1].at for k in kept if len(k) > MAX_KEPT]
    until = min([until, *(e for e in ends if e is not None)])
    for side in sides:
        side.steps = [s for s in side.steps if s.line <= side.line or s.at is None or s.at <= until]
    return until


def _often(index: LogIndex, sides: list[Side]) -> set[str]:
    """The kinds of lines that come all the time in both logs: in half of the slices of the whole
    log, or of the stretch around the window. The steps of a test that runs over and over come as
    often as the step where the logs are lined up, so those stay in."""
    found: list[set[str]] = []
    for side in sides:
        size = len(side.steps)
        near = max(NEAR[0], min(NEAR[1], size))
        low, high = side.steps[0].line - near, side.steps[-1].line + near
        low, high = max(1, low), min(side.file.lines, high)
        wide = max(1, (high - low + 1) // SLICES)
        around = [(low + i * wide, low + (i + 1) * wide - 1) for i in range(SLICES)]
        jump = max(1, side.file.lines // SLICES)
        length = min(jump, SLICE_LINES)
        whole = [(1 + i * jump, i * jump + length) for i in range(SLICES)]
        known = {s.line: s.kind for s in side.steps}
        often: set[str] = set()
        for slices in (around, whole):
            seen: Counter[str] = Counter()
            total: Counter[str] = Counter()
            for a, b in slices:
                kinds = _kinds(index, side, a, b, known)
                total.update(kinds)
                seen.update(kinds.keys())
            limit = REPEATS * max(1, total[side.step.kind])
            often |= {k for k, n in seen.items() if n >= SLICES // 2 and total[k] >= limit}
        found.append(often)
    return found[0] & found[1]


def _kinds(index: LogIndex, side: Side, a: int, b: int, known: dict[int, str]) -> Counter[str]:
    rows = index.conn.execute(
        "SELECT line_no, text FROM lines WHERE file_id = ? AND line_no BETWEEN ? AND ?"
        + (" AND cont = 0" if side.clock else ""),
        (side.file.id, a, b),
    )
    return Counter(known.get(n) or kind_of_line(text) for n, text in rows)


def lines(index: LogIndex, zero: str, first: int, last: int) -> list[Step]:
    """Lines of the log of line ``zero``, with their times from that line."""
    path, number = cited(zero)
    ids = index.file_ids(path) or []
    query = f"SELECT {_COLUMNS} FROM lines WHERE file_id = ? AND line_no BETWEEN ? AND ?"
    start = index.conn.execute(query, (ids[0], number, number)).fetchone()
    since = _seconds(*start[1:4]) if start else None
    out = []
    for row in index.conn.execute(query + " ORDER BY line_no", (ids[0], first, last)):
        now = _seconds(*row[1:4])
        gone = _gone(now, since, row[2])
        out.append(_step(row[0], gone, row[4], row[8]))
    return out


def _gone(now: float | None, since: float | None, kind: str | None) -> float | None:
    if now is None or since is None:
        return None
    gone = now - since
    if kind == "t" and abs(gone) > DAY / 2:  # past midnight
        gone -= DAY if gone > 0 else -DAY
    return gone


# --- Putting the lines side by side -------------------------------------------------------------


def _align(a: list[str], b: list[str]) -> list[tuple[int, int]]:
    """Pairs of the same kind, in the order of both lists. Kinds that both have exactly once hold
    the lists together; between them, the longest common runs."""
    out: list[tuple[int, int]] = []
    todo = [(0, len(a), 0, len(b))]
    while todo:
        a0, a1, b0, b1 = todo.pop()
        while a0 < a1 and b0 < b1 and a[a0] == b[b0]:
            out.append((a0, b0))
            a0, b0 = a0 + 1, b0 + 1
        while a0 < a1 and b0 < b1 and a[a1 - 1] == b[b1 - 1]:
            a1, b1 = a1 - 1, b1 - 1
            out.append((a1, b1))
        if a0 == a1 or b0 == b1:
            continue
        pins = _pins(a, b, a0, a1, b0, b1)
        if not pins:
            small = (a1 - a0) * (b1 - b0) <= 1_000_000
            sm = difflib.SequenceMatcher(None, a[a0:a1], b[b0:b1], autojunk=not small)
            for i, j, n in sm.get_matching_blocks():
                out += [(a0 + i + k, b0 + j + k) for k in range(n)]
            continue
        x, y = a0, b0
        for i, j in pins:
            todo.append((x, i, y, j))
            out.append((i, j))
            x, y = i + 1, j + 1
        todo.append((x, a1, y, b1))
    return sorted(out)


def _pins(a: list[str], b: list[str], a0: int, a1: int, b0: int, b1: int) -> list[tuple[int, int]]:
    """The kinds that both parts have once, as many of them as keep the order of both."""
    once_a = {k for k, n in Counter(a[a0:a1]).items() if n == 1}
    once = {k for k, n in Counter(b[b0:b1]).items() if n == 1} & once_a
    where = {b[j]: j for j in range(b0, b1) if b[j] in once}
    pairs = [(i, where[a[i]]) for i in range(a0, a1) if a[i] in once]
    # The longest rising row of the second numbers.
    ends: list[int] = []  # index in pairs of the smallest end of a row of each length
    before: list[int] = []
    for n, (_, j) in enumerate(pairs):
        low, high = 0, len(ends)
        while low < high:
            mid = (low + high) // 2
            low, high = (mid + 1, high) if pairs[ends[mid]][1] < j else (low, mid)
        before.append(ends[low - 1] if low else -1)
        ends[low : low + 1] = [n]
    out = []
    n = ends[-1] if ends else -1
    while n >= 0:
        out.append(pairs[n])
        n = before[n]
    return out[::-1]


def _result(
    sides: list[Side],
    kept: list[list[Step]],
    often: set[str],
    notes: list[str],
    before: float,
    after: float,
    only: str,
    until: float | None,
) -> Comparison:
    good, problem = kept
    g0 = next(i for i, s in enumerate(good) if s.line == sides[0].line)
    p0 = next(i for i, s in enumerate(problem) if s.line == sides[1].line)
    kinds = [[s.kind for s in k] for k in kept]
    pairs = [
        *_align(kinds[0][:g0], kinds[1][:p0]),
        (g0, p0),
        *((g0 + 1 + i, p0 + 1 + j) for i, j in _align(kinds[0][g0 + 1 :], kinds[1][p0 + 1 :])),
    ]
    if len(pairs) * 10 < min(len(good), len(problem)):
        notes.append(
            f"Only {len(pairs)} of the lines are the same in both logs. Perhaps these are not the "
            "same steps, or two very different versions of the software."
        )
    rows = _rows(good, problem, pairs)
    differences = _differences(rows, sides, often)
    return Comparison(
        good=sides[0],
        problem=sides[1],
        before=before,
        after=after,
        only=only,
        rows=_with_gaps(rows, sides, often),
        differences=differences,
        often=len(often & {s.kind for side in sides for s in side.steps}),
        kept=(len(good), len(problem)),
        same=len(pairs),
        until=until,
        notes=notes,
    )


def _rows(good: list[Step], problem: list[Step], pairs: list[tuple[int, int]]) -> list[Row]:
    """Between two pairs, lines of both logs stand in the order of their times."""
    rows: list[Row] = []
    i = j = 0
    for gi, pj in [*pairs, (len(good), len(problem))]:
        while i < gi or j < pj:
            if j >= pj:
                take_good = True
            elif i >= gi:
                take_good = False
            else:
                a, b = good[i].at, problem[j].at
                take_good = a is None or b is None or a <= b
            if take_good:
                rows.append(Row("good", good=good[i]))
                i += 1
            else:
                rows.append(Row("problem", problem=problem[j]))
                j += 1
        if gi < len(good):
            rows.append(Row("same", good=good[gi], problem=problem[pj]))
            i, j = gi + 1, pj + 1
    return rows


def _differences(rows: list[Row], sides: list[Side], often: set[str]) -> list[Difference]:
    left: dict[str, tuple[list[Row], list[Row]]] = defaultdict(lambda: ([], []))
    count: tuple[Counter[str], Counter[str]] = (Counter(), Counter())
    pairs: list[Row] = []
    for r in rows:
        for step, n in ((r.good, count[0]), (r.problem, count[1])):
            if step is not None:
                n[step.kind] += 1
        if r.what == "same":
            pairs.append(r)
        elif step := (r.good or r.problem):
            left[step.kind][0 if r.good else 1].append(r)
    found: list[tuple[Difference, list[Row]]] = []

    def add(kind: str, of: list[Row], note: str = "") -> None:
        d = Difference("", kind, [r.good for r in of if r.good], [], note)
        d.problem = [r.problem for r in of if r.problem]
        found.append((d, of))

    where = {(r.what, id(r)): n for n, r in enumerate(rows)}
    for kind, (g, p) in left.items():
        all_g, all_p = count[0][kind], count[1][kind]
        for mine, theirs in ((g, p), (p, g)):
            for n, r in enumerate(mine):  # where the other log has it
                if theirs:
                    o = theirs[min(n, len(theirs) - 1)]
                    r.other = o.good or o.problem
        if min(all_g, all_p) >= REPEATS:
            high, low = max(all_g, all_p), min(all_g, all_p)
            if high - low >= MORE and high >= TIMES * low:
                add("often", [*g, *p], f"{all_g} times in the good run, {all_p} with the problem")
            continue
        moved = min(len(g), len(p))
        if moved:
            add("order", [*g[:moved], *p[:moved]])
        if len(g) > moved:
            add("good", g[moved:], _elsewhere(all_p, "with the problem"))
        if len(p) > moved:
            add("problem", p[moved:], _elsewhere(all_g, "in the good run"))
    for r, note in _slower(pairs, count):
        add("time", [r], note)
    if all(s.clock for s in sides):
        found += _stopped(sides, often)
    found.sort(key=lambda f: min([where[(r.what, id(r))] for r in f[1]], default=len(rows)))
    # What comes all the time and stops has no row of its own: it goes to the end.
    for n, (d, of) in enumerate(found, start=1):
        d.id = f"D{n}"
        for r in of:
            r.difference = d.id
    return [d for d, _ in found]


def _elsewhere(others: int, where: str) -> str:
    return f"{others} such line{'s' if others != 1 else ''} {where} fit" if others else ""


def _slower(
    pairs: list[Row], count: tuple[Counter[str], Counter[str]]
) -> Iterable[tuple[Row, str]]:
    """Steps that took longer or less long, from the line before them of the same component."""
    last: dict[str, tuple[float, float]] = {}
    for r in pairs:
        g, p = r.good, r.problem
        if g is None or p is None or g.at is None or p.at is None:
            continue
        since = last.get(g.tag) or (0.0, 0.0)
        last[g.tag] = (g.at, p.at)
        took = (g.at - since[0], p.at - since[1])
        repeated = min(count[0][g.kind], count[1][g.kind]) >= REPEATS
        if g.at < 0 or p.at < 0 or repeated:
            continue
        if abs(took[1] - took[0]) >= max(LATER, max(took) / 2):
            yield (
                r,
                f"{took[0]:.3f} s in the good run, {took[1]:.3f} s with the problem"
                + (f", after the line of {g.tag} before it" if g.tag in last and since[0] else ""),
            )


def _stopped(sides: list[Side], often: set[str]) -> list[tuple[Difference, list[Row]]]:
    """What comes all the time in both logs, but not in one of the windows."""
    steps: list[dict[str, list[Step]]] = [defaultdict(list), defaultdict(list)]
    for side, by_kind in zip(sides, steps, strict=True):
        for s in side.steps:
            if s.kind in often and s.at is not None and s.at >= 0:
                by_kind[s.kind].append(s)
    out: list[tuple[Difference, list[Row]]] = []
    for kind in sorted(often):
        g, p = steps[0][kind], steps[1][kind]
        high, low = max(len(g), len(p)), min(len(g), len(p))
        if high - low >= MORE and high >= TIMES * max(1, low):
            note = f"{len(g)} times in the good run, {len(p)} with the problem"
            few = g if len(g) < len(p) else p
            if few and few[-1].at is not None:
                note += f", the last at {clock_text(few[-1].at)} s"
            d = Difference("", "often", g[-1:], p[-1:], note + ". It comes all the time in both")
            out.append((d, []))
    return out


def _with_gaps(rows: list[Row], sides: list[Side], often: set[str]) -> list[Row]:
    """The rows, and between them what was left out of each log."""
    kinds = [{s.line: s.kind for s in side.steps} for side in sides]
    done = [side.steps[0].line for side in sides]  # the next line of each log
    out: list[Row] = []

    def gap(to: list[int | None]) -> None:
        ranges: list[tuple[int, int] | None] = [None, None]
        for n, line in enumerate(to):
            if line is not None and line > done[n]:
                ranges[n] = (done[n], line - 1)
        if any(ranges):
            all_often = all(
                kinds[n].get(line) in often
                for n, r in enumerate(ranges)
                if r
                for line in range(r[0], r[1] + 1)
            )
            out.append(Row("gap", good_gap=ranges[0], problem_gap=ranges[1], often=all_often))

    for r in rows:
        to = [r.good.line if r.good else None, r.problem.line if r.problem else None]
        gap(to)
        out.append(r)
        done = [d if line is None else line + 1 for d, line in zip(done, to, strict=True)]
    gap([side.steps[-1].line + 1 for side in sides])
    return out
