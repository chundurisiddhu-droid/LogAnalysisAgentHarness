"""Recognise archives, media and log files from their name and first bytes."""

import bz2
import codecs
import lzma
import re
import zlib
from dataclasses import dataclass, field
from typing import Any

HEAD_BYTES = 4096
HEAD_LINES_KEPT = 6
HEAD_LINE_CHARS = 200

ARCHIVE_SUFFIXES = {
    ".tar.gz": "tar.gz",
    ".tgz": "tar.gz",
    ".tar.bz2": "tar.bz2",
    ".tbz2": "tar.bz2",
    ".tbz": "tar.bz2",
    ".tar.xz": "tar.xz",
    ".txz": "tar.xz",
    ".tar": "tar",
    ".zip": "zip",
    ".7z": "7z",
    ".rar": "rar",
    ".gz": "gz",
    ".bz2": "bz2",
    ".xz": "xz",
}

# A zip that was made in parts has a mark before its first file (files/split_zip.py).
SPLIT_ZIP_STARTS = (b"PK\x07\x08PK\x03\x04", b"PK00PK\x03\x04")

MEDIA_SUFFIXES = {
    **dict.fromkeys(
        (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".heic"), "image"
    ),
    ".pdf": "pdf",
    **dict.fromkeys((".mp4", ".mov", ".avi", ".mkv", ".webm", ".wmv"), "video"),
}
MEDIA_LABELS = {"image": "Images: later", "pdf": "PDFs: later", "video": "Videos: later"}

# Lines that start like a log line: a time stamp, a level, or a kernel time.
BUILTIN_LOG_PATTERNS = [
    r"^\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}[.,]\d{3}",  # logcat threadtime: 12-17 10:15:02.123
    r"^\[?\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}",  # ISO: 2026-12-17T10:15:02
    r"^\[?\d{4}/\d{2}/\d{2}[ T]\d{2}:\d{2}:\d{2}",  # 2026/12/17 10:15:02
    r"^[A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}",  # syslog: Dec 17 10:15:02
    r"^\[?\d{2}:\d{2}:\d{2}[.,:]\d+",  # time only: 10:15:02.123
    r"^\[\s*\d+\.\d+\]",  # kernel: [   12.345678]
    r"^<\d+>\s*\[\s*\d+\.\d+\]",  # kmsg with priority
    r"^[VDIWEFA]/[^:(]{1,60}(\(\s*\d+\))?:",  # logcat brief: E/Tag( 123):
    r"^\(\d+\.\d+\)\s+\w+\s+[0-9A-Fa-f]+#",  # candump: (1702811702.123456) can0 123#DEAD
    r"^\s*\d+\.\d+\s+\d+\s+[0-9A-Fa-f]+x?\s+(Rx|Tx)\b",  # Vector ASC: 0.0123 1 1A3 Rx
    r"^\d+\s+\d+\.\d+\s+\S+\s+\S+\s+(log|ctrl|trace)\s",  # DLT viewer text export
    r"^(TRACE|DEBUG|INFO|NOTICE|WARN|WARNING|ERROR|FATAL|CRITICAL)\b",
]
_BUILTIN = [re.compile(p) for p in BUILTIN_LOG_PATTERNS]
_LEVEL_WORD = re.compile(r"\b(TRACE|DEBUG|INFO|WARN|WARNING|ERROR|FATAL)\b")
_LEADING_NUMBER = re.compile(r"^\S*\d")


def archive_kind_from_name(name: str) -> str | None:
    lower = name.lower()
    for suffix, kind in ARCHIVE_SUFFIXES.items():
        if lower.endswith(suffix):
            return kind
    return None


def media_kind(name: str, head: bytes = b"") -> str | None:
    lower = name.lower()
    for suffix, kind in MEDIA_SUFFIXES.items():
        if lower.endswith(suffix):
            return kind
    if head.startswith(b"\x89PNG\r\n\x1a\n") or head.startswith(b"\xff\xd8\xff"):
        return "image"
    if head.startswith(b"%PDF-"):
        return "pdf"
    return None


def _decompressed_start(head: bytes, kind: str) -> bytes:
    """The first bytes of a compressed stream, to see whether it holds a tar."""
    try:
        if kind == "gz":
            return zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(head)[:512]
        if kind == "bz2":
            return bz2.BZ2Decompressor().decompress(head)[:512]
        if kind == "xz":
            return lzma.LZMADecompressor().decompress(head)[:512]
    except (OSError, EOFError, lzma.LZMAError, zlib.error, ValueError):
        return b""
    return b""


