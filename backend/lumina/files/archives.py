"""Look inside archives without unpacking everything, and unpack only the ticked files.

Supported: zip, tar, tar.gz/tgz, tar.bz2, tar.xz, 7z, and single compressed files
(.gz, .bz2, .xz). RAR is reported, not opened (F-15: only if needed). Archives inside
archives are opened up to ``max_depth`` levels (F-15: 5). A zip that was split into parts is
put together before it comes here (files/split_zip.py).

Protection: paths with ``..``, absolute paths and links are skipped (zip-slip), there is
a limit on entries and on how big a nested archive may get, and a file that grows past
the size its archive declared stops being unpacked (zip bombs).

An inventory is plain JSON::

    {"version": 1, "kind": "archive", "archive_kind": "zip", "error": "",
     "entries": [
        {"path": "logcat/main.txt", "size": 940000000, "kind": "file",
         "sniff": {"binary": false, "log": true}},
        {"path": "tombstones.tar.gz", "size": 40000000, "kind": "archive",
         "archive_kind": "tar.gz", "cache": "0001.tar.gz", "error": "",
         "entries": [...]}],
     "entry_count": 2, "unpacked_size": 980000000, "skipped": 0, "truncated": false}

A file inside a nested archive is named by its *member path*, with ``!/`` between the
archives: ``tombstones.tar.gz!/tombstone_00``.
"""

import bz2
import gzip
import lzma
import os
import shutil
import stat
import tarfile
import uuid
import zipfile
import zlib
from collections.abc import Callable, Iterator
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

import py7zr
import py7zr.exceptions
from py7zr.io import Py7zIO, WriterFactory

from lumina.files import split_zip
from lumina.files.detect import (
    HEAD_BYTES,
    archive_kind,
    archive_kind_from_name,
    sniff,
    strip_compression_suffix,
    utf16_text,
)

INVENTORY_VERSION = 1
SEPARATOR = "!/"
CHUNK = 1024 * 1024
TAR_KINDS = ("tar", "tar.gz", "tar.bz2", "tar.xz")
SINGLE_KINDS = {"gz": gzip.open, "bz2": bz2.open, "xz": lzma.open}


class ArchiveError(Exception):
    """Something about an archive the user should know, in plain words."""


@dataclass(frozen=True)
class Limits:
    max_depth: int = 5
    max_entries: int = 100_000
    max_inner_bytes: int = 8 * 1024**3
    max_file_bytes: int = 2 * 1024**3


def safe_member_path(name: str) -> str | None:
    """A clean relative path for an archive member, or None if it is unsafe or empty."""
    parts: list[str] = []
    for part in name.replace("\\", "/").split("/"):
        if part in ("", "."):
            continue
        if part == ".." or part.endswith("!"):
            return None
        parts.append(part)
    if parts and len(parts[0]) == 2 and parts[0][1] == ":":
        parts = parts[1:]  # a Windows drive letter
    if not parts or any(ord(c) < 32 for p in parts for c in p):
        return None
    return "/".join(parts)


def _friendly(exc: BaseException) -> str:
    if isinstance(exc, ArchiveError):
        return str(exc)
    if isinstance(exc, zipfile.BadZipFile):
        return f"Damaged zip file ({exc})"
    if isinstance(exc, tarfile.TarError):
        return f"Damaged tar file ({exc})"
    if isinstance(exc, (EOFError, zlib.error, lzma.LZMAError, OSError)):
        return f"Damaged or cut-off file ({exc})"
    if isinstance(exc, py7zr.exceptions.Bad7zFile):
        return f"Damaged 7z file ({exc})"
    if isinstance(exc, NotImplementedError):
        return f"Can't unpack: {exc}"
    return f"Can't open ({type(exc).__name__}: {exc})"


ARCHIVE_ERRORS = (
    ArchiveError,
    zipfile.BadZipFile,
    tarfile.TarError,
    EOFError,
    zlib.error,
    lzma.LZMAError,
    OSError,
    NotImplementedError,
    py7zr.exceptions.ArchiveError,
)


def damage(exc: BaseException) -> str | None:
    """What is wrong with the archive, in plain words. None: the error says nothing about it, such
    as a full disk or a bug."""
    if not isinstance(exc, ARCHIVE_ERRORS) or (isinstance(exc, OSError) and exc.errno):
        return None
    return _friendly(exc)


