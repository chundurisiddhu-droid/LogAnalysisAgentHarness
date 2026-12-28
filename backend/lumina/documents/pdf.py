"""PDF files: text page by page, cut into chapters.

The chapters come from the bookmarks of the PDF. Without them they come from lines that look like
numbered headings, and without those each page is one.

A page from a scanner has no text: it is only a picture. :func:`extract` says which pages these
are, a model reads them (services/documents.py), and :func:`build` puts it all together. Any page
can be looked at as a picture; the text says so where a page has a drawing.
"""

import ctypes
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pypdfium2
import pypdfium2.raw as pdfium
from pypdf import PasswordType, PdfReader
from pypdf.errors import PyPdfError

from lumina.documents.chapters import (
    NUMBERED,
    Builder,
    CantRead,
    Document,
    picture,
    split_number,
)

FEW = 25  # characters: a page with fewer has no text to speak of
MIN_HEADINGS = 3
DOTS = re.compile(r"(\.\s?){4,}|\s\d+$")  # a line of the contents list
GAP = re.compile(r" {4,}")
SMALL = 100  # pixels: a smaller picture is an icon
SLANTED = 3  # lines that are not level or upright: a table has none, a diagram has arrows
MAX_PATHS = 4000  # looked at on one page


@dataclass
class Pages:
    """What a PDF has, before the pages from a scanner are read."""

    texts: list[str]
    marks: list[tuple[int, str, int]] = field(default_factory=list)  # page from 0, title, level
    drawings: list[int] = field(default_factory=list)  # pages from 1
    only_pictures: list[int] = field(default_factory=list)  # pages from 1, without text


def _page_text(page: Any) -> str:
    """Laid out as on the page, so that the columns of a table stay apart."""
    try:
        text = page.extract_text(extraction_mode="layout")
    except Exception:  # some fonts have no widths; the plain way needs none
        text = page.extract_text()
    lines = [GAP.sub("    ", line.rstrip()) for line in text.splitlines()]
    left = min((len(x) - len(x.lstrip()) for x in lines if x.strip()), default=0)
    return "\n".join(x[left:] for x in lines)


def _images(page: Any) -> set[Any]:
    """The pictures of a page, by their number in the file. They are not opened."""
    try:
        objects = page["/Resources"]["/XObject"]
    except (KeyError, TypeError):
        return set()
    out = set()
    for name in objects:
        ref, found = objects.raw_get(name), objects[name]
        if found.get("/Subtype") == "/Form":  # a group: what is in it counts
            out |= _images(found)
        elif min(int(found.get("/Width", 0)), int(found.get("/Height", 0))) >= SMALL:
            out.add(getattr(ref, "idnum", id(ref)))
    return out


def _is_drawn(page: Any) -> bool:
    """Is there a diagram of lines? A table has level and upright lines only."""
    slanted = 0
    x, y = ctypes.c_float(), ctypes.c_float()
    for i, path in enumerate(page.get_objects(filter=[pdfium.FPDF_PAGEOBJ_PATH], max_depth=4)):
        if i > MAX_PATHS:
            break
        points = []
        for n in range(min(pdfium.FPDFPath_CountSegments(path.raw), 50)):
            segment = pdfium.FPDFPath_GetPathSegment(path.raw, n)
            pdfium.FPDFPathSegment_GetPoint(segment, x, y)
            points.append((x.value, y.value))
        slanted += any(
            abs(a[0] - b[0]) > 1 and abs(a[1] - b[1]) > 1
            for a, b in zip(points, points[1:], strict=False)
        )
        if slanted >= SLANTED:
            return True
    return False


