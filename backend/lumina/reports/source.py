"""The source code in a report: which code it was, the label of an implementation gap, and the
cited lines as blocks of code (docs/21)."""

from collections.abc import Callable, Iterable
from typing import Any

from lumina.reports.checks import Checked

KEY = "source_code"  # the report's key for which source code the agent had; LUMINA adds it
GAP = "implementation_gap"
SHOWS = "The code shows it."
MAY_DIFFER = (
    "The source code is of another commit than the code graph, so the software of the ticket may "
    "be different here."
)


def attach_source(given: dict[str, Any] | None) -> Callable[[Checked], list[str]]:
    """``given``: what ``services.source_code.Given.record`` says, or None without source code."""

    def attach(checked: Checked) -> list[str]:
        if given is None:
            return []
        checked.content[KEY] = given
        for gap in checked.content.get(GAP) or []:
            gap["label"] = "confirmed" if given["fits"] else "hypothesis"
        return []

    return attach


def label_of(gap: dict[str, Any]) -> str:
    return str(gap.get("label") or "hypothesis")


def why(gap: dict[str, Any]) -> str:
    return SHOWS if label_of(gap) == "confirmed" else MAY_DIFFER


def happened(gap: dict[str, Any]) -> str:
    return "Yes" if gap["happened"]["answer"] == "yes" else "Not known"


def which(record: dict[str, Any] | None) -> str:
    """Which code it was, for people: "commit 4f1c2ab, software 24.50.1"."""
    if not record:
        return ""
    said = []
    if record.get("commit"):
        said.append(f"commit {str(record['commit'])[:12]}")
    if record.get("software"):
        said.append(f"software {record['software']}")
    return ", ".join(said) or f"code graph v{record.get('graph')}"


def blocks(refs: Iterable[str], excerpts: dict[str, Any]) -> list[dict[str, Any]]:
    """The cited lines of code. Places in one file that touch become one block, so that a function
    stands there once with its cited lines marked."""
    out: list[dict[str, Any]] = []
    for ref in dict.fromkeys(r.strip() for r in refs):
        ex = excerpts.get(ref) or {}
        if ex.get("kind") != "source":
            continue
        rows = {ex["start"] + i: line for i, line in enumerate(ex["lines"])}
        cited = {n for n in rows if ex["first"] <= n <= ex["last"]}
        block = {
            "path": ex["path"],
            "functions": {ex["function"]} - {""},
            "refs": [ref],
            "rows": rows,
            "cited": cited,
            "cut": ex["cut"],
        }
        for other in [b for b in out if b["path"] == ex["path"]]:
            if min(rows) <= max(other["rows"]) + 1 and min(other["rows"]) <= max(rows) + 1:
                out.remove(other)
                block["rows"] = {**other["rows"], **block["rows"]}
                block["cited"] |= other["cited"]
                block["functions"] |= other["functions"]
                block["refs"] = [*other["refs"], *block["refs"]]
                block["cut"] = block["cut"] or other["cut"]
        out.append(block)
    return [
        {
            "path": b["path"],
            "function": ", ".join(sorted(b["functions"])),
            "refs": b["refs"],
            "cut": b["cut"],
            "lines": [
                {"no": n, "text": b["rows"][n], "cited": n in b["cited"]} for n in sorted(b["rows"])
            ],
        }
        for b in out
    ]
