"""The demo model with a good run: it compares both logs with the real tools, without an LLM.

It lines both logs up at the last line before the first error that the good run has too, and takes
the first difference after it. It doesn't know whether that difference matters, and says so.
"""

import re
from typing import Any

from langchain_core.messages import BaseMessage

from lumina.harness.demo_fta import pairs

LINE = re.compile(r"^\s+(\d+): (.*)$", re.M)
PATH = re.compile(r"^(/inputs/[^\n]+)$", re.M)
GOOD = re.compile(r"^(/inputs/.+?) · .* · good run: it worked there$", re.M)
FOUND = re.compile(r"^(D\d+) · ([^\n·]+)[^\n]*\n((?:  (?:good run|problem ) [^\n]*\n?)*)", re.M)
PLACE = re.compile(r"^  (good run|problem ) .*?(/inputs/\S+):(\d+) (.*)$", re.M)
# LUMINA's notes on a good run that is new (prompt.py).
NEW = re.compile(r"good run: it worked there$|^\[LUMINA\] Marked as a good run:", re.M)
GAP = {
    "missing": "A log of the same steps from a run that worked.",
    "would_decide": "Whether the same lines also appear there.",
    "good_run": True,
}


def said(turn: list[BaseMessage]) -> str:
    """What the reply says about it."""
    calls = pairs(turn)
    for name, args, text in reversed(calls):
        if name == "compare_findings" and text.startswith("Saved"):
            return f" I compared the logs with the good run: {args['summary']}"
        if name == "skip_good_run" and text.startswith("Saved"):
            return f" The good run can't be compared: {args['reason']}"
    return ""


def good_run(inventory: str, problem: str) -> str:
    """The good run to use: the first one. A real model picks the one that fits."""
    found = [p for p in GOOD.findall(inventory) if p != problem]
    return found[0] if found else ""


def words(text: str) -> str:
    """A pattern for lines that say the same: its words, without times, numbers and ids."""
    kept = [w for w in re.findall(r"[A-Za-z_]{3,}", re.sub(r"^[\d\-:.T+Z ]+", "", text))]
    return ".*".join(re.escape(w) for w in kept[:6])


def step(
    tools: list[str], inventory: str, around: str, error: tuple[str, int], turn: list[BaseMessage]
) -> tuple[str, list[tuple[str, dict[str, Any]]]] | None:
    """The next step, or None when it is done with the good run. ``around``: the lines around the
    first error (log_lines), ``error``: its file and line."""
    if "compare_runs" not in tools:
        return None
    problem, at = error
    good = good_run(inventory, problem)
    calls = [(name, args, text) for name, args, text in pairs(turn)]
    done = [name for name, _, _ in calls]
    if not good or "skip_good_run" in done or "compare_findings" in done:
        return None
    before = [(int(n), text) for n, text in LINE.findall(around) if int(n) < at and words(text)]
    tried = [a["pattern"] for name, a, _ in calls if name == "log_search" and a["files"] == [good]]
    if "compare_runs" not in done:
        last = next((t for name, a, t in reversed(calls) if tried and name == "log_search"), "")
        hit = LINE.search(last) if tried and PATH.search(last) else None
        if hit:
            line = next(n for n, text in before if words(text) == tried[-1])
            return "Demo model: lining both logs up at this line.", [
                ("compare_runs", {"good": f"{good}:{hit.group(1)}", "problem": f"{problem}:{line}"})
            ]
        left = [p for p in dict.fromkeys(words(t) for _, t in reversed(before)) if p not in tried]
        if left:
            return "Demo model: looking for the same step in the good run.", [
                ("log_search", {"pattern": left[0], "files": [good], "limit": 5})
            ]
        reason = "None of the lines right before the first error is in it (demo model)."
        return "Demo model: the good run doesn't fit.", [
            ("skip_good_run", {"file": good, "reason": reason})
        ]
    args, text = next((a, t) for name, a, t in reversed(calls) if name == "compare_runs")
    number = re.search(r"as comparison (\d+)\.", text)
    found = FOUND.findall(text)
    if number is None or not found:
        reason = "The comparison found no difference (demo model)." if number else text[:300]
        return "Demo model: nothing to show.", [("skip_good_run", {"file": good, "reason": reason})]
    return "Demo model: taking the first difference.", [
        ("compare_findings", _findings(int(number.group(1)), args, found))
    ]


def _findings(number: int, args: dict[str, Any], found: list[tuple[str, str, str]]) -> dict:
    def line(place: str) -> int:
        return int(place.rsplit(":", 1)[1])

    steps = [
        {
            "step": "Both logs are lined up here",
            "good": line(args["good"]),
            "problem": line(args["problem"]),
        }
    ]
    title = ""
    for i, (_, _kind, body) in enumerate(found[:4]):
        places = {who.strip(): (int(n), said) for who, _, n, said in PLACE.findall(body)}
        if not places:
            continue
        said = (places.get("problem") or places["good run"])[1]
        title = title or said
        steps.append(
            {
                "step": said[:120],
                "good": places["good run"][0] if "good run" in places else None,
                "problem": places["problem"][0] if "problem" in places else None,
            }
        )
        if i == 3:
            break
    return {
        "comparison": number,
        "lined_up_at": "the last line before the first error is in both logs",
        "summary": f"The first difference is “{title[:160]}”. The demo model doesn't know whether "
        "it has to do with the problem.",
        "steps": steps,
        "first": {
            "differences": [found[0][0]],
            "title": title[:200],
            "why": f"{found[0][1].strip()}. It is only the first one: the demo model doesn't read "
            "the code.",
        },
    }