# (file inside the archive, bytes written just now)
Copied = Callable[[str, int], None]


def _read_up_to(stream: IO[bytes], n: int) -> bytes:
    data = b""
    while len(data) < n:
        chunk = stream.read(n - len(data))
        if not chunk:
            break
        data += chunk
    return data


def _copy(
    head: bytes,
    stream: IO[bytes],
    dest: Path,
    cap: int,
    what: str,
    copied: Copied | None = None,
) -> int:
    """Write head + the rest of stream to dest. Stops with an error past cap bytes."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    try:
        with open(dest, "wb") as out:
            if head:
                out.write(head)
                written = len(head)
            while True:
                chunk = stream.read(CHUNK)
                if not chunk:
                    break
                written += len(chunk)
                if written > cap:
                    raise ArchiveError(f"{what} is bigger than {_size(cap)}, stopped unpacking it")
                out.write(chunk)
                if copied:
                    copied(what, len(chunk))
    except BaseException:
        with suppress(OSError):
            dest.unlink()
        raise
    return written


def _drain(stream: IO[bytes], cap: int, what: str) -> int:
    total = 0
    while True:
        chunk = stream.read(CHUNK)
        if not chunk:
            return total
        total += len(chunk)
        if total > cap:
            raise ArchiveError(f"{what} unpacks to more than {_size(cap)}, stopped reading it")


def _size(n: int) -> str:
    gib = n / 1024**3
    return f"{gib:.0f} GB" if gib >= 1 else f"{n / 1024**2:.0f} MB"


# --- Reading members ---------------------------------------------------------------------


@dataclass
class _Member:
    path: str
    size: int | None  # None when only reading tells (a single .gz file)
    open: Callable[[], IO[bytes]]
    compressed: int | None = None
    encrypted: bool = False


@dataclass
class _Stats:
    skipped: int = 0


def _zip_members(path: Path, stats: _Stats) -> Iterator[_Member]:
    seen: set[str] = set()
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            mode = (info.external_attr >> 16) & 0o170000
            safe = safe_member_path(info.filename)
            if mode == stat.S_IFLNK or safe is None or safe in seen:
                stats.skipped += 1
                continue
            seen.add(safe)
            yield _Member(
                safe,
                info.file_size,
                lambda info=info: zf.open(info),
                compressed=info.compress_size,
                encrypted=bool(info.flag_bits & 0x1),
            )


def _readable(name: str) -> str:
    """A name from a tar that isn't in UTF-8, for example from an old Windows or a Japanese PC.
    Python keeps its bytes as characters that neither a page nor the database takes. Which
    encoding it was isn't said anywhere, so this may not be how the name looked, but it is the same
    each time, and two names stay two names."""
    raw = name.encode("utf-8", errors="surrogateescape")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("cp1252")
    except UnicodeDecodeError:
        return raw.decode("cp437")  # like Python's zip reader: it has a character for each byte


def _tar_members(path: Path, stats: _Stats) -> Iterator[_Member]:
    seen: set[str] = set()
    with tarfile.open(path, mode="r|*") as tf:
        for member in tf:
            if member.isdir():
                continue
            safe = safe_member_path(_readable(member.name))
            if not member.isreg() or safe is None or safe in seen:
                stats.skipped += 1  # links, devices, unsafe paths
                continue
            seen.add(safe)

            def opener(member: tarfile.TarInfo = member) -> IO[bytes]:
                stream = tf.extractfile(member)
                if stream is None:
                    raise ArchiveError(f"Can't read {member.name}")
                return stream

            yield _Member(safe, member.size, opener)


def _single_member(path: Path, kind: str, name: str) -> Iterator[_Member]:
    inner = strip_compression_suffix(name.rsplit("/", 1)[-1])
    yield _Member(inner, None, lambda: SINGLE_KINDS[kind](path, "rb"))


def _members(path: Path, kind: str, name: str, stats: _Stats) -> Iterator[_Member]:
    if kind == "zip":
        return _zip_members(path, stats)
    if kind in TAR_KINDS:
        return _tar_members(path, stats)
    if kind in SINGLE_KINDS:
        return _single_member(path, kind, name)
    if kind == "rar":
        raise ArchiveError("RAR archives are not supported yet")
    raise ArchiveError(f"Unknown archive type {kind}")


# --- 7z: py7zr hands us each file as it decompresses ------------------------------------------


class _SevenZipWriter(Py7zIO):
    """Keeps the first bytes, counts the rest, and spools archives (or wanted files) to disk."""

    def __init__(
        self,
        name: str,
        spool: Callable[[str, bytes], Path | None],
        cap: int,
        copied: Copied | None = None,
    ) -> None:
        self.name, self._spool, self.cap, self._copied = name, spool, cap, copied
        self.head = b""
        self.count = 0
        self.dest: Path | None = None
        self._out: IO[bytes] | None = None
        self._decided = False
        self.error = ""

    def _decide(self) -> None:
        self._decided = True
        self.dest = self._spool(self.name, self.head)
        if self.dest is not None:
            self.dest.parent.mkdir(parents=True, exist_ok=True)
            self._out = open(self.dest, "wb")  # noqa: SIM115 - closed in close()
            self._out.write(self.head)

    def write(self, s: bytes | bytearray) -> int:
        n = len(s)
        self.count += n
        if self._copied:
            self._copied(self.name, n)
        if self.count > self.cap:
            self.error = f"{self.name} unpacks to more than {_size(self.cap)}"
            self._abort()
            return n
        if not self._decided:
            taken = min(n, HEAD_BYTES - len(self.head))
            self.head += bytes(s[:taken])
            if len(self.head) >= HEAD_BYTES:
                self._decide()
                if self._out and taken < n:
                    self._out.write(s[taken:])
            return n
        if self._out:
            self._out.write(s)
        return n

    def _abort(self) -> None:
        if self._out:
            self._out.close()
            self._out = None
        if self.dest:
            with suppress(OSError):
                self.dest.unlink()
            self.dest = None
        self._decided = True

    def read(self, size: int | None = None) -> bytes:
        return b""

    def seek(self, offset: int, whence: int = 0) -> int:
        return self.count

    def flush(self) -> None:
        if self._out:
            self._out.flush()

    def size(self) -> int:
        return self.count

    def close(self) -> None:
        if not self._decided and not self.error:
            self._decide()
        if self._out:
            self._out.close()
            self._out = None


class _SevenZipFactory(WriterFactory):
    def __init__(
        self,
        spool: Callable[[str, bytes], Path | None],
        cap: int,
        copied: Copied | None = None,
    ) -> None:
        self.spool, self.cap, self.copied = spool, cap, copied
        self.writers: dict[str, _SevenZipWriter] = {}

    def create(self, filename: str) -> Py7zIO:
        writer = _SevenZipWriter(filename, self.spool, self.cap, self.copied)
        self.writers[filename] = writer
        return writer


def _open_7z(path: Path) -> py7zr.SevenZipFile:
    archive = py7zr.SevenZipFile(path)
    if archive.needs_password():
        archive.close()
        raise ArchiveError("Password-protected 7z archive, not opened")
    return archive


def _7z_files(archive: py7zr.SevenZipFile, stats: _Stats) -> dict[str, tuple[str, int]]:
    """safe path -> (name inside the archive, size)."""
    files: dict[str, tuple[str, int]] = {}
    for info in archive.list():
        if info.is_directory:
            continue
        safe = safe_member_path(info.filename)
        if info.is_symlink or safe is None or safe in files:
            stats.skipped += 1
            continue
        files[safe] = (info.filename, info.uncompressed or 0)
    return files


# --- Inventory -----------------------------------------------------------------------------


class _Inventory:
    def __init__(self, cache_dir: Path, limits: Limits) -> None:
        self.cache_dir, self.limits = cache_dir, limits
        self.count = 0
        self.unpacked = 0
        self.truncated = False
        self.stats = _Stats()
        self._cache_n = 0

    def cache_path(self, kind: str) -> tuple[str, Path]:
        self._cache_n += 1
        rel = f"{self._cache_n:04d}.{kind}"
        return rel, self.cache_dir / rel

    def full(self) -> bool:
        if self.count >= self.limits.max_entries:
            self.truncated = True
            return True
        return False

    def list_archive(
        self, path: Path, kind: str, name: str, depth: int
    ) -> tuple[list[dict[str, Any]], str]:
        entries: list[dict[str, Any]] = []
        try:
            if kind == "7z":
                self._list_7z(path, depth, entries)
            else:
                for member in _members(path, kind, name, self.stats):
                    if self.full():
                        break
                    self.count += 1
                    entries.append(self._visit(member, depth))
        except ARCHIVE_ERRORS as exc:
            return entries, _friendly(exc)
        return entries, ""

    def _file_entry(self, path: str, size: int, head: bytes) -> dict[str, Any]:
        self.unpacked += size
        found = sniff(path.rsplit("/", 1)[-1], head, truncated=size > len(head))
        return {"path": path, "size": size, "kind": "file", "sniff": found.to_json()}

    def _archive_entry(self, path: str, kind: str, size: int, depth: int) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "path": path,
            "size": size,
            "kind": "archive",
            "archive_kind": kind,
            "entries": [],
            "error": "",
        }
        if kind == "rar":
            entry["error"] = "RAR archives are not supported yet"
        elif depth >= self.limits.max_depth:
            entry["error"] = f"Nested more than {self.limits.max_depth} levels deep, not opened"
        elif size > self.limits.max_inner_bytes:
            entry["error"] = f"Bigger than {_size(self.limits.max_inner_bytes)}, not opened"
        return entry

    def _visit(self, member: _Member, depth: int) -> dict[str, Any]:
        base = member.path.rsplit("/", 1)[-1]
        if member.encrypted:
            return {
                "path": member.path,
                "size": member.size or 0,
                "kind": "file",
                "sniff": {"binary": True, "log": False},
                "error": "Password-protected, not opened",
            }
        try:
            stream = member.open()
        except ARCHIVE_ERRORS as exc:
            return {
                "path": member.path,
                "size": member.size or 0,
                "kind": "file",
                "sniff": {"binary": True, "log": False},
                "error": _friendly(exc),
            }
        with stream:
            head = _read_up_to(stream, HEAD_BYTES)
            inner = archive_kind(base, head)
            if inner:
                entry = self._archive_entry(member.path, inner, member.size or 0, depth)
                if entry["error"]:
                    return entry
                rel, cache = self.cache_path(inner)
                try:
                    entry["size"] = _copy(
                        head, stream, cache, self.limits.max_inner_bytes, member.path
                    )
                except ARCHIVE_ERRORS as exc:
                    entry["error"] = _friendly(exc)
                    return entry
                entry["cache"] = rel
                entry["entries"], entry["error"] = self.list_archive(
                    cache, inner, member.path, depth + 1
                )
                return entry
            size = member.size
            if size is None:
                size = len(head) + _drain(stream, self.limits.max_inner_bytes, member.path)
        return self._file_entry(member.path, size, head)

    def _list_7z(self, path: Path, depth: int, entries: list[dict[str, Any]]) -> None:
        with _open_7z(path) as archive:
            files = _7z_files(archive, self.stats)
        by_name = {inner: safe for safe, (inner, _) in files.items()}
        spooled: dict[str, tuple[str, str, Path]] = {}

        def spool(name: str, head: bytes) -> Path | None:
            safe = by_name.get(name)
            kind = archive_kind(name.rsplit("/", 1)[-1], head) if safe else None
            if not safe or not kind or depth >= self.limits.max_depth or kind == "rar":
                return None
            rel, cache = self.cache_path(kind)
            spooled[safe] = (kind, rel, cache)
            return cache

        factory = _SevenZipFactory(spool, self.limits.max_inner_bytes)
        with _open_7z(path) as archive:
            archive.extract(factory=factory)
        for safe, (inner, size) in files.items():
            if self.full():
                break
            self.count += 1
            writer = factory.writers.get(inner)
            head = writer.head if writer else b""
            kind = archive_kind(safe.rsplit("/", 1)[-1], head)
            if kind:
                entry = self._archive_entry(safe, kind, size, depth)
                if writer and writer.error:
                    entry["error"] = writer.error
                if not entry["error"] and safe in spooled:
                    _, rel, cache = spooled[safe]
                    entry["cache"] = rel
                    entry["entries"], entry["error"] = self.list_archive(
                        cache, kind, safe, depth + 1
                    )
                entries.append(entry)
            else:
                entries.append(self._file_entry(safe, size, head))


def _one_part(size: int, text: str) -> dict[str, Any]:
    """One part of a split zip, without the others: nobody can use it."""
    return {
        "version": INVENTORY_VERSION,
        "kind": "archive",
        "archive_kind": "zip",
        "size": size,
        "entries": [],
        "error": text,
        "one_part": True,
        "entry_count": 0,
        "unpacked_size": 0,
        "skipped": 0,
        "truncated": False,
    }


def inventory(path: Path, name: str, cache_dir: Path, limits: Limits) -> dict[str, Any]:
    """Describe a stored file: a plain file, or an archive and everything inside it."""
    size = path.stat().st_size
    with open(path, "rb") as f:
        head = f.read(HEAD_BYTES)
    kind = archive_kind(name, head)
    if kind is None and (one_part := split_zip.alone(path, name)):
        return _one_part(size, one_part)
    if kind is None:
        found = sniff(name, head, truncated=size > len(head))
        return {
            "version": INVENTORY_VERSION,
            "kind": "file",
            "size": size,
            "sniff": found.to_json(),
            "entry_count": 1,
            "unpacked_size": size,
        }
    if cache_dir.exists():
        shutil.rmtree(cache_dir)
    walker = _Inventory(cache_dir, limits)
    entries, error = walker.list_archive(path, kind, name, depth=1)
    if error and not entries and (one_part := split_zip.alone(path, name)):
        return _one_part(size, one_part)
    return {
        "version": INVENTORY_VERSION,
        "kind": "archive",
        "archive_kind": kind,
        "size": size,
        "entries": entries,
        "error": error,
        "entry_count": walker.count,
        "unpacked_size": walker.unpacked,
        "skipped": walker.stats.skipped,
        "truncated": walker.truncated,
    }


# --- Finding and unpacking members ------------------------------------------------------------


def iter_files(
    entries: list[dict[str, Any]], prefix: str = ""
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Every file in an inventory with its full member path (nested archives included)."""
    for entry in entries:
        if entry["kind"] == "archive":
            if entry.get("entries") or not entry.get("error"):
                yield from iter_files(entry.get("entries", []), prefix + entry["path"] + SEPARATOR)
            else:  # an archive LUMINA couldn't open is offered as a plain file
                yield prefix + entry["path"], entry
        else:
            yield prefix + entry["path"], entry


