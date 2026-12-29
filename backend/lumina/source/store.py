"""LUMINA's copy of the source code that belongs to one version of the code graph: one SQLite file,
each source file compressed in it. Reading a file takes a fraction of a millisecond, searching all
of a code base with 35 million lines a few seconds, so there is no index of words.
"""

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import zlib
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path
from typing import Any

import regex

from lumina.source.folder import is_out

SCHEMA = 1
LEVEL = 6
SEARCH_SECONDS = 30.0  # then a search stops and says so
SEARCH_THREADS = 4
FILE_SECONDS = 2.0  # for one file: more means that the pattern tries far too many ways
BATCH = 64  # files a thread unpacks at once

DDL = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE files(
  f INTEGER PRIMARY KEY, path TEXT NOT NULL, lines INTEGER NOT NULL, size INTEGER NOT NULL,
  data BLOB NOT NULL
);
"""


def count_lines(data: bytes) -> int:
    return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)


class Writer:
    """Fills a new copy. ``finish`` or ``abort`` ends it."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.unlink(missing_ok=True)
        self.db = sqlite3.connect(path)
        for pragma in ("page_size=16384", "journal_mode=OFF", "synchronous=OFF"):
            self.db.execute(f"PRAGMA {pragma}")
        self.db.executescript(DDL)
        self._digest = hashlib.sha256()
        self._rows: list[tuple[str, int, int, bytes]] = []
        self._size = 0

    def add(self, path: str, data: bytes, packed: bytes | None = None) -> int:
        """Returns the bytes it takes in the copy. Files come in the order of the folders."""
        packed = packed or zlib.compress(data, LEVEL)
        self._digest.update(path.encode("utf-8") + b"\0" + hashlib.sha256(data).digest())
        self._rows.append((path, count_lines(data), len(data), packed))
        self._size += len(packed)
        if self._size > 8 * 1024 * 1024:
            self._flush()
        return len(packed)

    def _flush(self) -> None:
        self.db.executemany(
            "INSERT INTO files(path, lines, size, data) VALUES (?,?,?,?)", self._rows
        )
        self.db.commit()
        self._rows.clear()
        self._size = 0

    def finish(self, meta: dict[str, Any]) -> str:
        """Closes the copy and returns the fingerprint of what is in it."""
        self._flush()
        self.db.execute("CREATE UNIQUE INDEX files_path ON files(path)")
        digest = self._digest.hexdigest()
        rows = {"schema": SCHEMA, "digest": digest, **meta}
        self.db.executemany(
            "INSERT INTO meta VALUES (?, ?)", [(k, json.dumps(v)) for k, v in rows.items()]
        )
        self.db.commit()
        self.db.close()
        return digest

    def abort(self) -> None:
        try:
            self.db.close()
        finally:
            self.path.unlink(missing_ok=True)


@dataclass
class File:
    path: str
    lines: list[str]


@dataclass
class Hit:
    path: str
    line: int
    text: str


@dataclass
class Hits:
    """What a search found. ``total`` counts all hits, also those that aren't in ``hits``."""

    hits: list[Hit] = field(default_factory=list)
    total: int = 0
    files: int = 0  # files with a hit
    searched: int = 0  # files looked at
    stopped: bool = False  # the time was over before all files were looked at
    too_slow: str = ""  # the file at which the pattern tried far too many ways
    per_folder: dict[str, int] = field(default_factory=dict)
    plain: str = ""  # why the pattern was taken as plain text, if it was


class TooSlow(Exception):
    def __init__(self, path: str) -> None:
        super().__init__(path)
        self.path = path


