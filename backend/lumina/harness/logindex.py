"""The log index of one investigation: every line of every text input, in SQLite.

The agent never loads a log whole. It queries this index through the log tools
(``log_search``, ``log_slice``, ``error_groups``, ``stacktraces``, ``log_lines``,
``log_inventory``), so a 2 GB logcat costs only the lines that matter.

Per line the index keeps the file, line number, time stamp, level, tag, process id,
boot session and the text. Time stamps are normalised to ``YYYY-MM-DD HH:MM:SS.ffffff``;
what a format doesn't say is zero: logcat has no year (``0000-12-10 08:02:11.402000``),
a time-only log has no date (``0000-00-00 08:02:11.402000``). ``ts_kind`` says which
(``f`` full, ``md`` month and day, ``t`` time only), so a time window compares only
what both sides know. Kernel logs count seconds since boot (``uptime``), a separate
clock: a window of plain numbers (``12.5`` to ``30``) selects on that clock.

The index lives at ``.lumina/logs.sqlite`` in the investigation's folder, which the
agent's file tools can't read. It is built once, before the first turn. Files that are added
later are read into a copy of it, which then takes its place: whoever has the old one open
goes on reading it, and a stop in between leaves it as it was. Only when a file that is in
it changed or went, everything is read again.
"""

import codecs
import errno
import fnmatch
import hashlib
import json
import os
import re
import sqlite3
import threading
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from re import _constants, _parser  # type: ignore[attr-defined]
from typing import Any

INDEX_VERSION = 1
MAX_TEXT = 4000  # characters of one line kept in the index
SKIP_NAMES = {"manifest.json", "manifest.json.tmp", "ticket.md", "ticket.md.tmp"}
BATCH = 20_000

LEVEL_ORDER = {"V": 0, "D": 1, "I": 2, "W": 3, "E": 4, "F": 5}
LEVEL_WORDS = {
    "VERBOSE": "V",
    "TRACE": "V",
    "DEBUG": "D",
    "INFO": "I",
    "NOTICE": "I",
    "WARN": "W",
    "WARNING": "W",
    "ERROR": "E",
    "ERR": "E",
    "SEVERE": "E",
    "FATAL": "F",
    "CRIT": "F",
    "CRITICAL": "F",
    "EMERG": "F",
    "ALERT": "F",
    "PANIC": "F",
}
_LEVEL_WORD = re.compile(
    r"\b(VERBOSE|TRACE|DEBUG|INFO|NOTICE|WARN(?:ING)?|ERROR|ERR|SEVERE|FATAL|CRIT(?:ICAL)?|"
    r"EMERG|ALERT|PANIC)\b"
)
_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    )
}


@dataclass
class Parsed:
    ts: str | None = None
    ts_kind: str | None = None  # f | md | t
    uptime: float | None = None
    level: str | None = None
    tag: str | None = None
    pid: int | None = None
    message: str = ""


def _frac(text: str | None) -> str:
    return (text or "0")[:6].ljust(6, "0")


def _logcat(m: re.Match[str]) -> Parsed:
    mo, d, h, mi, s, f, pid, _tid, lvl, tag, msg = m.groups()
    return Parsed(
        ts=f"0000-{mo}-{d} {h}:{mi}:{s}.{_frac(f)}",
        ts_kind="md",
        level="F" if lvl == "A" else lvl,
        tag=tag.strip(),
        pid=int(pid),
        message=msg,
    )


def _logcat_year(m: re.Match[str]) -> Parsed:
    y, mo, d, h, mi, s, f, pid, _tid, lvl, tag, msg = m.groups()
    return Parsed(
        ts=f"{y}-{mo}-{d} {h}:{mi}:{s}.{_frac(f)}",
        ts_kind="f",
        level="F" if lvl == "A" else lvl,
        tag=tag.strip(),
        pid=int(pid),
        message=msg,
    )


def _logcat_brief(m: re.Match[str]) -> Parsed:
    lvl, tag, pid, msg = m.groups()
    return Parsed(
        level="F" if lvl == "A" else lvl,
        tag=tag.strip(),
        pid=int(pid) if pid else None,
        message=msg,
    )


def _iso(m: re.Match[str]) -> Parsed:
    y, mo, d, h, mi, s, f, rest = m.groups()
    return Parsed(ts=f"{y}-{mo}-{d} {h}:{mi}:{s}.{_frac(f)}", ts_kind="f", message=rest)


def _syslog(m: re.Match[str]) -> Parsed:
    mon, d, h, mi, s, f, _host, proc, pid, msg = m.groups()
    month = _MONTHS.get(mon)
    if month is None:
        return Parsed(message=m.group(0))
    return Parsed(
        ts=f"0000-{month:02d}-{int(d):02d} {h}:{mi}:{s}.{_frac(f)}",
        ts_kind="md",
        tag=proc,
        pid=int(pid) if pid else None,
        message=msg,
    )


def _kernel(m: re.Match[str]) -> Parsed:
    prio, secs, frac, msg = m.groups()
    level = None
    if prio is not None:
        p = int(prio) & 7
        level = "F" if p <= 2 else "E" if p == 3 else "W" if p == 4 else "I" if p <= 6 else "D"
    return Parsed(uptime=float(f"{secs}.{frac}"), level=level, message=msg)


def _time_only(m: re.Match[str]) -> Parsed:
    h, mi, s, f, rest = m.groups()
    return Parsed(ts=f"0000-00-00 {h}:{mi}:{s}.{_frac(f)}", ts_kind="t", message=rest)


def _candump(m: re.Match[str]) -> Parsed:
    secs, frac, rest = m.groups()
    try:
        when = datetime.fromtimestamp(int(secs), UTC)
    except (OverflowError, OSError, ValueError):
        return Parsed(message=m.group(0))
    return Parsed(
        ts=when.strftime("%Y-%m-%d %H:%M:%S") + "." + _frac(frac), ts_kind="f", message=rest
    )


def _relative(m: re.Match[str]) -> Parsed:
    secs, rest = m.groups()
    return Parsed(uptime=float(secs), message=rest)


def _anywhere(m: re.Match[str]) -> Parsed:
    y, mo, d, h, mi, s, f = m.groups()
    return Parsed(ts=f"{y}-{mo}-{d} {h}:{mi}:{s}.{_frac(f)}", ts_kind="f", message=m.string)


