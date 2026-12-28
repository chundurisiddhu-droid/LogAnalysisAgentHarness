"""What every reader makes of a document: chapters of text, in their order."""

import re
from dataclasses import asdict, dataclass, field
from typing import Any

MAX_TITLE = 160
PICTURE_KEY = re.compile(r"\[picture (p\d+)")
PAGE = re.compile(r"^\[page (\d+)\]$", re.MULTILINE)
# "5.4.2 Time limits", "A.1 Signals", "5. Components"
NUMBERED = re.compile(r"^((?:\d+|[A-Z](?=\.\d))(?:\.\d+)*)\.?\s+(\S.*)$")


def picture(key: str, said: str = "") -> str:
    """Where a picture stands in the text. ``key`` is how the model asks for it."""
    said = " ".join(said.split())
    return f"[picture {key}{f': {said[:200]}' if said else ''}]"


def lost_picture(why: str) -> str:
    return f"[a picture that LUMINA can't open: {why}]"


class CantRead(Exception):
    """The message is for the person who gave LUMINA the document."""


@dataclass
class Chapter:
    key: str  # how a source names it: its number in the document, or c<position>
    title: str
    number: str = ""
    level: int = 1
    page: int | None = None  # only a PDF has pages
    text: str = ""


@dataclass
class Document:
    kind: str
    chapters: list[Chapter] = field(default_factory=list)
    pages: int | None = None
    pictures: int = 0  # the model can look at these, as p1, p2 or, in a PDF, as p<page>
    lost: int = 0  # pictures in a format that LUMINA can't open
    from_pictures: int = 0  # pages whose text the model read from a picture
    unread: int = 0  # pages that are only a picture and that nobody could read

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "Document":
        chapters = [Chapter(**c) for c in data["chapters"]]
        return cls(**{**data, "chapters": chapters})


def split_number(title: str) -> tuple[str, str]:
    """("5.4", "Detection") of "5.4 Detection"."""
    title = " ".join(title.split())
    m = NUMBERED.match(title)
    return (m[1], m[2]) if m else ("", title)


class Builder:
    """Collects the text of a document under its headings."""

    def __init__(self) -> None:
        self.chapters: list[Chapter] = []
        self._lines: list[str] = []

    def heading(
        self, title: str, level: int = 1, number: str = "", page: int | None = None
    ) -> None:
        self._close()
        if not number:
            number, title = split_number(title)
        self.chapters.append(Chapter("", title[:MAX_TITLE].strip(), number, max(1, level), page))

    def line(self, text: str) -> None:
        self._lines.append(text.rstrip())

    def _close(self) -> None:
        while self._lines and (not self._lines[-1].strip() or PAGE.match(self._lines[-1])):
            self._lines.pop()  # a page that begins with the next heading
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(self._lines)).strip("\n")
        self._lines = []
        if not text.strip():
            return
        if not self.chapters:
            self.chapters.append(Chapter("", "Before the first chapter"))
        last = self.chapters[-1]
        last.text = f"{last.text}\n{text}".strip("\n")

    def done(self) -> list[Chapter]:
        """The chapters, each with a key that no other has."""
        self._close()
        used: set[str] = set()
        for i, c in enumerate(self.chapters, 1):
            c.key = c.number if c.number and c.number not in used else f"c{i}"
            used.add(c.key)
            c.title = c.title or c.number or f"Part {i}"
        return self.chapters
