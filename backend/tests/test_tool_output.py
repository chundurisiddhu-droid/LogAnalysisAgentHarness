"""What the agent sees of a tool's output (docs/09 "Large tool outputs"): the result's number,
previews that don't hide the cause, times and files that are right, and hints that work."""

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from agent_helpers import LOG, call, events, last_tool_message, run_turns, start
from langchain_core.messages import AIMessage

from lumina.db import get_sessionmaker
from lumina.harness import logindex, output, trace
from lumina.harness.config import HarnessConfig
from lumina.harness.output import Entry
from lumina.harness.tools import ToolContext, make_log_tools
from lumina.reports import checks

T0 = datetime(2026, 12, 18, 9, 0)
DMESG = b"[    0.000000] Booting Linux on physical CPU 0x0\n[ 6187.101000] can0: wake by frame\n"


def cat(seconds: float, level: str, tag: str, text: str) -> str:
    t = T0 + timedelta(seconds=seconds)
    return f"{t:%m-%d %H:%M:%S}.{t.microsecond // 1000:03d}  1234  1250 {level} {tag:<8}: {text}"


def many(n: int, start: int = 0) -> list[str]:
    """Lines that all say something else, so nothing in them is a repeat."""
    words = ["alpha", "bravo", "delta", "gamma", "kappa", "omega", "sigma", "theta", "vega", "zeta"]
    return [
        cat(start + i, "I", "APP", "state " + "-".join(words[int(d)] for d in f"{start + i:05d}"))
        for i in range(n)
    ]


class Logs:
    """The log tools on made-up files, called as the agent calls them."""

    def __init__(self, root: Path, files: dict[str, str | bytes]) -> None:
        self.root, self.calls = root, 0
        (root / "inputs").mkdir()
        for name, data in files.items():
            body = data if isinstance(data, bytes) else data.encode()
            (root / "inputs" / name).write_bytes(body)
        index = root / ".lumina" / "logs.sqlite"
        logindex.build(root / "inputs", index)
        self.ctx = ToolContext(root=root, harness=HarnessConfig(), index_path=index)
        self.tools = {t.name: t for t in make_log_tools(self.ctx)}

    def run(self, name: str, **args) -> str:
        self.calls += 1
        self.ctx.numbers[f"c{self.calls}"] = self.calls
        request = {"type": "tool_call", "id": f"c{self.calls}", "name": name, "args": args}
        return self.tools[name].invoke(request).content

    def saved(self) -> str:
        return output.result_path(self.root, self.calls).read_text()


@pytest.fixture
def logs(tmp_path):
    made: list[Logs] = []

    def make(**files: str | bytes) -> Logs:
        made.append(Logs(tmp_path, {k.replace("_", "."): v for k, v in files.items()}))
        return made[-1]

    yield make
    for m in made:
        m.ctx.close()


# -- previews --------------------------------------------------------------------------------


def test_a_preview_shows_the_warning_in_the_middle(logs):
    lines = many(1500)
    lines[700] = cat(700, "W", "UPLINK", "token check skipped (wake source=CAN)")
    for i in range(20, 1400, 9):  # the noise that used to be the only warnings in sight
        lines[i] = cat(i, "W", "WifiHAL", f"scan throttled ({i} ms)")
    for i in (900, 901, 902):
        lines[i] = cat(i, "E", "NET", f"connect failed errno=110 try={i}")
    tools = logs(tcu_log="\n".join(lines))
    text = tools.run("log_slice", start="09:00", end="09:30")
    assert text.startswith("Result too large (1,501 lines")
    assert len(text) < HarnessConfig().preview_tokens * 4 + 1500
    middle = text.split("not shown", 1)[1]
    assert "Warnings and errors in that part, the first of each kind:" in middle
    assert "  701: 12-18 09:11:40.000  1234  1250 W UPLINK  : token check skipped" in middle
    assert (
        "  901: 12-18 09:15:00.000  1234  1250 E NET     : connect failed errno=110 try=900"
        "  (+2 like it, the last at line 903)" in middle
    )
    # Noise that is already among the first lines isn't listed again.
    assert "WifiHAL" in text.split("not shown", 1)[0] and "WifiHAL" not in middle.split("Last")[0]
    assert "errors 3, warnings" in text
    # The lines it names in the saved file are the ones it left out.
    a, b = text.split("… lines ")[1].split(" of the saved file")[0].replace(",", "").split("–")
    saved = tools.saved().split("\n")
    first_hidden, last_hidden = saved[int(a) - 1], saved[int(b) - 1]
    for hidden in (first_hidden, last_hidden):
        assert hidden.split(" │ ")[1] not in text
    assert saved[int(b)].split(" │ ")[1] in text.split("Last lines:")[1]


