"""Looking inside archives, recognising logs, and the project file rules (F-15, F-16)."""

import gzip
import io
import json
import os
import tarfile
import zipfile
from pathlib import Path

import py7zr
import pytest

from lumina.files import archives, detect
from lumina.files.rules import Classifier, FileRules, RuleError, attachment_hint, matches, validate
from lumina.services.file_tree import build_tree

LOGCAT = "".join(
    f"12-17 10:15:{i % 60:02d}.123  1234  1250 I Uplink: tick {i}\n" for i in range(2000)
).encode()
LIMITS = archives.Limits()


def _tar_gz(files: dict[str, bytes], links: bool = False) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        if links:
            link = tarfile.TarInfo("passwd")
            link.type = tarfile.SYMTYPE
            link.linkname = "/etc/passwd"
            tar.addfile(link)
    return buf.getvalue()


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _7z(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with py7zr.SevenZipFile(buf, "w") as archive:
        for name, data in files.items():
            archive.writestr(data, name)
    return buf.getvalue()


def _write(tmp_path: Path, name: str, data: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


# --- What a file is ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "data", "kind"),
    [
        ("a.zip", _zip({"x": b"1"}), "zip"),
        ("a.bin", _zip({"x": b"1"}), "zip"),  # the bytes win over the name
        ("a.tgz", _tar_gz({"x": b"1"}), "tar.gz"),
        ("a.gz", _tar_gz({"x": b"1"}), "tar.gz"),  # a tar inside, whatever the name says
        ("a.log.gz", gzip.compress(b"hello"), "gz"),
        ("a.7z", _7z({"x": b"1"}), "7z"),
        ("a.rar", b"Rar!\x1a\x07\x01\x00" + b"\x00" * 20, "rar"),
        ("a.zip", b"this is not a zip", None),
        ("a.log", b"12-17 10:15:02.123 I x\n", None),
    ],
)
def test_archive_kind(name, data, kind):
    assert detect.archive_kind(name, data[: detect.HEAD_BYTES]) == kind


@pytest.mark.parametrize(
    "lines",
    [
        "12-17 10:15:02.123  1234  1250 I Uplink: tick\n" * 5,  # logcat threadtime
        "2026-12-17T10:15:02.123Z INFO scheduler started\n" * 5,  # ISO
        "Dec 17 10:15:02 host kernel: usb 1-1: new device\n" * 5,  # syslog
        "[    0.000000] Booting Linux on physical CPU 0x0\n" * 5,  # dmesg
        "E/Uplink( 1234): upload failed\n" * 5,  # logcat brief
        "(1702811702.123456) can0 1A3#DEADBEEF00112233\n" * 5,  # candump
        "ERROR something broke\nINFO all good\n" * 3,
    ],
)
def test_text_that_looks_like_a_log(lines):
    assert detect.sniff("trace.txt", lines.encode(), truncated=False).log


def test_text_and_binary_that_are_not_logs():
    prose = b"This document describes the release.\nIt has no time stamps.\n" * 5
    found = detect.sniff("notes.txt", prose, truncated=False)
    assert not found.log and not found.binary
    assert found.head[0] == "This document describes the release."
    assert detect.sniff("dump.bin", os.urandom(4096), truncated=True).binary
    assert detect.sniff("x.dlt", b"DLT\x01" + os.urandom(100), truncated=False).dlt
    assert detect.sniff("shot.png", b"\x89PNG\r\n\x1a\n", truncated=False).media == "image"


# --- Rules -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("*.log", "logs/app.log", True),
        ("*.log", "logs/app.LOG", True),  # case does not matter
        ("*.log", "app.log.1", False),
        ("*.log.[0-9]*", "app.log.1", True),
        ("logcat*", "logcat/logcat_main.txt", True),
        ("FS/", "bugreport/FS/data/x.xml", True),
        ("FS/", "FS.txt", False),
        ("logs/**/*.txt", "logs/a/b/c.txt", True),
        ("logs/**/*.txt", "logs/c.txt", True),
        ("logs/*.txt", "logs/a/c.txt", False),
        ("tombstones/", "dump.tar.gz!/tombstones/t0", True),  # through nested archives
    ],
)
def test_rule_matching(pattern, path, expected):
    assert matches(pattern, path) is expected


