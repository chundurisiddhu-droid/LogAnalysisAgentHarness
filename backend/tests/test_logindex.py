"""The log index and the log tools, without a database."""

from pathlib import Path

import pytest

from lumina.harness import logindex as li
from lumina.harness.config import HarnessConfig
from lumina.harness.tools import ToolContext, make_log_tools

MAIN = """\
12-10 08:02:11.402  1234  1250 I UPLINK  : session start id=42
12-10 08:02:12.000  1234  1250 W UPLINK  : retry 1 after 500 ms
12-10 10:14:02.100  1234  1251 E UPLINK  : HTTP 401 token expired 0xdeadbeef
12-10 10:14:03.100  1234  1251 E AndroidRuntime: FATAL EXCEPTION: main
12-10 10:14:03.101  1234  1251 E AndroidRuntime: java.lang.IllegalStateException: token missing
12-10 10:14:03.102  1234  1251 E AndroidRuntime: \tat com.demo.Token.check(Token.java:212)
12-10 10:14:03.103  1234  1251 E AndroidRuntime: \tat com.demo.Uplink.run(Uplink.java:88)
12-10 10:15:02.100  1234  1251 E UPLINK  : HTTP 401 token expired 0xfeedbeef
"""
DMESG = """\
[    0.000000] Booting Linux on physical CPU 0x0
[   12.345678] usb 1-1: new high-speed USB device number 2
[   13.000001] EXT4-fs error (device sda1): bad block
[    0.000000] Booting Linux on physical CPU 0x0
[    1.500000] usb 1-1: reset
"""
SYSLOG = """\
Dec 10 10:14:01 tcu scheduler[77]: job upload queued
Dec 10 10:14:05 tcu scheduler[77]: ERROR job upload never started
"""
ISO = """\
2026-12-10T10:13:59.500Z INFO  gateway: token refresh skipped (wake source=CAN)
2026-12-10T10:14:00.000Z WARN  gateway: token age 3601 s
plain continuation line
"""


@pytest.fixture
def index(tmp_path: Path) -> li.LogIndex:
    inputs = tmp_path / "inputs"
    (inputs / "ticket").mkdir(parents=True)
    (inputs / "ticket" / "main.log").write_text(MAIN)
    (inputs / "ticket" / "dmesg.txt").write_text(DMESG)
    (inputs / "syslog").write_text(SYSLOG)
    (inputs / "gateway.log").write_text(ISO)
    (inputs / "blob.bin").write_bytes(b"\x00\x01\x02" * 100)
    (inputs / "manifest.json").write_text("[]")
    (inputs / "ticket.md").write_text("# not a log")
    path = tmp_path / ".lumina" / "logs.sqlite"
    li.build(inputs, path)
    assert li.is_current(inputs, path)
    (inputs / "syslog").write_text(SYSLOG + SYSLOG)
    assert not li.is_current(inputs, path)
    (inputs / "syslog").write_text(SYSLOG)
    li.build(inputs, path)
    return li.LogIndex(path)


def test_formats_clocks_and_sessions(index):
    files = {f.path: f for f in index.files()}
    assert set(files) == {
        "/inputs/blob.bin",
        "/inputs/gateway.log",
        "/inputs/syslog",
        "/inputs/ticket/dmesg.txt",
        "/inputs/ticket/main.log",
    }
    assert files["/inputs/blob.bin"].kind == "binary"
    main = files["/inputs/ticket/main.log"]
    assert (main.format, main.lines, main.levels) == ("logcat", 8, {"I": 1, "W": 1, "E": 6})
    assert main.first_ts == "0000-12-10 08:02:11.402000"
    dmesg = files["/inputs/ticket/dmesg.txt"]
    assert (dmesg.format, dmesg.clock, dmesg.sessions) == ("kernel", "uptime", 2)
    assert files["/inputs/syslog"].format == "syslog"
    gw = files["/inputs/gateway.log"]
    assert gw.format == "iso" and gw.levels == {"I": 1, "W": 1}


def test_search_with_windows_levels_and_files(index):
    hits = index.search("token expired", start="10:14", end="10:14")
    assert [(h.path, h.line_no) for h in hits] == [("/inputs/ticket/main.log", 3)]
    assert hits[0].when() == "12-10 10:14:02.100"
    # A window with a date compares the date where the log has one, and only the
    # month and day where it doesn't (logcat has no year).
    both = index.search("token", start="2026-12-10 10:13:00", end="2026-12-10 10:14:30")
    assert {h.path for h in both} == {"/inputs/gateway.log", "/inputs/ticket/main.log"}
    assert [h.line_no for h in index.search("usb", start="12", end="20")] == [2]
    assert [h.line_no for h in index.search("job", files="syslog", min_level="E")] == [2]
    assert index.search("TOKEN", ignore_case=False) == []
    with pytest.raises(li.LogQueryError, match="No input file matches"):
        index.search("x", files="nope.log")
    with pytest.raises(li.LogQueryError, match="Can't read the time"):
        index.search("x", start="yesterday")
    with pytest.raises(li.LogQueryError, match="regular expression"):
        index.search("(")


