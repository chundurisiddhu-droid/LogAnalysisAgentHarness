"""Ask the code: one question in plain English, answered from the project's code graph.

Graphify's own ``query`` compares the words of the question with names, so "which code handles
login?" finds nothing when the code says ``authenticate``. Here the project's model turns the
question into words the code would use, looks them up with :mod:`lumina.graphs.explore` as
often as it needs, and writes a few sentences. LUMINA does the rest: it numbers every piece of
code a look-up shows, takes an answer only when each sentence points at code by those numbers,
and adds the code, the links and the notes from the graph itself. So the sentences are the
model's, and everything around them is the graph's.

The model sees names, files, log statements and links, no source text and no logs.
"""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field, ValidationError

from lumina.errors import NotFound
from lumina.graphs import explore
from lumina.graphs.query import GraphIndex, Node
from lumina.harness import llm, output
from lumina.harness.graph_tools import (
    FOLLOWED,
    NO_WAY,
    explored_lines,
    plural,
    searched_text,
    short_name,
)
from lumina.reports.checks import CONFIDENCE

log = logging.getLogger("lumina.codeask")

OUTCOMES = ("answered", "no_link", "unclear", "nothing_found", "not_in_graph")
MAX_LOOKUPS = 20  # a guard against a model that never stops, not a limit people meet
MAX_CALLS = 32
MAX_REFUSED = 4  # answers sent back before the sentences that pass are taken
MAX_MAP = 16_000  # characters of graph.md the model gets
MAX_CODE = explore.MAX_NODES
CITE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
CALLED = re.compile(r"\b([A-Za-z_][\w$]*(?:\.[A-Za-z_][\w$]*)*)\(\)")

NOTES = {
    "no_link": NO_WAY,
    "nothing_found": "No name, log text or comment in the graph has the words that were tried. "
    "That doesn't show that the code isn't there: it can have other names, or be in a part "
    "that the graph doesn't cover.",
    "inferred": "Dashed links are inferred: Graphify guessed them, or LUMINA followed a call "
    "from an interface to the methods that implement it.",
}

SYSTEM = """\
You answer one question about the code of the project {project}, for an engineer. You have its
code graph {label} and nothing else: the names of classes and functions, their files and lines,
which code calls which, the log statements, and some comments. You don't have the source text,
and you don't see any log file.

How to work:
1. The words of the question are rarely the names in the code. Think of the words the code
   would use: for "login" also authenticate, session, credentials, token; for "wakes up" also
   wake, resume, power state. Log texts and comments are searched too.
2. Call graph_explore with several phrases at once, and follow the calls: "calls" for what
   happens after something, "callers" for who triggers it, "affected" for what a change can
   break, `to` for how one place reaches another.
3. Look again when the first look didn't settle it: other words, more steps, or on from a
   function you found, by its number, as "[12]". For a broad question start from the main
   components in the map below ("community 3" is a phrase too).
4. Then call answer. Never reply without a tool.

The answer:
- One to six short, plain sentences, in the order things happen. Name the functions.
- Point at the code of every sentence with the numbers the look-ups give: [12], or [3][7].
- Say only what the graph shows: this function calls that one, it logs this text, this class
  implements that interface. The graph doesn't have conditions, values or timing. Write "can
  call" when a function has more than one way to go or a link is marked [INFERRED].
- No confidence, no percentages, no "probably". Say what the graph doesn't show instead.

The outcomes:
- answered: the sentences answer the question.
- no_link: the question is how or whether one place reaches another, and the look-up found no
  way. Say in one or two sentences what each side does.
- unclear: the question fits several different things, or is too broad for a few sentences.
  Give two to six choices: a more exact question each, with the number of the code it is about.
- nothing_found: you tried different words and no code fits. No sentences needed.
- not_in_graph: the code is there but the question needs something a code graph doesn't have,
  such as a reason, a value, who wrote it or what happened in the car. Say in one or two
  sentences what the graph does show about it.

The map of the graph:

{map}"""


class AskFailed(Exception):
    """The question has no answer; the message is for the person who asked."""


class Stopped(Exception):
    """The question was deleted while it ran."""


class Choice(BaseModel):
    question: str = Field(description="A more exact question.")
    code: int = Field(description="The number of the code it is about.")


