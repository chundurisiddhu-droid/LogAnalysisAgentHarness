"""The text of a skill, line by line, each with its sources.

The skill builder writes a skill as sections of lines. The agent gets them as Markdown, without
the sources. When someone edits that Markdown by hand, it is read back into lines: those that are
the same keep their sources, the others have the person as their source.
"""

import re
from collections.abc import Iterable
from typing import Any

Section = dict[str, Any]  # {title, numbered, lines: [{text, sources: [...]}]}

HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*$")
ITEM = re.compile(r"^(?:[-*+]|(\d+)[.)])\s+(.*)$")
FENCE = "```"


def render(sections: Iterable[Section]) -> str:
    """As the agent reads it."""
    out: list[str] = []
    for s in sections:
        out.append(f"## {s['title']}")
        for i, line in enumerate(s["lines"], 1):
            text = line["text"].strip()
            if text.startswith(FENCE):
                out.append(text)
                continue
            mark = f"{i}. " if s.get("numbered") else "- "
            out.append(mark + text.replace("\n", "\n" + " " * len(mark)))
        out.append("")
    return "\n".join(out).strip("\n")


def _parsed(text: str) -> list[Section]:
    out: list[Section] = []
    fenced = False
    fresh = True  # the next text starts a line of its own

    def lines() -> list[dict[str, Any]]:
        if not out:
            out.append({"title": "What to know", "numbered": False, "lines": []})
        return out[-1]["lines"]

    for raw in text.replace("\r\n", "\n").split("\n"):
        if raw.strip().startswith(FENCE):
            if fenced:
                lines()[-1]["text"] += f"\n{raw.strip()}"
            else:
                lines().append({"text": raw.strip()})
            fenced, fresh = not fenced, True
            continue
        if fenced:
            lines()[-1]["text"] += f"\n{raw}"
            continue
        if m := HEADING.match(raw):
            out.append({"title": m[1] or "What to know", "numbered": False, "lines": []})
            fresh = True
        elif not raw.strip():
            fresh = True
        elif m := ITEM.match(raw.strip() if fresh else raw):
            here = lines()
            if not here:
                out[-1]["numbered"] = m[1] is not None
            here.append({"text": m[2].strip()})
            fresh = False
        elif fresh or not lines():
            lines().append({"text": raw.strip()})
            fresh = False
        else:
            lines()[-1]["text"] += f"\n{raw.strip()}"
    return [s for s in out if s["lines"]]


def key(text: str) -> str:
    return " ".join(text.split())


def read_back(text: str, before: Iterable[Section], new: dict[str, Any]) -> list[Section]:
    """Edited Markdown as sections. ``new`` is the source of what someone changed."""
    known = {key(x["text"]): x.get("sources") or [] for s in before for x in s["lines"]}
    out = _parsed(text)
    for s in out:
        for line in s["lines"]:
            line["sources"] = known.get(key(line["text"]), [new])
    return out


def changed_lines(sections: Iterable[Section], before: Iterable[Section]) -> set[tuple[int, int]]:
    """(section, line) of what ``before`` doesn't have."""
    known = {(s["title"], key(x["text"])) for s in before for x in s["lines"]}
    return {
        (i, j)
        for i, s in enumerate(sections)
        for j, line in enumerate(s["lines"])
        if (s["title"], key(line["text"])) not in known
    }


def gone_lines(sections: Iterable[Section], before: Iterable[Section]) -> list[str]:
    """What ``before`` said and the skill doesn't say any more."""
    now = {key(x["text"]) for s in sections for x in s["lines"]}
    return [x["text"] for s in before for x in s["lines"] if key(x["text"]) not in now]


def code_words(sections: Iterable[Section]) -> list[str]:
    """What is written as code: names, log tags and log messages."""
    found = [w for s in sections for x in s["lines"] for w in re.findall(r"`([^`\n]+)`", x["text"])]
    return list(dict.fromkeys(w.strip() for w in found if w.strip()))
