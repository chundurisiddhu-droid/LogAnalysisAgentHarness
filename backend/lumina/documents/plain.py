"""Text files: HTML, Markdown, and plain text."""

import re
from html.parser import HTMLParser
from pathlib import Path

from lumina.documents.chapters import Builder, Document, lost_picture, split_number

ELSEWHERE = "it is not in this file"
LINES = 200  # of a text without headings make one part
MD_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*$")
MD_PICTURE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
BLOCKS = {"p", "div", "li", "pre", "section", "article", "ul", "ol", "dl", "dt", "dd", "table"}
HIDDEN = {"script", "style", "head", "template", "noscript", "nav"}


def decoded(path: Path) -> str:
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


class _Html(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out = Builder()
        self.lost = 0
        self._text: list[str] = []
        self._heading = 0
        self._hidden = 0
        self._row: list[str] | None = None
        self._pre = 0

    def _flush(self) -> None:
        text = "".join(self._text)
        self._text = []
        if not self._pre:
            text = " ".join(text.split())
        if text.strip():
            self.out.line(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in HIDDEN:
            self._hidden += 1
        elif tag == "img":
            self.lost += 1
            said = (dict(attrs).get("alt") or "").strip()
            self._text.append(f" {lost_picture(ELSEWHERE + (f', {said}' if said else ''))} ")
        elif re.fullmatch(r"h[1-6]", tag):
            self._flush()
            self._heading = int(tag[1])
        elif tag == "tr":
            self._flush()
            self._row = []
        elif tag == "br":
            self._text.append("\n" if self._pre else " ")
        elif tag in BLOCKS and self._row is None:
            self._flush()
            self._pre += tag == "pre"
            if tag == "li":
                self._text.append("- ")

    def handle_endtag(self, tag: str) -> None:
        if tag in HIDDEN:
            self._hidden = max(0, self._hidden - 1)
        elif re.fullmatch(r"h[1-6]", tag) and self._heading:
            title = " ".join("".join(self._text).split())
            self._text = []
            if title:
                self.out.heading(title, self._heading)
            self._heading = 0
        elif tag in ("td", "th") and self._row is not None:
            self._row.append(" ".join("".join(self._text).split()))
            self._text = []
        elif tag == "tr" and self._row is not None:
            if any(self._row):
                self.out.line("| " + " | ".join(self._row) + " |")
            self._row = None
        elif tag in BLOCKS and self._row is None:
            self._flush()
            if tag == "pre":
                self._pre = max(0, self._pre - 1)

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self._text.append(data)


def read_html(path: Path) -> Document:
    parser = _Html()
    parser.feed(decoded(path))
    parser.close()
    parser._flush()
    return Document("html", parser.out.done(), lost=parser.lost)


def _lost(m: re.Match[str]) -> str:
    return lost_picture(ELSEWHERE + (f", {m[1]}" if m[1] else ""))


def read_markdown(path: Path) -> Document:
    out, lost, fenced = Builder(), 0, False
    for line in decoded(path).splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        m = None if fenced else MD_HEADING.match(line)
        if m:
            out.heading(m[2], len(m[1]))
            continue
        lost += len(MD_PICTURE.findall(line))
        out.line(MD_PICTURE.sub(_lost, line))
    return Document("markdown", out.done(), lost=lost)


def read_text(path: Path) -> Document:
    from lumina.documents.pdf import _follows, _is_heading  # noqa: PLC0415

    lines = decoded(path).splitlines()
    out, found, before = Builder(), 0, ""
    for line in lines:
        number = split_number(line)[0] if _is_heading(line) else ""
        if number and _follows(number, before):
            out.heading(line.strip(), number.count(".") + 1)
            found, before = found + 1, number
        else:
            out.line(line)
    if found < 3:
        out = Builder()
        for i in range(0, len(lines), LINES):
            out.heading(f"Lines {i + 1} to {min(i + LINES, len(lines))}")
            for line in lines[i : i + LINES]:
                out.line(line)
    return Document("text", out.done())