def test_classifier_order_and_reasons():
    c = Classifier(FileRules())
    log = {"binary": False, "log": True}
    assert c.classify("logcat/logcat_main.txt", 10, log).why == "name"  # name rule first
    assert c.classify("FS/system/x.log", 10, log).why == "excl"  # exclude beats include
    verdict = c.classify("notes/trace.txt", 10, log)
    assert (verdict.why, verdict.text, verdict.ticked) == ("log", "Looks like a log", True)
    assert c.classify("dump.bin", 10, {"binary": True}).text == "Binary, no decoder"
    assert c.classify("readme.txt", 10, {"binary": False, "head": ["hello"]}).why == "none"
    later = c.classify("screens/a.png", 10, {"binary": True, "media": "image"})
    assert (later.why, later.locked, later.ticked) == ("later", True, False)
    assert c.classify("empty.txt", 0, {"binary": False}).text == "Empty file"


def test_project_log_patterns_and_peek_switch():
    head = {"binary": False, "head": ["#42 boot ok", "#43 link up", "#44 link down"]}
    assert Classifier(FileRules()).classify("t.txt", 9, head).why == "none"
    custom = FileRules(log_patterns=(r"^#\d+ ",))
    assert (
        Classifier(custom).classify("t.txt", 9, head).text == "Looks like a log (project pattern)"
    )
    no_peek = FileRules(peek=False)
    assert Classifier(no_peek).classify("t.txt", 9, {"binary": False, "log": True}).why == "none"


def test_rules_are_validated():
    with pytest.raises(RuleError):
        validate({"log_patterns": ["("]})
    with pytest.raises(RuleError):
        validate({"include": [" "]})
    assert validate({"include": ["*.trace"]}).include == ("*.trace",)


def test_attachment_hints_before_download():
    rules = FileRules()
    assert attachment_hint("bugreport.zip", rules).tag == "Archive"
    assert attachment_hint("main.log", rules).tag == "Log"
    assert attachment_hint("can_trace.txt", rules).tag == "Text file"
    hint = attachment_hint("shot.png", rules)
    assert (hint.tag, hint.locked, hint.suggested) == ("Images: later", True, False)
    assert attachment_hint("diag.bin", rules).suggested is False


# --- Inventory and unpacking ----------------------------------------------------------------


def _bugreport() -> bytes:
    return _zip(
        {
            "logcat/main.txt": LOGCAT,
            "dmesg.txt": b"[    0.000000] Booting\n[    0.100000] ok\n",
            "tombstones.tar.gz": _tar_gz({"tombstone_00": b"*** crash ***\n" * 10}, links=True),
            "inner.7z": _7z({"deep/radio.log": LOGCAT}),
            "old.log.gz": gzip.compress(LOGCAT),
            "FS/system/lib/libx.so": os.urandom(500),
            "screens/a.png": b"\x89PNG\r\n\x1a\n" + os.urandom(50),
            "../evil.txt": b"zip slip",
            "/abs/evil.txt": b"absolute",
        }
    )


def test_inventory_lists_nested_archives_and_skips_unsafe_paths(tmp_path):
    path = _write(tmp_path, "bug.zip", _bugreport())
    inv = archives.inventory(path, "bug.zip", tmp_path / "cache", LIMITS)
    files = dict(archives.iter_files(inv["entries"]))
    assert set(files) == {
        "logcat/main.txt",
        "dmesg.txt",
        "tombstones.tar.gz!/tombstone_00",
        "inner.7z!/deep/radio.log",
        "old.log.gz!/old.log",
        "FS/system/lib/libx.so",
        "screens/a.png",
        "abs/evil.txt",  # the leading slash is dropped, so it stays inside
    }
    assert inv["skipped"] == 2  # "../evil.txt" and the symlink in the tar
    assert files["old.log.gz!/old.log"]["size"] == len(LOGCAT)
    assert files["inner.7z!/deep/radio.log"]["sniff"]["log"] is True
    assert inv["unpacked_size"] > 3 * len(LOGCAT)


