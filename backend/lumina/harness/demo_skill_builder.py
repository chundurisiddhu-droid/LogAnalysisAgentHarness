"""The demo model in the skill builder: it writes a skill with the real tools, without an LLM.

It groups the code by folders, matches the chapters of a document by their titles, and puts
together what the tools return: whole sentences of the document, log messages of the code. It
understands nothing, and says so. It is for showing and testing LUMINA.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from lumina.harness.demo_fta import pairs
from lumina.harness.demo_model import DemoModel

SAID = re.compile(r"\[said:(\d+)\] ([^:\n]+): ((?:(?!\[said:|\[LUMINA\]).)*)", re.S)
FOLDER = re.compile(r"^(\S+/) · ([\d,]+) files?, [^\n]*?(?: · tags ([^\n]+))?$", re.M)
CHAPTER = re.compile(r"^  (D\d+/\S+) (.+?)(?: \(page \d+\))?$", re.M)
MESSAGE = re.compile(r"^(graph:.+?) · (\S+) · (.*)$", re.M)
DECIDED = re.compile(r"^(.+?) is only in the (?:code|document)\. (Keep it|Leave it out)$", re.M)
HARMLESS = "Which of these messages are harmless at a normal start?"
NONE = "None of them"
NUMBER = re.compile(r"\d+ ?(?:ms|s|seconds?|images?|MB|°C|V)\b")


@dataclass
class _Component:
    name: str
    folders: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    chapters: list[str] = field(default_factory=list)
    also: list[str] = field(default_factory=list)
    decided: bool = True

    def given(self, **more: Any) -> dict[str, Any]:
        """As save_components takes it."""
        return {
            "name": self.name,
            "other_names": self.also,
            "folders": self.folders,
            "log_tags": self.tags,
            "chapters": self.chapters,
            "decided": self.decided,
            **more,
        }


def _listed(state: str) -> list[_Component]:
    part = state.partition("# The components of ")[2].partition("\n# ")[0]
    out = []
    for name, facts in re.findall(r"^- (.+?): (.*)$", part, re.M):
        c = _Component(name, decided="[people haven't decided on it]" not in facts)
        for fact in facts.split("; "):
            for word, values in (
                ("also called ", c.also),
                ("code ", c.folders),
                ("log tags ", c.tags),
                ("chapters ", c.chapters),
            ):
                if fact.startswith(word):
                    text = fact.removeprefix(word).partition(". ")[0].rstrip(".")
                    values += text.split(", ")
        out.append(c)
    return out


def _alike(name: str, title: str) -> bool:
    """framebuf and Frame buffer, detect and Detection."""
    a, b = (re.sub(r"[^a-z]", "", x.lower()) for x in (name, title))
    return min(len(a), len(b)) >= 5 and (a.startswith(b) or b.startswith(a))


def _name(folder: str) -> str:
    text = re.sub(r"[_-]+", " ", folder.rstrip("/").rsplit("/", 1)[-1])
    return text[:1].upper() + text[1:]


def _message(call: str) -> str:
    """The text of a log call, as it looks in a log."""
    found = re.findall(r'"((?:[^"\\]|\\.)*)"', call)
    texts = found[1:] if len(found) > 1 else found
    text = re.sub(r"%[-+ #0]*[\d.]*[hlzjt]*[a-zA-Z]", "<value>", " ".join(texts))
    return f"{found[0]}: {text}" if len(found) > 1 else text


class DemoSkillBuilder(DemoModel):
    def _next(self, messages: list[BaseMessage]) -> AIMessage:
        if not isinstance(messages[0], SystemMessage):
            return AIMessage("(empty)")  # a page from a scanner: it can't see
        state = str(messages[0].content)
        at = max(
            (i for i, m in enumerate(messages) if isinstance(m, HumanMessage) and _written(m)),
            default=0,
        )
        turn = messages[at + 1 :]
        said = SAID.findall(str(messages[at].content))
        item, _, text = said[-1] if said else ("", "", "")
        text = text.strip()
        done = pairs([m for m in turn if not isinstance(m, HumanMessage)])
        listed = _listed(state)
        if not listed and not text and "code_folders" in self.tool_names:
            return self._group(done)
        if text.startswith("Here is ") and "read_chapter" in self.tool_names:
            return self._compare(state, listed, done)
        if (decided := DECIDED.findall(text)) and "write_skill" not in str(turn):
            return self._decide(listed, decided, done)
        written = _skill(state)
        named = [c for c in listed if _names(c, text)]
        if written:
            return self._change(written, text, item, done)
        if named:
            return self._write(named[0], done)
        return AIMessage(
            "I'm the demo model, so I only understand the name of a component from the list, "
            "such as **" + (listed[0].name if listed else "Detection") + "**."
        )

    # -- components ------------------------------------------------------------------------
    def _group(self, done: list[Any]) -> AIMessage:
        if not done:
            return _call("code_folders", depth=3)
        if len(done) == 1:
            found = [(p, t) for p, _, t in FOLDER.findall(done[0][2])]
            # The deepest folders: one that has another one below it is only a place.
            leaves = [
                (p, t) for p, t in found if not any(o != p and o.startswith(p) for o, _ in found)
            ]
            given = [
                _Component(_name(p), [p], t.split(" and ")[0].split(", ") if t else []).given()
                for p, t in leaves[:25]
            ]
            if given:
                return _call("save_components", components=given)
        return AIMessage(
            "These are the components I found in the code graph, by its folders. They are on the "
            "right.\n\nNext, add the **SWAD** with the + button, so that I can use its names. Or "
            "say which skill to build."
        )

    def _compare(self, state: str, listed: list[_Component], done: list[Any]) -> AIMessage:
        if done:
            open_ones = [c for c in listed if not c.decided]
            only = done[0][1]["components"]
            where = {True: "code", False: "document"}
            asked = [
                {
                    "title": f"{c['name']} is only in the {where[bool(c['folders'])]}.",
                    "detail": "Does it belong in the list?",
                    "options": ["Keep it", "Leave it out"],
                }
                for c in only
                if not c["decided"]
            ][:4]
            text = "I compared the document with the code, and took the names of the document."
            if asked:
                return _call("ask", say=text, questions=asked)
            return AIMessage(f"{text} {len(open_ones)} are still open.\n\nWhich skill do we build?")
        chapters = CHAPTER.findall(state)
        given, taken = [], set()
        for c in listed:
            names = [c.name, *c.also]
            fits = [(r, t) for r, t in chapters if any(_alike(n, t) for n in names)]
            if fits:
                ref, title = fits[0]
                taken.add(ref)
                also = [*c.also, c.name] if c.name != title else c.also
                new = _Component(title, c.folders, c.tags, [ref], also)
                given.append(new.given(was=c.name))
            elif not c.chapters:
                given.append(c.given(decided=False))
        parents = {r.rpartition(".")[0] for r in taken if "." in r}
        for ref, title in chapters:
            if ref not in taken and ref.rpartition(".")[0] in parents:
                given.append(_Component(title, chapters=[ref], decided=False).given())
        if not given:
            return AIMessage("I read it, and found no component in it. Which skill do we build?")
        return _call("save_components", components=given)

    def _decide(
        self, listed: list[_Component], decided: list[tuple[str, str]], done: list[Any]
    ) -> AIMessage:
        if done:
            return AIMessage("The list is right now. Which skill do we build?")
        by_name = {c.name: c for c in listed}
        keep = [
            by_name[n].given(decided=True) for n, a in decided if a == "Keep it" and n in by_name
        ]
        out = [n for n, a in decided if a != "Keep it"]
        return _call("save_components", components=keep, remove=out)

    # -- the skill -------------------------------------------------------------------------
    def _write(self, c: _Component, done: list[Any]) -> AIMessage:
        names = [name for name, _, _ in done]
        left = [t for t in ("log_messages", "read_chapter") if t in self.tool_names]
        left = [t for t in left if t not in names]
        if "log_messages" in left and (c.folders or c.tags):
            return _call("log_messages", folders=c.folders, log_tags=c.tags)
        if "read_chapter" in left and c.chapters:
            return _call("read_chapter", chapter=c.chapters[0])
        found = {name: text for name, _, text in done}
        messages = MESSAGE.findall(found.get("log_messages", ""))
        if "write_skill" not in names:
            return _call("write_skill", **_first(c, messages, found.get("read_chapter", "")))
        if not found["write_skill"].startswith("Saved"):
            return AIMessage(f"I couldn't write the skill (demo model): {found['write_skill']}")
        text = (
            f"The skill for **{c.name}** is on the right. Each line shows where it comes from. "
            "I'm the demo model: I put it together from the code graph and the document, without "
            "understanding it."
        )
        warnings = [_message(t) for _, level, t in messages if level == "W"][:3]
        if not warnings:
            return AIMessage(text)
        question = {
            "title": HARMLESS,
            "detail": "The code and the document don't say it.",
            "options": [*(f"`{w}`" for w in warnings), NONE],
        }
        return _call("ask", say=text, questions=[question])

    def _change(self, written: dict[str, Any], text: str, item: str, done: list[Any]) -> AIMessage:
        if done:
            return AIMessage("I changed the skill. What is new is marked.")
        source = [{"ref": f"said:{item}"}]
        sections = written["sections"]
        if text.startswith(HARMLESS):
            answer = text.removeprefix(HARMLESS).strip()
            line = "None is known." if answer == NONE else f"{answer}, at a normal start."
            for s in sections:
                if s["title"].startswith("Harmless"):
                    s["lines"] = [{"text": line, "sources": source}]
        else:
            checks = next((s for s in sections if s["title"] == "What to check"), None)
            if checks is None:
                checks = {"title": "What to check", "numbered": True, "lines": []}
                sections.append(checks)
            checks["lines"].append({"text": " ".join(text.split())[:600], "sources": source})
        return _call("write_skill", **written)


def _written(m: BaseMessage) -> bool:
    """Not the pictures and notes that go along in the middle of an answer."""
    return isinstance(m.content, str) and not m.content.startswith("[LUMINA] Your answer")


def _call(tool: str, /, **args: Any) -> AIMessage:
    # A turn calls each tool once at most, or with other arguments.
    return AIMessage("", tool_calls=[{"name": tool, "args": args, "id": f"demo-{tool}"}])


def _names(c: _Component, text: str) -> bool:
    plain = text.lower()
    return any(re.search(rf"\b{re.escape(n.lower())}\b", plain) for n in (c.name, *c.also))


def _skill(state: str) -> dict[str, Any] | None:
    """The skill as it is, in the form write_skill takes."""
    part = state.partition("# The skill of this chat\n")[2]
    name = re.search(r"^Name: ([\w-]+)\.", part, re.M)
    use = re.search(r"^use_when: (.*)$", part, re.M)
    sections = re.search(r"^sections: (.*)$", part, re.M)
    component = re.search(r"^This chat is about the component (.+)\.$", state, re.M)
    if not (name and use and sections):
        return None
    return {
        "name": name[1],
        "component": component[1] if component else "",
        "use_when": use[1],
        "sections": json.loads(sections[1]),
    }


def _first(c: _Component, messages: list[tuple[str, str, str]], chapter: str) -> dict[str, Any]:
    """A first version from what the tools returned."""
    sections: list[dict[str, Any]] = []

    def add(
        title: str, lines: list[tuple[str, list[dict[str, str]]]], numbered: bool = False
    ) -> None:
        if lines:
            given = [{"text": text, "sources": sources} for text, sources in lines]
            sections.append({"title": title, "numbered": numbered, "lines": given})

    ref, sentences = "", []
    for line in chapter.splitlines():
        if m := re.match(r"## (D\d+/\S+) ", line):
            ref = m[1]
        elif line and not line.startswith(("|", "[", "(")):
            sentences += [(ref, s) for s in re.split(r"(?<=[.!?]) (?=[A-Z])", line)]

    def cited(ref: str, sentence: str) -> tuple[str, list[dict[str, str]]]:
        return sentence, [{"ref": f"doc:{ref}", "quote": sentence}]

    limits = [cited(*s) for s in sentences if NUMBER.search(s[1])]
    add("What it does", [cited(*s) for s in sentences if not NUMBER.search(s[1])][:4])
    where = []
    for tag in c.tags:
        own = next((r for r, _, t in messages if f'"{tag}"' in t), None)
        if own:
            where.append((f"Log tag `{tag}`.", [{"ref": own}]))
    if c.folders and messages:
        code = ", ".join(f"`{f}`" for f in c.folders)
        where.append((f"Code: {code}.", [{"ref": messages[0][0]}]))
    add("Where to look", where)
    good = [
        (f"`{_message(t)}`", [{"ref": r}]) for r, level, t in messages if level in ("I", "D", "V")
    ]
    add("Messages of a run that works", good[:6])
    bad = [
        (f"`{_message(t)}` is {'an error' if level in 'EF' else 'a warning'}.", [{"ref": r}])
        for r, level, t in messages
        if level in ("E", "F", "W")
    ]
    add("What to check", bad[:8], numbered=True)
    add("Limits", limits[:4])
    add("Harmless at a normal start", [("Not known yet.", [])])
    tags = f", or the logs show errors of {' or '.join(c.tags)}" if c.tags else ""
    return {
        "name": re.sub(r"[^a-z0-9]+", "-", c.name.lower()).strip("-")[:60] or "skill",
        "component": c.name,
        "use_when": f"The ticket is about {c.name}{tags}.",
        "sections": sections,
    }