# (name, clock, regex, parser). The first that matches most of a file's first lines wins.
FORMATS: list[tuple[str, str, re.Pattern[str], Callable[[re.Match[str]], Parsed]]] = [
    (
        "logcat",
        "wall",
        re.compile(
            r"^(\d{2})-(\d{2})\s+(\d{2}):(\d{2}):(\d{2})[.,](\d{3,6})\s+(\d+)\s+(\d+)\s+"
            r"([VDIWEFA])\s+(.*?)\s*:\s?(.*)$"
        ),
        _logcat,
    ),
    (
        "logcat",
        "wall",
        re.compile(
            r"^(\d{4})-(\d{2})-(\d{2})\s+(\d{2}):(\d{2}):(\d{2})[.,](\d{3,6})\s+(\d+)\s+(\d+)\s+"
            r"([VDIWEFA])\s+(.*?)\s*:\s?(.*)$"
        ),
        _logcat_year,
    ),
    (
        "iso",
        "wall",
        re.compile(
            r"^\[?(\d{4})[-/](\d{2})[-/](\d{2})[T ](\d{2}):(\d{2}):(\d{2})(?:[.,](\d{1,9}))?"
            r"\S*\]?\s?(.*)$"
        ),
        _iso,
    ),
    (
        "syslog",
        "wall",
        re.compile(
            r"^([A-Z][a-z]{2})\s+(\d{1,2})\s+(\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?\s+(\S+)\s+"
            r"([^:\[\s]+)(?:\[(\d+)\])?:\s?(.*)$"
        ),
        _syslog,
    ),
    (
        "kernel",
        "uptime",
        re.compile(r"^(?:<(\d+)>)?\[\s*(\d+)\.(\d+)\]\s?(.*)$"),
        _kernel,
    ),
    (
        "candump",
        "wall",
        re.compile(r"^\((\d{9,11})\.(\d+)\)\s+(.*)$"),
        _candump,
    ),
    (
        "time",
        "wall",
        re.compile(r"^\[?(\d{2}):(\d{2}):(\d{2})[.,:](\d+)\]?\s?(.*)$"),
        _time_only,
    ),
    (
        "relative",
        "uptime",
        re.compile(r"^\s*(\d+\.\d+)\s+(.*)$"),
        _relative,
    ),
    (
        "logcat-brief",
        "none",
        re.compile(r"^([VDIWEFA])/([^:(]{1,80})(?:\(\s*(\d+)\))?:\s?(.*)$"),
        _logcat_brief,
    ),
    (
        "dated",
        "wall",
        re.compile(r"(\d{4})[-/](\d{2})[-/](\d{2})[ T](\d{2}):(\d{2}):(\d{2})(?:[.,](\d{1,9}))?"),
        _anywhere,
    ),
]


def _detect(lines: list[str]) -> int | None:
    """Index into FORMATS of the format most of these lines have, or None."""
    sample = [ln for ln in lines if ln.strip()][:200]
    if not sample:
        return None
    best, best_hits = None, 0
    for i, (_name, _clock, rx, _parse) in enumerate(FORMATS):
        hits = sum(1 for ln in sample if (rx.search(ln) if i == len(FORMATS) - 1 else rx.match(ln)))
        if hits > best_hits:
            best, best_hits = i, hits
    if best is None or best_hits < max(1, len(sample) // 5):
        return None
    return best


def _level_from_text(text: str) -> str | None:
    m = _LEVEL_WORD.search(text[:160])
    return LEVEL_WORDS.get(m.group(1)) if m else None


def _is_binary(head: bytes) -> bool:
    if not head:
        return False
    if b"\x00" in head[:8192]:
        return True
    try:
        head[:8192].decode("utf-8")
        return False
    except UnicodeDecodeError as exc:
        # A multi-byte character cut at the end of the sample is fine.
        if exc.start >= len(head[:8192]) - 4:
            return False
    text_bytes = sum(1 for b in head[:8192] if b >= 32 or b in (9, 10, 13))
    return text_bytes < 0.9 * len(head[:8192])


def _iter_lines(path: Path) -> Iterator[tuple[str, int]]:
    """Every line, and how many bytes it takes in the file."""
    with path.open("rb") as fh:
        for n, raw in enumerate(fh):
            # The mark that Windows programs put in front of UTF-8 isn't part of the first line.
            text = raw if n else raw.removeprefix(codecs.BOM_UTF8)
            yield text.rstrip(b"\r\n").decode("utf-8", errors="replace"), len(raw)


# Codes that tell two problems apart ("HTTP 401" and "HTTP 503", "errno=110", "signal 11", a
# trouble code such as U0100, the id of a CAN frame): a signature keeps them. Every other
# number is a value and goes.
_CODE = re.compile(
    r"(?i:\b(?:https?(?:/\d(?:\.\d)?)?|status(?:[ _]?code)?|"
    r"(?:error|err|exit|result|return|response|reason|cause)(?:[ _]?code)?|"
    r"code|errno|ret|rc|signal|sig)\b[\"']?(?:\s*[=:(]\s*|\s+)"
    r"(-?(?:0x[0-9a-f]{1,8}|\d{1,5}))(?![\w-]|[.:]\d)"
    r"(?!\s*(?:(?:ms|us|s|sec|seconds|bytes|kb|mb|dbm|times)\b|%)))"
    r"|\b([PCBU][0-3][0-9A-F]{3}(?:-?[0-9A-F]{2})?)\b"
    r"|\b(?i:id)\s*[=:]?\s*(0x[0-7][0-9A-Fa-f]{2})\b"
    r"|\bv?can\d+\s+([0-9A-F]{3}|[0-9A-F]{8})(?=#|\s+\[)"
)
_SIG_SUBS: list[tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]]] = [
    (re.compile(r"0x[0-9a-fA-F]+"), "<hex>"),
    (
        re.compile(
            r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
        ),
        "<uuid>",
    ),
    (re.compile(r"\b[0-9a-fA-F]{12,}\b"), "<hex>"),
    (re.compile(r"'[^']*'"), "'…'"),
    # A quoted value goes, a JSON key ("status":) stays.
    (re.compile(r'"[^"]*"(\s*:)?'), lambda m: m.group(0) if m.group(1) else '"…"'),
    (re.compile(r"\d+"), "#"),
    (re.compile(r"\s+"), " "),
]


