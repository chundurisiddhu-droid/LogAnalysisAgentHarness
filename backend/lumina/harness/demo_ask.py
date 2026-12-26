"""The demo model's steps for a question about the code, in *Ask the code* and in the
conversation of an investigation: it has no language model, so it looks up the words of the
question as they are and reads the answer off the first look-up."""

import re

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

from lumina.harness.demo_fta import _call

# Words of a question that no name in the code is about.
_PLAIN = {
    "a", "an", "and", "any", "are", "at", "be", "been", "by", "can", "code", "could", "did",
    "do", "does", "for", "from", "function", "functions", "get", "gets", "happen", "happens",
    "handle", "handled", "handles", "how", "i", "if", "in", "into", "is", "it", "its", "of",
    "on", "one", "or", "our", "out", "reach", "reaches", "so", "that", "the", "their", "then",
    "there", "these", "this", "to", "under", "up", "was", "we", "what", "when", "where",
    "which", "while", "who", "why", "will", "with", "work", "works", "would", "you",
}  # fmt: skip
_NODE = re.compile(r"^\[(\d+)\] (\w+) (\S+)", re.M)
_CALLS = re.compile(r"^   ─(?:calls|dispatches_to)→ \[(\d+)\]", re.M)
_PRINTS = re.compile(r'^   prints L\S+ · \S+ · .*?"([^"]{4,80})', re.M)


_FOUND = re.compile(r"^\d+\. graph:\S+ · function (\S+)", re.M)
_NUMBER = re.compile(r"\[tool result #(\d+)\]")


def _look(question: str, n: int) -> AIMessage:
    words = [w for w in re.findall(r"[A-Za-z0-9_]+", question) if w.lower() not in _PLAIN]
    find = [" ".join(words[:4]), *words[:5]] if len(words) > 1 else words
    return AIMessage(
        content="",
        tool_calls=[_call("graph_explore", {"find": find or [question], "steps": 2}, n)],
    )


def in_chat(question: str, tools: list[str], turn: list[BaseMessage], n: int) -> AIMessage | None:
    """A question to the agent of an investigation; None when no code fits its words."""
    seen = {m.name: str(m.content) for m in turn if isinstance(m, ToolMessage)}
    explored = seen.get("graph_explore")
    if explored is None:
        return _look(question, n)
    names = list(dict.fromkeys(_FOUND.findall(explored)))
    if not names:
        return None
    number = _NUMBER.search(explored)
    if "graph_log_lines" in tools and "graph_log_lines" not in seen and number:
        args = {"look_up": int(number[1])}
        return AIMessage(content="", tool_calls=[_call("graph_log_lines", args, n)])
    those = ", ".join(f"`{x}`" for x in names[:3])
    return AIMessage(
        content=f"**Demo model, no LLM.** This code fits the words of your question: {those}. "
        "A real model would say here what the code does and what the logs show of it."
    )


def step(question: str, turn: list[BaseMessage], n: int) -> AIMessage:
    seen = [str(m.content) for m in turn if isinstance(m, ToolMessage)]
    if not seen:
        return _look(question, n)
    blocks = re.split(r"\n(?=\[\d+\] )", seen[0])
    names = {m[1]: m[3] for m in _NODE.finditer(seen[0])}
    if len(seen) > 1 or not names:
        return AIMessage(content="", tool_calls=[_call("answer", {"outcome": "nothing_found"}, n)])
    sentences = []
    for block in blocks:
        head = _NODE.match(block)
        if head is None or head[2] != "function":
            continue
        text = f"Demo model: {head[3]} fits the words of the question [{head[1]}]"
        called = list(dict.fromkeys(c for c in _CALLS.findall(block) if c in names))[:4]
        if called:
            text += " and can call " + ", ".join(f"{names[c]} [{c}]" for c in called)
        elif prints := _PRINTS.search(block):
            text += f' and logs "{prints[1].strip()}"'
        sentences.append(text + ".")
        if len(sentences) == 3:
            break
    if not sentences:
        n1, name = next(iter(names.items()))
        sentences = [f"Demo model: {name} fits the words of the question [{n1}]."]
    return AIMessage(
        content="",
        tool_calls=[_call("answer", {"outcome": "answered", "sentences": sentences}, n)],
    )