def test_slice_merges_files_by_time(index):
    lines = index.slice(start="12-10 10:13:59", end="12-10 10:14:06")
    assert [(ln.path.rsplit("/", 1)[-1], ln.line_no) for ln in lines] == [
        ("gateway.log", 1),
        ("gateway.log", 2),
        ("gateway.log", 3),  # a line without a time keeps the one before
        ("syslog", 1),
        ("main.log", 3),
        ("main.log", 4),
        ("main.log", 5),
        ("main.log", 6),
        ("main.log", 7),
        ("syslog", 2),
    ]


def test_helpers():
    assert li.literal_hint("HTTP 40[13] token") == "http 40"
    assert li.literal_hint("a|b") is None
    assert li.literal_hint("tokens?x") == "token"
    assert li.signature("HTTP 401 token expired 0xfeedbeef id='abc' try 7") == (
        "HTTP 401 token expired <hex> id='…' try #"
    )


def test_log_tools(tmp_path, index):
    ctx = ToolContext(root=tmp_path, harness=HarnessConfig(), index_path=index.path)
    tools = {t.name: t for t in make_log_tools(ctx)}

    def run(name, args):
        return (
            tools[name]
            .invoke({"type": "tool_call", "id": f"c-{name}", "name": name, "args": args})
            .content
        )

    inventory = run("log_inventory", {})
    assert (
        "/inputs/ticket/main.log · 8 lines · logcat · 12-10 08:02:11.402 → 12-10 10:15:02.100"
        in inventory
    )
    assert (
        "/inputs/ticket/dmesg.txt · 5 lines · kernel · 0.000s → 13.000s since boot · "
        "2 boot sessions" in inventory
    )
    assert "/inputs/blob.bin · 300 bytes · binary, not indexed" in inventory

    groups = run("error_groups", {"min_level": "E"})
    assert groups.startswith("6 groups of 7 lines")
    assert "2 × [E] UPLINK: HTTP 401 token expired <hex>" in groups
    assert "first 12-10 10:14:02.100 (/inputs/ticket/main.log:3)" in groups

    traces = run("stacktraces", {})
    assert traces.startswith("1 stack traces, 1 different\n\n× 1 · first at 12-10 10:14:03.100")
    assert "\n/inputs/ticket/main.log:\n  4: " in traces and "\n  7: " in traces

    ctx_search = run("log_search", {"pattern": "IllegalState", "context": 1})
    assert ctx_search.startswith("1 matching lines\n/inputs/ticket/main.log:\n  4- 12-10 10:14")
    assert "\n  5: 12-10 10:14:03.101" in ctx_search and "\n  6- " in ctx_search

    none = run("log_search", {"pattern": "never-there"})
    assert "doesn't prove" in none
    assert run("log_lines", {"file": "main.log", "first_line": 3, "last_line": 3}).startswith(
        "/inputs/ticket/main.log:\n  3: 12-10 10:14:02.100"
    )
    assert run("log_lines", {"file": "*.log", "first_line": 1, "last_line": 2}).startswith("Error")
    index.close()


def test_building_says_how_far_it_is(tmp_path, monkeypatch):
    monkeypatch.setattr(li, "BATCH", 10)
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    (inputs / "a.log").write_text(SYSLOG * 20)
    (inputs / "b.txt").write_text("no time stamp in this one\n" * 95)
    seen: list[tuple[str, int, int, int]] = []
    li.build(
        inputs,
        tmp_path / "logs.sqlite",
        lambda p: seen.append((p.file, p.number, p.done, p.lines)),
    )
    size = len(SYSLOG) * 20
    assert seen[0] == ("/inputs/a.log", 1, 0, 0)
    assert ("/inputs/b.txt", 2, size, 40) in seen
    # Lines without a time stamp are written in batches too: a big file isn't kept in memory.
    in_b = [done for file, _, done, _ in seen if file == "/inputs/b.txt"]
    assert len(in_b) >= 9 and in_b == sorted(in_b)
    index = li.LogIndex(tmp_path / "logs.sqlite")
    assert [f.lines for f in index.files()] == [40, 95]
    index.close()


@pytest.mark.parametrize("when", ["reading", "sorting"])
def test_a_build_can_be_stopped(tmp_path, monkeypatch, when):
    monkeypatch.setattr(li, "BATCH", 10)
    monkeypatch.setattr(li, "CHECK_STEPS", 50)
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    (inputs / "a.log").write_text(SYSLOG * 200)

    class Stop(Exception):
        pass

    def progress(p: li.Progress) -> None:
        if (p.done == p.total) == (when == "sorting") and p.done:
            raise Stop

    with pytest.raises(Stop):
        li.build(inputs, tmp_path / "logs.sqlite", progress)
    assert [p.name for p in tmp_path.iterdir()] == ["inputs"]
