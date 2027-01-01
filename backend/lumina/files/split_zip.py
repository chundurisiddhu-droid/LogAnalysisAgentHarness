"""A big zip that somebody cut into parts, for example of 20 MB, to get it through a size limit.

There are two kinds, and the names don't say which one it is:

- **Split by the zip program** (the zip format calls it *spanned*): ``logs.z01``, ``logs.z02``,
  ``logs.zip``, or ``logs.001``, ``logs.002``, ``logs.zip``. The last part is the ``.zip``. It has
  the file list, which says for each file in which part it begins, and how many parts there are.
- **Just cut:** ``logs.zip.001``, ``logs.zip.002``. The parts in a row are the zip, byte by byte.
  ``logs.7z.001`` and ``logs.tar.gz.001`` are made the same way.

:func:`groups` finds by their names the files that belong together. :func:`join` looks into them,
puts them in order and writes one ordinary file, that everything else in LUMINA reads like any other
archive. Only the file list at the end is written anew; nothing is unpacked.
"""

import re
import struct
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

from lumina.files.detect import SPLIT_ZIP_STARTS, archive_kind_from_name

CHUNK = 1024 * 1024
# The file list of a zip is read into memory. 100,000 files need about 10 MB.
MAX_LIST = 256 * 1024 * 1024

ALL_NEEDED = "A split zip can only be unpacked when all its parts are there."

_NUMBERED = re.compile(r"(?P<stem>.+)\.(?:z(?P<z>\d{2,4})|(?P<n>\d{3,4}))", re.IGNORECASE)

_END = struct.Struct("<4s4H2LH")  # end of central directory
_END64 = struct.Struct("<4sQ2H2L4Q")
_LOCATOR = struct.Struct("<4sLQL")
_ENTRY = struct.Struct("<4s4B4HL2L5H2L")  # one file in the central directory
_END_SIG, _END64_SIG, _LOCATOR_SIG = b"PK\x05\x06", b"PK\x06\x06", b"PK\x06\x07"
_ENTRY_SIG = b"PK\x01\x02"
_MAX16, _MAX32 = 0xFFFF, 0xFFFFFFFF


class SplitError(Exception):
    """The parts can't be put together. The text says why, for people."""


class PartMissing(SplitError):
    """Names the part. What to do about it depends on where the parts come from."""


class NotSplit(SplitError):
    """The .zip is complete: the numbered files next to it are something else, such as old logs."""


# --- Which files belong together ----------------------------------------------------------------


@dataclass
class Group:
    """Files that are one archive, by their names. The numbers are places in the list of names."""

    name: str  # what it is called once it is whole: logs.zip
    parts: list[int]  # in order, the .zip at the end
    zip: int | None  # the .zip, when it is there

    @property
    def lead(self) -> int:
        """The one that stands for all of them."""
        return self.parts[0] if self.zip is None else self.zip


def number_of(name: str) -> int | None:
    """Which part it is: 2 for ``logs.z02`` and ``logs.002``. None: no number."""
    m = _NUMBERED.fullmatch(name)
    return int(m["z"] or m["n"]) if m else None


def groups(names: Sequence[str]) -> list[Group]:
    """The split archives among these files. Of two files with the same name the later one counts.

    ``trace.001`` is a part only when there is a ``trace.zip`` or the name says what it is a part of
    (``trace.zip.001``): old logs are numbered like this too."""
    at = {name.lower(): i for i, name in enumerate(names)}
    found: dict[tuple[str, bool], dict[int, int]] = {}
    whole: dict[tuple[str, bool], str] = {}
    for lower, i in at.items():
        m = _NUMBERED.fullmatch(names[i])
        if not m:
            continue
        stem, z = m["stem"], m["z"] is not None
        kind = archive_kind_from_name(stem)
        name = stem if kind else f"{stem}.zip"
        if kind == "rar" or not (z or kind or name.lower() in at):
            continue
        key = (name.lower(), z)
        whole.setdefault(key, name)
        found.setdefault(key, {})[int(m["z"] or m["n"])] = at[lower]
    out, taken = [], set()
    for (lower, z), parts in sorted(found.items(), key=lambda f: not f[0][1]):
        last = at.get(lower) if archive_kind_from_name(lower) == "zip" else None
        if last in taken:
            continue  # both logs.z01 and logs.001: the .zip belongs to the first
        if last is not None:
            taken.add(last)
        name = names[last] if last is not None else whole[(lower, z)]
        ordered = [parts[n] for n in sorted(parts)] + ([last] if last is not None else [])
        out.append(Group(name, ordered, last))
    return sorted(out, key=lambda g: g.parts[0])