def signature(text: str) -> str:
    """The message with numbers, ids and quoted values taken out, to group repeats. Status,
    error and trouble codes stay: they say which problem it is."""
    text = text[:300]
    parts: list[str] = []
    pos = 0
    for m in _CODE.finditer(text):
        i = m.lastindex or 0
        parts += [_blank(text[pos : m.start(i)]), m.group(i)]
        pos = m.end(i)
    parts.append(_blank(text[pos:]))
    return "".join(parts).strip()[:200]


def _blank(text: str) -> str:
    for rx, sub in _SIG_SUBS:
        text = rx.sub(sub, text)
    return text


# ---- the parts of a line --------------------------------------------------------------

_LOGCAT_HEAD = re.compile(
    r"^(?:\d{4}-)?\d{2}-\d{2}\s+[\d:.,]+\s+\d+\s+\d+\s+([VDIWEFA])\s+(.*?)\s*:(?:\s|$)"
)
_BRIEF_HEAD = re.compile(r"^([VDIWEFA])/([^:(]{1,80})(?:\(\s*\d+\))?:\s?")
_SYSLOG_HEAD = re.compile(
    r"^[A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}\S*\s+\S+\s+([^:\[\s]+)(?:\[\d+\])?:\s?"
)
# A date and time, a time alone, seconds since boot, or a candump time.
_TIME_HEAD = re.compile(
    r"^(?:\[?(?:(?:\d{4}[-/])?\d{2}[-/]\d{2}[T ]\s*)?\d{2}:\d{2}:\d{2}\S*|"
    r"(?:<\d+>)?\[\s*\d+\.\d+\]|\(\d{9,11}\.\d+\))\s*"
)
_LEVEL_HEAD = re.compile(
    r"^(?:\[(?:VERBOSE|TRACE|DEBUG|INFO|NOTICE|WARN(?:ING)?|ERROR|ERR|SEVERE|FATAL|CRIT(?:ICAL)?)\]"
    r"|(?:VERBOSE|TRACE|DEBUG|INFO|NOTICE|WARN(?:ING)?|ERROR|ERR|SEVERE|FATAL|CRIT(?:ICAL)?)\b)"
    r":?\s*"
)


def split_line(text: str) -> tuple[str, str]:
    """(component, message) of a log line, without its time stamp, process ids and level.
    The component is empty when the format doesn't name one of its own."""
    m = _LOGCAT_HEAD.match(text) or _BRIEF_HEAD.match(text)
    if m:
        return m.group(2).strip(), text[m.end() :]
    m = _SYSLOG_HEAD.match(text)
    if m:
        return m.group(1), text[m.end() :]
    return "", _LEVEL_HEAD.sub("", _TIME_HEAD.sub("", text, count=1), count=1)


def kind_of_line(text: str) -> str:
    """What makes two log lines "the same message": the component and the signature."""
    component, message = split_line(text)
    return (f"{signature(component)}: " if component else "") + signature(message)


_FRAME = re.compile(r"^\s*(?:at [\w$.<>/]+\(|\.\.\. \d+ more|#\d+\s+pc\s+[0-9a-fA-F]+)")


def guess_level(text: str) -> str | None:
    """The level of a log line that is read as plain text (the index knows its own)."""
    m = _LOGCAT_HEAD.match(text) or _BRIEF_HEAD.match(text)
    if m:
        return "F" if m.group(1) == "A" else m.group(1)
    return _level_from_text(text)


def is_frame(text: str) -> bool:
    """A line inside a stack trace: it goes with the line that names the exception."""
    return _FRAME.match(split_line(text)[1]) is not None


# ---- time windows -------------------------------------------------------------------

_MIN_TS = "0000-01-01 00:00:00.000000"
_MAX_TS = "9999-12-31 23:59:59.999999"
_WIN_FULL = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:[.,](\d+))?)?$")
_WIN_MD = re.compile(r"^(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:[.,](\d+))?)?$")
_WIN_T = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2})(?:[.,](\d+))?)?$")
_OFFSET = {"f": 0, "md": 5, "t": 11}


class WindowError(ValueError):
    pass


@dataclass
class Window:
    """A time window from the agent: on the wall clock, or seconds on the uptime clock."""

    precision: str | None = None  # f | md | t (wall clock) or None
    start: str | None = None
    end: str | None = None
    up_start: float | None = None
    up_end: float | None = None

    @property
    def empty(self) -> bool:
        return self.precision is None and self.up_start is None and self.up_end is None


def _wall(text: str, bound: str) -> tuple[str, str]:
    """Normalise a start or end time the agent gave; returns (precision, padded value)."""
    t = text.strip()
    template = _MIN_TS if bound == "start" else _MAX_TS
    m = _WIN_FULL.match(t)
    if m:
        y, mo, d, h, mi, s, f = m.groups()
        given = f"{y}-{mo}-{d} {h}:{mi}" + (f":{s}" if s else "") + (f".{f[:6]}" if f else "")
        return "f", given + template[len(given) :]
    m = _WIN_MD.match(t)
    if m:
        mo, d, h, mi, s, f = m.groups()
        given = f"0000-{mo}-{d} {h}:{mi}" + (f":{s}" if s else "") + (f".{f[:6]}" if f else "")
        return "md", given + template[len(given) :]
    m = _WIN_T.match(t)
    if m:
        h, mi, s, f = m.groups()
        given = (
            f"0000-00-00 {int(h):02d}:{mi}" + (f":{s}" if s else "") + (f".{f[:6]}" if f else "")
        )
        return "t", given + template[len(given) :]
    raise WindowError(
        f"Can't read the time {text!r}. Use HH:MM[:SS], MM-DD HH:MM[:SS], "
        "YYYY-MM-DD HH:MM[:SS], or seconds since boot (e.g. 12.5) for kernel logs."
    )