def find_member(inv: dict[str, Any], member: str) -> dict[str, Any] | None:
    """The inventory entry of a member path, or None."""
    if inv.get("kind") != "archive":
        return None
    *archives, last = member.split(SEPARATOR)
    entries = inv.get("entries", [])
    for part in archives:
        entry = next((e for e in entries if e["path"] == part and e["kind"] == "archive"), None)
        if entry is None:
            return None
        entries = entry.get("entries", [])
    return next((e for e in entries if e["path"] == last), None)


def _resolve_archive(
    stored: Path, inv: dict[str, Any], chain: list[str], name: str, cache_dir: Path, limits: Limits
) -> tuple[Path, str, str]:
    """(file, archive kind, name) of the archive that holds the member after ``chain``."""
    path, kind, entries = stored, inv["archive_kind"], inv.get("entries", [])
    for i, part in enumerate(chain):
        entry = next((e for e in entries if e["path"] == part and e["kind"] == "archive"), None)
        if entry is None or not entry.get("cache"):
            raise ArchiveError(f"{SEPARATOR.join(chain[: i + 1])} can't be opened")
        cache = cache_dir / entry["cache"]
        if not cache.is_file():  # the cache was cleaned: unpack the inner archive again
            _extract_from(path, kind, name, {part: (cache, limits.max_inner_bytes)}, limits)
        path, kind, name, entries = cache, entry["archive_kind"], part, entry.get("entries", [])
    return path, kind, name


