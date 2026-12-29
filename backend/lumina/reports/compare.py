"""Two reports about the same bug, side by side (docs/10 "Comparing two reports").

No model is asked, and LUMINA doesn't say which report is right. What belongs together is found by
what the reports cite: two findings are a pair when they cite the same log line, and two causes in
the fault trees also when they cite the same code. The wording says nothing, because two models
hardly ever write the same sentence; when they did, the two are a pair too.

Lines of the ticket count for neither: most findings can cite its description. Tool results (#12)
are numbered in each run on its own, so the same number means nothing.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from lumina.reports import good_run, source
from lumina.reports.checks import LINE_REF, walk_refs
from lumina.source.reading import CODE_REF

TICKET = "/inputs/ticket.md"
IN_BOTH = "In both"
LEFT, RIGHT = "left", "right"  # only there

Item = dict[str, Any]  # a finding, a cause, an event as the report has it
Lines = set[tuple[str, int]]


@dataclass
class Ref:
    ref: str
    text: str  # short: the file's or the function's name
    kind: str  # line | code | other
    both: bool = False  # the other report cites it too


@dataclass
class Point:
    """A line of text with what it cites."""

    text: str
    refs: list[Ref] = field(default_factory=list)
    note: str = ""


@dataclass
class Part:
    title: str
    points: list[Point]


@dataclass
class Cell:
    """What one report says in a row."""

    label: str = ""  # confirmed | hypothesis | ruled_out | no_data | open
    id: str = ""  # F1, A2, E7
    title: str = ""
    where: str = ""  # time and component
    text: str = ""
    refs: list[Ref] = field(default_factory=list)
    parts: list[Part] = field(default_factory=list)


@dataclass
class Row:
    left: Cell | None
    right: Cell | None
    # In words, or "left"/"right" when only that report has it. Nothing when it can't be told.
    tag: str = ""
    same: bool = False  # "Only differences" leaves it out


@dataclass
class Section:
    id: str
    title: str
    rows: list[Row]


@dataclass
class Count:
    both: int = 0
    left: int = 0
    right: int = 0


@dataclass
class Compared:
    sections: list[Section]
    findings: Count
    lines: Count
    causes: Count | None  # of the fault trees


class _Report:
    """One of the two."""

    def __init__(self, content: dict[str, Any], excerpts: dict[str, Any], cause: str) -> None:
        self.content, self.excerpts, self.cause = content, excerpts, cause
        refs = walk_refs({k: v for k, v in content.items() if k != good_run.KEY})
        if found := content.get(good_run.KEY):  # without the differences nobody looked at
            refs += good_run.refs_of(found)
        refs = [r.strip() for r in refs]
        self.lines = lines_of(refs, ticket=True)
        self.code = code_of(refs)
        self.source_lines = source_lines(refs)
        self.places = [p for r in refs if (p := _place(r)) and p[0] != TICKET]
        self.other: _Report | None = None

    def ref(self, ref: str) -> Ref:
        ref = ref.strip()
        if place := _place(ref):
            path, first, last = place
            text = f"{path.rsplit('/', 1)[-1]}:{first}" + (f"-{last}" if last > first else "")
            both = bool(lines_of([ref], ticket=True) & self.other.lines)
            return Ref(ref, text, "line", both)
        if m := CODE_REF.match(ref):
            text = f"{m['path'].rsplit('/', 1)[-1]}:{m['a']}" + (f"-{m['b']}" if m["b"] else "")
            both = bool(source_lines([ref]) & self.other.source_lines)
            return Ref(ref, text, "code", both)
        if node := _node(ref):
            name = (self.excerpts.get(ref) or {}).get("node", {}).get("name") or node
            return Ref(ref, name, "code", node in self.other.code)
        return Ref(ref, ref, "other")

    def refs(self, item: Item) -> list[Ref]:
        return [self.ref(r) for r in dict.fromkeys(item.get("refs") or [])]

    def evidence(self, title: str, items: list[Item] | None, none: str = "") -> list[Part]:
        points = [Point(e["text"], self.refs(e)) for e in items or []]
        if not points and none:
            points = [Point(none)]
        return [Part(title, points)] if points else []


def _place(ref: str) -> tuple[str, int, int] | None:
    m = LINE_REF.match(ref)
    return (m["path"], int(m["a"]), int(m["b"] or m["a"])) if m else None


def _node(ref: str) -> str:
    """The node of a citation of code; a log statement in it is ``graph:<node>:L<line>``."""
    if not ref.startswith("graph:"):
        return ""
    node, colon, line = ref.removeprefix("graph:").rpartition(":L")
    return node if colon and line.isdigit() else ref.removeprefix("graph:")


def lines_of(refs: Iterable[str], ticket: bool = False) -> Lines:
    out: Lines = set()
    for ref in refs:
        place = _place(ref.strip())
        if place and (ticket or place[0] != TICKET):
            out.update((place[0], n) for n in range(place[1], place[2] + 1))
    return out


def code_of(refs: Iterable[str]) -> set[str]:
    return {node for r in refs if (node := _node(r.strip()))}


def source_lines(refs: Iterable[str]) -> Lines:
    """The cited lines of the source code."""
    out: Lines = set()
    for m in (CODE_REF.match(r.strip()) for r in refs):
        if m:
            out.update((m["path"], n) for n in range(int(m["a"]), int(m["b"] or m["a"]) + 1))
    return out


# --- What belongs together -----------------------------------------------------------------------


def pair(
    left: list[Item], right: list[Item], cites: Callable[[Item], set[Any]]
) -> list[tuple[Item | None, Item | None]]:
    """Pairs that cite the same; then what only the left one has, then what only the right one has.
    In the order of the reports. When there is a choice, the closest ones belong together."""
    a, b = [cites(x) for x in left], [cites(x) for x in right]
    close = sorted(
        (-len(a[i] & b[j]) / len(a[i] | b[j]), i, j)
        for i in range(len(a))
        for j in range(len(b))
        if a[i] & b[j]
    )
    close += [(0, i, j) for i in range(len(a)) for j in range(len(b)) if _same(left[i], right[j])]
    found: dict[int, int] = {}
    for _, i, j in close:
        if i not in found and j not in found.values():
            found[i] = j
    out: list[tuple[Item | None, Item | None]] = [
        (left[i], right[j]) for i, j in sorted(found.items())
    ]
    out += [(x, None) for i, x in enumerate(left) if i not in found]
    out += [(None, x) for j, x in enumerate(right) if j not in found.values()]
    return out


def _same(x: Item, y: Item) -> bool:
    """Word for word."""
    a, b = (i.get("title") or i.get("hypothesis") or i.get("statement") or "" for i in (x, y))
    return bool(a) and a.casefold() == b.casefold()


def _cited_lines(item: Item) -> Lines:
    return lines_of(walk_refs(item))


def _cited_lines_or_code(item: Item) -> set[Any]:
    refs = walk_refs(item)
    return lines_of(refs) | code_of(refs) | source_lines(refs)


def _count(pairs: list[tuple[Item | None, Item | None]]) -> Count:
    return Count(
        both=sum(1 for x, y in pairs if x and y),
        left=sum(1 for x, y in pairs if not y),
        right=sum(1 for x, y in pairs if not x),
    )


def count_places(left: list[tuple[str, int, int]], right: list[tuple[str, int, int]]) -> Count:
    """How many places in the logs both cite, and how many only one does. Citations that overlap
    are one place, so a long range doesn't count more than a line."""
    out = Count()
    sides: set[str] = set()
    path, end = "", -1

    def close() -> None:
        if sides == {LEFT, RIGHT}:
            out.both += 1
        elif sides:
            side = next(iter(sides))
            setattr(out, side, getattr(out, side) + 1)

    for place, side in sorted([(p, LEFT) for p in left] + [(p, RIGHT) for p in right]):
        if place[0] != path or place[1] > end:
            close()
            sides, path, end = set(), place[0], -1
        sides.add(side)
        end = max(end, place[2])
    close()
    return out