@dataclass
class Spent:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost: Decimal = Decimal(0)
    cost_missing: bool = False

    def add(self, message: AIMessage) -> None:
        usage = message.usage_metadata or {}
        self.calls += 1
        self.input_tokens += int(usage.get("input_tokens") or 0)
        self.output_tokens += int(usage.get("output_tokens") or 0)
        reported = (message.response_metadata or {}).get("lumina_cost")
        cost = Decimal(str(reported)) if reported is not None else llm.take_cost()
        if cost is None:
            self.cost_missing = True
        else:
            self.cost += cost


@dataclass
class Given:
    """The model's answer, as LUMINA took it."""

    outcome: str
    sentences: list[str]
    choices: list[Choice]
    dropped: int = 0


@dataclass
class LookUps:
    """Everything the look-ups of one question found, numbered as the model sees it."""

    graph: GraphIndex
    numbers: dict[int, int] = field(default_factory=dict)  # node -> its number
    nodes: dict[int, Node] = field(default_factory=dict)  # number -> node
    reached: set[int] = field(default_factory=set)
    more: bool = False
    searched: dict[str, explore.Searched] = field(default_factory=dict)
    ways: list[explore.Way] = field(default_factory=list)
    count: int = 0

    def number(self, node: Node) -> str:
        n = self.numbers.get(node.n)
        if n is None:
            n = self.numbers[node.n] = len(self.numbers) + 1
            self.nodes[n] = node
        return f"[{n}]"

    def phrase(self, text: str) -> str:
        """A number the model gives back stands for its code."""
        m = re.fullmatch(r"\s*(?:\[(\d+)\]|#(\d+))\s*", text)
        node = self.nodes.get(int(m[1] or m[2])) if m else None
        return node.ref if node else text

    def look(
        self, find: list[str], follow: str, to: list[str] | None, steps: int, limit: int
    ) -> str:
        self.count += 1
        x = explore.explore(
            self.graph,
            [self.phrase(p) for p in find],
            follow,
            [self.phrase(p) for p in to or []],
            steps,
            limit,
        )
        for s in x.searched:
            if s.phrase.startswith("graph:"):
                if s.picked:
                    s.phrase = short_name(s.picked[0])
                continue
            self.searched.setdefault(s.phrase, s)
        self.reached |= x.reached
        self.more = self.more or x.more
        self.ways += x.ways
        if not x.found:
            return (
                "Nothing fits: "
                + "; ".join(searched_text(s) for s in x.searched)
                + ". Try other words the code may use."
            )

        def name(node: Node) -> output.Entry:
            return output.Entry(
                f"{self.number(node)} {node.kind} {short_name(node)} · {node.where}", level=""
            )

        for f in x.found:  # numbered in their order, before a line points at one
            self.number(f.node)
        what = f"Followed: {FOLLOWED[x.follow]}. " if x.follow in FOLLOWED else ""
        return what + output.compose(explored_lines(x, self.number, name))


# -- what the model can call -------------------------------------------------------------------
def _tools(look: LookUps) -> list[BaseTool]:
    @tool(parse_docstring=True)
    def graph_explore(
        find: list[str],
        follow: Literal["calls", "callers", "both", "affected", "none", ""] = "",
        to: list[str] | None = None,
        steps: int = 2,
        limit: int = 60,
    ) -> str:
        """Find code by words and follow it from there.

        It searches names, the fixed text of log statements and WHY/NOTE comments, takes the
        best hits, and follows them. Calls through an interface go on to the methods that
        implement it, marked [INFERRED].

        Args:
            find: One to six phrases of words the code would use, e.g. ["wake received",
                "on wake", "power state"], or numbers of code you have seen, e.g. ["[12]"].
            follow: "calls" (what the hits call; the default), "callers", "both", "affected"
                (what a change can reach: callers, sub-classes, users) or "none".
            to: Phrases or numbers of a second place: also find the way from the hits there.
            steps: How far to follow, 1 to 6 (default 2).
            limit: At most this many functions, nearest first (default 60, at most 100).
        """
        if not any(p.strip() for p in find):
            return "Error: give at least one phrase or number in find."
        return look.look(find, follow, to, steps, limit)

    return [graph_explore]