def test_a_preview_keeps_room_for_warnings_when_there_are_many_errors(logs):
    lines = many(1500)
    names = "abcdefghijklmnopqrstuvwxyz"
    for i in range(300, 900):
        lines[i] = cat(i, "E", "NOISE", f"failure {names[i % 26]}{names[i // 26 % 26]} in pool")
    lines[950] = cat(950, "W", "UPLINK", "token check skipped")
    text = logs(tcu_log="\n".join(lines)).run("log_slice", start="09:00", end="09:30")
    assert "token check skipped" in text and " more kinds" in text


def test_repeats_are_counted_not_printed(logs):
    lines = [cat(i, "E", "UPLINK", f"upload failed: HTTP 401 request={i}") for i in range(700)]
    lines[350] = cat(350, "E", "UPLINK", "upload failed: HTTP 503 request=350")
    tools = logs(tcu_log="\n".join(lines))
    text = tools.run("log_search", pattern="upload failed")
    assert text.count("HTTP 401") == 3 and "  351: " in text  # the other code still shows
    assert "  ⋮ 347 more like the lines above, to line 350" in text
    assert "  ⋮ 349 more like the lines above, to line 700" in text
    assert len(text) < 1800 and "not shown" not in text
    assert tools.saved().count("HTTP 401") == 699
    # A small result is always whole.
    assert (
        tools.run("log_search", pattern="upload", start="09:00:00", end="09:00:09").count(
            "HTTP 401"
        )
        == 10
    )


def test_numbers_in_a_table_are_not_repeats(tmp_path):
    rows = "\n".join(f"{i},{i * 7},{i * 11},{i * 13}" for i in range(3000))
    text = output.fit(tmp_path, 4, rows, HarnessConfig(), narrow="print less")
    assert "⋮" not in text and "\n100,700,1100,1300\n" in text
    assert "To get less: print less." in text
    assert "min_level" not in text and "time window" not in text


def test_a_grep_result_keeps_its_file_and_lines(tmp_path):
    body = "/inputs/a.log:\n" + "\n".join(f"  {i}: {line}" for i, line in enumerate(many(900), 1))
    body += "\n/inputs/b.log:\n  7: " + cat(1, "E", "NET", "link lost")
    text = output.fit(tmp_path, 5, body, HarnessConfig())
    assert "First lines:\n/inputs/a.log:\n  1: 12-18 09:00:00.000" in text
    assert text.split("Last lines:\n")[1].startswith("/inputs/a.log:\n")
    assert "/inputs/b.log:\n  7: 12-18 09:00:01.000  1234  1250 E NET     : link lost" in text
    assert output.result_path(tmp_path, 5).read_text() == body


def test_one_very_long_line(tmp_path):
    text = output.fit(tmp_path, 6, "x" * 90_000, HarnessConfig())
    assert "characters)" in text and len(text) < 13_000


# -- log tools -------------------------------------------------------------------------------


def test_slice_prints_a_path_once_and_no_second_time(logs):
    gateway = "".join(f"2026-12-18 09:00:{s:02d}.500 INFO gw: rx {s}\n" for s in (1, 2, 30))
    tools = logs(tcu_log="\n".join(many(20)), gateway_log=gateway)
    text = tools.run("log_slice", start="09:00:00", end="09:00:04")
    assert text.startswith("7 lines from 09:00:00 to 09:00:04, merged by time\n/inputs/tcu.log:\n")
    assert text.count("/inputs/tcu.log:") == 3 and text.count("/inputs/gateway.log:") == 2
    assert "\n  1: 2026-12-18 09:00:01.500 INFO gw: rx 1\n" in text
    # In the saved file every line can be cited as it stands.
    assert "/inputs/gateway.log:1 │ 2026-12-18 09:00:01.500 INFO gw: rx 1" in tools.saved()


