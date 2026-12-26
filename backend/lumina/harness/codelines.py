"""The log lines that a set of log statements can have printed: the log files, filtered by code.

*Ask the code* finds functions; their log statements have fixed text. This module reads every
line of an investigation's log index once and keeps the lines that contain all of the fixed
text of a statement, in its order, whatever the variables were (:func:`logcalls.match`).
Several functions can print the same text, so a line belongs to every statement it fits.

One pass serves any number of statements: each is looked up by one of its whole words, and only
the few it can be are compared. The lines found go into a small SQLite file in the
investigation's own folder, so deleting the investigation or its log files deletes them too.

A question of its own gets a file with its lines (:func:`write`). The agent of an investigation
looks at code again and again, so its look-ups share one :class:`LineStore`: a statement is looked
for once, and only where its lines are is kept.
"""

import json
import os
import sqlite3
import threading
from collections.abc import Callable, Collection, Iterable, Iterator
from contextlib import closing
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


def _collect(
    logs: LogIndex,
    statements: list[Logged],
    keep: Callable[[Line, list[int]], None],
    stop: Callable[[], None],
) -> list[Counted]:
    matcher = Matcher(statements)
    counts = [0] * len(statements)
    spans = [Spans() for _ in statements]
    for line, those in logs.picked(matcher, stop) if any(matcher.usable) else ():
        for i in those:
            counts[i] += 1
            spans[i].add(line)
        keep(line, those)
    return [
        Counted(c, [(a.when(), b.when()) for a, b in s.all()]) if ok else Counted(None)
        for ok, c, s in zip(matcher.usable, counts, spans, strict=True)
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


def as_filed(line: Kept | Line) -> bytes:
    """A line of a download: with its file and number."""
    return f"{line.path.removeprefix('/inputs/')}:{line.line_no}: {line.text}\n".encode()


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


# -- the look-ups of an investigation's agent --------------------------------------------------
STORE = ".lumina/code-found.sqlite"
_SPAN_CLOCKS = tuple(n for name, n in sorted(CLOCKS.items(), key=lambda kv: kv[1]) if name)

STORE_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS statements (
    id INTEGER PRIMARY KEY, text TEXT NOT NULL, pieces TEXT NOT NULL, usable INTEGER NOT NULL,
    UNIQUE (text, pieces)
);
CREATE TABLE IF NOT EXISTS paths (id INTEGER PRIMARY KEY, path TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hits (
    clock INTEGER NOT NULL, at TEXT NOT NULL, file INTEGER NOT NULL, line_no INTEGER NOT NULL,
    statement INTEGER NOT NULL,
    PRIMARY KEY (clock, at, file, line_no, statement)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS by_statement ON hits (statement, clock, at, file, line_no);
"""

_filling: dict[str, threading.Lock] = {}
_guard = threading.Lock()


class LineStore:
    """Where in the log files the lines of each log statement are, for the look-ups of one
    investigation. The text of a line stays in the log index. When log files were added, the
    statements are looked for again in all of them."""

    def __init__(self, workspace: Path) -> None:
        self.path = workspace / STORE
        with _guard:
            self._lock = _filling.setdefault(str(self.path), threading.Lock())

    def _open(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=60)

    def fill(
        self, logs: LogIndex, statements: list[Logged], stop: Callable[[], None] = lambda: None
    ) -> None:
        """Look for the statements that aren't here yet, in one pass over the logs."""
        now = logs.fingerprint
        with self._lock, closing(self._open()) as db:
            db.execute("PRAGMA journal_mode = WAL")  # people read while this writes
            db.executescript(STORE_SCHEMA)
            known = self._ids(db)
            new = [s for s in dict.fromkeys(_key(s) for s in statements) if s not in known]
            before = db.execute("SELECT value FROM meta WHERE key = 'logs'").fetchone()
            if not new and before == (now,):
                return
            if before is not None and before != (now,):
                new = [*known, *new]
            wanted = [(text, json.loads(pieces)) for text, pieces in new]
            matcher = Matcher(wanted)
            with db:
                if before != (now,):
                    for table in ("hits", "statements", "paths"):
                        db.execute(f"DELETE FROM {table}")
                    db.execute("INSERT OR REPLACE INTO meta VALUES ('logs', ?)", (now,))
                    paths = enumerate(sorted(f.path for f in logs.files()))
                    db.executemany("INSERT INTO paths VALUES (?, ?)", list(paths))
                file = {path: n for n, path in db.execute("SELECT id, path FROM paths")}
                ids = [
                    db.execute(
                        "INSERT INTO statements (text, pieces, usable) VALUES (?, ?, ?)", (*k, ok)
                    ).lastrowid
                    for k, ok in zip(new, matcher.usable, strict=True)
                ]
                rows: list[tuple[Any, ...]] = []
                insert = "INSERT OR IGNORE INTO hits VALUES (?, ?, ?, ?, ?)"
                for line, those in logs.picked(matcher, stop) if any(matcher.usable) else ():
                    at = _order(line)
                    rows += [(*at, file[line.path], line.line_no, ids[i]) for i in those]
                    if len(rows) >= _BATCH:
                        db.executemany(insert, rows)
                        rows.clear()
                db.executemany(insert, rows)

    def _ids(self, db: sqlite3.Connection) -> dict[tuple[str, str], int]:
        return {(t, p): i for i, t, p in db.execute("SELECT id, text, pieces FROM statements")}

    def filled(self, statements: list[Logged]) -> bool:
        """Were all of these looked for?"""
        if not self.path.is_file():
            return False
        with closing(self._open()) as db:
            known = self._ids(db)
        return all(_key(s) in known for s in statements)

    def counted(
        self, logs: LogIndex, statements: list[Logged], good_runs: Collection[str] = ()
    ) -> list[Counted]:
        """How many lines each statement has, and the first and the last of them. Lines of
        ``good_runs`` (logs of a run that worked) are counted apart."""
        with closing(self._joined(logs)) as db:
            known = self._ids(db)
            usable = dict(db.execute("SELECT id, usable FROM statements").fetchall())
            good = [n for n, path in db.execute("SELECT id, path FROM paths") if path in good_runs]
            apart = f"file IN ({_marks(good)})"
            out: dict[int, Counted] = {}
            for key in dict.fromkeys(_key(s) for s in statements):
                n = known.get(key)
                if n is None or not usable[n]:
                    continue
                total = db.execute("SELECT count(*) FROM hits WHERE statement = ?", (n,))
                found = Counted(int(total.fetchone()[0]))
                if found.count and good:
                    those = db.execute(
                        f"SELECT count(*) FROM hits WHERE statement = ? AND {apart}", (n, *good)
                    )
                    found.good = int(those.fetchone()[0])
                    found.count -= found.good
                for clock in _SPAN_CLOCKS if found.count else ():
                    ends = [
                        db.execute(
                            f"SELECT {_LINE} FROM (SELECT file, line_no FROM hits WHERE "
                            f"statement = ? AND clock = ? AND NOT {apart} "
                            f"ORDER BY at {way}, file {way}, line_no {way} LIMIT 1) h {_TEXT}",
                            (n, clock, *good),
                        ).fetchone()
                        for way in ("ASC", "DESC")
                    ]
                    if ends[0] and ends[1]:
                        found.spans.append((Line(*ends[0]).when(), Line(*ends[1]).when()))
                out[n] = found
            return [out.get(known.get(_key(s), -1)) or Counted(None) for s in statements]

    def _joined(self, logs: LogIndex) -> sqlite3.Connection:
        """The store together with the log index, read-only."""
        db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, timeout=60)
        db.execute("ATTACH ? AS logs", (f"file:{logs.path}?mode=ro",))
        return db

    def read(
        self,
        logs: LogIndex,
        statements: list[Logged],
        texts: Iterable[int] | None = None,
        *,
        files: list[str] | None = None,
        start: str | None = None,
        end: str | None = None,
        offset: int = 0,
        limit: int | None = None,
    ) -> tuple[list[tuple[Line, list[int]]], int]:
        """The lines of these statements (or of those at the places ``texts``) in time order,
        each with the places of those it fits; and how many there are."""
        with closing(self._joined(logs)) as db:
            places = self._places(db, statements, texts)
            sql, params = self._select(logs, places, files, start, end)
            total = db.execute(f"SELECT count(*) FROM (SELECT 1 {sql})", params).fetchone()[0]
            return list(self._lines(db, sql, params, places, offset, limit)), int(total)

    def stream(
        self, logs: LogIndex, statements: list[Logged], texts: Iterable[int] | None = None
    ) -> Iterator[Line]:
        """All of them, one after the other, for a download."""
        db = self._joined(logs)
        try:
            places = self._places(db, statements, texts)
            sql, params = self._select(logs, places, None, None, None)
            for line, _ in self._lines(db, sql, params, places, 0, None):
                yield line
        finally:
            db.close()

    def _places(
        self, db: sqlite3.Connection, statements: list[Logged], texts: Iterable[int] | None
    ) -> dict[int, list[int]]:
        """Statement here -> its places in the list: the same text can be there twice."""
        known = self._ids(db)
        chosen = range(len(statements)) if texts is None else sorted(set(texts))
        out: dict[int, list[int]] = {}
        for i in chosen:
            if 0 <= i < len(statements) and (n := known.get(_key(statements[i]))) is not None:
                out.setdefault(n, []).append(i)
        return out

    def _select(
        self,
        logs: LogIndex,
        places: dict[int, list[int]],
        files: list[str] | None,
        start: str | None,
        end: str | None,
    ) -> tuple[str, dict[str, Any]]:
        params: dict[str, Any] = {}
        where = logs.where(params, files, start, end, None)
        where.append(f"h.statement IN ({','.join(str(n) for n in places)})")
        return (
            f"FROM hits h {_TEXT} WHERE {' AND '.join(where)} "
            "GROUP BY h.clock, h.at, h.file, h.line_no",
            params,
        )

    def _lines(
        self,
        db: sqlite3.Connection,
        sql: str,
        params: dict[str, Any],
        places: dict[int, list[int]],
        offset: int,
        limit: int | None,
    ) -> Iterator[tuple[Line, list[int]]]:
        page = {**params, "limit": -1 if limit is None else limit, "offset": offset}
        rows = db.execute(
            f"SELECT group_concat(h.statement), {_LINE} {sql} "
            "ORDER BY h.clock, h.at, h.file, h.line_no LIMIT :limit OFFSET :offset",
            page,
        )
        for those, *row in rows:
            yield Line(*row), sorted(i for n in those.split(",") for i in places[int(n)])


_LINE = "p.path, h.line_no, l.ts, l.ts_kind, l.uptime, l.level, l.text"
# From the lines found to their text: CROSS JOIN keeps SQLite from going through all lines first.
_TEXT = (
    "CROSS JOIN paths p ON p.id = h.file CROSS JOIN logs.files f ON f.path = p.path "
    "CROSS JOIN logs.lines l ON l.file_id = f.id AND l.line_no = h.line_no"
)


def _key(statement: Logged) -> tuple[str, str]:
    text, pieces = statement
    return text, json.dumps(pieces, ensure_ascii=False)


def _marks(values: Collection[object]) -> str:
    return ",".join("?" * len(values))