# --- The rows ------------------------------------------------------------------------------------


def _row(left: Cell | None, right: Cell | None, tag: str = "", same: bool = False) -> Row:
    if left is None or right is None:
        return Row(left, right, LEFT if right is None else RIGHT)
    return Row(left, right, tag, same)


def _items(
    a: _Report,
    b: _Report,
    pairs: list[tuple[Item | None, Item | None]],
    cell: Callable[[_Report, Item], Cell],
) -> list[Row]:
    rows = []
    for x, y in pairs:
        left, right = cell(a, x) if x else None, cell(b, y) if y else None
        same = x is not None and y is not None and x["label"] == y["label"]
        rows.append(_row(left, right, IN_BOTH if same else f"{IN_BOTH}, other label", same))
    return rows


def _single(
    a: _Report,
    b: _Report,
    key: str,
    cell: Callable[[_Report, Any], Cell],
    tag: Callable[[Any, Any], tuple[str, bool]] = lambda x, y: ("", x == y),
) -> list[Row]:
    """A section with one row."""
    x, y = a.content.get(key), b.content.get(key)
    if not x and not y:
        return []
    left, right = cell(a, x) if x else None, cell(b, y) if y else None
    return [_row(left, right, *(tag(x, y) if x and y else ("", False)))]


def _root_cause(r: _Report, value: Item) -> Cell:
    parts = r.evidence("Evidence for", value["evidence_for"])
    parts += r.evidence("Evidence against", value.get("evidence_against"), none="None found")
    if value.get("how_to_confirm"):
        parts.append(Part("How to confirm", [Point(value["how_to_confirm"])]))
    return Cell(label=value["label"], title=value["statement"], parts=parts)


