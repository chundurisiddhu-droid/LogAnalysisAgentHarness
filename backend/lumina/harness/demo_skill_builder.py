"""The demo model in the skill builder: it writes a skill with the real tools, without an LLM.

It finds the component by its name, matches the chapters of a document by their titles, and puts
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
CHAPTER = re.compile(r"^  (D\d+/\S+) (.+?)(?: \(page \d+\))?$", re.M)
MESSAGE = re.compile(r"^(graph:.+?) · (\S+) · (.*)$", re.M)
HARMLESS = "Which of these messages are harmless at a normal start?"
WHEN = "When should the agent open this skill?"
ABOUT = re.compile(r'^About the line "(.*?)" of the skill: (.*)$', re.S)
ADDED = re.compile(r"\n?\(Added [^\n]+\.\)$")
ONLY_FILES = ("Use this file too.", "Use these files too.")
NONE = "None of them"
NUMBER = re.compile(r"\d+ ?(?:ms|s|seconds?|images?|MB|°C|V)\b")


@dataclass
class _Component:
    name: str
    folders: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    chapters: list[str] = field(default_factory=list)
    also: list[str] = field(default_factory=list)

    def given(self, **more: Any) -> dict[str, Any]:
        """As save_components takes it."""
        return {
            "name": self.name,
            "other_names": self.also,
            "folders": self.folders,
            "log_tags": self.tags,
            "chapters": self.chapters,
            **more,
        }


def _listed(state: str) -> list[_Component]:
    part = state.partition("# The components of ")[2].partition("\n# ")[0]
    out = []
    for name, facts in re.findall(r"^- (.+?): (.*)$", part, re.M):
        c = _Component(name)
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


def _wanted(state: str, text: str) -> tuple[_Component, str] | None:
    """The component that the text names, and what the list calls it. A chapter with its name
    gives its own name, when the list doesn't have that chapter."""
    listed, chapters = _listed(state), CHAPTER.findall(state)
    words = re.findall(r"[A-Za-z]+", text)
    said = [*words, *(a + b for a, b in zip(words, words[1:], strict=False))]
    named = [c for c in listed if any(_names(n, text) for n in (c.name, *c.also))] or [
        c for c in listed if any(_alike(n, w) for n in (c.name, *c.also) for w in said)
    ]
    about = re.search(r"^This chat is about the component (.+)\.$", state, re.M)
    if not named and about:
        named = [c for c in listed if c.name == about[1]]
    if not named:
        fits = [(r, t) for r, t in chapters if _names(t, text)]
        return (_Component(fits[0][1], chapters=[fits[0][0]]), "") if fits else None
    c = named[0]
    if not c.chapters:
        for ref, title in chapters:
            if any(_alike(n, title) for n in (c.name, *c.also)):
                also = [*c.also, c.name] if c.name != title else c.also
                return _Component(title, c.folders, c.tags, [ref], also), c.name
    return c, c.name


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
        if written := _skill(state):
            return self._change(written, state, text, item, done)
        if wanted := _wanted(state, text):
            return self._write(state, *wanted, done)
        listed = _listed(state)
        return AIMessage(
            "I'm the demo model, so I only understand the name of a component, such as **"
            + (listed[0].name if listed else "Detection")
            + "**. Write it, and I put together what the code and the documents say about it."
        )

    # -- the skill -------------------------------------------------------------------------
    def _write(self, state: str, c: _Component, was: str, done: list[Any]) -> AIMessage:
        names = [name for name, _, _ in done]
        if c.name != was and "save_components" not in names:
            return _call("save_components", components=[c.given(was=was)])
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
        questions = []
        if warnings := [_message(t) for _, level, t in messages if level == "W"][:3]:
            questions.append(
                {
                    "title": HARMLESS,
                    "detail": "The code and the documents don't say it.",
                    "options": [*(f"`{w}`" for w in warnings), NONE],
                    "several": True,
                }
            )
        if c.tags:
            options = [f"Only for tickets about {c.name}", "Also when the logs show its errors"]
            questions.append({"title": WHEN, "options": options})
        return _call("ask", say=text, questions=questions) if questions else AIMessage(text)

    def _change(
        self, written: dict[str, Any], state: str, text: str, item: str, done: list[Any]
    ) -> AIMessage:
        names, sections = [name for name, _, _ in done], written["sections"]
        if "write_skill" in names:
            return AIMessage("I changed the skill. What is new is marked.")
        source, more = [{"ref": f"said:{item}"}], []
        text, added = ADDED.subn("", text)
        if about := ABOUT.match(text):
            for s in sections:
                for line in s["lines"]:
                    if line["text"] == about[1]:
                        line |= {"text": _one_line(about[2]), "sources": source}
            return _call("write_skill", **written)
        for line in text.splitlines():
            if line.startswith(HARMLESS):
                answer = line.removeprefix(HARMLESS).strip()
                said = "None is known." if answer == NONE else f"{answer}, at a normal start."
                for s in sections:
                    if s["title"].startswith("Harmless"):
                        s["lines"] = [{"text": said, "sources": source}]
            elif line.startswith(WHEN):
                if "Only for" in line:
                    written["use_when"] = f"The ticket is about {written['component']}."
            elif line.strip() not in ONLY_FILES:
                more.append(line)
        if rest := _one_line(" ".join(more)):
            _section(sections, "What to check", True).append({"text": rest, "sources": source})
        if added:
            cited = {re.sub(r"^doc:|/.*", "", r) for r in re.findall(r"doc:D\d+/", str(sections))}
            fits = [
                ref
                for ref, title in CHAPTER.findall(state)
                if ref.partition("/")[0] not in cited and _alike(written["component"], title)
            ]
            if fits and "read_chapter" not in names:
                return _call("read_chapter", chapter=fits[0])
            if not fits and not rest:
                return AIMessage(
                    "I looked for a chapter with the name of the component in the new files, and "
                    "found none. The skill stays as it is (demo model)."
                )
            for where, sentence in _sentences(done[0][2] if done else "")[:4]:
                title = "Limits" if NUMBER.search(sentence) else "What it does"
                _section(sections, title).append(_cited(where, sentence))
        return _call("write_skill", **written)


