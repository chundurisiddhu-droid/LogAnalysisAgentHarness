"""The good run: tools that compare a log with a log of a run that worked (docs/09).

People mark a file as a good run, at the start or later (``services/good_runs.py``). Then the
agent can use three tools (the one flow always has them, and without a good run they say so):

- ``compare_runs`` puts both logs side by side and numbers what is different (``compare.py``).
  No model is needed for that. Sub-agents have it too.
- ``compare_findings`` takes the agent's reading of it: the first difference, what follows from
  it, and what has nothing to do with it. People see it in the conversation, in the side panel
  and on the page with both logs side by side.
- ``skip_good_run`` says why a good run can't be compared.

What the agent found is ``/notes/good-run.json``. Only these tools write it, and LUMINA copies it
into the report, so the agent doesn't write it twice.
"""

import json
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Annotated, Any

from langchain_core.tools import BaseTool, InjectedToolCallId, tool
from pydantic import BaseModel, ConfigDict, Field

from lumina.fta.tree import lock_for
from lumina.harness import compare
from lumina.harness.compare import KINDS, Comparison, Difference, Step, clock_text
from lumina.harness.logindex import LogQueryError
from lumina.harness.output import Entry
from lumina.harness.tools import ToolContext
from lumina.reports.checks import Checked, EvidenceReader, language_problems
from lumina.reports.good_run import KEY, refs_of

FILE = "notes/good-run.json"
RAW = ".lumina/compare"  # each compare_runs result, for compare_findings
SHOWN = 3  # lines of one difference in a result
KEPT_LINES = 20  # of one difference in what the agent found
NOT_LOOKED = 60  # named; the others are counted
MAIN_ONLY = ("compare_findings", "skip_good_run")
NO_GOOD_RUN = "no log is marked as a good run, so there is nothing to compare."
NO_FAILURE = "there is no log of the failure, so there is nothing to compare the good run with."