def _root_cause_tag(x: Item, y: Item) -> tuple[str, bool]:
    """The wording can't be compared, so a root cause is never "the same" unless it is word for
    word. A line that speaks for one and against the other is nothing in common."""
    if x["statement"].casefold() == y["statement"].casefold() and x["label"] == y["label"]:
        return "The same", True
    a, b = (lines_of(walk_refs(c["evidence_for"])) for c in (x, y))
    label, lines = x["label"] != y["label"], not a & b
    if label and lines:
        return "Label and log lines differ", False
    if label:
        return "Label differs", False
    return "Different log lines" if lines else "Same label, and log lines in common", False


def _good_runs(r: _Report) -> dict[tuple[str, str], Item]:
    """What it found when it compared two logs, by the files of the good run and of the problem."""
    found = (r.content.get(good_run.KEY) or {}).get("comparisons") or []
    return {(c["good"]["path"], c["problem"]["path"]): c for c in found}


def _good_run(r: _Report, c: Item) -> Cell:
    first = c["first"]
    refs = good_run.item_refs(first) if first else []
    return Cell(
        title=first["title"] if first else "No difference that matters for the bug",
        where=f"Lined up at: {c['lined_up_at']}",
        text=c["summary"],
        refs=r.refs({"refs": refs}),
    )


def _good_run_rows(a: _Report, b: _Report) -> list[Row]:
    x, y = _good_runs(a), _good_runs(b)
    rows = []
    for key in dict.fromkeys([*x, *y]):
        left, right = x.get(key), y.get(key)
        tag, same = "", False
        if left and right:
            one, two = (
                lines_of(good_run.item_refs(c["first"])) if c["first"] else set()
                for c in (left, right)
            )
            same = bool(one & two) or not (one or two)
            tag = f"{'The same' if same else 'Another'} first difference"
        cells = (left and _good_run(a, left), right and _good_run(b, right))
        rows.append(_row(*cells, tag, same))
    return rows


def _failure_point(r: _Report, value: Item) -> Cell:
    where = " · ".join(filter(None, [value["time"], value["component"]]))
    return Cell(where=where, text=value["description"], refs=r.refs(value))


def _failure_point_tag(x: Item, y: Item) -> tuple[str, bool]:
    same = bool(_cited_lines(x) & _cited_lines(y))
    return ("Same log line" if same else "Different log lines"), same


def _finding(r: _Report, f: Item) -> Cell:
    return Cell(f["label"], f["id"], f["title"], text=f["detail"], refs=r.refs(f))


def _alternatives(r: _Report) -> list[Item]:
    """Reports from before release 0.11.0 only list what was ruled out, in a shape of its own."""
    old = [
        {
            "id": "",
            "hypothesis": x["what"],
            "label": "ruled_out",
            "evidence_against": [{"text": x["why"], "refs": x["refs"]}],
        }
        for x in r.content.get("ruled_out") or []
    ]
    return (r.content.get("alternatives") or []) + old


def _alternative(r: _Report, a: Item) -> Cell:
    parts = r.evidence("Evidence for", a.get("evidence_for"))
    parts += r.evidence("Evidence against", a.get("evidence_against"))
    if a.get("would_decide"):
        parts.append(Part("What would decide it", [Point(a["would_decide"])]))
    return Cell(a["label"], a["id"], a["hypothesis"], parts=parts)