def _is_tar(block: bytes) -> bool:
    return len(block) >= 262 and block[257:262] == b"ustar"


def archive_kind(name: str, head: bytes) -> str | None:
    """zip, tar, tar.gz, tar.bz2, tar.xz, gz, bz2, xz, 7z or rar; None if not an archive."""
    by_name = archive_kind_from_name(name)
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06", *SPLIT_ZIP_STARTS)):
        return "zip"
    if head.startswith(b"7z\xbc\xaf\x27\x1c"):
        return "7z"
    if head.startswith(b"Rar!\x1a\x07"):
        return "rar"
    for magic, kind in ((b"\x1f\x8b", "gz"), (b"BZh", "bz2"), (b"\xfd7zXZ\x00", "xz")):
        if head.startswith(magic):
            if by_name == f"tar.{kind}" or _is_tar(_decompressed_start(head, kind)):
                return f"tar.{kind}"
            return kind
    if _is_tar(head):
        return "tar"
    if head:  # the bytes say it is not an archive, whatever the name says
        return None
    return by_name


def strip_compression_suffix(name: str) -> str:
    for suffix in (".gz", ".bz2", ".xz"):
        if name.lower().endswith(suffix):
            return name[: -len(suffix)]
    return name + ".out"


@dataclass
class Sniff:
    """What the first bytes of a file say about it."""

    binary: bool = False
    log: bool = False
    dlt: bool = False
    media: str | None = None
    head: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {"binary": self.binary, "log": self.log}
        if self.dlt:
            data["dlt"] = True
        if self.media:
            data["media"] = self.media
        if self.head:
            data["head"] = self.head
        return data


def utf16_text(head: bytes) -> str | None:
    """The first characters of a text in UTF-16, which Windows PowerShell writes for
    ``adb logcat > log.txt``. None: something else, also when it only begins like one."""
    if not head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return None
    text = head[: len(head) // 2 * 2].decode("utf-16", errors="replace")
    # Almost any bytes are characters in UTF-16, but only a text has digits, spaces and lines.
    latin = sum(1 for c in text if c < "\x7f")
    return None if "\x00" in text or latin < len(text) / 10 or _mostly_odd(text) else text


def _mostly_odd(text: str) -> bool:
    odd = sum(1 for c in text if c == "\ufffd" or (ord(c) < 32 and c not in "\t\r\n\f\x1b"))
    return bool(text) and odd / len(text) > 0.1


def _decode(head: bytes) -> str | None:
    if (text := utf16_text(head)) is not None:
        return text
    if head.startswith(b"\xef\xbb\xbf"):
        head = head[3:]
    if b"\x00" in head:
        return None
    text = head.decode("utf-8", errors="replace")
    return None if _mostly_odd(text) else text


def head_lines(text: str, truncated: bool) -> list[str]:
    lines = text.splitlines()
    if truncated and len(lines) > 1:
        lines = lines[:-1]  # the last line was cut in the middle
    return [line for line in lines if line.strip()][:30]


def lines_look_like_log(lines: list[str], patterns: list[re.Pattern[str]]) -> bool:
    """Most of the first lines start like a log line (F-16 note: names are not enough)."""
    if not lines:
        return False
    hits = 0
    for line in lines:
        stripped = line.lstrip("\ufeff")
        if any(p.search(stripped) for p in patterns) or (
            _LEVEL_WORD.search(stripped[:80]) and _LEADING_NUMBER.search(stripped)
        ):
            hits += 1
    return hits >= min(2, len(lines)) and hits / len(lines) >= 0.5


def sniff(name: str, head: bytes, truncated: bool) -> Sniff:
    media = media_kind(name, head)
    if media:
        return Sniff(binary=True, media=media)
    if head.startswith(b"DLT\x01"):
        return Sniff(binary=True, log=True, dlt=True)
    text = _decode(head)
    if text is None:
        return Sniff(binary=True)
    lines = head_lines(text, truncated)
    if lines_look_like_log(lines, _BUILTIN):
        return Sniff(log=True)
    return Sniff(head=[line[:HEAD_LINE_CHARS] for line in lines[:HEAD_LINES_KEPT]])


def compile_patterns(patterns: list[str]) -> list[re.Pattern[str]]:
    return [re.compile(p) for p in patterns]