class _Answer(BaseModel):
    """Give the answer. Call this once, when the look-ups have settled the question."""

    outcome: Literal["answered", "no_link", "unclear", "nothing_found", "not_in_graph"]
    sentences: list[str] = Field(
        default_factory=list,
        description="One to six short sentences, each with the numbers of its code: [12].",
    )
    choices: list[Choice] = Field(
        default_factory=list, description="Only for unclear: two to six more exact questions."
    )


def _answer_tool() -> dict[str, Any]:
    from langchain_core.utils.function_calling import convert_to_openai_tool  # noqa: PLC0415

    made = convert_to_openai_tool(_Answer)
    made["function"]["name"] = "answer"
    return made


# -- checking an answer ------------------------------------------------------------------------
def cites(text: str) -> list[int]:
    return [int(n) for group in CITE.findall(text) for n in group.split(",")]


def _known_names(look: LookUps) -> set[str]:
    out: set[str] = set()
    for node in look.nodes.values():
        full = node.title.removesuffix("()").lower()
        parts = full.split(".")
        out |= {node.name.lower(), full} | {".".join(parts[i:]) for i in range(len(parts))}
    return out


def _sentence_problem(text: str, look: LookUps, known: set[str], must_cite: bool) -> str:
    numbers = cites(text)
    unknown = [n for n in numbers if n not in look.nodes]
    if unknown:
        return f"[{unknown[0]}] is not a number of the look-ups"
    if must_cite and not numbers:
        return "it doesn't point at any code: add the numbers, such as [3]"
    if m := CONFIDENCE.search(text):
        return f"it says how sure it is ({m[0]!r}): say what the graph shows, or doesn't show"
    for m in CALLED.finditer(text):
        if m[1].lower() not in known:
            return f"{m[1]}() is not in the look-ups: use a name they show"
    return ""


def check(given: _Answer, look: LookUps) -> tuple[Given, list[str]]:
    """The answer with the parts that hold, and what is wrong with the rest."""
    sentences = [s.strip() for s in given.sentences if s.strip()]
    known = _known_names(look)
    problems: list[str] = []
    good: list[str] = []
    for i, text in enumerate(sentences, 1):
        problem = _sentence_problem(text, look, known, given.outcome == "answered")
        if problem:
            problems.append(f"Sentence {i}: {problem}.")
        else:
            good.append(text)
    choices = [c for c in given.choices if c.code in look.nodes and c.question.strip()]
    if given.outcome == "unclear":
        if len(choices) < 2:
            problems.append(
                "unclear needs two to six choices, each with the number of code you have seen."
            )
    else:
        choices = []
    if given.outcome in ("answered", "no_link", "not_in_graph") and not sentences:
        problems.append(f"{given.outcome} needs at least one sentence.")
    if given.outcome == "nothing_found" and not look.searched:
        problems.append("Look first: call graph_explore with words the code may use.")
    return Given(given.outcome, good, choices[:6], len(sentences) - len(good)), problems


