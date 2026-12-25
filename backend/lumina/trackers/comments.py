"""A comment as LUMINA writes it, and the forms Jira and RTC take.

The text comes from an agent's report and from a person, so nothing in it may act as markup:
no mention that sends somebody an e-mail, no macro, no picture that is loaded from elsewhere.
"""

import html
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

# The end of every comment that LUMINA writes. It is also how LUMINA knows one again.
FOOT = "An AI agent wrote it from the logs and the code: check it before you act on it."


def by_lumina(body: str) -> bool:
    """Is this ticket comment one that LUMINA wrote, or that somebody pasted from it? An answer
    that quotes one and goes on is not."""
    return " ".join(body.split()).endswith(FOOT)


@dataclass(frozen=True)
class Span:
    text: str
    bold: bool = False
    code: bool = False
    href: str = ""


Line = tuple[Span, ...]


@dataclass(frozen=True)
class Block:
    """A paragraph (one line of spans, in which a newline is a line break) or a list."""

    kind: Literal["text", "list"]
    lines: tuple[Line, ...]


_INLINE = re.compile(r"\*\*(.+?)\*\*|`([^`]+)`", re.S)


def spans(value: str) -> Line:
    """Text of a report, where ``**bold**`` and ```code``` mean what they say."""
    out: list[Span] = []
    at = 0
    for m in _INLINE.finditer(value):
        if m.start() > at:
            out.append(Span(value[at : m.start()]))
        out.append(Span(m[1], bold=True) if m[1] else Span(m[2], code=True))
        at = m.end()
    if at < len(value):
        out.append(Span(value[at:]))
    return tuple(out)


# --- Jira Cloud: Atlassian Document Format --------------------------------------------------


def _adf_line(line: Line) -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    for span in line:
        marks: list[dict[str, Any]] = []
        if span.code:  # Jira takes no other mark but a link next to it
            marks.append({"type": "code"})
        elif span.bold:
            marks.append({"type": "strong"})
        if span.href:
            marks.append({"type": "link", "attrs": {"href": span.href}})
        for i, part in enumerate(span.text.split("\n")):
            if i:
                content.append({"type": "hardBreak"})
            if part:
                node: dict[str, Any] = {"type": "text", "text": part}
                content.append({**node, "marks": marks} if marks else node)
    return {"type": "paragraph", "content": content}


def to_adf(blocks: Sequence[Block]) -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    for block in blocks:
        if block.kind == "text":
            content += [_adf_line(line) for line in block.lines]
        else:
            items = [{"type": "listItem", "content": [_adf_line(line)]} for line in block.lines]
            content.append({"type": "bulletList", "content": items})
    return {"type": "doc", "version": 1, "content": content}


# --- Jira Data Center: wiki text ------------------------------------------------------------

# Links, macros, pictures and tables, wherever they are.
_WIKI_ALWAYS = r"[{}\[\]|!]"
# Bold, italic, lists and so on, only where Jira reads them as such: not in a_name or 10-20.
_WIKI_EDGE = r"(?<![A-Za-z0-9])[*_+^~\-#]|[*_+^~\-#](?![A-Za-z0-9])"
# Smileys such as (x), :D and ;), a citation, and a heading or a quote at the start of a line.
_WIKI_REST = (
    r"\((?=(?:[xyni!/?+\-*]|\*[rgby]|on|off|flag|flagoff)\))|[:;](?=[)(DPp|](?![A-Za-z0-9]))"
    r"|\?(?=\?)|(?m:(?<=^h[1-6])\.|(?<=^bq)\.)"
)
_WIKI = re.compile(rf"(\\)|({_WIKI_ALWAYS}|{_WIKI_EDGE}|{_WIKI_REST})")


def wiki_escape(value: str) -> str:
    # Two backslashes are a line break in Jira, so one that is meant is written as a number.
    return _WIKI.sub(lambda m: "&#92;" if m[1] else "\\" + m[2], value)


def _wiki_line(line: Line) -> str:
    out = []
    for span in line:
        safe = wiki_escape(span.text)
        if span.href:
            out.append(f"[{safe}|{span.href}]")
        elif span.code and "\n" not in span.text:
            out.append("{{" + safe + "}}")
        elif span.bold and "\n" not in span.text:
            out.append(f"*{safe}*")
        else:
            out.append(safe)
    return "".join(out)


def to_wiki(blocks: Sequence[Block]) -> str:
    out = []
    for block in blocks:
        lines = [_wiki_line(line) for line in block.lines]
        if block.kind == "list":  # a line break inside an item must not end the list
            out.append("\n".join("* " + re.sub(r"\n+", " ", line) for line in lines))
        else:
            out += lines
    return "\n\n".join(out)


# --- RTC: XHTML -----------------------------------------------------------------------------

# Characters that XML can't hold at all. A log line quoted in a report may have some.
_NOT_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _html_line(line: Line) -> str:
    out = []
    for span in line:
        safe = html.escape(_NOT_XML.sub(" ", span.text), quote=False).replace("\n", "<br/>")
        if span.href:
            out.append(f'<a href="{html.escape(span.href)}">{safe}</a>')
        elif span.bold:
            out.append(f"<b>{safe}</b>")
        else:
            out.append(safe)
    return "".join(out)


def to_html(blocks: Sequence[Block]) -> str:
    """Only line breaks, bold and links: what RTC's own comment box makes."""
    out = ""
    for block in blocks:
        if block.kind == "list":  # right under its heading
            out += "".join(f"<br/>- {_html_line(line)}" for line in block.lines)
        else:
            out += "".join(f"<br/><br/>{_html_line(line)}" for line in block.lines)
    return re.sub(r"^(<br/>)+", "", out)


def _text_line(line: Line) -> str:
    return "".join(f"{s.text}: {s.href}" if s.href else s.text for s in line)


def to_text(blocks: Sequence[Block]) -> str:
    out = ""
    for block in blocks:
        start = "\n- " if block.kind == "list" else "\n\n"
        out += "".join(start + _text_line(line) for line in block.lines)
    return out.strip()