def in_order(names: Sequence[str]) -> list[str]:
    """The names of the parts of one split archive in the order to send them."""
    return [names[i] for g in groups(names) for i in g.parts]


# --- Reading the parts as if they were one file ---------------------------------------------------


@dataclass(frozen=True)
class Piece:
    """One part: a file, or ``size`` bytes of a file from ``start`` on."""

    name: str
    path: Path
    size: int
    start: int = 0


@dataclass
class _Row:
    """Pieces in a row, read like one file."""

    pieces: list[Piece]
    starts: list[int] = field(init=False)
    size: int = field(init=False)

    def __post_init__(self) -> None:
        self.starts, self.size = [], 0
        for p in self.pieces:
            self.starts.append(self.size)
            self.size += p.size

    def read(self, offset: int, n: int) -> bytes:
        out = b""
        for piece, start in zip(self.pieces, self.starts, strict=True):
            inside = offset + len(out) - start
            if len(out) < n and 0 <= inside < piece.size:
                with open(piece.path, "rb") as f:
                    f.seek(piece.start + inside)
                    out += f.read(min(n - len(out), piece.size - inside))
        return out

    def copy(self, end: int, out: IO[bytes], done: Callable[[Piece], None] | None) -> None:
        """Everything before ``end``. ``done`` hears of each piece that isn't needed any more."""
        for piece, start in zip(self.pieces, self.starts, strict=True):
            left = min(piece.size, end - start)
            if left > 0:
                with open(piece.path, "rb") as f:
                    f.seek(piece.start)
                    while left and (chunk := f.read(min(CHUNK, left))):
                        out.write(chunk)
                        left -= len(chunk)
                if left:
                    raise SplitError(f"{piece.name} is shorter than it should be.")
            if done:
                done(piece)


@dataclass
class _End:
    """What the end of a zip says about the rest of it."""

    at: int  # where the end begins, which is where the file list should stop
    disk: int  # how many parts come before this one
    list_disk: int  # the part in which the file list begins
    count: int
    list_size: int
    list_at: int  # in that part
    comment: bytes
    far: tuple[int, int] | None = None  # (part, offset) of the longer end, for big zips


def _find_end(row: _Row) -> _End | None:
    """The end of the zip. None: it isn't in these pieces. Nothing may come after it but padding:
    a zip inside the zip has an end too, and a part can stop shortly after that one."""
    base = max(0, row.size - _END.size - _MAX16 - _LOCATOR.size)
    tail = row.read(base, row.size - base)
    at = tail.rfind(_END_SIG)
    while at >= 0:
        if at + _END.size <= len(tail):
            _, disk, list_disk, _, count, size, offset, n = _END.unpack_from(tail, at)
            after = at + _END.size + n
            if after <= len(tail) and not tail[after:].strip(b"\0\r\n"):
                break
        at = tail.rfind(_END_SIG, 0, at)
    if at < 0:
        return None
    comment = tail[at + _END.size : at + _END.size + n]
    end = _End(base + at, disk, list_disk, count, size, offset, comment)
    if at >= _LOCATOR.size:
        sig, far_disk, far_at, disks = _LOCATOR.unpack_from(tail, at - _LOCATOR.size)
        if sig == _LOCATOR_SIG:
            end.far = (far_disk, far_at)
            if disk == _MAX16:
                end.disk = disks - 1
    return end


def _long_end(row: _Row, end: _End) -> None:
    """Big zips have a longer end before the short one, for the numbers that don't fit there."""
    if end.far is None:
        return
    disk, offset = end.far
    at = (row.starts[disk] if disk < len(row.starts) else 0) + offset
    data = row.read(at, _END64.size)
    if len(data) < _END64.size or data[:4] != _END64_SIG:
        raise SplitError("The end of the zip is damaged.")
    _, _, _, _, end.disk, end.list_disk, _, end.count, end.list_size, end.list_at = _END64.unpack(
        data
    )
    end.at = at