def test_names_in_an_old_encoding_can_be_read_and_picked(tmp_path):
    raw = io.BytesIO()
    with tarfile.open(
        fileobj=raw, mode="w:gz", encoding="shift_jis", format=tarfile.GNU_FORMAT
    ) as tf:
        for name in ("ログ/メイン.log", "ログ/ラジオ.log", "ok.log"):
            info = tarfile.TarInfo(name)
            info.size = len(LOGCAT)
            tf.addfile(info, io.BytesIO(LOGCAT))
    path = _write(tmp_path, "pc.tar.gz", raw.getvalue())
    inv = archives.inventory(path, "pc.tar.gz", tmp_path / "cache", LIMITS)
    names = [name for name, _ in archives.iter_files(inv["entries"])]
    assert len(set(names)) == 3 and "ok.log" in names
    json.dumps(names, ensure_ascii=False).encode()  # no half characters: a page can show them
    wanted = {name: tmp_path / "out" / str(n) for n, name in enumerate(names)}
    written = archives.extract_members(path, "pc.tar.gz", inv, tmp_path / "cache", wanted, LIMITS)
    assert written == dict.fromkeys(names, len(LOGCAT))


@pytest.mark.parametrize("encoding", ["utf-16-le", "utf-16-be"])
def test_a_log_in_utf_16_becomes_utf_8(tmp_path, encoding):
    text = LOGCAT.decode().replace("\n", "\r\n") + "gerät ☃\r\n"
    stored = _write(tmp_path, "stored", ("\ufeff" + text).encode(encoding))
    before = stored.read_bytes()
    assert detect.sniff("log.txt", before[:4096], True).log
    path = tmp_path / "log.txt"
    archives.link_or_copy(stored, path)
    pieces = []
    assert archives.to_utf8(path, lambda: pieces.append(1))
    assert path.read_bytes() == text.encode() and pieces
    assert stored.read_bytes() == before  # the same file on the disk until now
    assert not archives.to_utf8(path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["log.txt", "stored"]
    for other in (b"\xff\xfe\x00\x00a\x00\x00\x00", b"\xff\xfe" + bytes(range(256)) * 20, b""):
        path.write_bytes(other)
        assert not archives.to_utf8(path)
        assert path.read_bytes() == other


def test_tree_marks_why_files_are_ticked(tmp_path):
    path = _write(tmp_path, "bug.zip", _bugreport())
    inv = archives.inventory(path, "bug.zip", tmp_path / "cache", LIMITS)
    tree = build_tree("bug.zip", inv, Classifier(FileRules()))
    assert tree is not None and tree["type"] == "archive"

    def leaves(node):
        if node["type"] == "file":
            yield node
        for child in node["children"]:
            yield from leaves(child)

    by_id = {n["id"]: n for n in leaves(tree)}
    # "logcat*" matches file names, not folders: this one is ticked by its first lines.
    assert by_id["logcat/main.txt"]["why_text"] == "Looks like a log"
    assert by_id["dmesg.txt"]["why"] == "name"
    assert by_id["inner.7z!/deep/radio.log"]["why_text"] == "Name rule: *.log"
    assert by_id["tombstones.tar.gz!/tombstone_00"]["ticked"] is False
    assert by_id["FS/system/lib/libx.so"]["why_text"] == "Excluded: FS/"
    assert by_id["screens/a.png"]["locked"] is True
    top_names = [n["name"] for n in tree["children"]]
    assert "logcat/" in top_names and "tombstones.tar.gz" in top_names


def test_extract_only_the_picked_members(tmp_path):
    path = _write(tmp_path, "bug.zip", _bugreport())
    cache = tmp_path / "cache"
    inv = archives.inventory(path, "bug.zip", cache, LIMITS)
    out = tmp_path / "out"
    wanted = {
        "logcat/main.txt": out / "main.txt",
        "tombstones.tar.gz!/tombstone_00": out / "t0",
        "inner.7z!/deep/radio.log": out / "radio.log",
        "old.log.gz!/old.log": out / "old.log",
    }
    written = archives.extract_members(path, "bug.zip", inv, cache, wanted, LIMITS)
    assert written["logcat/main.txt"] == len(LOGCAT)
    assert (out / "radio.log").read_bytes() == LOGCAT
    assert (out / "t0").read_bytes() == b"*** crash ***\n" * 10
    assert sorted(p.name for p in out.iterdir()) == ["main.txt", "old.log", "radio.log", "t0"]

    # The cache of nested archives can be cleaned: they are unpacked again when needed.
    for p in cache.iterdir():
        p.unlink()
    again = archives.extract_members(
        path, "bug.zip", inv, cache, {"inner.7z!/deep/radio.log": out / "r2.log"}, LIMITS
    )
    assert again == {"inner.7z!/deep/radio.log": len(LOGCAT)}


@pytest.mark.parametrize("name", ["logs.zip", "logs.tar.gz", "logs.7z"])
def test_unpacking_says_how_far_it_is_and_can_be_stopped(tmp_path, name):
    files = {"a.log": LOGCAT * 400, "b.log": LOGCAT * 400}
    make = {"logs.zip": _zip, "logs.tar.gz": _tar_gz, "logs.7z": _7z}[name]
    path = _write(tmp_path, name, make(files))
    inv = archives.inventory(path, name, tmp_path / "cache", LIMITS)
    seen: dict[str, int] = {}

    def copied(member: str, size: int) -> None:
        seen[member] = seen.get(member, 0) + size

    wanted = {f: tmp_path / "out" / f for f in files}
    archives.extract_members(path, name, inv, tmp_path / "cache", wanted, LIMITS, copied)
    assert seen == {f: len(data) for f, data in files.items()}

    class Stop(Exception):
        pass

    def stop(member: str, size: int) -> None:
        raise Stop

    with pytest.raises(Stop):
        archives.extract_members(path, name, inv, tmp_path / "cache", wanted, LIMITS, stop)


def test_extract_refuses_members_that_are_not_there(tmp_path):
    path = _write(tmp_path, "bug.zip", _bugreport())
    inv = archives.inventory(path, "bug.zip", tmp_path / "cache", LIMITS)
    with pytest.raises(archives.ArchiveError):
        archives.extract_members(
            path, "bug.zip", inv, tmp_path / "cache", {"../evil.txt": tmp_path / "x"}, LIMITS
        )


def test_a_file_bigger_than_declared_stops_unpacking(tmp_path):
    path = _write(tmp_path, "logs.tar.gz", _tar_gz({"big.log": LOGCAT}))
    inv = archives.inventory(path, "logs.tar.gz", tmp_path / "cache", LIMITS)
    entry = archives.find_member(inv, "big.log")
    assert entry is not None
    entry["size"] = 100  # as if the archive had lied about the size
    small = archives.Limits(max_file_bytes=1000)
    with pytest.raises(archives.ArchiveError, match="bigger than"):
        archives.extract_members(
            path, "logs.tar.gz", inv, tmp_path / "cache", {"big.log": tmp_path / "x"}, small
        )
    assert not (tmp_path / "x").exists()


def test_nesting_depth_and_entry_limits(tmp_path):
    data = b"12-17 10:15:02.123 I x\n" * 3
    for level in range(6):
        data = _zip({f"level{level}.zip" if level else "deep.log": data})
    path = _write(tmp_path, "nested.zip", data)
    inv = archives.inventory(path, "nested.zip", tmp_path / "cache", archives.Limits(max_depth=3))
    files = dict(archives.iter_files(inv["entries"]))
    (member, entry), *_ = files.items()
    assert member.count("!/") == 2
    assert "Nested more than 3 levels deep" in entry["error"]

    many = _write(tmp_path, "many.zip", _zip({f"f{i}.log": b"x" for i in range(50)}))
    inv = archives.inventory(many, "many.zip", tmp_path / "c2", archives.Limits(max_entries=10))
    assert inv["truncated"] is True and inv["entry_count"] == 10


def test_rar_and_damaged_archives_are_reported(tmp_path):
    rar = _write(tmp_path, "x.rar", b"Rar!\x1a\x07\x01\x00" + b"\x00" * 50)
    inv = archives.inventory(rar, "x.rar", tmp_path / "c", LIMITS)
    assert inv["error"] == "RAR archives are not supported yet"
    node = build_tree("x.rar", inv, Classifier(FileRules()))
    assert node is not None and node["type"] == "file" and node["id"] == ""

    damaged = _write(tmp_path, "d.zip", _zip({"a.log": LOGCAT})[:200])
    inv = archives.inventory(damaged, "d.zip", tmp_path / "c3", LIMITS)
    assert inv["error"]


def test_plain_file_inventory(tmp_path):
    path = _write(tmp_path, "main.log", LOGCAT)
    inv = archives.inventory(path, "main.log", tmp_path / "c", LIMITS)
    assert inv["kind"] == "file" and inv["sniff"]["log"] is True
    tree = build_tree("main.log", inv, Classifier(FileRules()))
    assert tree is not None and tree["id"] == "" and tree["ticked"] is True