class SourceStore:
    """A copy, opened to read. ``left_out`` says which folders stay out now: it is asked for each
    time, so a change by the admin counts from the agent's next step on."""

    def __init__(
        self, path: Path, left_out: Callable[[], frozenset[str]] = lambda: frozenset()
    ) -> None:
        self.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self.lock = threading.Lock()  # several tools of the agent may read at the same time
        self.left_out = left_out
        self.path = path

    def close(self) -> None:
        with self.lock:
            self.db.close()

    def _all(self, sql: str, args: tuple[str, ...] = ()) -> list[tuple[Any, ...]]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    @property
    def meta(self) -> dict[str, Any]:
        return {k: json.loads(v) for k, v in self._all("SELECT key, value FROM meta")}

    def totals(self) -> tuple[int, int]:
        """(files, lines) that the agent can read now."""
        out = self.left_out()
        if not out:
            files, lines = self._all("SELECT count(*), coalesce(sum(lines), 0) FROM files")[0]
            return int(files), int(lines)
        files = lines = 0
        for path, n in self._all("SELECT path, lines FROM files"):
            if not is_out(path, out):
                files, lines = files + 1, lines + n
        return files, lines

    def text(self, path: str) -> str | None:
        """The whole file, or None when the agent can't read it."""
        if is_out(path, self.left_out()):
            return None
        rows = self._all("SELECT data FROM files WHERE path = ?", (path,))
        return zlib.decompress(rows[0][0]).decode("utf-8", "replace") if rows else None

    def file(self, path: str) -> File | None:
        text = self.text(path)
        return None if text is None else File(path, lines_of(text))

    def named(self, name: str, limit: int = 20) -> list[str]:
        """Files whose path ends with this."""
        out = self.left_out()
        name = name.strip("/")
        like = "%/" + re.sub(r"([%_\\])", r"\\\1", name)
        rows = self._all(
            "SELECT path FROM files WHERE path = ? OR path LIKE ? ESCAPE '\\' ORDER BY path",
            (name, like),
        )
        return list(islice((p for (p,) in rows if not is_out(p, out)), limit))

    def has_folder(self, folder: str) -> bool:
        out = self.left_out()
        rows = self._all(
            "SELECT path FROM files WHERE path >= ? AND path < ?", (folder, folder + "\U0010ffff")
        )
        return any(not is_out(p, out) for (p,) in rows)

    def folders(self, inside: str = "") -> list[str]:
        """The folders right in this one."""
        out = self.left_out()
        found = {}
        rows = self._all(
            "SELECT path FROM files WHERE path >= ? AND path < ?", (inside, inside + "\U0010ffff")
        )
        for (path,) in rows:
            name, slash, _ = path[len(inside) :].partition("/")
            if slash and not is_out(path, out):
                found[inside + name + "/"] = None
        return list(found)

    # -- searching -----------------------------------------------------------------------------
    def search(
        self,
        pattern: str,
        *,
        inside: str = "",
        ignore_case: bool = False,
        limit: int = 200,
        seconds: float = SEARCH_SECONDS,
    ) -> Hits:
        """Lines that match, file by file. ``inside``: a folder (ends with ``/``) or one file. A
        pattern that is no regular expression, such as ``wait(``, is looked for as it stands."""
        found = Hits()
        rx, needle, found.plain = _compile(pattern, ignore_case)
        started = time.monotonic()
        with ThreadPoolExecutor(SEARCH_THREADS, thread_name_prefix="lumina-source") as pool:
            waiting = []
            batches = self._batches(inside)
            more = True
            while more or waiting:
                while more and len(waiting) < SEARCH_THREADS * 2:
                    batch = next(batches, None)
                    if batch is None:
                        more = False
                    else:
                        waiting.append(pool.submit(_scan, batch, rx, needle))
                if not waiting:
                    break
                try:
                    searched, those = waiting.pop(0).result()
                except TooSlow as exc:
                    found.too_slow = exc.path
                    for w in waiting:
                        w.cancel()
                    break
                found.searched += searched
                for path, lines in those:
                    found.files += 1
                    found.total += len(lines)
                    top = _folder_of(path, inside)
                    found.per_folder[top] = found.per_folder.get(top, 0) + len(lines)
                    room = limit - len(found.hits)
                    found.hits += [Hit(path, n, text) for n, text in lines[: max(room, 0)]]
                if time.monotonic() - started > seconds and (more or waiting):
                    found.stopped = True
                    for w in waiting:
                        w.cancel()
                    break
        return found

    def _batches(self, inside: str) -> Iterator[list[tuple[str, bytes]]]:
        out = self.left_out()
        sql, args = "SELECT path, data FROM files", ()
        if inside.endswith("/"):
            sql, args = f"{sql} WHERE path >= ? AND path < ?", (inside, inside + "\U0010ffff")
        elif inside:
            sql, args = f"{sql} WHERE path = ?", (inside,)
        with self.lock:
            rows = self.db.execute(f"{sql} ORDER BY f", args)
        while True:
            with self.lock:
                batch = rows.fetchmany(BATCH)
            if not batch:
                return
            if those := [(p, d) for p, d in batch if not is_out(p, out)]:
                yield those


def lines_of(text: str) -> list[str]:
    """Lines end at ``\\n`` only, as Graphify counts them."""
    lines = text.split("\n")
    if lines and not lines[-1]:
        lines.pop()
    return lines