# -- the question ------------------------------------------------------------------------------
def run(
    chat: BaseChatModel,
    graph: GraphIndex,
    question: str,
    *,
    project: str,
    label: str,
    graph_map: str,
    context_window: int,
    spent: Spent,
    progress: Callable[[str], None] = lambda _: None,
) -> dict[str, Any]:
    """Ask the model until it has answered. Raises :class:`AskFailed` when it doesn't."""
    look = LookUps(graph)
    lookers = {t.name: t for t in _tools(look)}
    bound = chat.bind_tools([*lookers.values(), _answer_tool()])
    if len(graph_map) > MAX_MAP:
        graph_map = graph_map[:MAX_MAP] + "\n… (the rest is left out)"
    messages: list[BaseMessage] = [
        SystemMessage(SYSTEM.format(project=project, label=label, map=graph_map)),
        HumanMessage(question),
    ]
    refused = 0
    best: Given | None = None
    for _ in range(MAX_CALLS):
        llm.take_cost()  # forget anything left from an earlier call in this thread
        reply = bound.invoke(messages)
        if not isinstance(reply, AIMessage):
            raise AskFailed("The model's reply has a form LUMINA doesn't know.")
        spent.add(reply)
        messages.append(reply)
        if not reply.tool_calls:
            refused += 1
            if refused > MAX_REFUSED:
                break
            messages.append(HumanMessage("Use a tool: graph_explore to look, answer to answer."))
            continue
        full = look.count >= MAX_LOOKUPS or (
            look.count > 0 and _tokens(messages) > context_window * 0.7
        )
        for call in reply.tool_calls:
            args = call["args"]
            if call["name"] == "answer":
                try:
                    given, problems = check(_Answer.model_validate(args), look)
                except ValidationError as exc:
                    given, problems = None, [_invalid(exc)]
                if given is not None and not problems:
                    return compose(look, given)
                refused += 1
                if given is not None and (given.sentences or given.choices):
                    best = given
                if refused > MAX_REFUSED:
                    break
                text = "Not taken. " + " ".join(problems) + " Correct it and call answer again."
            elif call["name"] not in lookers:
                text = f"Error: there is no tool {call['name']!r}. Use graph_explore or answer."
            elif full:
                text = "No more look-ups fit in this question. Call answer with what you have."
            else:
                progress(_looking(args))
                try:
                    text = str(lookers[call["name"]].invoke(args))
                except ValidationError as exc:
                    text = f"Error: {_invalid(exc)}"
            messages.append(ToolMessage(text, tool_call_id=call["id"] or "", name=call["name"]))
        if refused > MAX_REFUSED:
            break
    if best is not None and (best.sentences or best.outcome == "unclear"):
        log.warning("Took an answer without %s of its sentences", best.dropped)
        return compose(look, best)
    raise AskFailed(
        "The model didn't give an answer that points at code in the graph. Ask again, or with "
        "other words."
    )


def _tokens(messages: list[BaseMessage]) -> int:
    return sum(output.estimate_tokens(str(m.content)) for m in messages)


def _invalid(exc: ValidationError) -> str:
    first = exc.errors()[0]
    return f"{'.'.join(str(p) for p in first['loc'])}: {first['msg']}."


def _looking(args: dict[str, Any]) -> str:
    words = [str(w) for w in (args.get("find") or []) if not str(w).startswith(("[", "#"))]
    if not words:
        return "Following the code"
    return "Looking for " + ", ".join(words[:6])


# -- the answer people see -----------------------------------------------------------------------
def code_entry(f: explore.Found, n: int, cited: bool = False) -> dict[str, Any]:
    return {
        "n": n,
        "ref": f.node.ref,
        "name": short_name(f.node),
        "full_name": f.node.title,
        "kind": f.node.kind,
        "file": f.node.file,
        "line": f.node.line,
        "lang": f.node.lang,
        "cited": cited,
        "signature": f.signature,
        "comments": [{"line": line, "text": text} for line, text in f.comments[:10]],
        "prints": [
            {"line": p.line, "level": p.level, "text": p.text, "pieces": p.pieces} for p in f.prints
        ],
        "calls": f.calls,
        "callers": f.callers,
    }


def link_entry(link: explore.Link, numbers: dict[int, int]) -> dict[str, Any]:
    return {
        "from": numbers[link.src.n],
        "to": numbers[link.dst.n],
        "relation": link.rel,
        "line": link.line,
        "inferred": link.inferred,
    }


def next_boxes(
    graph: GraphIndex, ref: str, follow: str, steps: int, shown: list[str]
) -> dict[str, Any]:
    """The next callers or calls of one function that a drawing doesn't show yet, with the links
    to what is there: a click on its box."""
    node = graph.node(ref)
    if node is None:
        raise NotFound("That code is not in the graph.")
    there = [n for n in (graph.node(r) for r in shown) if n]
    x = explore.around(graph, node, follow, steps, skip={n.n for n in there})
    every = {n.n: n for n in [f.node for f in x.found] + there}
    numbers = {n: i for i, n in enumerate(every)}
    refs = [n.ref for n in every.values()]
    links = [link_entry(x, numbers) for x in explore.links_among(graph, list(every.values()))]
    return {
        "code": [code_entry(f, 0) for f in x.found],
        "links": [{**x, "from": refs[x["from"]], "to": refs[x["to"]]} for x in links],
        "left_out": x.left_out,
    }