# --- Putting them together ------------------------------------------------------------------


def _missing(names: Sequence[str], numbers: Sequence[int]) -> PartMissing:
    """Names the parts that aren't there like those that are: ``a.z03 and a.z05``."""
    like = re.fullmatch(r"(.*?)(\d+)", names[0]) if names else None
    shown = [f"{like[1]}{n:0{len(like[2])}d}" if like else f"part {n}" for n in numbers[:5]]
    if len(numbers) > 5:
        shown.append(f"{len(numbers) - 5} more")
    text = " and ".join([", ".join(shown[:-1]), shown[-1]] if len(shown) > 1 else shown)
    return PartMissing(f"{text} {'is' if len(numbers) == 1 else 'are'} missing.")


def needed[T](items: Sequence[T], before: int | None, name: Callable[[T], str]) -> list[T]:
    """The numbered parts in order. ``before``: how many there have to be, as the .zip says. Raises
    when one is missing, which the numbers alone can show too."""
    there = {n: p for p in items if (n := number_of(name(p))) is not None}
    first = 0 if 0 in there else 1  # some programs count from .000
    wanted = range(first, first + before if before else max(there, default=0) + 1)
    gaps = [n for n in wanted if n not in there]
    if gaps:
        raise _missing([name(p) for p in there.values()], gaps)
    return [there[n] for n in wanted]


def parts_before(last: Piece) -> int | None:
    """How many parts come before this .zip, as it says itself: 0 when it was only cut, or is
    complete (then :class:`NotSplit` is raised). None: it is not the last part."""
    row = _Row([last])
    end = _find_end(row)
    if end is None:
        return None
    if end.disk == 0 and _complete(row, end):
        raise NotSplit(
            f"{last.name} is complete without the other files. They are something else: "
            "use them on their own."
        )
    return end.disk


def _complete(row: _Row, end: _End) -> bool:
    """Is the file list where the end of the zip says? Something in front of the zip is fine."""
    places = [(end.at, end.list_size, end.list_at)]
    if end.far is not None:
        # The longer end is right before the locator, or where the locator says.
        places = []
        for at in (end.at - _LOCATOR.size - _END64.size, end.far[1]):
            data = row.read(at, _END64.size) if at >= 0 else b""
            if data[:4] == _END64_SIG:
                *_, size, offset = _END64.unpack(data)
                places.append((at, size, offset))
    for at, size, offset in places:
        start = at - size
        if start >= offset and (not size or row.read(start, 4) == _ENTRY_SIG):
            return True
    return False


def _in_order(pieces: Sequence[Piece]) -> list[Piece]:
    last = next((p for p in pieces if number_of(p.name) is None), None)
    if last is None:
        return needed(pieces, None, lambda p: p.name)
    before = parts_before(last)
    numbered = needed(pieces, before, lambda p: p.name)
    # Without the end of the zip in it, it can only be the first part.
    return [last, *numbered] if before is None else [*numbered, last]


def copy(piece: Piece, out: IO[bytes] | Any) -> None:
    _Row([piece]).copy(piece.size, out, None)


def join(
    name: str,
    pieces: Sequence[Piece],
    out: IO[bytes] | Any,
    done: Callable[[Piece], None] | None = None,
) -> None:
    """Write the pieces to ``out`` as one ordinary archive with this name. ``done`` hears of each
    piece that was copied. Raises :class:`SplitError` before it writes anything, or when a piece
    turns out to be damaged."""
    row = _Row(_in_order(pieces))
    if archive_kind_from_name(name) != "zip":
        row.copy(row.size, out, done)  # a 7z or tar: its own end says whether it is complete
        return
    end = _find_end(row)
    if end is None:
        raise PartMissing("The last part is missing.")
    if end.disk == 0:
        if not _complete(row, end):
            raise SplitError(
                "Some of the parts are missing or damaged: together they are not the whole zip."
            )
        row.copy(row.size, out, done)
        return
    if end.disk + 1 != len(row.pieces):
        raise SplitError(
            f"The zip has {end.disk + 1} parts, and there are {len(row.pieces)} of them."
        )
    _long_end(row, end)
    start, entries = _file_list(row, end)
    row.copy(start, out, done)
    out.write(entries)
    out.write(_ending(end.count, len(entries), start, end.comment))


