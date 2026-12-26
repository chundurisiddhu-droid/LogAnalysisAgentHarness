"""The log lines that a set of log statements can have printed: the log files, filtered by code.

*Ask the code* finds functions; their log statements have fixed text. This module reads every
line of an investigation's log index once and keeps the lines that contain all of the fixed
text of a statement, in its order, whatever the variables were (:func:`logcalls.match`).
Several functions can print the same text, so a line belongs to every statement it fits.

One pass serves any number of statements: each is looked up by one of its whole words, and only
the few it can be are compared. The lines found go into a small SQLite file in the
investigation's own folder, so deleting the investigation or its log files deletes them too.
"""

import os
import sqlite3
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lumina.graphs import logcalls
from lumina.harness.logindex import Line, LogIndex, Spans, clock_of

MIN_LITERAL = 4  # characters of fixed text; with fewer, almost every line would match
FOLDER = ".lumina/code-lines"
CLOCKS = {"date": 0, "time": 1, "boot": 2, "": 3}
_BATCH = 5000

SCHEMA = """
CREATE TABLE lines (
    id INTEGER PRIMARY KEY, clock INTEGER NOT NULL, at TEXT NOT NULL, path TEXT NOT NULL,
    line_no INTEGER NOT NULL, shown TEXT NOT NULL, level TEXT, text TEXT NOT NULL
);
CREATE TABLE fits (text INTEGER NOT NULL, line INTEGER NOT NULL);
"""


# A log statement's source text and its literal pieces, as the graph index has them.
Logged = tuple[str, list[str]]


@dataclass
class Counted:
    """What one log statement has in the logs. ``count`` is None when its fixed text is too
    short to search for."""

    count: int | None = 0
    spans: list[tuple[str, str]] = field(default_factory=list)  # first and last, per clock
    good: int = 0  # lines of good runs, when those are counted apart


def literal(pieces: list[str]) -> int:
    return sum(len(p.strip()) for p in pieces)


class Matcher:
    """Which of these statements can have printed a line."""

    def __init__(self, statements: list[Logged]) -> None:
        self.pieces = [pieces for _, pieces in statements]
        self.usable = [literal(p) >= MIN_LITERAL for p in self.pieces]
        self._words: dict[str, list[int]] = {}
        self._parts: dict[str, list[int]] = {}
        for i, (text, pieces) in enumerate(statements):
            if not self.usable[i]:
                continue
            if known := logcalls.whole_words(text):
                word = max(known, key=lambda w: (len(w), w))
                self._words.setdefault(word, []).append(i)
            else:
                # The longest part without a space: the line may have a tab or two spaces there.
                part = max(" ".join(pieces).lower().split(), key=len)
                self._parts.setdefault(part, []).append(i)
        self._keys = self._words.keys()

    def __call__(self, text: str) -> list[int]:
        low = text.lower()
        maybe: list[int] = []
        for word in self._keys & set(logcalls.WORD.findall(low)):
            maybe += self._words[word]
        for part, those in self._parts.items():
            if part in low:
                maybe += those
        out = []
        for i in maybe:
            got, total = logcalls.match(self.pieces[i], text)
            if got >= total:
                out.append(i)
        return sorted(out)


def count(
    logs: LogIndex, statements: list[Logged], good_runs: Collection[str] = ()
) -> list[Counted]:
    """How many lines each statement has, and the first and the last of them. Lines of
    ``good_runs`` (logs of a run that worked) are counted apart."""
    return _collect(logs, statements, None, lambda: None, good_runs)


def _collect(
    logs: LogIndex,
    statements: list[Logged],
    keep: Callable[[Line, list[int]], None] | None,
    stop: Callable[[], None],
    good_runs: Collection[str] = (),
) -> list[Counted]:
    matcher = Matcher(statements)
    counts, good = [0] * len(statements), [0] * len(statements)
    spans = [Spans() for _ in statements]
    for line, those in logs.picked(matcher, stop) if any(matcher.usable) else ():
        if line.path in good_runs:
            for i in those:
                good[i] += 1
            continue
        for i in those:
            counts[i] += 1
            spans[i].add(line)
        if keep is not None:
            keep(line, those)
    return [
        Counted(c, [(a.when(), b.when()) for a, b in s.all()], g) if ok else Counted(None)
        for ok, c, s, g in zip(matcher.usable, counts, spans, good, strict=True)
    ]