def parse_window(start: str | None, end: str | None) -> Window:
    start = (start or "").strip() or None
    end = (end or "").strip() or None
    if not start and not end:
        return Window()
    numbers = [v for v in (start, end) if v is not None]
    if all(re.fullmatch(r"\d+(\.\d+)?", v) for v in numbers):
        return Window(up_start=float(start) if start else None, up_end=float(end) if end else None)
    s_prec, s_val = _wall(start, "start") if start else (None, None)
    e_prec, e_val = _wall(end, "end") if end else (None, None)
    if s_prec and e_prec and s_prec != e_prec:
        raise WindowError(
            "Give the start and the end in the same form (both with dates or both without)."
        )
    return Window(precision=s_prec or e_prec, start=s_val, end=e_val)


def window_sql(win: Window, params: dict[str, Any]) -> str:
    """A SQL condition for the window on table alias ``l``; fills ``params``."""
    if win.empty:
        return "1"
    if win.precision is None:
        parts = ["l.uptime IS NOT NULL"]
        if win.up_start is not None:
            parts.append("l.uptime >= :up_start")
            params["up_start"] = win.up_start
        if win.up_end is not None:
            parts.append("l.uptime <= :up_end")
            params["up_end"] = win.up_end
        return "(" + " AND ".join(parts) + ")"
    ors = []
    for kind in ("f", "md", "t"):
        off = max(_OFFSET[win.precision], _OFFSET[kind])
        col = "l.ts" if off == 0 else f"substr(l.ts, {off + 1})"
        conds = [f"l.ts_kind = '{kind}'"]
        if win.start is not None:
            key = f"ws_{kind}"
            params[key] = win.start[off:]
            conds.append(f"{col} >= :{key}")
        if win.end is not None:
            key = f"we_{kind}"
            params[key] = win.end[off:]
            conds.append(f"{col} <= :{key}")
        if (
            off == 11
            and win.start is not None
            and win.end is not None
            and win.start[off:] > win.end[off:]
        ):
            # A window over midnight, e.g. 23:50 to 00:10.
            conds = [conds[0], f"({conds[1]} OR {conds[2]})"]
        ors.append("(" + " AND ".join(conds) + ")")
    return "(" + " OR ".join(ors) + ")"


# ---- building -------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE files (
    id INTEGER PRIMARY KEY, path TEXT NOT NULL, size INTEGER NOT NULL, lines INTEGER NOT NULL,
    format TEXT, clock TEXT, kind TEXT NOT NULL, first_ts TEXT, last_ts TEXT,
    first_up REAL, last_up REAL, sessions INTEGER NOT NULL DEFAULT 1, levels TEXT
);
CREATE TABLE lines (
    id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL, line_no INTEGER NOT NULL,
    ts TEXT, ts_kind TEXT, uptime REAL, level TEXT, tag TEXT, pid INTEGER,
    boot INTEGER NOT NULL, cont INTEGER NOT NULL, text TEXT NOT NULL
);
"""
INDEXES = """
CREATE INDEX ix_lines_file ON lines (file_id, line_no);
CREATE INDEX ix_lines_ts ON lines (ts);
CREATE INDEX ix_lines_level ON lines (level);
"""
NO_INDEXES = """
DROP INDEX IF EXISTS ix_lines_file;
DROP INDEX IF EXISTS ix_lines_ts;
DROP INDEX IF EXISTS ix_lines_level;
"""

CHECK_STEPS = 200_000  # SQLite steps between two looks at the clock while it sorts
COPY_CHUNK = 64 * 1024 * 1024
CACHE_KB = 256 * 1024  # memory for the sorted parts while lines are added to them


@dataclass
class Progress:
    """How far a build is. ``done`` of ``total`` bytes are read; at the end SQLite sorts."""

    file: str
    number: int  # of the file, from 1
    count: int
    done: int
    total: int
    lines: int


# Called for every file and every BATCH lines. It may raise to stop the build.
ProgressFn = Callable[[Progress], None]


def fingerprint(inputs: Path, only: set[str] | None = None) -> str:
    """Changes when an input file is added, removed or changed. ``only``: as if there were no
    other files than these (paths as in the index, ``/inputs/...``)."""
    parts = []
    for path in sorted(_input_files(inputs)):
        if only is not None and _shown(inputs, path) not in only:
            continue
        st = path.stat()
        parts.append(f"{path.relative_to(inputs)}|{st.st_size}|{int(st.st_mtime)}")
    digest = hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]
    return f"v{INDEX_VERSION}:{digest}"


def _shown(inputs: Path, path: Path) -> str:
    """The path of an input file as the agent sees it."""
    return "/inputs/" + str(path.relative_to(inputs)).replace(os.sep, "/")


def _input_files(inputs: Path) -> list[Path]:
    out = []
    for path in inputs.rglob("*"):
        if path.parent == inputs and path.name in SKIP_NAMES:
            continue  # LUMINA's own files: the file list and the ticket text
        if path.is_file() and not path.is_symlink():
            out.append(path)
    return out


def build(inputs: Path, index_path: Path, progress: ProgressFn | None = None) -> None:
    """(Re)build the index of every file under ``inputs``, atomically."""
    with _new_index(index_path) as conn:
        conn.executescript(SCHEMA)
        files = sorted(_input_files(inputs), key=lambda p: str(p.relative_to(inputs)))
        tell, at = _add_files(conn, inputs, files, 1, progress)
        _sort(conn, lambda: tell(at))
        _sign(conn, inputs)


def grow(inputs: Path, index_path: Path, progress: ProgressFn | None = None) -> bool:
    """Read the files that were added since the index was built into it. False, and nothing is
    changed, when that isn't enough: there is no index, or a file that is in it changed."""
    known = _known_files(index_path)
    if known is None:
        return False
    paths, was = known
    if fingerprint(inputs, only=paths) != was:
        return False
    new = [p for p in _input_files(inputs) if _shown(inputs, p) not in paths]
    new.sort(key=lambda p: str(p.relative_to(inputs)))
    tell = progress or (lambda _: None)
    at = Progress("", 0, len(new), 0, sum(p.stat().st_size for p in new), 0)
    with _new_index(index_path, copy=lambda: tell(at)) as conn:
        conn.execute(f"PRAGMA cache_size = -{CACHE_KB}")
        first = conn.execute("SELECT coalesce(max(id), 0) + 1 FROM files").fetchone()[0]
        size = conn.execute("SELECT coalesce(sum(size), 0) FROM files").fetchone()[0]
        # Lines go one by one into the sorted parts. With many of them, sorting all lines once at
        # the end is quicker.
        many = at.total > size
        if many:
            conn.executescript(NO_INDEXES)
        tell, at = _add_files(conn, inputs, new, first, progress)
        if many:
            _sort(conn, lambda: tell(at))
        _sign(conn, inputs)
    return True