def _extract_from(
    path: Path,
    kind: str,
    name: str,
    wanted: dict[str, tuple[Path, int]],
    limits: Limits,
    copied: Copied | None = None,
) -> dict[str, int]:
    """Unpack some members of one archive in a single pass. wanted: member -> (dest, cap)."""
    done: dict[str, int] = {}
    if kind == "7z":
        with _open_7z(path) as archive:
            files = _7z_files(archive, _Stats())
        targets = {files[m][0]: m for m in wanted if m in files}

        def spool(inner: str, head: bytes) -> Path | None:
            member = targets.get(inner)
            return wanted[member][0] if member else None

        cap = max((c for _, c in wanted.values()), default=limits.max_file_bytes)
        factory = _SevenZipFactory(spool, cap, copied)
        with _open_7z(path) as archive:
            archive.extract(targets=list(targets), factory=factory)
        for inner, member in targets.items():
            writer = factory.writers.get(inner)
            if writer is None or writer.error:
                raise ArchiveError(writer.error if writer else f"{member} was not unpacked")
            done[member] = writer.count
    else:
        for member in _members(path, kind, name, _Stats()):
            if member.path not in wanted:
                continue
            dest, cap = wanted[member.path]
            with member.open() as stream:
                done[member.path] = _copy(b"", stream, dest, cap, member.path, copied)
            if len(done) == len(wanted):
                break
    missing = [m for m in wanted if m not in done]
    if missing:
        raise ArchiveError(f"{missing[0]} is no longer in {name}")
    return done


