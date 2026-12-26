"""Comparing a log with a good run (harness/compare.py), without a database or a model. All logs
are made up."""

from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from lumina.harness import logindex as li
from lumina.harness.compare import Comparison, clock_text, compare, lines

GOOD, BAD = "/inputs/good.log", "/inputs/bad.log"
ZERO = 60.0  # seconds into a log: the call ends
Line = tuple[float, str]
STEPS: tuple[Line, ...] = (
    (-0.4, "I Telephony: hang up requested"),
    (0.0, "I Telephony: call 17 ended"),
    (0.13, "I AudioRoute: switch CALL -> SPEAKER starts"),
    (0.17, "I AudioRoute: mute MEDIA"),
    (0.40, "I AudioRoute: switch done in 272 ms"),
    (0.41, "I AudioService: unmute MEDIA"),
    (0.47, "I AudioHal: output stream active"),
)


def text(steps: Sequence[Line], start: datetime, noise: bool = True, until: float = 90) -> str:
    """A log with lines that come all the time, and the steps of one phone call in it."""
    found = [(ZERO + at, line) for at, line in steps]
    if noise:
        n = int((ZERO + until) * 5)
        found += [(i / 5 + 0.003, f"D GnssHal: position {i * 7} valid") for i in range(n)]
        found += [(i / 2 + 0.007, f"D CanBus: frame {i} rx") for i in range(n * 2 // 5)]
    return "".join(
        f"{(start + timedelta(seconds=at)).strftime('%m-%d %H:%M:%S.%f')[:-3]}  "
        f"100   200 {line[0]} {line[2:]}\n"
        for at, line in sorted(found)
    )


@pytest.fixture
def made(tmp_path: Path):
    def make(good: str, bad: str) -> li.LogIndex:
        inputs = tmp_path / "inputs"
        inputs.mkdir(exist_ok=True)
        (inputs / "good.log").write_text(good)
        (inputs / "bad.log").write_text(bad)
        li.build(inputs, tmp_path / "logs.sqlite")
        return li.LogIndex(tmp_path / "logs.sqlite")

    return make


def at(index: li.LogIndex, path: str, what: str) -> str:
    hits = [ln for ln in index.search(what, files=[path], limit=10)]
    return f"{path}:{hits[0].line_no}"


def run(index: li.LogIndex, what: str = "call 17 ended", **kw) -> Comparison:
    return compare(index, at(index, GOOD, what), at(index, BAD, what), **kw)


def told(c: Comparison) -> list[tuple[str, str]]:
    return [(d.kind, (d.problem or d.good)[0].text) for d in c.differences]


DAY1, DAY2 = datetime(2026, 5, 4, 9, 0), datetime(2026, 5, 6, 17, 30)


def test_two_runs_of_the_same_steps_are_the_same(made):
    """Another day, other ids and numbers, and lines that come all the time: no difference."""
    c = run(made(text(STEPS, DAY1), text(STEPS, DAY2)))
    assert c.differences == [] and c.notes == []
    assert c.same == c.kept[0] == c.kept[1] == len(STEPS)
    assert c.often == 2 and c.until == 60.0
    # Every line of the window is there, or in a gap between two rows.
    assert [r.what for r in c.rows if r.what != "gap"] == ["same"] * len(STEPS)
    for side, path in (("good_gap", GOOD), ("problem_gap", BAD)):
        seen = [r.good.line if path == GOOD else r.problem.line for r in c.rows if r.what == "same"]
        for r in c.rows:
            if (gap := getattr(r, side)) is not None:
                seen += range(gap[0], gap[1] + 1)
        side_ = c.good if path == GOOD else c.problem
        assert sorted(seen) == [s.line for s in side_.steps]
    assert all(r.often for r in c.rows if r.what == "gap")


def test_another_order_and_a_line_of_one_log(made):
    bad = [s for s in STEPS if "unmute" not in s[1] and "active" not in s[1]]
    bad += [(0.15, "I AudioService: unmute MEDIA"), (0.2, "W AudioRoute: still busy, 1 waiting")]
    c = run(made(text(STEPS, DAY1), text(bad, DAY2)))
    assert told(c) == [
        ("order", "AudioService: unmute MEDIA"),
        ("problem", "AudioRoute: still busy, 1 waiting"),
        ("good", "AudioHal: output stream active"),
    ]
    first = c.differences[0]
    assert [d.id for d in c.differences] == ["D1", "D2", "D3"]
    assert (first.good[0].at, first.problem[0].at) == (0.41, 0.15)
    # In the rows, both places say where the other one is.
    row = next(r for r in c.rows if r.what == "problem" and r.difference == "D1")
    assert row.other and row.other.line == first.good[0].line
    assert row.problem and row.problem.text == "AudioService: unmute MEDIA"


def test_a_step_that_took_longer(made):
    bad = [(at + 2.0 if at > 0.2 else at, line) for at, line in STEPS]
    c = run(made(text(STEPS, DAY1), text(bad, DAY2)))
    kinds = told(c)
    assert ("time", "AudioRoute: switch done in 272 ms") in kinds
    assert {k for k, _ in kinds} == {"time"}
    note = next(d.note for d in c.differences if "switch done" in d.good[0].text)
    assert note.startswith("0.230 s in the good run, 2.230 s with the problem, after the line of")


def test_how_often_and_what_stops(made):
    many = [(1 + i / 10, "W AudioHal: write failed, retry") for i in range(40)]
    good = text([*STEPS, *many[:4]], DAY1)
    bad = text([*STEPS, *many], DAY2)
    c = run(made(good, bad))
    assert [d.kind for d in c.differences] == ["often"]
    assert c.differences[0].note == "4 times in the good run, 40 with the problem"

    # A line that comes all the time in both logs and stops after the call.
    quiet = "\n".join(
        ln
        for ln in text(STEPS, DAY2).splitlines()
        if "CanBus" not in ln or not "17:31:05" <= ln[6:14] <= "17:31:59"
    )
    c = run(made(text(STEPS, DAY1), quiet))
    assert [d.kind for d in c.differences] == ["often"]
    assert "120 times in the good run, 10 with the problem, the last at +" in c.differences[0].note


def test_a_log_that_ends_early_misses_nothing(made):
    """What one log can't show any more is no difference."""
    late = (30.0, "I AudioService: MEDIA plays")
    c = run(made(text([*STEPS, late], DAY1), text(STEPS, DAY2, until=8)))
    assert c.differences == []
    assert c.until and 7 < c.until <= 8
    assert "bad.log ends +7." in c.notes[0]


def test_restart_and_a_clock_that_was_set(made):
    boot = "05-06 17:31:10.000  100   200 I boot: Booting Linux on physical CPU 0x0\n"
    bad = text(STEPS, DAY2).splitlines(keepends=True)
    cut = next(i for i, ln in enumerate(bad) if ln[6:14] == "17:31:10")
    c = run(made(text(STEPS, DAY1), "".join([*bad[:cut], boot, *bad[cut:]])))
    assert c.until and 9 < c.until <= 10
    assert "started again" in c.notes[0]

    ahead = text([], DAY2 + timedelta(days=2)).splitlines(keepends=True)
    c = run(made(text(STEPS, DAY1), "".join([*bad[:cut], *ahead[:200]])))
    assert "the clock was set to another time" in c.notes[0] and c.differences == []

    later = text([], DAY2 + timedelta(hours=-3)).splitlines(keepends=True)
    c = run(made(text(STEPS, DAY1), "".join([*bad[:cut], *later[:200]])))
    assert "or its clock was set back, at line" in c.notes[0]
    assert c.differences == []


def test_only_some_lines(made):
    bad = [*STEPS, (0.3, "I WifiScanner: roam to ap 4")]
    index = made(text(STEPS, DAY1), text(bad, DAY2))
    assert told(run(index)) == [("problem", "WifiScanner: roam to ap 4")]
    c = run(index, only="audio")
    assert c.differences == [] and c.only == "audio"
    # Also the step where the logs are lined up, although it doesn't match.
    assert c.kept == (6, 6)


def test_logs_without_times(made):
    good = "\n".join(["start", "open door", "light on", "close door", "light off", "end"])
    bad = "\n".join(["start", "open door", "close door", "light on", "end"])
    c = compare(made(good, bad), f"{GOOD}:1", f"{BAD}:1")
    assert c.until is None and not c.good.clock and c.good.steps[1].at is None
    assert told(c) == [("order", "light on"), ("good", "light off")] or told(c) == [
        ("order", "close door"),
        ("good", "light off"),
    ]


def test_too_many_lines_are_said(made, monkeypatch):
    from lumina.harness import compare as module  # noqa: PLC0415

    monkeypatch.setattr(module, "MAX_KEPT", 5)
    c = run(made(text(STEPS, DAY1), text(STEPS, DAY2)))
    assert c.until == pytest.approx(0.4) and max(c.kept) <= 5
    assert "too many lines" in c.notes[0] and "only until +0.400 s" in c.notes[0]


def test_two_lines_that_are_not_the_same_step(made):
    index = made(text(STEPS, DAY1), text(STEPS, DAY2))
    c = compare(index, at(index, GOOD, "call 17 ended"), at(index, BAD, "output stream"))
    assert any("don't say the same" in n for n in c.notes)


def test_what_is_refused(made):
    index = made(text(STEPS, DAY1), text(STEPS, DAY2))
    for good, bad, kw, why in (
        ("good.log", f"{BAD}:1", {}, "is not a line of a log"),
        (f"{GOOD}:999999", f"{BAD}:1", {}, "so there is no line 999999"),
        ("/inputs/none.log:1", f"{BAD}:1", {}, "No input file matches"),
        (f"{GOOD}:1", f"{BAD}:1", {"after": 4000}, "Compare up to 3600 seconds"),
        (f"{GOOD}:1", f"{BAD}:1", {"only": "("}, "not a valid regular expression"),
    ):
        with pytest.raises(li.LogQueryError, match=why):
            compare(index, good, bad, **kw)


def test_lines_with_their_times(made):
    index = made(text(STEPS, DAY1), text(STEPS, DAY2))
    zero = at(index, GOOD, "call 17 ended")
    n = int(zero.rsplit(":", 1)[1])
    found = lines(index, zero, n - 2, n + 1)
    assert [s.line for s in found] == [n - 2, n - 1, n, n + 1]
    assert found[2].at == 0.0 and found[0].at is not None and found[0].at < 0
    assert (clock_text(-0.258), clock_text(0.0), clock_text(None)) == ("−0.258", "+0.000", "")
