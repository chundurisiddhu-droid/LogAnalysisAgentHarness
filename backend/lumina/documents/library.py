"""The documents of a project while an agent works with them: their chapters, searching them, and
finding what a source quotes."""

import re
from dataclasses import dataclass, field
from pathlib import Path

from lumina.documents.chapters import PAGE, Chapter, Document
from lumina.graphs.index import words

PART = 12_000  # characters of a chapter that the agent gets at once
CONTENTS = 260  # lines of the list of chapters
SNIPPETS = 3


@dataclass
class Text:
    """One document. ``name`` is how a source names it, such as D1."""

    name: str
    label: str
    filename: str
    document: Document
    folder: Path

    def chapter(self, key: str) -> Chapter | None:
        return next((c for c in self.document.chapters if c.key == key), None)


@dataclass
class Library:
    texts: list[Text] = field(default_factory=list)

    def find(self, ref: str) -> tuple[Text | None, str]:
        """The document of D1/5.4, and the rest."""
        name, _, rest = ref.strip().removeprefix("doc:").partition("/")
        return next((t for t in self.texts if t.name.lower() == name.lower()), None), rest.strip()

    def chapter(self, ref: str) -> tuple[Text, Chapter] | None:
        text, key = self.find(ref)
        found = text.chapter(key) if text else None
        return (text, found) if text and found else None

    # -- for the prompt --------------------------------------------------------------------
    def contents(self) -> str:
        out = []
        for t in self.texts:
            d = t.document
            size = _counted(d.pages or len(d.chapters), "page" if d.pages else "chapter")
            out.append(f"{t.name} = {t.label} ({t.filename}), {size}{_missing(d)}")
            level = max((c.level for c in d.chapters), default=1)
            while level > 1 and sum(c.level <= level for c in d.chapters) > CONTENTS:
                level -= 1
            shown = [c for c in d.chapters if c.level <= level]
            for c in shown[:CONTENTS]:
                page = f" (page {c.page})" if c.page else ""
                out.append(f"  {t.name}/{c.key} {c.title}{page}")
            if len(shown) < len(d.chapters):
                out.append("  Deeper chapters are not listed; read_chapter shows them.")
            if len(shown) > CONTENTS:
                out.append(f"  and {len(shown) - CONTENTS} more: find them with search_documents")
        return "\n".join(out)

    # -- reading ---------------------------------------------------------------------------
    def read(self, ref: str, part: int = 1) -> str:
        """A chapter with those below it."""
        found = self.chapter(ref)
        if found is None:
            return f"Error: there is no chapter {ref!r}. Take a name from the list, such as D1/5.4."
        text, first = found
        chapters = text.document.chapters
        at = chapters.index(first)
        end = at + 1
        while end < len(chapters) and chapters[end].level > first.level:
            end += 1
        body = "\n\n".join(_with_title(text.name, c) for c in chapters[at:end])
        parts = max(1, -(-len(body) // PART))
        part = min(max(part, 1), parts)
        shown = body[(part - 1) * PART : part * PART]
        more = f"\n\n(part {part} of {parts}: ask for part {part + 1})" if part < parts else ""
        return shown + more

    def search(self, phrase: str, limit: int = 15) -> str:
        wanted = words(phrase)
        hits = []
        for t in self.texts:
            for c in t.document.chapters:
                have = words(c.title) | words(c.text)
                got = {w for w in wanted if w in have or any(_near(w, h) for h in have)}
                if got:
                    in_title = len(got & words(c.title))
                    hits.append((len(got), in_title, t, c, got))
        if not hits:
            return f"No chapter has {phrase!r}. Try other words."
        hits.sort(key=lambda h: (-h[0], -h[1]))
        out = [f"{_counted(len(hits), 'chapter')}, the best first:"]
        for n, _, t, c, got in hits[:limit]:
            page = f" (page {c.page})" if c.page else ""
            some = "" if n == len(wanted) else f" · only {', '.join(sorted(got))}"
            out.append(f"{t.name}/{c.key} {c.title}{page}{some}")
            lines = [x.strip() for x in c.text.splitlines() if got & _with_near(x, got)]
            out += [f"   {x[:220]}" for x in lines[:SNIPPETS]]
        return "\n".join(out)

    # -- sources ---------------------------------------------------------------------------
    def quoted(self, c: Chapter, quote: str) -> tuple[bool, int | None]:
        """Is it there word for word, and on which page? Spaces and line ends don't count."""
        plain, pages = _squeeze(c.text)
        at = plain.find(_squeeze(quote)[0]) if quote.strip() else -1
        if at < 0:
            return False, c.page
        return True, next((p for start, p in reversed(pages) if start <= at), c.page)


def _squeeze(text: str) -> tuple[str, list[tuple[int, int]]]:
    """The text without spaces and signs, and where each page begins in it."""
    out, pages, size, last = [], [], 0, 0
    for m in [*PAGE.finditer(text), None]:
        piece = re.sub(r"[\W_]+", "", text[last : m.start() if m else None]).lower()
        out.append(piece)
        size += len(piece)
        if m:
            pages.append((size, int(m[1])))
            last = m.end()
    return "".join(out), pages


def _with_title(name: str, c: Chapter) -> str:
    page = f" (page {c.page})" if c.page else ""
    return f"## {name}/{c.key} {c.title}{page}\n{c.text or '(no text of its own)'}"


def _near(word: str, other: str) -> bool:
    """Simple endings: "limit" finds "limits"."""
    a, b = sorted((word, other), key=len)
    return len(a) >= 4 and b.startswith(a) and len(b) - len(a) <= 3


def _with_near(line: str, wanted: set[str]) -> set[str]:
    have = words(line)
    return {w for w in wanted if w in have or any(_near(w, h) for h in have)}


def _counted(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


def _missing(d: Document) -> str:
    out = ""
    if d.pictures:
        out += f", {_counted(d.pictures, 'picture')} you can look at"
    if d.lost:
        out += f", {_counted(d.lost, 'picture')} that LUMINA can't open"
    if d.unread:
        out += f", {_counted(d.unread, 'page')} from a scanner, not read"
    return out