def extract_members(
    stored: Path,
    name: str,
    inv: dict[str, Any],
    cache_dir: Path,
    wanted: dict[str, Path],
    limits: Limits,
    copied: Copied | None = None,
) -> dict[str, int]:
    """Unpack the given member paths to their destinations. Returns bytes per member. ``copied``
    hears of every piece that was written; it may raise to stop."""
    groups: dict[tuple[str, ...], dict[str, tuple[Path, int]]] = {}
    for member, dest in wanted.items():
        entry = find_member(inv, member)
        if entry is None:
            raise ArchiveError(f"{member} is not in {name}")
        declared = int(entry.get("size") or 0)
        # A little slack for archives that store a rounded size; never past the file limit.
        cap = min(limits.max_file_bytes, declared + 64 * 1024)
        *chain, last = member.split(SEPARATOR)
        groups.setdefault(tuple(chain), {})[last] = (dest, cap)
    written: dict[str, int] = {}
    for chain, items in groups.items():
        path, kind, inner_name = _resolve_archive(stored, inv, list(chain), name, cache_dir, limits)
        result = _extract_from(path, kind, inner_name, items, limits, copied)
        prefix = "".join(part + SEPARATOR for part in chain)
        written.update({prefix + m: n for m, n in result.items()})
    return written


