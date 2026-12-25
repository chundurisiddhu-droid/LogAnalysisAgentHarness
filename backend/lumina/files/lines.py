"""Lines of a text file by their number, without reading the whole file: for the log view.

A log can have gigabytes. The first time a file is asked for, it is read once and the line breaks
of every block of 1 MB are counted (about a second per GB). After that any line is found by reading
one block. This doesn't need the log index, so it also works for the ticket text, while the index is
being built, and when it is gone.

A line ends at ``\\n``, as in the log index (``harness/logindex.py``), so both give a line the same
number. A ``\\r`` alone ends nothing: logs saved on Windows often have ``\\r\\r\\n``.
"""

from bisect import bisect_left
from collections import deque
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from lumina.harness.logindex import MAX_TEXT, _is_binary

BLOCK = 1024 * 1024
BEFORE, AFTER = 1000, 2000  # found lines given on either side of where the reader is
MAX_FOUND = 100_000  # counted; a word in every line of a big log says nothing


@dataclass
class TextLine:
    text: str
    cut: bool  # longer than what is shown


@dataclass
class Found:
    lines: list[int]
    skipped: int  # found before the first of these
    total: int
    more: bool  # not counted to the end


def is_text(path: Path) -> bool:
    with path.open("rb") as fh:
        head = fh.read(8192)
    return not head.startswith(b"DLT\x01") and not _is_binary(head)


@lru_cache(maxsize=256)
def _count(path: str, size: int, changed: int) -> tuple[list[int], int]:
    """The line breaks before each block, and the number of lines. ``size`` and ``changed`` are
    there so that a file that changed is counted again."""
    before: list[int] = []
    breaks = 0
    last = b"\n"
    with open(path, "rb") as fh:
        while block := fh.read(BLOCK):
            before.append(breaks)
            breaks += block.count(b"\n")
            last = block[-1:]
    return before, breaks + (last != b"\n")


def _table(path: Path) -> tuple[list[int], int]:
    st = path.stat()
    return _count(str(path), st.st_size, st.st_mtime_ns)


def count(path: Path) -> int:
    return _table(path)[1]


def read(path: Path, first: int, number: int) -> list[TextLine]:
    """``number`` lines from line ``first`` (1 is the first), fewer at the end of the file."""
    before, total = _table(path)
    if first < 1 or first > total:
        return []
    with path.open("rb") as fh:
        if first > 1:
            # The line begins after this many line breaks: find the block with the last of them.
            i = bisect_left(before, first - 1) - 1
            fh.seek(i * BLOCK)
            block = fh.read(BLOCK)
            at = -1
            for _ in range(first - 1 - before[i]):
                at = block.index(b"\n", at + 1)
            fh.seek(i * BLOCK + at + 1)
        out = []
        for _ in range(min(number, total - first + 1)):
            # A character has at most 4 bytes, so this is enough for what is shown.
            raw = part = fh.readline(4 * MAX_TEXT + 2)
            while part and not part.endswith(b"\n"):
                part = fh.readline(BLOCK)
            text = raw.rstrip(b"\r\n").decode("utf-8", errors="replace")
            out.append(TextLine(text[:MAX_TEXT], len(text) > MAX_TEXT))
    return out


def find(path: Path, text: str, near: int = 1) -> Found:
    """The lines that contain ``text``, around line ``near``. Capital and small letters of A to Z
    are the same."""
    wanted = text.encode("utf-8").lower()
    if not wanted or b"\n" in wanted:
        return Found([], 0, 0, False)
    earlier: deque[int] = deque(maxlen=BEFORE)
    later: list[int] = []
    total = passed = last = 0  # passed: found before ``near``
    breaks = 0  # before ``data``
    keep = b""  # the end of the block before: the text may begin there
    with path.open("rb") as fh:
        while block := fh.read(BLOCK):
            data = keep + block.lower()
            line, seen, at = breaks + 1, 0, data.find(wanted)
            while at >= 0:
                line += data.count(b"\n", seen, at)
                seen = at
                if line != last:
                    last = line
                    total += 1
                    if line < near:
                        passed += 1
                        earlier.append(line)
                    elif len(later) < AFTER:
                        later.append(line)
                    if total >= MAX_FOUND and len(later) == AFTER:
                        return Found([*earlier, *later], passed - len(earlier), total, True)
                end = data.find(b"\n", at)
                at = data.find(wanted, end) if end >= 0 else -1
            keep = data[len(data) - len(wanted) + 1 :] if len(wanted) > 1 else b""
            breaks += data.count(b"\n") - keep.count(b"\n")
    return Found([*earlier, *later], passed - len(earlier), total, False)