# -- the lines, kept -------------------------------------------------------------------------
def lines_file(workspace: Path, key: str) -> Path:
    return workspace / FOLDER / f"{key}.sqlite"


def _order(line: Line) -> tuple[int, str]:
    """Lines are sorted per clock. Logs with and without a year are merged from the month on,
    as the log tools do; seconds since boot start again with every boot, so there the order of
    the file counts."""
    clock = clock_of(line)
    at = (line.ts or "")[11 if clock == "time" else 5 :] if clock in ("date", "time") else ""
    return CLOCKS[clock], at


def write(
    logs: LogIndex,
    statements: list[Logged],
    target: Path,
    stop: Callable[[], None] = lambda: None,
) -> tuple[list[Counted], int]:
    """Filter the logs into ``target``. Returns what each statement has, and how many lines
    were found (one that fits several statements counts once)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    total = 0
    rows: list[tuple[Any, ...]] = []
    fits: list[tuple[int, int]] = []

    def flush() -> None:
        db.executemany("INSERT INTO lines VALUES (?,?,?,?,?,?,?,?)", rows)
        db.executemany("INSERT INTO fits VALUES (?,?)", fits)
        rows.clear()
        fits.clear()

    def keep(line: Line, those: list[int]) -> None:
        nonlocal total
        total += 1
        rows.append(
            (total, *_order(line), line.path, line.line_no, line.when(), line.level, line.text)
        )
        fits.extend((i, total) for i in those)
        if len(rows) >= _BATCH:
            flush()

    try:
        db.execute("PRAGMA journal_mode = OFF")
        db.execute("PRAGMA synchronous = OFF")
        db.executescript(SCHEMA)
        counted = _collect(logs, statements, keep, stop)
        flush()
        db.execute("CREATE INDEX by_time ON lines (clock, at, path, line_no)")
        db.execute("CREATE INDEX by_text ON fits (line, text)")
        db.commit()
    except BaseException:
        db.close()
        tmp.unlink(missing_ok=True)
        raise
    db.close()
    os.replace(tmp, target)
    return counted, total


@dataclass
class Kept:
    path: str
    line_no: int
    when: str
    level: str | None
    text: str
    texts: list[int]  # the statements it fits


def read(
    source: Path, texts: Iterable[int] | None = None, offset: int = 0, limit: int | None = None
) -> tuple[list[Kept], int]:
    """The kept lines in time order, only those of the statements ``texts``; and how many
    there are."""
    db = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    try:
        where, args = _chosen(texts)
        total = db.execute(f"SELECT count(*) FROM lines l {where}", args).fetchone()[0]
        return list(_kept(db, where, args, offset, limit)), int(total)
    finally:
        db.close()


def stream(source: Path, texts: Iterable[int] | None = None) -> Iterator[Kept]:
    """All of them, one after the other, for a download."""
    db = sqlite3.connect(f"file:{source}?mode=ro", uri=True, check_same_thread=False)
    try:
        yield from _kept(db, *_chosen(texts), 0, None)
    finally:
        db.close()


def _chosen(texts: Iterable[int] | None) -> tuple[str, list[int]]:
    if texts is None:
        return "", []
    ids = sorted(set(texts))
    marks = ",".join("?" * len(ids))
    return f"WHERE EXISTS (SELECT 1 FROM fits f WHERE f.line = l.id AND f.text IN ({marks}))", ids


def _kept(
    db: sqlite3.Connection, where: str, args: list[int], offset: int, limit: int | None
) -> Iterator[Kept]:
    for path, line_no, shown, level, text, texts in db.execute(
        "SELECT l.path, l.line_no, l.shown, l.level, l.text, "
        "(SELECT group_concat(f.text) FROM fits f WHERE f.line = l.id) "
        f"FROM lines l {where} ORDER BY l.clock, l.at, l.path, l.line_no LIMIT ? OFFSET ?",
        [*args, -1 if limit is None else limit, offset],
    ):
        yield Kept(path, line_no, shown, level, text, sorted(int(t) for t in texts.split(",")))