def _known_files(index_path: Path) -> tuple[set[str], str] | None:
    """The files in an index, and its fingerprint."""
    if not index_path.is_file():
        return None
    try:
        conn = sqlite3.connect(f"file:{index_path}?mode=ro", uri=True)
        try:
            row = conn.execute("SELECT value FROM meta WHERE key = 'fingerprint'").fetchone()
            paths = {r[0] for r in conn.execute("SELECT path FROM files")}
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return (paths, row[0]) if row else None


@contextmanager
def _new_index(
    index_path: Path, copy: Callable[[], None] | None = None
) -> Iterator[sqlite3.Connection]:
    """A new index that takes the place of the old one when all went well. ``copy``: it starts as
    a copy of the old one; called now and then on the way, and may raise."""
    index_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = index_path.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    conn: sqlite3.Connection | None = None
    try:
        if copy is not None:
            _copy(index_path, tmp, copy)
        conn = sqlite3.connect(tmp)
        conn.execute("PRAGMA journal_mode = OFF")
        conn.execute("PRAGMA synchronous = OFF")
        yield conn
        conn.commit()
    except BaseException:
        if conn is not None:
            conn.close()
        tmp.unlink(missing_ok=True)
        raise
    conn.close()
    os.replace(tmp, index_path)


def _copy(src: Path, dest: Path, tell: Callable[[], None]) -> None:
    """Copy a big file in pieces. The kernel does it, on XFS without writing the bytes again."""
    with src.open("rb") as a, dest.open("wb") as b:
        in_kernel = hasattr(os, "copy_file_range")
        while True:
            tell()
            if in_kernel:
                try:
                    if not os.copy_file_range(a.fileno(), b.fileno(), COPY_CHUNK):
                        return
                    continue
                except OSError as exc:
                    if exc.errno == errno.ENOSPC or os.fstat(b.fileno()).st_size:
                        raise
                    in_kernel = False  # not on this file system
            piece = a.read(COPY_CHUNK)
            if not piece:
                return
            b.write(piece)


def _add_files(
    conn: sqlite3.Connection,
    inputs: Path,
    files: list[Path],
    first_id: int,
    progress: ProgressFn | None,
) -> tuple[ProgressFn, Progress]:
    """Read every line of these files into the index. Returns whom to tell about the rest."""
    tell = progress or (lambda _: None)
    at = Progress("", 0, len(files), 0, sum(p.stat().st_size for p in files), 0)
    before = total_lines = 0
    for number, path in enumerate(files, start=1):
        rel = _shown(inputs, path)
        at.file, at.number, at.done, at.lines = rel, number, before, total_lines
        tell(at)

        def read(offset: int, lines: int, start: tuple[int, int] = (before, total_lines)) -> None:
            at.done, at.lines = start[0] + offset, start[1] + lines
            tell(at)

        total_lines += _index_file(conn, first_id + number - 1, path, rel, read)
        before += path.stat().st_size
    at.done, at.lines = at.total, total_lines
    tell(at)
    return tell, at


def _sign(conn: sqlite3.Connection, inputs: Path) -> None:
    """Write down what is in the index."""
    lines = conn.execute("SELECT coalesce(sum(lines), 0) FROM files").fetchone()[0]
    conn.executemany(
        "INSERT OR REPLACE INTO meta VALUES (?, ?)",
        [
            ("version", str(INDEX_VERSION)),
            ("fingerprint", fingerprint(inputs)),
            ("built_at", datetime.now(UTC).isoformat()),
            ("lines", str(lines)),
        ],
    )


_building: dict[str, threading.Lock] = {}
_guard = threading.Lock()


def ensure(
    inputs: Path,
    index_path: Path,
    progress: ProgressFn | None = None,
    waiting: Callable[[], None] = lambda: None,
) -> bool:
    """Build the index if there is none or the inputs changed; when files were only added, read
    just those. True when it had to be done now.
    When two callers need the same one at the same time, the second one waits, and ``waiting``,
    which may raise like ``progress``, is called while it does."""
    with _guard:
        lock = _building.setdefault(str(index_path), threading.Lock())
    while not lock.acquire(timeout=0.5):
        waiting()
    try:
        if is_current(inputs, index_path):
            return False
        if not grow(inputs, index_path, progress):
            build(inputs, index_path, progress)
        return True
    finally:
        lock.release()


def _sort(conn: sqlite3.Connection, tell: Callable[[], None]) -> None:
    """SQLite's own indexes. For big logs this takes minutes, and ``tell`` may still stop it."""
    stopped: list[Exception] = []

    def look() -> int:
        try:
            tell()
        except Exception as exc:
            stopped.append(exc)
        return len(stopped)

    conn.set_progress_handler(look, CHECK_STEPS)
    try:
        conn.executescript(INDEXES)
    except sqlite3.OperationalError:
        if stopped:
            raise stopped[0] from None
        raise
    finally:
        conn.set_progress_handler(None, 0)


