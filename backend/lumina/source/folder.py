"""Reading a folder with source code: which files there are, which are text, and which commit it is.

The folder belongs to other programs and people, so nothing in it is trusted: links are not
followed, only ordinary files are read, and git is not started (the repository's own settings could
make it run something). Keys, certificates and files with passwords never go into LUMINA's copy.
"""

import os
import re
import stat
import struct
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

MAX_FILE_BYTES = 2 * 1024 * 1024
# The history of the code, not the code.
HISTORY = frozenset({".git", ".svn", ".hg", ".repo", ".bzr", "CVS"})

# Why a file is always left out.
NOT_TEXT, KEY, CERTIFICATE, TOO_BIG, NO_RIGHT, LINK = (
    "not_text",
    "key",
    "certificate",
    "too_big",
    "no_right",
    "link",
)

_KEY_NAMES = re.compile(
    r"\.(?:jks|keystore|p12|pfx|key|ppk|kdbx|gpg|snk|pvk)$"
    r"|^id_(?:rsa|dsa|ecdsa|ed25519)$"
    r"|^\.(?:env|netrc|npmrc|pypirc|git-credentials|htpasswd|pgpass)$|^\.env\."
    r"|\.env$|^credentials$"
    r"|^(?:credentials|secrets?)\.(?:json|ya?ml|properties|toml|ini|xml|csv|txt)$",
    re.IGNORECASE,
)
_CERT_NAMES = re.compile(r"\.(?:pem|crt|cer|der|p7b|p7c|csr)$", re.IGNORECASE)
_PRIVATE_KEY = re.compile(rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")
_CERT = re.compile(rb"^\s*-----BEGIN (?:TRUSTED )?CERTIFICATE-----", re.MULTILINE)


@dataclass
class Found:
    """A file in the folder. ``path`` is relative to it, with ``/``."""

    path: str
    size: int
    full: str
    left_out: str = ""  # one of the reasons above


class CantRead(Exception):
    """The folder can't be used. ``kind``: missing | no_folder | rights | own."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


def look(folder: Path) -> None:
    """Can LUMINA read this folder at all?"""
    try:
        info = folder.stat()
        if not stat.S_ISDIR(info.st_mode):
            raise CantRead("no_folder", f"{folder} is a file, not a folder.")
        with os.scandir(folder) as entries:
            next(iter(entries), None)
    except FileNotFoundError:
        raise CantRead("missing", f"There is no folder {folder} on this server.") from None
    except NotADirectoryError:
        raise CantRead("no_folder", f"{folder} is not a folder.") from None
    except PermissionError:
        raise CantRead("rights", f"LUMINA has no right to open {folder}.") from None
    except OSError as exc:
        raise CantRead("rights", f"LUMINA can't open {folder}: {exc.strerror or exc}.") from None


def files(folder: Path) -> Iterator[Found]:
    """All files, folder by folder in the order of their names. Links are named and not followed."""
    yield from _files(str(folder), "")


def _files(full: str, inside: str) -> Iterator[Found]:
    try:
        with os.scandir(full) as found:
            entries = sorted(found, key=lambda e: e.name)
    except OSError:
        yield Found(inside, 0, full, NO_RIGHT)
        return
    folders = []
    for e in entries:
        path = inside + e.name
        if not _printable(e.name):
            continue
        try:
            if e.is_symlink():
                yield Found(path, 0, e.path, LINK)
            elif e.is_dir(follow_symlinks=False):
                if e.name not in HISTORY:
                    folders.append((e.path, path + "/"))
            elif e.is_file(follow_symlinks=False):
                yield Found(path, e.stat(follow_symlinks=False).st_size, e.path, _by_name(e.name))
        except OSError:
            yield Found(path, 0, e.path, NO_RIGHT)
    for sub, name in folders:
        yield from _files(sub, name)


def _printable(name: str) -> bool:
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:  # a name that isn't UTF-8
        return False
    return name.isprintable()


def _by_name(name: str) -> str:
    if _KEY_NAMES.search(name):
        return KEY
    return CERTIFICATE if _CERT_NAMES.search(name) else ""


def read(found: Found) -> bytes | None:
    """The file as UTF-8 with ``\\n`` at the end of its lines, or None: ``found.left_out`` says
    why it stays out."""
    if found.left_out:
        return None
    if found.size > MAX_FILE_BYTES:
        # A big file that isn't text is no source code that somebody could miss.
        found.left_out = TOO_BIG if _head_is_text(found) else (found.left_out or NOT_TEXT)
        return None
    try:
        fd = os.open(
            found.full, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        )
        with os.fdopen(fd, "rb") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                found.left_out = NOT_TEXT
                return None
            data = fh.read(MAX_FILE_BYTES + 1)
    except OSError:
        found.left_out = NO_RIGHT
        return None
    if len(data) > MAX_FILE_BYTES:
        found.left_out = TOO_BIG
        return None
    text = _as_text(data)
    if text is None:
        found.left_out = NOT_TEXT
        return None
    if _PRIVATE_KEY.search(text):
        found.left_out = KEY
        return None
    if _CERT.search(text) and len(text) < 64 * 1024:
        found.left_out = CERTIFICATE
        return None
    return text.replace(b"\r\n", b"\n")


def _head_is_text(found: Found) -> bool:
    try:
        fd = os.open(
            found.full, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        )
        with os.fdopen(fd, "rb") as fh:
            return b"\0" not in fh.read(8192)
    except OSError:
        found.left_out = NO_RIGHT
        return False


def _as_text(data: bytes) -> bytes | None:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16").encode("utf-8")
        except UnicodeError:
            return None
    if b"\0" in data:
        return None
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        data.decode("utf-8")
        return data
    except UnicodeDecodeError:
        # Old code with umlauts in its comments. Every byte is a character there.
        return data.decode("cp1252", errors="replace").encode("utf-8")


# -- which commit ------------------------------------------------------------------------------
@dataclass
class Commit:
    id: str = ""
    day: str = ""  # ISO date of the commit; "" when it isn't easy to read


def commit_of(folder: Path) -> Commit:
    """The commit that is checked out, read from the files of git. Empty without a repository."""
    try:
        git = _git_folder(folder)
        if git is None:
            return Commit()
        common = git
        if (git / "commondir").is_file():
            common = (git / _small(git / "commondir")).resolve()
        head = _small(git / "HEAD")
        if head.startswith("ref: "):
            head = _ref(git, common, head[5:].strip())
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head):
            return Commit()
        return Commit(head, _day(common, head))
    except (OSError, ValueError, UnicodeError):
        return Commit()


def _git_folder(folder: Path) -> Path | None:
    for here in (folder, *folder.parents):
        git = here / ".git"
        if git.is_dir():
            return git
        if git.is_file():  # a worktree or a submodule
            text = _small(git)
            return (here / text[8:].strip()).resolve() if text.startswith("gitdir: ") else None
    return None


def _small(path: Path) -> str:
    with path.open("rb") as fh:
        return fh.read(4096).decode("utf-8").strip()


def _ref(git: Path, common: Path, name: str) -> str:
    if ".." in name.split("/") or name.startswith("/"):
        return ""
    for base in (git, common):
        if (base / name).is_file():
            return _small(base / name)
    packed = common / "packed-refs"
    if packed.is_file():
        with packed.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                sha, _, ref = line.strip().partition(" ")
                if ref == name:
                    return sha
    return ""


_COMMITTER = re.compile(rb"^committer .*> (\d+) [+-]\d{4}$", re.MULTILINE)


def _day(common: Path, sha: str) -> str:
    try:
        raw = _loose(common, sha) or _packed(common, sha)
    except (OSError, ValueError, zlib.error, struct.error, IndexError):
        return ""
    m = _COMMITTER.search(raw or b"")
    return datetime.fromtimestamp(int(m[1]), UTC).date().isoformat() if m else ""


def _loose(common: Path, sha: str) -> bytes | None:
    path = common / "objects" / sha[:2] / sha[2:]
    if not path.is_file():
        return None
    return zlib.decompressobj().decompress(path.read_bytes(), 64 * 1024)


def _packed(common: Path, sha: str) -> bytes | None:
    """The commit out of a pack file. One that is only stored as a difference is left alone."""
    want = bytes.fromhex(sha)
    for idx in sorted((common / "objects" / "pack").glob("*.idx")):
        with idx.open("rb") as fh:
            if fh.read(8) != b"\xfftOc\x00\x00\x00\x02":
                continue
            fan = struct.unpack(">256I", fh.read(1024))
            total, size = fan[255], len(want)
            lo, hi = (fan[want[0] - 1] if want[0] else 0), fan[want[0]]
            names = 8 + 1024
            while lo < hi:
                mid = (lo + hi) // 2
                fh.seek(names + mid * size)
                name = fh.read(size)
                if name == want:
                    break
                lo, hi = (mid + 1, hi) if name < want else (lo, mid)
            else:
                continue
            offsets = names + total * (size + 4)
            fh.seek(offsets + mid * 4)
            at = struct.unpack(">I", fh.read(4))[0]
            if at & 0x80000000:
                fh.seek(offsets + total * 4 + (at & 0x7FFFFFFF) * 8)
                at = struct.unpack(">Q", fh.read(8))[0]
        with idx.with_suffix(".pack").open("rb") as fh:
            fh.seek(at)
            data = fh.read(64 * 1024)
        kind, i = (data[0] >> 4) & 7, 0
        while data[i] & 0x80:
            i += 1
        return zlib.decompressobj().decompress(data[i + 1 :], 64 * 1024) if kind == 1 else None
    return None


# -- the folders for the ticks -----------------------------------------------------------------
def is_out(path: str, left_out: frozenset[str] | set[str]) -> bool:
    """Is the file in one of the folders that stay out? They end with ``/``."""
    if not left_out:
        return False
    at = path.find("/")
    while at >= 0:
        if path[: at + 1] in left_out:
            return True
        at = path.find("/", at + 1)
    return False