def _one_line(text: str) -> str:
    return " ".join(text.split())[:600]


def _section(
    sections: list[dict[str, Any]], title: str, numbered: bool = False
) -> list[dict[str, Any]]:
    """Its lines. A new one goes to the end."""
    found = next((s for s in sections if s["title"] == title), None)
    if found is None:
        found = {"title": title, "numbered": numbered, "lines": []}
        sections.append(found)
    return found["lines"]


def _sentences(chapter: str) -> list[tuple[str, str]]:
    """What read_chapter returned, as (chapter, sentence)."""
    ref, out = "", []
    for line in chapter.splitlines():
        if m := re.match(r"## (D\d+/\S+) ", line):
            ref = m[1]
        elif line and not line.startswith(("|", "[", "(")):
            out += [(ref, s) for s in re.split(r"(?<=[.!?]) (?=[A-Z])", line)]
    return out


def _cited(ref: str, sentence: str) -> dict[str, Any]:
    return {"text": sentence, "sources": [{"ref": f"doc:{ref}", "quote": sentence}]}


def _written(m: BaseMessage) -> bool:
    """Not the pictures and notes that go along in the middle of an answer."""
    return isinstance(m.content, str) and not m.content.startswith("[LUMINA] Your answer")


def _call(tool: str, /, **args: Any) -> AIMessage:
    # A turn calls each tool once at most, or with other arguments.
    return AIMessage("", tool_calls=[{"name": tool, "args": args, "id": f"demo-{tool}"}])


def _names(name: str, text: str) -> bool:
    return bool(re.search(rf"\b{re.escape(name.lower())}\b", text.lower()))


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

    def add(title: str, lines: list[dict[str, Any]], numbered: bool = False) -> None:
        if lines:
            sections.append({"title": title, "numbered": numbered, "lines": lines})

    def line(text: str, *refs: str) -> dict[str, Any]:
        return {"text": text, "sources": [{"ref": r} for r in refs]}

    said = _sentences(chapter)
    add("What it does", [_cited(*s) for s in said if not NUMBER.search(s[1])][:4])
    where = []
    for tag in c.tags:
        own = next((r for r, _, t in messages if f'"{tag}"' in t), None)
        if own:
            where.append(line(f"Log tag `{tag}`.", own))
    if c.folders and messages:
        code = ", ".join(f"`{f}`" for f in c.folders)
        where.append(line(f"Code: {code}.", messages[0][0]))
    add("Where to look", where)
    good = [line(f"`{_message(t)}`", r) for r, level, t in messages if level in ("I", "D", "V")]
    add("Messages of a run that works", good[:6])
    bad = [
        line(f"`{_message(t)}` is {'an error' if level in 'EF' else 'a warning'}.", r)
        for r, level, t in messages
        if level in ("E", "F", "W")
    ]
    add("What to check", bad[:8], numbered=True)
    add("Limits", [_cited(*s) for s in said if NUMBER.search(s[1])][:4])
    add("Harmless at a normal start", [line("Not known yet.")])
    tags = f", or the logs show errors of {' or '.join(c.tags)}" if c.tags else ""
    return {
        "name": re.sub(r"[^a-z0-9]+", "-", c.name.lower()).strip("-")[:60] or "skill",
        "component": c.name,
        "use_when": f"The ticket is about {c.name}{tags}.",
        "sections": sections,
    }