def _index_file(
    conn: sqlite3.Connection,
    file_id: int,
    path: Path,
    rel: str,
    read: Callable[[int, int], None] = lambda offset, lines: None,
) -> int:
    """One file. ``read`` hears after every batch how many bytes and lines are done."""
    size = path.stat().st_size
    with path.open("rb") as fh:
        head = fh.read(65536)
    if head.startswith(b"DLT\x01") or _is_binary(head):
        kind = "dlt-binary" if head.startswith(b"DLT\x01") else "binary"
        conn.execute(
            "INSERT INTO files (id, path, size, lines, kind) VALUES (?, ?, ?, 0, ?)",
            (file_id, rel, size, kind),
        )
        return 0
    first = head.decode("utf-8-sig", errors="replace").splitlines()[:300]
    fmt = _detect(first)
    name, clock = (FORMATS[fmt][0], FORMATS[fmt][1]) if fmt is not None else (None, None)
    rx = FORMATS[fmt][2] if fmt is not None else None
    parse = FORMATS[fmt][3] if fmt is not None else None
    anywhere = fmt == len(FORMATS) - 1

    rows: list[tuple[Any, ...]] = []
    levels: Counter[str] = Counter()
    boot = 1
    last_ts: str | None = None
    last_kind: str | None = None
    last_up: float | None = None
    first_ts = first_up = None
    max_up = None
    n = 0
    offset = 0
    for n, (line, length) in enumerate(_iter_lines(path), start=1):
        offset += length
        if len(rows) >= BATCH:
            _flush(conn, rows)
            read(offset, n)
        text = line[:MAX_TEXT]
        p = None
        if rx is not None and parse is not None:
            m = rx.search(text) if anywhere else rx.match(text)
            if m:
                p = parse(m)
        if p is None:
            # A line without its own time stamp (a stack frame, a wrapped line): it
            # belongs to the line before it.
            level = _level_from_text(text) if name is None else None
            rows.append((file_id, n, last_ts, last_kind, last_up, level, None, None, boot, 1, text))
            if level:
                levels[level] += 1
            continue
        level = p.level or _level_from_text(p.message)
        new_boot = False
        if p.uptime is not None:
            new_boot = last_up is not None and p.uptime + 1.0 < last_up
            last_up = p.uptime
            first_up = p.uptime if first_up is None else first_up
            max_up = p.uptime if max_up is None else max(max_up, p.uptime)
        if p.ts is not None:
            if last_ts is not None and p.ts_kind == last_kind and _earlier(p.ts, last_ts):
                new_boot = True
            last_ts, last_kind = p.ts, p.ts_kind
            first_ts = first_ts or p.ts
        if "Booting Linux" in p.message and n > 1:
            new_boot = True
        if new_boot:
            boot += 1
        if level:
            levels[level] += 1
        rows.append((file_id, n, last_ts, last_kind, p.uptime, level, p.tag, p.pid, boot, 0, text))
    _flush(conn, rows)
    conn.execute(
        "INSERT INTO files (id, path, size, lines, format, clock, kind, first_ts, last_ts, "
        "first_up, last_up, sessions, levels) VALUES (?, ?, ?, ?, ?, ?, 'text', ?, ?, ?, ?, ?, ?)",
        (
            file_id,
            rel,
            size,
            n,
            name,
            clock,
            first_ts,
            last_ts,
            first_up,
            max_up,
            boot,
            json.dumps(dict(levels)),
        ),
    )
    return n


def _earlier(ts: str, previous: str) -> bool:
    """True when ``ts`` is more than five minutes before ``previous`` (a reboot or a reset)."""
    try:
        a = datetime.strptime(ts[11:19], "%H:%M:%S")
        b = datetime.strptime(previous[11:19], "%H:%M:%S")
    except ValueError:
        return False
    if ts[:10] != previous[:10]:
        return ts[:10] < previous[:10]
    return (b - a).total_seconds() > 300