def _gaps(r: _Report) -> list[Item]:
    return [{**g, "label": source.label_of(g)} for g in r.content.get(source.GAP) or []]


def _gap(r: _Report, gap: Item) -> Cell:
    should, does, happened = gap["should"], gap["does"], gap["happened"]
    parts = [
        Part("What it should do", [Point(should["text"], r.refs(should))]),
        Part("What the code does", [Point(does["text"], r.refs(does))]),
        Part(
            "Did it happen here?",
            [Point(f"{source.happened(gap)}. {happened['text']}".strip(), r.refs(happened))],
        ),
    ]
    return Cell(gap["label"], gap["id"], gap["statement"], parts=parts)


def _code(r: _Report, value: Item) -> Cell:
    points = [Point(i["why"], [r.ref(i["ref"])], i["role"]) for i in value["items"]]
    return Cell(parts=[Part("", points)])


def _code_tag(x: Item, y: Item) -> tuple[str, bool]:
    a, b = code_of(i["ref"] for i in x["items"]), code_of(i["ref"] for i in y["items"])
    if a == b:
        return "Same code", True
    return ("Partly the same code" if a & b else "Different code"), False


def _next_steps(r: _Report, value: list[Item]) -> Cell:
    points = [
        Point(n["action"], note=" · ".join(filter(None, [n.get("priority"), n["owner"]])))
        for n in value
    ]
    return Cell(parts=[Part("", points)])


def _event(r: _Report, e: Item) -> Cell:
    parts = []
    if e.get("would_decide"):
        parts.append(Part("What would decide it", [Point(e["would_decide"])]))
    text = e.get("reasoning") or e.get("description") or ""
    return Cell(e["label"], e["id"], e["title"], text=text, refs=r.refs(e), parts=parts)


def _tree(r: _Report) -> dict[str, Item]:
    tree = (r.content.get("fault_tree") or {}).get("tree") or {}
    return tree.get("events") or {}


def _top(r: _Report) -> Item | None:
    tree = (r.content.get("fault_tree") or {}).get("tree") or {}
    return _tree(r).get(tree.get("top") or "")


def _causes(r: _Report) -> list[Item]:
    """The events at the ends of the tree; those between only bundle them."""
    ends = [e for e in _tree(r).values() if e.get("kind") in ("basic", "undeveloped")]
    return sorted(ends, key=lambda e: int(e["id"][1:]))


def compare(
    left: tuple[dict[str, Any], dict[str, Any], str],
    right: tuple[dict[str, Any], dict[str, Any], str],
) -> Compared:
    """``left`` and ``right``: content, excerpts and what a report calls its cause."""
    a, b = _Report(*left), _Report(*right)
    a.other, b.other = b, a
    findings = pair(a.content.get("findings") or [], b.content.get("findings") or [], _cited_lines)
    in_code = pair(_gaps(a), _gaps(b), lambda g: source_lines(g["does"]["refs"]))
    others = pair(_alternatives(a), _alternatives(b), _cited_lines)
    causes = pair(_causes(a), _causes(b), _cited_lines_or_code)
    top = [_top(a), _top(b)]
    cells = [t and _event(r, t) for r, t in zip((a, b), top, strict=True)]
    tree = [_row(*cells, same=all(top) and _same(*top))] if any(top) else []
    titles = {r.cause for r in (a, b)}
    sections = [
        Section(
            "root_cause",
            titles.pop() if len(titles) == 1 else "Root cause",
            _single(a, b, "root_cause", _root_cause, _root_cause_tag),
        ),
        Section(good_run.KEY, good_run.TITLE, _good_run_rows(a, b)),
        Section(
            "failure_point",
            "Failure point",
            _single(a, b, "failure_point", _failure_point, _failure_point_tag),
        ),
        Section(source.GAP, "Implementation gap", _items(a, b, in_code, _gap)),
        Section("findings", "Findings", _items(a, b, findings, _finding)),
        Section("alternatives", "Other causes checked", _items(a, b, others, _alternative)),
        Section("fault_tree", "Fault tree", tree + _items(a, b, causes, _event)),
        Section("code_involved", "Code involved", _single(a, b, "code_involved", _code, _code_tag)),
        Section("next_steps", "Next steps", _single(a, b, "next_steps", _next_steps)),
    ]
    return Compared(
        sections=[s for s in sections if s.rows],
        findings=_count(findings),
        lines=count_places(a.places, b.places),
        causes=_count(causes) if causes else None,
    )