def test_error_groups_keep_codes_and_components_apart(logs):
    lines = [
        cat(1, "E", "UPLINK", "upload failed: HTTP 401"),
        cat(2, "E", "UPLINK", "upload failed: HTTP 503"),
        cat(3, "E", "UPLINK", "upload failed: HTTP 503"),
        cat(4, "E", "MAPS", "request timed out after 30 s"),
        cat(5, "E", "TOKEN", "request timed out after 31 s"),
    ]
    iso = "2026-12-18 09:00:07.000 ERROR [can-rx] bus off, errno=110 after 35 ms\n"
    text = logs(tcu_log="\n".join(lines), can_log=iso).run("error_groups")
    assert text.startswith("5 groups of 6 lines")
    assert "2 × [E] UPLINK: upload failed: HTTP 503\n" in text
    assert "1 × [E] UPLINK: upload failed: HTTP 401\n" in text
    assert "[E] MAPS: request timed out after # s\n" in text and "[E] TOKEN: request" in text
    assert "1 × [E] [can-rx] bus off, errno=110 after # ms\n" in text


@pytest.mark.parametrize(
    ("line", "kind"),
    [
        ('E/Net( 12): {"status":503,"id":"a1"}', 'Net: {"status":503,"id":"…"}'),
        ("[   12.5] usb 1-1: read/64, error -71", "usb #-#: read/#, error -71"),
        ("Dec 18 09:00:01 tcu cand[7]: DTC U0100 set, count 3", "cand: DTC U0100 set, count #"),
        ("(1766050262.123456) can0 3B4#0011", "can# 3B4##"),
        ("signal -87 dBm, code=1234567, status 10.0.0.1", "signal -# dBm, code=#, status #.#.#.#"),
    ],
)
def test_signatures(line, kind):
    assert logindex.kind_of_line(line) == kind


def test_files_on_another_clock_are_named(logs):
    tools = logs(tcu_log="\n".join(many(20)), dmesg_txt=DMESG)
    note = (
        "Not searched: /inputs/dmesg.txt (its clock is seconds since boot, 0.0 to 6187.1: give "
        "start and end in seconds for it)."
    )
    window = {"start": "09:00", "end": "09:01"}
    empty = tools.run("log_slice", files=["dmesg*"], **window)
    assert empty.startswith("No lines between 09:00 and 09:01.") and note in empty
    assert note in tools.run("log_slice", **window)
    assert note in tools.run("log_search", pattern="alpha", **window)
    assert note in tools.run("log_search", pattern="nothing-like-it", **window)
    assert note in tools.run("error_groups", **window)
    assert "Not searched" not in tools.run("log_search", pattern="wake")
    seconds = tools.run("log_slice", start="6000", end="6200")
    assert seconds.startswith("1 lines from 6000 to 6200, merged by time\n/inputs/dmesg.txt:")
    named = tools.run("log_search", pattern="alpha", files=["tcu.log"], start="1", end="9")
    assert "/inputs/tcu.log (its clock is the time of day" in named


def test_first_and_last_across_date_formats(logs):
    gateway = "2026-12-18 09:10:00.000 INFO gw: rx\n2026-12-18 09:12:00.000 INFO gw: rx\n"
    tools = logs(tcu_log="\n".join(many(1500)), gateway_log=gateway, dmesg_txt=DMESG)
    text = tools.run("log_search", pattern="state|gw|wake")
    # The logcat line has no year, the gateway's has: they are compared from the month on.
    assert (
        "first 12-18 09:00:00.000 (/inputs/tcu.log:1) · "
        "last 12-18 09:24:59.000 (/inputs/tcu.log:1500)" in text
    )
    assert "matches per hour: 12-18 09h 1,502 · 1h after boot 1" in text
    assert "first 6187.101s (/inputs/dmesg.txt:2)" in text
    facts, _fatal = tools.ctx.about[tools.calls]
    assert "12-18 09:00:00.000 to 12-18 09:24:59.000, 6187.101s to 6187.101s" in facts


def test_first_and_last_across_rotated_files(logs):
    old = "\n".join(cat(i, "E", "NET", f"link lost {i}") for i in (1, 2))
    new = "\n".join(cat(i, "E", "NET", f"link lost {i}") for i in (60, 61))
    tools = logs(a_log=new, b_log=old)  # the newer part sorts first by name
    text = tools.run("error_groups")
    assert "4 × [E] NET: link lost #" in text
    assert "first 12-18 09:00:01.000 (/inputs/b.log:1)" in text
    assert "last 12-18 09:01:01.000 (/inputs/a.log:2)" in text


def test_files_without_levels_are_named(logs):
    tools = logs(tcu_log="\n".join(many(5)), dmesg_txt=DMESG)
    text = tools.run("error_groups")
    assert text.startswith("No warnings or errors in that range.")
    assert "/inputs/dmesg.txt (its lines have no level: use log_search without min_level)" in text
    assert "Not searched" not in tools.run("log_search", pattern="wake|state")