class _M(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class RunStep(_M):
    step: str = Field(min_length=1, max_length=200, description="What happens, in a few words.")
    good: int | None = Field(default=None, description="Its line number in the good run.")
    problem: int | None = Field(
        default=None, description="Its line number in the log with the problem; null: none."
    )
    good_note: str = Field(default="", max_length=120, description="Optional: 'after the switch'.")
    problem_note: str = Field(default="", max_length=120)


class Found(_M):
    differences: list[str] = Field(
        min_length=1, max_length=200, description="Ids from compare_runs, the main one first."
    )
    title: str = Field(min_length=1, max_length=300, description="What is different, one sentence.")
    why: str = Field(
        min_length=1,
        max_length=1_000,
        description="One or two short sentences: what each log shows, or why it is set aside.",
    )


# --- What the agent found ----------------------------------------------------------------------


def load(root: Path) -> dict[str, Any]:
    """``comparisons``: one for each pair of logs. ``skipped``: good runs that don't fit."""
    try:
        data = json.loads((root / FILE).read_text(encoding="utf-8"))
        return {"comparisons": list(data["comparisons"]), "skipped": list(data["skipped"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {"comparisons": [], "skipped": []}


def _save(root: Path, data: dict[str, Any]) -> None:
    path = root / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def name_of(path: str) -> str:
    return path.rsplit("/", 1)[-1]


def _place(path: str, step: Step, note: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {"line": step.line, "at": step.at, "ref": f"{path}:{step.line}"}
    return {**out, "note": note} if note else out


def _raw(d: Difference, good: str, problem: str) -> dict[str, Any]:
    def lines(path: str, steps: list[Step]) -> list[dict[str, Any]]:
        return [{**_place(path, s), "text": s.text[:300]} for s in steps[:KEPT_LINES]]

    return {
        "id": d.id,
        "kind": d.kind,
        "note": d.note,
        "good": lines(good, d.good),
        "problem": lines(problem, d.problem),
    }


# --- The tools ---------------------------------------------------------------------------------


def _line(who: str, path: str, step: Step) -> Entry:
    at = f"{clock_text(step.at)} s " if step.at is not None else ""
    return Entry(f"  {who} {at}{path}:{step.line} {step.text[:300]}", level=step.level)


def _shown(c: Comparison) -> list[Entry]:
    out: list[Entry] = []
    for d in c.differences:
        note = f" · {d.note}" if d.note else ""
        out.append(Entry(f"{d.id} · {KINDS[d.kind]}{note}", level=""))
        for who, side, steps in (("good run", c.good, d.good), ("problem ", c.problem, d.problem)):
            out += [_line(who, side.path, s) for s in steps[:SHOWN]]
            if len(steps) > SHOWN:
                last = steps[-1]
                until = f", the last at {side.path}:{last.line}"
                out.append(Entry(f"  {who} … and {len(steps) - SHOWN:,} more{until}", level=""))
    return out


def _head(c: Comparison, number: int) -> str:
    until = f"{clock_text(-c.before)} to {clock_text(c.until)} s" if c.until is not None else ""
    lines = [
        f"{len(c.differences):,} differences between the good run {c.good.path}:{c.good.line} "
        f"and the log with the problem {c.problem.path}:{c.problem.line}. "
        + (
            "Times count from these two lines."
            if c.good.clock and c.problem.clock
            else "At least one of the logs has no times, so only the order was compared."
        ),
        f"Compared{f' {until}' if until else ''}: {c.kept[0]:,} lines of the good run, "
        f"{c.kept[1]:,} with the problem; {c.same:,} are the same step in both. "
        f"Left out: {c.often:,} kinds of lines that come all the time in both"
        + (f", and every line without {c.only!r}" if c.only else "")
        + ".",
        *(f"Note: {n}" for n in c.notes),
    ]
    if c.differences:
        lines.append(
            "Most differences between two runs have nothing to do with a bug. A line that is only "
            "in one log proves nothing on its own."
        )
    if number:
        lines.append(f"compare_findings takes this result as comparison {number}.")
    return "\n".join(lines)


def make_compare_runs(ctx: ToolContext) -> BaseTool:
    @tool(parse_docstring=True)
    def compare_runs(
        good: str,
        problem: str,
        seconds: float = compare.AFTER,
        seconds_before: float = compare.BEFORE,
        only: str | None = None,
        looking_for: str | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Compare a log with a good run: a log of the same steps from a run that worked.

        Lines both logs up at the same step and numbers what is different after it: another
        order, a line that only one log has, a step that took longer, a line that comes much
        more often. Values, ids and times inside the lines are ignored, and lines that come all
        the time in both logs are left out. Find the step first (log_search with both files):
        the last one that surely went well in both, such as the user's action or the call's end.

        Args:
            good: The line of that step in the good run, as /inputs/<file>:<line>.
            problem: The line of the same step in the log with the problem.
            seconds: How long to compare after that step (default 60).
            seconds_before: How long before it (default 1).
            only: Compare only lines that match this regular expression, for example
                "Audio|MediaPlayer". For logs with too many other differences.
            looking_for: One sentence: what you hope to find or settle with this call.
        """
        try:
            (good_path, _), (problem_path, _) = compare.cited(good), compare.cited(problem)
            if good_path not in ctx.good_runs:
                raise LogQueryError(
                    f"{good_path} is not marked as a good run. Good runs: "
                    f"{', '.join(ctx.good_runs) or 'none'}."
                )
            if problem_path in ctx.good_runs:
                raise LogQueryError(
                    f"{problem_path} is a good run too. Give a line of the log with the problem."
                )
            c = compare.compare(
                ctx.index, good, problem, before=seconds_before, after=seconds, only=only or ""
            )
        except LogQueryError as exc:
            return f"Error: {exc}"
        n = ctx.number(tool_call_id)
        folder = ctx.root / RAW
        folder.mkdir(parents=True, exist_ok=True)
        n = n or 1 + max((int(p.stem) for p in folder.glob("*.json")), default=0)
        kept = {
            "good": {"path": c.good.path, "line": c.good.line},
            "problem": {"path": c.problem.path, "line": c.problem.line},
            "before": c.before,
            "after": c.after,
            "only": c.only,
            "until": c.until,
            "differences": [_raw(d, c.good.path, c.problem.path) for d in c.differences],
        }
        (folder / f"{n}.json").write_text(json.dumps(kept), encoding="utf-8")
        body = _shown(c) or [Entry("No differences in the lines that were compared.", level="")]
        ctx.about[n] = (f"{len(c.differences):,} differences between two logs", False)
        return ctx.fit(
            tool_call_id,
            body,
            title=_head(c, n),
            narrow="fewer seconds, a later step in both logs, or only",
        )

    return compare_runs


def make_good_run_tools(
    ctx: ToolContext, turn: int, on_change: Callable[[dict[str, Any]], None]
) -> list[BaseTool]:
    """The tools of the main agent. ``on_change`` hears what the agent found."""

    @tool(parse_docstring=True)
    def compare_findings(
        comparison: int,
        lined_up_at: str,
        summary: str,
        steps: list[RunStep],
        first: Found | None = None,
        follows: list[Found] | None = None,
        set_aside: list[Found] | None = None,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Say what a comparison with the good run shows. The engineers see it at once, with
        both logs side by side, and LUMINA copies it into the report.

        Read the lines and the code behind them first. Put differences that belong together
        into one item. Differences you name nowhere are listed as "Not looked at", which is
        better than a guess. Calling it again for the same two logs replaces what you said.

        Args:
            comparison: The number of the compare_runs result.
            lined_up_at: The step where both logs are lined up, in a few words: "the call ends".
            summary: One or two sentences for the engineers: what is different first, and what
                it leads to.
            steps: 3 to 8 steps that show it, in their order in the good run, with the line
                number in each log. The first difference is one of them.
            first: The first difference that matters for the bug. Leave it out if none does.
            follows: What follows from it.
            set_aside: What has nothing to do with the bug, and why (another service, not on the
                path in the code, also different in healthy periods).
        """
        path = ctx.root / RAW / f"{comparison}.json"
        if not path.is_file():
            return f"Error: #{comparison} is not a compare_runs result."
        raw = json.loads(path.read_text(encoding="utf-8"))
        good, problem = raw["good"]["path"], raw["problem"]["path"]
        if good not in ctx.good_runs:
            return f"Error: {good} is not marked as a good run any more."
        problems: list[str] = []
        known = {d["id"]: d for d in raw["differences"]}
        used: dict[str, str] = {}

        def item(found: Found, where: str) -> dict[str, Any]:
            ds = []
            for ref in found.differences:
                key = ref.strip().upper()
                if key not in known:
                    problems.append(f"{where}: there is no difference {ref} in #{comparison}")
                elif key in used:
                    problems.append(f"{where}: {key} is already in {used[key]}")
                else:
                    used[key] = where
                    ds.append(known[key])
            return {
                "title": found.title,
                "why": found.why,
                "kind": ds[0]["kind"] if ds else "",
                "good": _lines(ds, "good"),
                "problem": _lines(ds, "problem"),
            }

        out: dict[str, Any] = {
            "comparison": comparison,
            "turn": turn,
            **{k: raw[k] for k in ("good", "problem", "before", "after", "only", "until")},
            "lined_up_at": lined_up_at.strip(),
            "summary": summary.strip(),
            "first": item(first, "first") if first else None,
            "follows": [item(f, f"follows.{i}") for i, f in enumerate(follows or [])],
            "set_aside": [item(f, f"set_aside.{i}") for i, f in enumerate(set_aside or [])],
        }
        for text, where in ((out["lined_up_at"], "lined_up_at"), (out["summary"], "summary")):
            if not text:
                problems.append(f"{where}: is empty")
        out["steps"] = _steps(ctx, raw, steps, out["first"], problems)
        problems += language_problems("compare_findings", out)
        if problems:
            return "Error: not saved.\n- " + "\n- ".join(problems)
        left = [d for d in raw["differences"] if d["id"] not in used]
        out["not_looked"] = len(left)
        out["not_looked_at"] = [
            {
                "kind": d["kind"],
                "title": (d["problem"] or d["good"])[0]["text"][:200],
                "good": _lines([d], "good"),
                "problem": _lines([d], "problem"),
            }
            for d in left[:NOT_LOOKED]
        ]
        with lock_for(ctx.root):
            data = load(ctx.root)
            pair = (good, problem)
            data["comparisons"] = [
                c for c in data["comparisons"] if (c["good"]["path"], c["problem"]["path"]) != pair
            ] + [out]
            data["skipped"] = [s for s in data["skipped"] if s["path"] != good]
            _save(ctx.root, data)
        on_change(out)
        return (
            f"Saved. The engineers see it, and it goes into the report. Not looked at: {len(left)}"
            + (f" ({', '.join(d['id'] for d in left[:30])})" if left else "")
            + "."
        )

    @tool(parse_docstring=True)
    def skip_good_run(
        file: str, reason: str, tool_call_id: Annotated[str, InjectedToolCallId] = ""
    ) -> str:
        """Say that a good run can't be compared, for example because the step isn't in it.

        Only after you looked. The engineers see the reason and can add another good run. List
        in gaps what the good run would have to show, with "good_run": true.

        Args:
            file: The good run, as /inputs/<file>.
            reason: One or two sentences for the engineers: what you looked for, and what the log
                has instead.
        """
        path = file.strip()
        if path not in ctx.good_runs:
            return f"Error: {path} is not a good run. Good runs: {', '.join(ctx.good_runs)}."
        if not reason.strip():
            return "Error: say why."
        entry = {"path": path, "reason": reason.strip()[:1_000], "turn": turn}
        with lock_for(ctx.root):
            data = load(ctx.root)
            data["skipped"] = [s for s in data["skipped"] if s["path"] != path] + [entry]
            data["comparisons"] = [c for c in data["comparisons"] if c["good"]["path"] != path]
            _save(ctx.root, data)
        on_change({"skipped": entry})
        return "Saved. Go on without it, and list in gaps what it would have to show."

    return [compare_findings, skip_good_run]


def _lines(differences: Iterable[dict[str, Any]], side: str) -> list[dict[str, Any]]:
    lines = {ln["line"]: ln for d in differences for ln in d[side]}
    return [{k: lines[n][k] for k in ("line", "at", "ref")} for n in sorted(lines)[:KEPT_LINES]]


def _steps(
    ctx: ToolContext,
    raw: dict[str, Any],
    steps: list[RunStep],
    first: dict[str, Any] | None,
    problems: list[str],
) -> list[dict[str, Any]]:
    """The steps with their times, which LUMINA reads from the logs."""
    if not 1 <= len(steps) <= 12:
        problems.append("steps: give 3 to 8 steps")
    out = []
    for i, s in enumerate(steps):
        row: dict[str, Any] = {"step": s.step, "good": None, "problem": None, "first": False}
        if s.good is None and s.problem is None:
            problems.append(f"steps.{i}: give the line number in at least one of the logs")
        for side, line, note in (
            ("good", s.good, s.good_note),
            ("problem", s.problem, s.problem_note),
        ):
            if line is None:
                if note:
                    row[f"{side}_note"] = note
                continue
            place = raw[side]
            found = compare.lines(ctx.index, f"{place['path']}:{place['line']}", line, line)
            if not found:
                problems.append(f"steps.{i}.{side}: {place['path']} has no line {line}")
                continue
            row[side] = _place(place["path"], found[0], note)
        out.append(row)
    if first and (at := _first_step(out, first)) is not None:
        out[at]["first"] = True
    return out


def _first_step(steps: list[dict[str, Any]], first: dict[str, Any]) -> int | None:
    """The step that shows the first difference: where the log with the problem has it earliest."""
    for side in ("problem", "good"):
        lines = {x["line"] for x in first[side]}
        hits = [(s[side]["line"], i) for i, s in enumerate(steps) if s[side]]
        if hits := [h for h in hits if h[0] in lines]:
            return min(hits)[1]
    return None


# --- In the report -----------------------------------------------------------------------------


def for_report(root: Path, good_runs: Iterable[str]) -> dict[str, Any] | None:
    """What goes into a report: comparisons with files that are still marked."""
    here = set(good_runs)
    found = [c for c in load(root)["comparisons"] if c["good"]["path"] in here]
    return {"comparisons": found} if found else None


def attach_good_run(
    ctx: ToolContext, reader: EvidenceReader, stopped: Callable[[], str], compares: bool = True
) -> Callable[[Checked], list[str]]:
    """Part of the ``attach`` of the report tools: a good run that people marked is compared, or
    the report says why not. ``compares``: whether there is a log of the failure to compare it
    with."""

    def attach(checked: Checked) -> list[str]:
        checked.content.pop(KEY, None)
        if not ctx.good_runs or not compares:
            return []
        data = load(ctx.root)
        compared = {c["good"]["path"] for c in data["comparisons"]}
        skipped = {s["path"] for s in data["skipped"]}
        problems = []
        if not stopped():
            for files in (ctx.new_good_runs, ctx.good_runs):
                if files and not {*files} & (compared | skipped):
                    problems.append(
                        f"good run: {', '.join(files[:5])} is a log of a run that worked, and you "
                        "haven't compared it. Call compare_runs, then compare_findings. If the "
                        "logs don't fit together, say so with skip_good_run."
                    )
                    break
            gaps = checked.content.get("gaps") or []
            if (
                not problems
                and not compared & {*ctx.good_runs}
                and not any(g.get("good_run") or g.get("left_out") for g in gaps)
            ):
                problems.append(
                    "gaps: the good run could not be compared. Add what a good run has to show, "
                    'with "good_run": true, so that the engineers can add one.'
                )
        if problems:
            return problems
        if (found := for_report(ctx.root, ctx.good_runs)) is not None:
            checked.content[KEY] = found
            for ref in refs_of(found):
                if ref not in checked.excerpts:
                    _, shown = reader.check(ref)
                    if shown is not None:
                        checked.excerpts[ref] = shown
        return []

    return attach


def as_text(root: Path) -> str:
    """What the agent found so far, in short: for its context after a compaction."""
    data = load(root)
    out = []
    for c in data["comparisons"]:
        good, problem = (f"{c[side]['path']}:{c[side]['line']}" for side in ("good", "problem"))
        out.append(
            f"- #{c['comparison']} compared {good} (good run) with {problem}, lined up at: "
            f"{c['lined_up_at']}. {c['summary']}"
        )
        out += [f"  - First difference: {_brief(c['first'])}" if c["first"] else "  - No first one"]
        out += [f"  - Follows from it: {_brief(f)}" for f in c["follows"]]
        out += [f"  - Set aside: {_brief(f)}" for f in c["set_aside"]]
        out.append(f"  - Not looked at: {c['not_looked']}")
    out += [f"- Not compared: {s['path']}. {s['reason']}" for s in data["skipped"]]
    return "\n".join(out)


def _brief(item: dict[str, Any]) -> str:
    at = ", ".join(ln["ref"] for side in ("good", "problem") for ln in item[side][:1])
    return f"{item['title']} ({at})" if at else str(item["title"])