def _file_list(row: _Row, end: _End) -> tuple[int, bytes]:
    """Where the file list begins, and the list itself with places that count from the start of
    the whole zip instead of from the start of a part."""
    damaged = SplitError("The file list at the end of the zip is damaged.")
    if end.list_disk >= len(row.starts):
        raise damaged
    start = row.starts[end.list_disk] + end.list_at
    if end.list_size > MAX_LIST or start + end.list_size > end.at:
        raise damaged
    data = row.read(start, end.list_size)
    out, at = bytearray(), 0
    for _ in range(end.count):
        if at + _ENTRY.size > len(data) or data[at : at + 4] != _ENTRY_SIG:
            raise damaged
        fields = list(_ENTRY.unpack_from(data, at))
        packed, full, name_len, extra_len, comment_len, disk = fields[10:16]
        at += _ENTRY.size
        name = data[at : at + name_len]
        extra = data[at + name_len : at + name_len + extra_len]
        comment = data[at + name_len + extra_len : at + name_len + extra_len + comment_len]
        at += name_len + extra_len + comment_len
        try:
            big, extra = _take_big(extra)
            sizes = 8 * ((full == _MAX32) + (packed == _MAX32))
            kept, rest = big[:sizes], big[sizes:]
            offset = fields[18]
            if offset == _MAX32:
                (offset,), rest = struct.unpack_from("<Q", rest), rest[8:]
            if disk == _MAX16:
                (disk,) = struct.unpack_from("<L", rest)
            offset += row.starts[disk]
        except (struct.error, IndexError):
            raise damaged from None
        if offset >= _MAX32:
            kept += struct.pack("<Q", offset)
        if kept:
            extra = struct.pack("<2H", 1, len(kept)) + kept + extra
            fields[3] = max(fields[3], 45)  # the version of the format that knows big files
        fields[13], fields[15] = len(extra), 0
        fields[18] = min(offset, _MAX32)
        out += _ENTRY.pack(*fields) + name + extra + comment
    return start, bytes(out)


def _take_big(extra: bytes) -> tuple[bytes, bytes]:
    """The numbers that don't fit into 32 bits (field 1), and the other extra fields."""
    big, others, at = b"", b"", 0
    while at + 4 <= len(extra):
        kind, n = struct.unpack_from("<2H", extra, at)
        part = extra[at : at + 4 + n]
        if kind == 1:
            big = part[4:]
        else:
            others += part
        at += 4 + n
    return big, others + extra[at:]


def _ending(count: int, size: int, start: int, comment: bytes) -> bytes:
    out = b""
    if count >= _MAX16 or size >= _MAX32 or start >= _MAX32:
        out += _END64.pack(_END64_SIG, _END64.size - 12, 45, 45, 0, 0, count, count, size, start)
        out += _LOCATOR.pack(_LOCATOR_SIG, 0, start + size, 1)
    short = min(count, _MAX16)
    return (
        out
        + _END.pack(
            _END_SIG, 0, 0, short, short, min(size, _MAX32), min(start, _MAX32), len(comment)
        )
        + comment
    )


# --- A part without the others ------------------------------------------------------------------


def alone(path: Path, name: str) -> str | None:
    """What to say about a single file that is only one part of a split zip. None: it isn't one."""
    number = number_of(name)
    if number is not None:
        with open(path, "rb") as f:
            head = f.read(8)
        stem = name.rsplit(".", 1)[0]
        begins = head.startswith((b"PK\x03\x04", *SPLIT_ZIP_STARTS))
        if begins or archive_kind_from_name(stem) == "zip" or re.search(r"\.z\d+\Z", name, re.I):
            return f"Part {number} of a split zip. All parts are needed."
        return None
    if archive_kind_from_name(name) != "zip":
        return None
    end = _find_end(_Row([Piece(name, path, path.stat().st_size)]))
    if end is not None and end.disk:
        return f"The last of {end.disk + 1} parts of a split zip. All are needed."
    return None