def to_utf8(path: Path, copied: Callable[[], None] = lambda: None) -> bool:
    """Write a text in UTF-16 anew, in UTF-8: the log index, the agent's file tools and the log
    view read only that. ``path`` is a name of its own in a workspace; the stored file, which may be
    the same file on the disk, stays as it came. ``copied`` is called for every piece; it may raise
    to stop. False: it is something else."""
    with open(path, "rb") as f:
        if utf16_text(f.read(HEAD_BYTES)) is None:
            return False
    tmp = path.with_name(f".{uuid.uuid4().hex}.utf8")
    try:
        with (
            open(path, encoding="utf-16", errors="replace", newline="") as old,
            open(tmp, "w", encoding="utf-8", errors="replace", newline="") as new,
        ):
            while piece := old.read(CHUNK):
                new.write(piece)
                copied()
        os.replace(tmp, path)
    except BaseException:
        with suppress(OSError):
            tmp.unlink()
        raise
    return True


def link_or_copy(src: Path, dest: Path) -> None:
    """Hard-link a stored file into a workspace (same disk), or copy it."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with suppress(FileNotFoundError):
        dest.unlink()
    try:
        os.link(src, dest)
    except OSError:
        shutil.copyfile(src, dest)


__all__ = [
    "SEPARATOR",
    "ArchiveError",
    "Limits",
    "archive_kind_from_name",
    "damage",
    "extract_members",
    "find_member",
    "inventory",
    "iter_files",
    "link_or_copy",
    "safe_member_path",
    "to_utf8",
]
