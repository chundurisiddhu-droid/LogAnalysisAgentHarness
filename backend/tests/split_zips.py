"""Cuts a zip into parts, the way zip programs do it."""

import io
import struct
import zipfile

ENTRY = struct.Struct("<4s4B4HL2L5H2L")
END = struct.Struct("<4s4H2LH")


def zipped(files: dict[str, bytes]) -> bytes:
    """Stored, not packed, so that the size is easy to foresee."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def cut(data: bytes, size: int) -> list[bytes]:
    """Just cut, as 7-Zip does for ``x.zip.001``."""
    return [data[i : i + size] for i in range(0, len(data), size)]


def split(data: bytes, size: int) -> list[bytes]:
    """Split as the zip format says, for ``x.z01`` ... ``x.zip``: a mark at the start, and every
    place in the file list counts from the start of the part it is in."""
    sig, _, _, _, count, list_size, list_at, _ = END.unpack(data[-END.size :])
    body = b"PK\x07\x08" + data[:list_at]
    entries, at = b"", list_at
    for _ in range(count):
        fields = list(ENTRY.unpack_from(data, at))
        tail = sum(fields[12:15])
        fields[15], fields[18] = divmod(fields[18] + 4, size)
        entries += ENTRY.pack(*fields) + data[at + ENTRY.size : at + ENTRY.size + tail]
        at += ENTRY.size + tail
    total = len(body) + list_size + END.size
    last = (total - 1) // size
    assert total - last * size >= END.size, "the end must be in one part: take another size"
    disk, offset = divmod(len(body), size)
    end = END.pack(sig, last, disk, count, count, list_size, offset, 0)
    return cut(body + entries + end, size)


def named(name: str, parts: list[bytes], style: str = "{stem}.{n:03d}") -> dict[str, bytes]:
    """``logs.001``, ``logs.002``, ``logs.zip``: the .zip is the last part."""
    stem = name.removesuffix(".zip")
    numbered = {style.format(stem=stem, n=i): p for i, p in enumerate(parts[:-1], start=1)}
    return {**numbered, name: parts[-1]}
