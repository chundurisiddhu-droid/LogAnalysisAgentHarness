"""The comparison with a good run in a report (docs/10): what the agent found with
``compare_findings`` (``harness/good_run.py``), copied as it was when the report was made.

It is ``good_run`` in the content of a report: ``comparisons``, one for each pair of logs.
"""

from collections.abc import Iterator
from typing import Any

KEY = "good_run"
TITLE = "Compared with the good run"
SHOWN = 3  # cited lines of one difference
SIDES = ("good", "problem")
KIND_TEXT = {
    "order": "Other order",
    "problem": "Only with the problem",
    "good": "Only in the good run",
    "time": "Other time",
    "often": "How often",
}


def refs_of(found: dict[str, Any]) -> list[str]:
    """The lines that a report shows: those of the steps and of the differences that matter."""
    out: list[str] = []
    for c in found["comparisons"]:
        out += [s[side]["ref"] for s in c["steps"] for side in SIDES if s[side]]
        for item in [*([c["first"]] if c["first"] else []), *c["follows"]]:
            out += item_refs(item)
    return list(dict.fromkeys(out))


def item_refs(item: dict[str, Any]) -> list[str]:
    return [ln["ref"] for side in SIDES for ln in item[side][:SHOWN]]


def seconds(at: float | None) -> str:
    """A time from the step where both logs are lined up."""
    return "" if at is None else f"{at:.3f} s".replace("-", "\N{MINUS SIGN}")


def _span(c: dict[str, Any]) -> str:
    """How far the comparison went, for "no such line"."""
    until = c.get("until")
    return "" if until is None else f" in these {until:,.0f} s"


def _cell(c: dict[str, Any], step: dict[str, Any], side: str) -> dict[str, Any]:
    place, note = step[side], step.get(f"{side}_note", "")
    if not place:
        return {"line": None, "time": "", "note": note or f"No such line{_span(c)}", "refs": []}
    return {
        "line": place["line"],
        "time": seconds(place["at"]),
        "note": place.get("note", ""),
        "refs": [place["ref"]],
    }


def view(found: dict[str, Any] | None) -> dict[str, Any] | None:
    """The same for both layouts: LUMINA's own, and uploaded templates (docs/19)."""
    if not found or not found.get("comparisons"):
        return None
    return {"comparisons": list(_comparisons(found))}


def brief(found: dict[str, Any] | None) -> list[dict[str, Any]] | None:
    """What it shows, for programs that read a report over MCP."""
    shown = view(found)
    if shown is None:
        return None
    return [
        {k: v for k, v in c.items() if k != "timed" and v not in (None, [])}
        for c in shown["comparisons"]
    ]


def _comparisons(found: dict[str, Any]) -> Iterator[dict[str, Any]]:
    def item(i: dict[str, Any]) -> dict[str, Any]:
        return {
            "title": i["title"],
            "why": i["why"],
            "kind": KIND_TEXT.get(i["kind"], ""),
            "refs": item_refs(i),
        }

    for c in found["comparisons"]:
        yield {
            "good": c["good"]["path"],
            "good_line": c["good"]["line"],
            "problem": c["problem"]["path"],
            "problem_line": c["problem"]["line"],
            "lined_up_at": c["lined_up_at"],
            "summary": c["summary"],
            "timed": any(
                s[side] and s[side]["at"] is not None for s in c["steps"] for side in SIDES
            ),
            "steps": [
                {
                    "step": s["step"],
                    "first": s["first"],
                    "good": _cell(c, s, "good"),
                    "problem": _cell(c, s, "problem"),
                }
                for s in c["steps"]
            ],
            "first": item(c["first"]) if c["first"] else None,
            "follows": [item(i) for i in c["follows"]],
            "set_aside": [item(i) for i in c["set_aside"]],
            "not_looked": c["not_looked"],
        }
