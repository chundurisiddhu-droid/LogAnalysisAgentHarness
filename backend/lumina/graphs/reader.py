"""Reading ``graph.json`` as a stream, from a ``graphify-out.zip`` or on its own.

Graphify writes ``graph.json`` on one line (NetworkX node-link data):
``{"directed":…,"multigraph":…,"graph":{"schema_version":…,"graphify_version":…},
"nodes":[…],"links":[…],"hyperedges":[…],"built_at_commit":"…"}``. A real one can be
40 GB or more, so it is never loaded whole: :func:`first_pass` reads it once from the
upload, keeps a gzip copy, hashes it and yields the nodes; :func:`edges` then reads the
copy again for the edges. The metadata at the start and end of the file is read from the
first and last bytes.
"""

import gzip
import hashlib
import io
import json
import re
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

import ijson

HEAD_BYTES = 1 << 20
TAIL_BYTES = 1 << 16
CHUNK = 1 << 20
NAME = "graph.json"

Progress = Callable[[int], None]


class GraphFileError(Exception):
    """The upload has no usable graph.json (the check result says why)."""


@dataclass
class Source:
    """Where graph.json is: the upload itself, or one member of the uploaded zip."""

    path: Path
    member: str | None  # name inside the zip, or None for a bare graph.json
    size: int  # bytes of graph.json itself (unzipped)
    found: list[str] = field(default_factory=list)  # every graph.json in the zip


def locate(path: Path) -> Source:
    """Find graph.json in the upload. Raises GraphFileError when there is none or several."""
    with path.open("rb") as fh:
        magic = fh.read(4)
    if magic.startswith(b"PK"):
        try:
            with zipfile.ZipFile(path) as zf:
                members = [
                    i
                    for i in zf.infolist()
                    if not i.is_dir() and i.filename.replace("\\", "/").rsplit("/", 1)[-1] == NAME
                ]
        except zipfile.BadZipFile as exc:
            raise GraphFileError(f"The zip can't be opened: {exc}") from exc
        names = [m.filename for m in members]
        if not members:
            raise GraphFileError("The zip has no graph.json.")
        if len(members) > 1:
            raise GraphFileError(
                f"The zip has {len(members)} graph.json files ({', '.join(names[:5])}); "
                "upload a zip with exactly one."
            )
        return Source(path=path, member=members[0].filename, size=members[0].file_size, found=names)
    if magic[:2] == b"\x1f\x8b":
        raise GraphFileError("Upload graphify-out.zip or graph.json, not a .gz file.")
    return Source(path=path, member=None, size=path.stat().st_size, found=[path.name])


class _Tee(io.RawIOBase):
    """Reads the source and, on the way, hashes it, copies it to gzip, keeps its head and
    tail, and reports progress."""

    def __init__(
        self, src: BinaryIO, copy: BinaryIO, progress: Progress | None, limit: int
    ) -> None:
        self.src, self.copy, self.progress, self.limit = src, copy, progress, limit
        self.sha = hashlib.sha256()
        self.head = bytearray()
        self.tail = b""
        self.done = 0

    def readable(self) -> bool:
        return True

    def read(self, n: int = -1) -> bytes:
        data = self.src.read(CHUNK if n is None or n < 0 else n)
        if not data:
            return b""
        self.done += len(data)
        if self.done > self.limit:
            raise GraphFileError(
                f"graph.json is bigger than the limit of {self.limit / 1024**3:.0f} GB."
            )
        self.sha.update(data)
        self.copy.write(data)
        if len(self.head) < HEAD_BYTES:
            self.head += data[: HEAD_BYTES - len(self.head)]
        self.tail = (self.tail + data)[-TAIL_BYTES:]
        if self.progress:
            self.progress(self.done)
        return data

    def readinto(self, b: Any) -> int:
        data = self.read(len(b))
        b[: len(data)] = data
        return len(data)


@dataclass
class FirstPass:
    sha256: str = ""
    size: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)  # the "graph" object
    built_at_commit: str | None = None
    directed: bool | None = None


def _open(source: Source) -> tuple[BinaryIO, zipfile.ZipFile | None]:
    if source.member is None:
        return source.path.open("rb"), None
    zf = zipfile.ZipFile(source.path)
    return zf.open(source.member), zf


def _metadata(head: bytes, tail: bytes, result: FirstPass) -> None:
    try:
        for value in ijson.items(io.BytesIO(head), "graph"):
            if isinstance(value, dict):
                result.metadata = value
            break
    except ijson.JSONError:
        pass
    m = re.search(rb'"directed"\s*:\s*(true|false)', head[:200])
    if m:
        result.directed = m[1] == b"true"
    m = re.search(rb'"built_at_commit"\s*:\s*"([^"\\]{0,200})"\s*}\s*$', tail)
    if m:
        result.built_at_commit = m[1].decode("utf-8", "replace")


def first_pass(
    source: Source,
    copy_to: Path,
    progress: Progress | None,
    limit: int,
    result: FirstPass,
) -> Iterator[dict[str, Any]]:
    """Yield every node while copying graph.json to ``copy_to`` (gzip). Fills ``result``
    once the generator is exhausted. Raises ijson.JSONError on broken JSON."""
    src, zf = _open(source)
    try:
        with gzip.open(copy_to, "wb", compresslevel=1) as copy:
            tee = _Tee(src, copy, progress, limit)
            for node in ijson.items(tee, "nodes.item", use_float=True):
                if isinstance(node, dict):
                    yield node
            while tee.read(CHUNK):  # the rest, if the parser stopped early
                pass
        result.sha256 = tee.sha.hexdigest()
        result.size = tee.done
        _metadata(bytes(tee.head), tee.tail, result)
    finally:
        src.close()
        if zf is not None:
            zf.close()


class _Counting(io.RawIOBase):
    def __init__(self, src: BinaryIO, progress: Progress | None) -> None:
        self.src, self.progress, self.done = src, progress, 0

    def readable(self) -> bool:
        return True

    def read(self, n: int = -1) -> bytes:
        data = self.src.read(CHUNK if n is None or n < 0 else n)
        self.done += len(data)
        if self.progress and data:
            self.progress(self.done)
        return data

    def readinto(self, b: Any) -> int:
        data = self.read(len(b))
        b[: len(data)] = data
        return len(data)


def edges(copy: Path, progress: Progress | None) -> Iterator[dict[str, Any]]:
    """Yield every edge from the gzip copy (``links``, or ``edges`` in older files)."""
    found = False
    for key in ("links", "edges"):
        with gzip.open(copy, "rb") as fh:
            for item in ijson.items(_Counting(fh, progress), f"{key}.item", use_float=True):
                if isinstance(item, dict):
                    found = True
                    yield item
        if found:
            return


def read_json_head(copy: Path) -> dict[str, Any]:
    """The small top-level values (for tests and diagnostics)."""
    with gzip.open(copy, "rb") as fh:
        head = fh.read(HEAD_BYTES)
    out = FirstPass()
    _metadata(head, b"", out)
    return {"graph": out.metadata, "directed": out.directed}


def dumps_compact(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))