def _folder_of(path: str, inside: str) -> str:
    base = inside if inside.endswith("/") else ""
    name, slash, _ = path[len(base) :].partition("/")
    return base + name + slash


def _compile(pattern: str, ignore_case: bool) -> tuple[regex.Pattern[bytes], bytes, str]:
    """The expression, a piece of text that every hit has to have ("" when there is none), and why
    it was taken as plain text."""
    flags = regex.MULTILINE | (regex.IGNORECASE if ignore_case else 0)
    raw = pattern.encode("utf-8")
    plain = ""
    try:
        rx = regex.compile(raw, flags)
        if rx.search(b""):
            plain = "it would match every line"
    except (regex.error, RecursionError, OverflowError) as exc:
        plain = str(exc)
    if plain:
        rx = regex.compile(re.escape(raw), flags)
    needle = raw if plain or not re.search(rb"[\\.^$*+?{}\[\]|()]", raw) else _needle(raw)
    return rx, (b"" if ignore_case else needle), plain


def _needle(raw: bytes) -> bytes:
    """The longest text that a match must hold, if that is easy to see: no alternatives, no groups
    that may be left out."""
    if re.search(rb"[|]|\)[*?{]|\(\?", raw):
        return b""
    best = b""
    for m in re.finditer(rb"(?:[A-Za-z0-9_ ,:;=<>/\"'!@#%&~`-]|\\[().\[\]{}*+?^$|])+", raw):
        text, after = m[0], raw[m.end() : m.end() + 1]
        before = raw[max(m.start() - 1, 0) : m.start()]
        if before in (b"\\", b"{") or _in_class(raw, m.start()):
            continue  # \d, \bword, {2,3}, or a set of characters
        if after in (b"*", b"?", b"{"):
            text = text[:-2] if text[-2:-1] == b"\\" else text[:-1]
        text = re.sub(rb"\\(.)", rb"\1", text)
        if len(text) > len(best):
            best = text
    return best


def _in_class(raw: bytes, at: int) -> bool:
    before = re.sub(rb"\\.", b"  ", raw[:at])
    return before.rfind(b"[") > before.rfind(b"]")


def _scan(
    batch: Iterable[tuple[str, bytes]], rx: regex.Pattern[bytes], needle: bytes
) -> tuple[int, list[tuple[str, list[tuple[int, str]]]]]:
    searched, out = 0, []
    for path, packed in batch:
        searched += 1
        data = zlib.decompress(packed)
        if needle and needle not in data:
            continue
        lines: list[tuple[int, str]] = []
        n, at, pos = 1, 0, 0
        ends = time.monotonic() + FILE_SECONDS
        while (m := _next(rx, data, pos, ends, path)) is not None:
            # An expression that starts with \s can begin at the end of the line before.
            here = m.end() - len(m[0].lstrip()) if m[0][:1].isspace() else m.start()
            here = min(here, max(m.end() - 1, m.start()))
            start = data.rfind(b"\n", 0, here) + 1
            end = data.find(b"\n", here)
            end = len(data) if end < 0 else end
            n += data.count(b"\n", at, start)
            at = start
            lines.append((n, data[start:end].decode("utf-8", "replace")))
            pos = end + 1
            if pos > len(data):
                break
        if lines:
            out.append((path, lines))
    return searched, out


def _next(
    rx: regex.Pattern[bytes], data: bytes, pos: int, ends: float, path: str
) -> regex.Match[bytes] | None:
    try:
        return rx.search(data, pos, timeout=max(ends - time.monotonic(), 0.001))
    except TimeoutError:
        raise TooSlow(path) from None


def without(path: Path, left_out: Iterable[str]) -> tuple[str, int, int]:
    """Take folders out of a copy: what the agent must not see leaves this disk too. A new file
    takes its place, so whoever has the old one open reads on. Returns the new fingerprint and how
    many files and lines there are now."""
    out = frozenset(left_out)
    old = SourceStore(path, lambda: out)
    new = Writer(path.with_suffix(".sqlite.new"))
    files = lines = 0
    try:
        meta = {k: v for k, v in old.meta.items() if k not in ("schema", "digest")}
        for batch in old._batches(""):
            for name, packed in batch:
                data = zlib.decompress(packed)
                new.add(name, data, packed)
                files, lines = files + 1, lines + count_lines(data)
        digest = new.finish(meta)
    except BaseException:
        new.abort()
        raise
    finally:
        old.close()
    os.replace(new.path, path)
    return digest, files, lines