def _flush(conn: sqlite3.Connection, rows: list[tuple[Any, ...]]) -> None:
    if rows:
        conn.executemany(
            "INSERT INTO lines (file_id, line_no, ts, ts_kind, uptime, level, tag, pid, boot, "
            "cont, text) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        rows.clear()


# ---- querying -------------------------------------------------------------------------

BINARY_TEXT = {"dlt-binary": "a DLT trace in binary form", "binary": "a binary file"}


class LogQueryError(ValueError):
    pass


@dataclass
class Line:
    path: str
    line_no: int
    ts: str | None
    ts_kind: str | None
    uptime: float | None
    level: str | None
    text: str

    def when(self) -> str:
        return display_ts(self.ts, self.ts_kind, self.uptime)

    def body(self) -> str:
        """The line's text; one whose time is in Unix seconds also gets it readable."""
        return f"{self.when()} {self.text}" if _EPOCH.match(self.text) else self.text


_EPOCH = re.compile(r"^\(\d{9,11}\.\d+\)")


def clock_of(line: Line) -> str:
    """The clock a line's time is on: "date", "time" (a time of day without a date), "boot"
    (seconds since boot) or "" (no time). Only times on the same clock can be compared."""
    if line.ts is not None:
        return "time" if line.ts_kind == "t" else "date"
    return "boot" if line.uptime is not None else ""


class Spans:
    """The first and the last line in time, for each clock the lines use."""

    def __init__(self, lines: Iterable[Line] = ()) -> None:
        self._ends: dict[str, tuple[Line, Line]] = {}
        for ln in lines:
            self.add(ln)

    def add(self, line: Line) -> None:
        if not (clock := clock_of(line)):
            return
        first, last = self._ends.get(clock, (line, line))
        # Seconds since boot start again with every boot, so there the order of the file counts.
        if clock != "boot" and _before(line, first):
            first = line
        if clock == "boot" or not _before(line, last):
            last = line
        self._ends[clock] = (first, last)

    def all(self) -> list[tuple[Line, Line]]:
        return [self._ends[c] for c in ("date", "time", "boot") if c in self._ends]


def _before(a: Line, b: Line) -> bool:
    """Is ``a`` earlier than ``b``? Logs with and without a year are compared from the month
    on, as :meth:`LogIndex.slice` merges them."""
    cut = 0 if a.ts_kind == b.ts_kind else _OFFSET["md"]
    return (a.ts or "")[cut:] < (b.ts or "")[cut:]


def display_ts(ts: str | None, kind: str | None, uptime: float | None = None) -> str:
    if ts is None:
        return f"{uptime:.3f}s" if uptime is not None else "-"
    if kind == "t":
        return ts[11:23]
    if kind == "md":
        return ts[5:23]
    return ts[:23]


@dataclass
class FileInfo:
    id: int
    path: str
    size: int
    lines: int
    format: str | None
    clock: str | None
    kind: str
    first_ts: str | None
    last_ts: str | None
    first_up: float | None
    last_up: float | None
    sessions: int
    levels: dict[str, int] = field(default_factory=dict)


def _regexp(pattern: str, text: str | None, _cache: dict[str, re.Pattern[str]] = {}) -> bool:  # noqa: B006
    if text is None:
        return False
    rx = _cache.get(pattern)
    if rx is None:
        rx = re.compile(pattern)
        if len(_cache) > 64:
            _cache.clear()
        _cache[pattern] = rx
    return rx.search(text) is not None


_REPEATS = (_constants.MAX_REPEAT, _constants.MIN_REPEAT, _constants.POSSESSIVE_REPEAT)


def literal_hint(pattern: str) -> str | None:
    """The longest plain piece of a regex that every match must contain, lower-cased.

    Used to let SQLite skip most lines fast before Python checks the regex. So it must never be a
    piece that a match can be without: then lines that match would not be found. That is why
    Python's own parser takes the pattern apart. Only ASCII: SQLite makes only A to Z small.
    """
    try:
        parsed = _parser.parse(pattern)
    except (re.error, RecursionError, OverflowError):
        return None
    runs = [""]
    _literals(parsed, runs)
    best = max(runs, key=len)
    return best.lower() if len(best) >= 3 else None


def _literals(parsed: Any, runs: list[str]) -> None:
    """Add the characters that stand in a row in every match: the last run goes on, and anything
    else than a plain character begins a new one."""
    for op, arg in parsed:
        if op is _constants.LITERAL and arg < 128:
            runs[-1] += chr(arg)
        elif op is _constants.SUBPATTERN:
            _literals(arg[3], runs)
        elif op in _REPEATS and arg[0] > 0:  # at least once, and then perhaps again
            runs.append("")
            _literals(arg[2], runs)
            runs.append("")
        elif op is not _constants.AT:  # a place such as \b takes no room
            runs.append("")


class LogIndex:
    """Read-only queries on a built index. One connection per thread."""

    def __init__(self, path: Path) -> None:
        if not path.is_file():
            raise LogQueryError("The log index is not built yet.")
        self.path = path
        self._local = threading.local()

    @property
    def conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, check_same_thread=False)
            conn.create_function("REGEXP", 2, _regexp, deterministic=True)
            self._local.conn = conn
        return conn

    def files(self) -> list[FileInfo]:
        rows = self.conn.execute(
            "SELECT id, path, size, lines, format, clock, kind, first_ts, last_ts, first_up, "
            "last_up, sessions, levels FROM files ORDER BY path"
        ).fetchall()
        return [
            FileInfo(*r[:12], levels=json.loads(r[12]) if r[12] else {})  # type: ignore[misc]
            for r in rows
        ]

    def file_ids(self, files: str | list[str] | None) -> list[int] | None:
        """Ids of the files matching names, paths or glob patterns; None = all files."""
        if not files:
            return None
        wanted = [files] if isinstance(files, str) else list(files)
        known = self.files()
        ids: list[int] = []
        for w in wanted:
            w = w.strip()
            norm = w if w.startswith("/") else None
            hits = [
                f.id
                for f in known
                if f.path == norm
                or f.path.endswith("/" + w)
                or fnmatch.fnmatch(f.path, w if w.startswith("/") else "*" + w.lstrip("*"))
            ]
            if not hits:
                names = ", ".join(f.path for f in known[:30])
                raise LogQueryError(f"No input file matches {w!r}. Files: {names}")
            ids.extend(hits)
        return sorted(set(ids))

    def left_out(
        self,
        files: str | list[str] | None,
        start: str | None,
        end: str | None,
        *,
        min_level: str | None = None,
        empty: bool = False,
    ) -> list[str]:
        """The files a call can't look at, each with why: another clock than the window, no
        levels, or not a text file. ``empty``: the call found nothing, so every binary file
        counts, not only those the call named."""
        ids = self.file_ids(files)
        win = parse_window(start, end)
        out = []
        for f in self.files():
            if ids is not None and f.id not in ids:
                continue
            if f.kind != "text":
                if ids is not None or empty:
                    out.append(f"{f.path} ({BINARY_TEXT.get(f.kind, 'binary')}, not indexed)")
            elif not f.lines:
                continue
            elif win.precision is not None and f.first_ts is None:
                out.append(
                    f"{f.path} (its clock is seconds since boot, {f.first_up:.1f} to "
                    f"{f.last_up:.1f}: give start and end in seconds for it)"
                    if f.first_up is not None and f.last_up is not None
                    else f"{f.path} (no time stamps: call without start and end)"
                )
            elif win.precision is None and not win.empty and f.first_up is None:
                if ids is None:
                    continue  # a window in seconds is meant for the kernel logs alone
                out.append(
                    f"{f.path} (its clock is the time of day: give start and end as HH:MM:SS)"
                    if f.first_ts is not None
                    else f"{f.path} (no time stamps: call without start and end)"
                )
            elif min_level and not f.levels:
                out.append(f"{f.path} (its lines have no level: use log_search without min_level)")
        return out

    def _where(
        self,
        params: dict[str, Any],
        files: str | list[str] | None,
        start: str | None,
        end: str | None,
        min_level: str | None,
    ) -> list[str]:
        where: list[str] = []
        ids = self.file_ids(files)
        if ids is not None:
            where.append(f"l.file_id IN ({','.join(str(i) for i in ids)})")
        try:
            win = parse_window(start, end)
        except WindowError as exc:
            raise LogQueryError(str(exc)) from exc
        if not win.empty:
            where.append(window_sql(win, params))
        if min_level:
            lvl = min_level.strip().upper()[:1]
            if lvl not in LEVEL_ORDER:
                raise LogQueryError("min_level is one of V, D, I, W, E, F.")
            allowed = [k for k, v in LEVEL_ORDER.items() if v >= LEVEL_ORDER[lvl]]
            where.append("l.level IN (" + ",".join(f"'{x}'" for x in allowed) + ")")
        return where

    def _rows_to_lines(self, rows: list[tuple[Any, ...]]) -> list[Line]:
        paths = {f.id: f.path for f in self.files()}
        return [Line(paths[r[0]], r[1], r[2], r[3], r[4], r[5], r[6]) for r in rows]

    def search(
        self,
        pattern: str,
        *,
        files: str | list[str] | None = None,
        start: str | None = None,
        end: str | None = None,
        min_level: str | None = None,
        ignore_case: bool = True,
        limit: int = 100_000,
    ) -> list[Line]:
        """Lines matching a regular expression, in file and line order."""
        try:
            re.compile(pattern)
        except (re.error, OverflowError, RecursionError) as exc:
            raise LogQueryError(f"The pattern is not a valid regular expression: {exc}") from exc
        params: dict[str, Any] = {}
        where = self._where(params, files, start, end, min_level)
        hint = literal_hint(pattern)
        if hint:
            where.append("instr(lower(l.text), :hint) > 0")
            params["hint"] = hint
        where.append("l.text REGEXP :rx")
        params["rx"] = ("(?i)" if ignore_case else "") + pattern
        params["limit"] = limit
        rows = self.conn.execute(
            "SELECT l.file_id, l.line_no, l.ts, l.ts_kind, l.uptime, l.level, l.text FROM lines l "
            f"WHERE {' AND '.join(where)} ORDER BY l.file_id, l.line_no LIMIT :limit",
            params,
        ).fetchall()
        return self._rows_to_lines(rows)

    def around(self, line: Line, before: int, after: int) -> list[Line]:
        fid = next(f.id for f in self.files() if f.path == line.path)
        rows = self.conn.execute(
            "SELECT l.file_id, l.line_no, l.ts, l.ts_kind, l.uptime, l.level, l.text FROM lines l "
            "WHERE l.file_id = ? AND l.line_no BETWEEN ? AND ? ORDER BY l.line_no",
            (fid, line.line_no - before, line.line_no + after),
        ).fetchall()
        return self._rows_to_lines(rows)

    def slice(
        self,
        *,
        files: str | list[str] | None = None,
        start: str | None = None,
        end: str | None = None,
        min_level: str | None = None,
        limit: int = 100_000,
    ) -> list[Line]:
        """Lines of several files merged by time (lines without a time keep their place)."""
        params: dict[str, Any] = {"limit": limit}
        where = self._where(params, files, start, end, min_level) or ["1"]
        # Order on what every file knows: with a month-day window (or none), a full date
        # compares from the month on, like logcat; time-only logs compare by time.
        try:
            prec = parse_window(start, end).precision or "md"
        except WindowError as exc:
            raise LogQueryError(str(exc)) from exc
        cases = " ".join(
            f"WHEN '{k}' THEN substr(l.ts, {max(_OFFSET[prec], _OFFSET[k]) + 1})"
            for k in ("f", "md", "t")
        )
        order = f"CASE l.ts_kind {cases} END"
        if start and re.fullmatch(r"\d+(\.\d+)?", start.strip()):
            order = "l.uptime"
        rows = self.conn.execute(
            "SELECT l.file_id, l.line_no, l.ts, l.ts_kind, l.uptime, l.level, l.text FROM lines l "
            f"WHERE {' AND '.join(where)} ORDER BY {order}, l.file_id, l.line_no LIMIT :limit",
            params,
        ).fetchall()
        return self._rows_to_lines(rows)

    def lines(self, file: str, first: int, last: int) -> list[Line]:
        ids = self.file_ids(file)
        if not ids or len(ids) != 1:
            raise LogQueryError(f"{file!r} matches {len(ids or [])} files; give one file.")
        rows = self.conn.execute(
            "SELECT l.file_id, l.line_no, l.ts, l.ts_kind, l.uptime, l.level, l.text FROM lines l "
            "WHERE l.file_id = ? AND l.line_no BETWEEN ? AND ? ORDER BY l.line_no",
            (ids[0], first, last),
        ).fetchall()
        return self._rows_to_lines(rows)

    def picked(self, pick: Callable[[str], list[int]]) -> Iterator[tuple[Line, list[int]]]:
        """One pass over every line: those ``pick`` returns something for, with it."""
        paths = {f.id: f.path for f in self.files()}
        rows = self.conn.execute(
            "SELECT file_id, line_no, ts, ts_kind, uptime, level, text FROM lines ORDER BY id"
        )
        for r in rows:
            if got := pick(r[6]):
                yield Line(paths[r[0]], r[1], r[2], r[3], r[4], r[5], r[6]), got

    def leveled(
        self,
        *,
        files: str | list[str] | None = None,
        start: str | None = None,
        end: str | None = None,
        min_level: str = "W",
    ) -> Iterator[Line]:
        params: dict[str, Any] = {}
        where = self._where(params, files, start, end, min_level)
        where.append("l.cont = 0")
        cur = self.conn.execute(
            "SELECT l.file_id, l.line_no, l.ts, l.ts_kind, l.uptime, l.level, l.text FROM lines l "
            f"WHERE {' AND '.join(where)} ORDER BY l.file_id, l.line_no",
            params,
        )
        paths = {f.id: f.path for f in self.files()}
        for r in cur:
            yield Line(paths[r[0]], r[1], r[2], r[3], r[4], r[5], r[6])

    def candidates(self, files: str | list[str] | None, needles: list[str]) -> Iterator[Line]:
        """Every line with one of these (ASCII, small letters), in the order of the files."""
        params: dict[str, Any] = {}
        where = self._where(params, files, None, None, None)
        ors = []
        for i, needle in enumerate(needles):
            params[f"n{i}"] = needle
            ors.append(f"instr(lower(l.text), :n{i}) > 0")
        where.append("(" + " OR ".join(ors) + ")")
        paths = {f.id: f.path for f in self.files()}
        # The lines of a file are written one after the other, so this is their order, without a
        # sort: a log can have millions of lines with "error:".
        for r in self.conn.execute(
            "SELECT l.file_id, l.line_no, l.ts, l.ts_kind, l.uptime, l.level, l.text FROM lines l "
            f"WHERE {' AND '.join(where)} ORDER BY l.id",
            params,
        ):
            yield Line(paths[r[0]], r[1], r[2], r[3], r[4], r[5], r[6])

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None


def paths(index_path: Path) -> set[str]:
    """The files that are in the index, as the agent sees them (``/inputs/...``)."""
    known = _known_files(index_path)
    return known[0] if known else set()


def is_current(inputs: Path, index_path: Path) -> bool:
    known = _known_files(index_path)
    return known is not None and known[1] == fingerprint(inputs)