def compose(look: LookUps, given: Given) -> dict[str, Any]:
    """The answer with its code: what it cites, what lies between, then what is nearest."""
    named = [look.nodes[n] for text in given.sentences for n in cites(text)]
    named += [look.nodes[c.code] for c in given.choices]
    ways = _ways(look, given, named)
    named += [n for w in ways if not w.steps for n in (w.start, w.end)]
    cited = {n.n: n for n in named}
    seen = list(look.nodes.values())
    links = explore.links_among(look.graph, seen)
    order = nearest(list(cited), [(x.src.n, x.dst.n) for x in links], ways)[:MAX_CODE]
    numbers = {n: i for i, n in enumerate(order, 1)}
    old = {look.numbers[n]: i for n, i in numbers.items() if n in look.numbers}

    def renumber(text: str) -> str:
        return CITE.sub(
            lambda m: "".join(f"[{old[int(n)]}]" for n in m[1].split(",") if int(n) in old), text
        )

    found = explore.describe(look.graph, dict.fromkeys(order, 0))
    code = [code_entry(f, numbers[f.node.n], f.node.n in cited) for f in found]
    shown = [link_entry(x, numbers) for x in links if x.src.n in numbers and x.dst.n in numbers]
    notes = []
    if given.outcome in ("no_link", "nothing_found"):
        notes.append(NOTES[given.outcome])
    if any(x["inferred"] for x in shown):
        notes.append(NOTES["inferred"])
    if given.dropped:
        notes.append(
            f"LUMINA left out {plural(given.dropped, 'sentence')} of the model that didn't point "
            "at code in the graph."
        )
    return {
        "outcome": given.outcome,
        "answer": [renumber(s) for s in given.sentences],
        "code": code,
        "links": shown,
        "no_link": [
            {"from": numbers[w.start.n], "to": numbers[w.end.n]}
            for w in ways
            if not w.steps and w.start.n in numbers and w.end.n in numbers
        ],
        "choices": [
            {"question": c.question.strip(), "n": old[c.code]}
            for c in given.choices
            if c.code in old
        ],
        "notes": notes,
        "searched": [
            {"words": s.phrase, "hits": s.hits, "all_words": s.complete}
            for s in look.searched.values()
        ],
        "found": len(look.reached | set(numbers)) if order else 0,
        "more": look.more,
    }


def _ways(look: LookUps, given: Given, named: list[Node]) -> list[explore.Way]:
    """The ways that belong to the answer: between two places it names, or, when it says that
    there is none, the last one that was looked for in vain."""
    ns = {n.n for n in named}
    out: dict[tuple[int, int], explore.Way] = {}
    for w in look.ways:
        if {w.start.n, w.end.n} <= ns and (w.steps or given.outcome == "no_link"):
            out[w.start.n, w.end.n] = w
    if given.outcome == "no_link" and not out:
        missing = [w for w in look.ways if not w.steps]
        out = {(w.start.n, w.end.n): w for w in missing[-1:]}
    return list(out.values())


def nearest(cited: list[int], pairs: list[tuple[int, int]], ways: list[explore.Way]) -> list[int]:
    """The cited code, then what connects it, then the rest by its distance to it."""
    beside: dict[int, list[int]] = {}
    for a, b in pairs:
        beside.setdefault(a, []).append(b)
        beside.setdefault(b, []).append(a)
    order = dict.fromkeys(cited)
    order |= dict.fromkeys(n.n for w in ways for n in w.steps)
    group = {n: n for n in order}

    def top(n: int) -> int:
        while group[n] != n:
            n = group[n]
        return n

    # Grow from all cited code at once; where two sides meet, what lies between joins them.
    parent: dict[int, int | None] = dict.fromkeys(order)
    near: list[int] = list(order)
    front = list(order)
    while front:
        new: list[int] = []
        for here in front:
            for there in beside.get(here, []):
                if there not in parent:
                    parent[there] = here
                    group[there] = top(here)
                    new.append(there)
                    near.append(there)
                elif top(there) != top(here):
                    group[top(there)] = top(here)
                    for side in (here, there):
                        at: int | None = side
                        while at is not None:
                            order.setdefault(at)
                            at = parent[at]
        front = new
    return list(order | dict.fromkeys(near))