def _plain(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def _without_repeats(pages: list[str]) -> list[str]:
    """Without the head and foot line that most pages have."""

    def ends(text: str) -> list[str]:
        lines = [x for x in text.splitlines() if x.strip()]
        return [*lines[:2], *lines[-2:]]

    def key(line: str) -> str:
        return re.sub(r"\d+", "0", _plain(line))

    if len(pages) < 5:
        return pages
    often = Counter(k for p in pages for k in {key(x) for x in ends(p)})
    gone = {k for k, n in often.items() if n > len(pages) / 2 and k}
    out = []
    for text in pages:
        at = {id(x) for x in ends(text)}
        lines = text.splitlines()
        drop = {i for i, x in enumerate(lines) if x.strip() and key(x) in gone}
        edge = [i for i, x in enumerate(lines) if x.strip()]
        drop &= {*edge[:2], *edge[-2:]} if at else set()
        out.append("\n".join(x for i, x in enumerate(lines) if i not in drop))
    return out


def _bookmarks(reader: PdfReader) -> list[tuple[int, str, int]]:
    """(page from 0, title, level) of each, in the order of the pages."""
    out: list[tuple[int, str, int]] = []

    def walk(items: list[Any], level: int) -> None:
        for item in items:
            if isinstance(item, list):
                walk(item, level + 1)
                continue
            page = reader.get_destination_page_number(item)
            title = " ".join(str(item.title or "").split())
            if title and page is not None and page >= 0:
                out.append((page, title, level))

    try:
        walk(reader.outline, 1)
    except Exception:  # damaged bookmarks: the headings in the text have to do
        return []
    return sorted(out, key=lambda b: b[0]) if len(out) >= 2 else []


def _heading_lines(lines: list[str], title: str, start: int) -> tuple[int, int] | None:
    """Where the heading of a bookmark is on its page: from, to. It can go over two lines."""
    wanted = _plain(title)
    bare = _plain(split_number(title)[1])
    for i in range(start, len(lines)):
        one, two = _plain(lines[i]), _plain("".join(lines[i : i + 2]))
        if one and (one in (wanted, bare) or split_plain(lines[i]) == bare):
            return i, i + 1
        if one and two in (wanted, bare):
            return i, i + 2
    return None


def split_plain(line: str) -> str:
    return _plain(split_number(line)[1])


def _by_bookmarks(pages: list[str], marks: list[tuple[int, str, int]]) -> Builder:
    out = Builder()
    by_page: dict[int, list[tuple[str, int]]] = {}
    for page, title, level in marks:
        by_page.setdefault(page, []).append((title, level))
    for n, text in enumerate(pages):
        lines, at = text.splitlines(), 0
        out.line(f"[page {n + 1}]")
        for title, level in by_page.get(n, []):
            found = _heading_lines(lines, title, at)
            if found is not None:
                for line in lines[at : found[0]]:
                    out.line(line)
                at = found[1]
            out.heading(title, level, page=n + 1)
        for line in lines[at:]:
            out.line(line)
    return out


def _is_heading(line: str) -> bool:
    text = line.strip()
    m = NUMBERED.match(text)
    return bool(
        m
        and len(text) <= 90
        and m[2][0].isupper()
        and not DOTS.search(text)
        and not text.endswith((".", ",", ";", ":"))
        and "    " not in text
    )


def _follows(number: str, before: str) -> bool:
    """5.4 can come after 5.3.2 or 5, but not after 7: such a line is no heading."""

    def key(text: str) -> list[tuple[int, int | str]]:
        return [(0, int(p)) if p.isdigit() else (1, p) for p in text.split(".")]

    if not before:
        return True
    new, old = key(number), key(before)
    return new > old and (new[0] == old[0] or new[0][0] != old[0][0] or new[0][1] == old[0][1] + 1)  # type: ignore[operator]


def _by_headings(pages: list[str]) -> Builder | None:
    out = Builder()
    found, before = 0, ""
    for n, text in enumerate(pages):
        out.line(f"[page {n + 1}]")
        for line in text.splitlines():
            if _is_heading(line):
                number, _ = split_number(line)
                if _follows(number, before):
                    out.heading(line, number.count(".") + 1, page=n + 1)
                    found, before = found + 1, number
                    continue
            out.line(line)
    return out if found >= MIN_HEADINGS else None


def _by_pages(pages: list[str]) -> Builder:
    out = Builder()
    for n, text in enumerate(pages):
        if text.strip():
            out.heading(f"Page {n + 1}", page=n + 1)
            for line in text.splitlines():
                out.line(line)
    return out


def extract(path: Path) -> Pages:
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    try:
        reader = PdfReader(path)
        if reader.is_encrypted and reader.decrypt("") == PasswordType.NOT_DECRYPTED:
            raise CantRead("This PDF has a password. Save it without one and add it again.")
        images = [_images(page) for page in reader.pages]
        texts = [_page_text(page) for page in reader.pages]
        marks = _bookmarks(reader)
    except (PyPdfError, OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
        raise CantRead("LUMINA can't open this PDF: the file is damaged.") from exc
    if not texts:
        raise CantRead("This PDF has no pages.")
    # A logo is on many pages. It is no reason to look at them.
    often = Counter(i for page in images for i in page)
    logos = {i for i, n in often.items() if n > max(3, len(texts) / 5)}
    empty = [len(_plain(t)) < FEW for t in texts]
    document = pypdfium2.PdfDocument(path)
    try:
        drawn = [_is_drawn(document[n]) for n in range(len(texts))]
    finally:
        document.close()
    numbers = range(1, len(texts) + 1)
    # Without text, any picture is a page from a scanner.
    only = [n for n in numbers if empty[n - 1] and (images[n - 1] or drawn[n - 1])]
    drawings = [n for n in numbers if n not in only and (images[n - 1] - logos or drawn[n - 1])]
    if all(empty) and not only:
        raise CantRead("There is no text in this PDF.")
    return Pages(_without_repeats(texts), marks, drawings, only)


def build(pages: Pages, read: dict[int, str]) -> Document:
    """``read``: what a model read on the pages that are only a picture."""
    texts = []
    for n, text in enumerate(pages.texts, 1):
        if n in pages.only_pictures:
            text = f"{read[n]}\n{picture(f'p{n}')}" if n in read else picture(f"p{n}", "not read")
        elif n in pages.drawings:
            text = f"{text}\n{picture(f'p{n}', 'this page has a drawing')}"
        texts.append(text)
    marks = [(p, t, lvl) for p, t, lvl in pages.marks]
    built = _by_bookmarks(texts, marks) if marks else _by_headings(texts) or _by_pages(texts)
    return Document(
        "pdf",
        built.done(),
        pages=len(texts),
        pictures=len(pages.drawings) + len(pages.only_pictures),
        from_pictures=len(read),
        unread=len(set(pages.only_pictures) - set(read)),
    )