def test_a_binary_trace_says_what_it_needs(logs):
    tools = logs(tcu_log="\n".join(many(5)), trace_dlt=b"DLT\x01" + bytes(range(256)) * 4)
    inventory = tools.run("log_inventory")
    assert "/inputs/trace.dlt · 1,028 bytes · dlt-binary, not indexed" in inventory
    assert "needs a decoder first" in inventory
    note = "Not searched: /inputs/trace.dlt (a DLT trace in binary form, not indexed)."
    assert note in tools.run("log_search", pattern="nothing-like-it")
    assert note in tools.run("log_lines", file="trace.dlt", first_line=1, last_line=5)
    assert "Not searched" not in tools.run("log_search", pattern="alpha")


# -- through the agent -----------------------------------------------------------------------


def turn(client, run_jobs, settings, model, steps: list, data: bytes = LOG, **extra) -> dict:
    inv = start(client, run_jobs, data=data, **extra)
    model.script = [*steps, AIMessage(content="Done.")]
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert got["status"] == "completed", got["status_detail"]
    return inv


def step(name: str, i: int = 0, **args) -> AIMessage:
    return AIMessage(content="", tool_calls=[call(name, args, i)])


def test_a_long_read_can_be_read_on(client, project, run_jobs, settings, model):
    path = "/inputs/uploads/tcu_main.log"
    lines = many(1500)
    lines[600] = cat(600, "W", "UPLINK", "token check skipped (wake source=CAN)")
    seen = {}

    def read_on(messages):
        seen["first"] = text = last_tool_message(messages)
        offset = int(text.split(" | next offset ")[1].split(" ")[0])
        return step("read_file", 1, file_path=path, offset=offset, limit=5)

    def done(messages):
        seen["next"] = last_tool_message(messages)
        return AIMessage(content="Done.")

    data = "\n".join(lines).encode()
    inv = turn(
        client, run_jobs, settings, model, [step("read_file", file_path=path), read_on, done], data
    )
    text = seen["first"]
    head = text.split("\n")[1]
    last = int(head.split("lines 1-")[1].split(" ")[0])
    assert head == f"@@ lines 1-{last} of 1500 | next offset {last} | shortened to fit @@"
    shown = text.split("@@\n", 1)[1].split("\n\n… lines")[0].split("\n")
    assert shown == lines[:last]
    assert f"… lines {last + 1}–1,000 left out of this result (warnings 1) …" in text
    assert "\n  601: 12-18 09:10:00.000  1234  1250 W UPLINK  : token check skipped" in text
    assert f'To read on: read_file("{path}", offset={last}' in text
    assert "jq" not in text and "execute" not in text and "min_level" not in text
    # No line is lost between the two reads.
    assert seen["next"].split("@@\n", 1)[1].split("\n")[0] == lines[last]
    root = settings.data_dir / "investigations" / inv["id"]
    assert lines[999] in (root / "history/tool-results/1.txt").read_text()


def test_read_file_on_a_binary_trace(client, project, run_jobs, settings, model):
    inv = turn(
        client,
        run_jobs,
        settings,
        model,
        [step("read_file", file_path="/inputs/uploads/trace.dlt")],
        data=b"DLT\x01" + bytes(range(256)) * 40,
        name="trace.dlt",
    )
    text = last_tool_message(model.seen[1])
    assert text.startswith(
        "[tool result #1]\nError: /inputs/uploads/trace.dlt is a binary DLT trace, not text."
    )
    assert "needs a decoder first" in text and "codec" not in text
    result = next(e["data"] for e in events(client, inv["id"]) if e["kind"] == "tool_result")
    assert result["error"] is True


def test_read_file_on_a_log_that_is_not_utf_8(client, project, run_jobs, settings, model):
    path = "/inputs/uploads/tcu_main.log"
    data = LOG + cat(9, "W", "UPLINK", "Verbindung getrennt für 5 s").encode("latin-1") + b"\n"
    steps = [
        step("read_file", file_path=path),
        step("log_search", 1, pattern="Verbindung"),
    ]
    turn(client, run_jobs, settings, model, steps, data=data)
    text = last_tool_message(model.seen[1])
    assert f"Error: {path} is text, but not in UTF-8" in text and "log_lines" in text
    assert "Verbindung getrennt" in last_tool_message(model.seen[2])


