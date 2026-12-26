"""The code that the agent of an investigation looked at, for the people who read along.

People ask LUMINA about the code in the conversation, and the agent looks it up with its graph
tools. This module keeps what the look-ups of a turn found, so that the conversation shows it: a
drawing of the calls, the list of the code, and the log lines that this code can have printed.
What the agent names in its reply comes first.

One file per turn, ``history/code/turn-<n>.json``: it stays when only the log files are deleted.
Where the log lines are is in the :class:`~lumina.harness.codelines.LineStore`, which goes with
them.
"""

import json
import os
import re
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from lumina.graphs import explore
from lumina.graphs.query import GraphIndex, Node
from lumina.harness.codeask import (
    MAX_CODE,
    NOTES,
    code_entry,
    link_entry,
    nearest,
)

FOLDER = "history/code"
MOST_KEPT = 2000  # places of one turn; a longer list would only be slow, 100 are shown
SAME_NAME = 3  # a name in the reply that more places have points at none of them

_REF = re.compile(r"graph:[^\s`\"'<>|,;)\]]+")
_NAME = re.compile(r"(?<![\w$.:/])~?[A-Za-z_$][\w$]*(?:(?:\.|::|#|->)~?[A-Za-z_$][\w$]*)*(?:\(\))?")
_JOIN = re.compile(r"\.|::|#|->")
_CODELIKE = re.compile(r"\(\)$|\.|::|#|->|_|[a-z0-9][A-Z]")


def turn_file(workspace: Path, turn: int) -> Path:
    return workspace / FOLDER / f"turn-{turn}.json"


def load(workspace: Path, turn: int) -> dict[str, Any] | None:
    try:
        data = json.loads(turn_file(workspace, turn).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def save(workspace: Path, turn: int, data: dict[str, Any]) -> None:
    target = turn_file(workspace, turn)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, target)


def _parts(name: str) -> list[str]:
    return _JOIN.split(name.removesuffix("()").lower())


def named_in(text: str, nodes: Iterable[Node]) -> list[int]:
    """The code that a text names, in its order: by reference, or by a name such as
    ``UplinkScheduler.onWake()`` that only a few of these places have."""
    by_ref: dict[str, int] = {}
    by_name: dict[str, list[int]] = {}
    for node in nodes:
        by_ref[node.ref] = node.n
        parts = _parts(node.title)
        for i in range(len(parts)):
            by_name.setdefault(".".join(parts[i:]), []).append(node.n)
    found: list[tuple[int, int]] = []
    for m in _REF.finditer(text):
        ref = re.sub(r":L\d+$", "", m[0].rstrip(".:"))
        if ref in by_ref:
            found.append((m.start(), by_ref[ref]))
    for m in _NAME.finditer(_REF.sub(lambda m: " " * len(m[0]), text)):
        those = by_name.get(".".join(_parts(m[0])), [])
        if len(those) <= SAME_NAME and _CODELIKE.search(m[0]):
            found += [(m.start(), n) for n in those]
    return list(dict.fromkeys(n for _, n in sorted(found)))


class CodeSeen:
    """What the graph tools of one turn found. Sub-agents call them at the same time."""

    def __init__(
        self,
        workspace: Path,
        graph: GraphIndex,
        label: str,
        graph_id: str,
        turn: int,
        changed: Callable[[dict[str, Any]], None] = lambda _: None,
    ) -> None:
        self.workspace = workspace
        self.graph = graph
        self.turn = turn
        self._head = {"graph": label, "graph_id": graph_id}
        self._changed = changed
        self._lock = threading.Lock()
        self._nodes: dict[int, Node] = {}
        self._direct: dict[int, None] = {}  # what a look-up was after, the latest first
        self._ways: list[explore.Way] = []
        self._searched: dict[str, dict[str, Any]] = {}
        self._look_ups: dict[str, list[str]] = {}
        self._more = False
        self._go_on(load(workspace, turn))

    def _go_on(self, before: dict[str, Any] | None) -> None:
        """A turn that goes on after a question or a restart keeps what it had."""
        if not before or before.get("graph_id") != self._head["graph_id"]:
            return
        nodes = {ref: self.graph.node(ref) for ref in before["seen"]}
        self._nodes = {n.n: n for n in nodes.values() if n}
        self._direct = {n.n: None for ref in before["direct"] if (n := nodes.get(ref))}
        self._searched = {s["words"]: s for s in before["searched"]}
        self._look_ups = before["look_ups"]
        self._more = before["more"]

    def add(
        self,
        call: int,
        nodes: Iterable[Node],
        direct: Iterable[Node] = (),
        ways: Iterable[explore.Way] = (),
        searched: Iterable[explore.Searched] = (),
        more: bool = False,
    ) -> None:
        """What call #``call`` found. ``direct``: what it was after; the rest lies around it."""
        with self._lock:
            hit = [n for n in direct if n.kind != "log"]
            seen = [n for n in (*hit, *nodes) if n.kind != "log"]
            if not seen:
                return
            for n in seen:
                if len(self._nodes) < MOST_KEPT:
                    self._nodes.setdefault(n.n, n)
                else:
                    more = True
            fresh = dict.fromkeys(n.n for n in hit if n.n in self._nodes)
            self._direct = fresh | {n: None for n in self._direct if n not in fresh}
            self._ways += [w for w in ways if w.steps]
            for s in searched:
                if not s.phrase.startswith("graph:"):
                    self._searched[s.phrase] = {
                        "words": s.phrase,
                        "hits": s.hits,
                        "all_words": s.complete,
                    }
            self._look_ups[str(call)] = list(dict.fromkeys(n.ref for n in seen))
            self._more = self._more or more
            self._write([])

    @property
    def any(self) -> bool:
        return bool(self._nodes)

    def finish(self, reply: str) -> None:
        """The turn is over: what its reply names comes first."""
        with self._lock:
            self._write(named_in(reply, self._nodes.values()))

    def found_by(self, call: int) -> list[str] | None:
        """The references that a look-up of this investigation found."""
        if (refs := self._look_ups.get(str(call))) is not None:
            return refs
        for turn in range(self.turn - 1, 0, -1):
            data = load(self.workspace, turn)
            if data and str(call) in data["look_ups"]:
                return list(data["look_ups"][str(call)])
        return None

    def _write(self, named: list[int]) -> None:
        nodes = list(self._nodes.values())
        links = explore.links_among(self.graph, nodes)
        first = named or list(self._direct)
        on_it = set(first)
        ways = [w for w in self._ways if {w.start.n, w.end.n} <= on_it]
        near = nearest(first, [(x.src.n, x.dst.n) for x in links], ways)
        order = list(dict.fromkeys([*near, *self._nodes]))[:MAX_CODE]
        numbers = {n: i for i, n in enumerate(order, 1)}
        found = explore.describe(self.graph, dict.fromkeys(order, 0))
        shown = [link_entry(x, numbers) for x in links if x.src.n in numbers and x.dst.n in numbers]
        data = {
            **self._head,
            "seen": [n.ref for n in nodes],
            "direct": [self._nodes[n].ref for n in self._direct],
            "look_ups": self._look_ups,
            "searched": list(self._searched.values()),
            "more": self._more,
            "named": bool(named),
            "code": [code_entry(f, numbers[f.node.n], f.node.n in on_it) for f in found],
            "links": shown,
            "found": len(nodes),
            "notes": [NOTES["inferred"]] if any(x["inferred"] for x in shown) else [],
        }
        save(self.workspace, self.turn, data)
        self._changed({"turn": self.turn, "code": len(nodes), "look_ups": len(self._look_ups)})