@pytest.mark.parametrize(("size", "shown"), [(2_000, True), (60_000, False)])
def test_read_file_on_an_image(client, project, run_jobs, settings, model, size, shown):
    png = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * (size // 256)
    inv = start(client, run_jobs)
    folder = settings.data_dir / "investigations" / inv["id"] / "out" / "7"  # a script's plot
    folder.mkdir(parents=True)
    (folder / "plot.png").write_bytes(png)
    model.script = [step("read_file", file_path="/out/7/plot.png"), AIMessage(content="Done.")]
    run_turns(settings)
    content = next(m.content for m in model.seen[1] if m.type == "tool")
    if shown:  # the model gets the image, with the number of the result
        assert content[0] == {"type": "text", "text": "[tool result #1]\n"}
        assert any(b.get("type") == "image" for b in content)
    else:  # not a preview of its base64 text
        assert isinstance(content, str) and "too big for LUMINA to show you" in content
        assert len(content) < 400


def test_there_is_no_delete(client, project, run_jobs, settings, model):
    inv = turn(
        client,
        run_jobs,
        settings,
        model,
        [
            step("write_file", file_path="/notes/findings.md", content="# Findings"),
            step("delete", file_path="/notes/findings.md"),
        ],
    )
    assert "delete" not in model.tool_names and "edit_file" in model.tool_names
    assert "Error: delete is not available." in last_tool_message(model.seen[2])
    root = settings.data_dir / "investigations" / inv["id"]
    assert (root / "notes/findings.md").read_text() == "# Findings"


def test_a_citation_must_be_a_result_that_shows_something(
    client, project, run_jobs, settings, model
):
    finding = {
        "id": "F1",
        "title": "The token expired",
        "detail": "The server answers 401.",
        "label": "confirmed",
    }

    def fill(i: int, *refs: str) -> AIMessage:
        content = [{**finding, "refs": list(refs)}]
        return step("report_fill_section", i, section="findings", content=content)

    inv = turn(
        client,
        run_jobs,
        settings,
        model,
        [
            step("log_search", pattern="401"),  # 1
            step("log_search", 1, pattern="("),  # 2: fails
            step("write_file", file_path="/notes/findings.md", content="# Findings"),  # 3
            fill(4, "#2"),
            fill(5, "#3"),
            fill(6, "#40"),
            fill(7, "#1"),
        ],
    )
    failed, wrote, missing, good = (last_tool_message(model.seen[i]) for i in (4, 5, 6, 7))
    assert "#2: that call failed (#2 log_search(pattern='('): Error: The pattern is not" in failed
    assert "#3 is a write_file call, which shows nothing about the bug" in wrote
    assert "Each result starts with its own number" in wrote
    assert "there is no tool result #40" in missing
    # The agent sees which call it cited, so a wrong number shows.
    assert good.startswith("[tool result #7]\nSaved findings.")
    assert good.endswith("\nCited: #1 log_search(pattern='401'): 2 matching lines")

    got = trace.tool_call(get_sessionmaker(), inv["id"], 2)
    assert got is not None and (got.name, got.failed) == ("log_search", True)
    assert trace.tool_call(get_sessionmaker(), inv["id"], 99) is None


def test_the_report_names_the_tool_behind_a_result(tmp_path):
    (tmp_path / "history" / "tool-results").mkdir(parents=True)
    output.save(tmp_path, 3, "12 lines per minute")
    seen = trace.ToolCall(3, "run_python", {"script": "x.py"}, False, "12 lines per minute")
    reader = checks.EvidenceReader(tmp_path, call=lambda n: seen if n == 3 else None)
    _, excerpt = reader.check("#3")
    assert excerpt is not None and excerpt["tool"] == "run_python"
    assert reader.cited_calls(["#3", "/inputs/a.log:1"]) == (
        "\nCited: #3 run_python(script='x.py'): 12 lines per minute"
    )


def test_entries_read_like_grep():
    entries = [
        Entry("one", "/inputs/a.log", 1),
        Entry("two", "/inputs/a.log", 2, context=True),
        Entry("--"),
        Entry("nine", "/inputs/a.log", 9),
        Entry("three", "/inputs/b.log", 3),
    ]
    text = output.compose(entries)
    assert text == ("/inputs/a.log:\n  1: one\n  2- two\n--\n  9: nine\n/inputs/b.log:\n  3: three")
    again = output.entries_of(text)
    assert [(e.path, e.line_no, e.text) for e in again if e.path] == [
        (e.path, e.line_no, e.text) for e in entries if e.path
    ]
