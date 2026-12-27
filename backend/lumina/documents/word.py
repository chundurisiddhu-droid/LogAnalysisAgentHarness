"""Word documents (.docx): a zip with XML in it. Read with the standard library only.

Headings are paragraphs with an outline level, from their style or their own. Word stores no
numbers for headings that it numbers itself, so they are counted here, as Word does. Pictures
become files of their own, for the model to look at; of a diagram drawn in Word itself only the
words in its boxes are left.
"""

import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

from lumina.documents import pictures
from lumina.documents.chapters import Builder, CantRead, Document, lost_picture, picture

MAX_PART = 400 * 1024**2  # a part of the zip, unpacked
MAX_PICTURE = 60 * 1024**2
PICTURES = ("drawing", "pict", "object")
SKIP = ("del", "moveFrom", "Fallback")  # deleted with "track changes", or there twice
HEADING = re.compile(r"^heading (\d)$", re.IGNORECASE)


def _name(el: ET.Element) -> str:
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def _child(el: ET.Element | None, *path: str) -> ET.Element | None:
    for step in path:
        if el is None:
            return None
        el = next((c for c in el if _name(c) == step), None)
    return el


def _val(el: ET.Element | None) -> str | None:
    if el is None:
        return None
    return next((v for k, v in el.attrib.items() if k.rsplit("}", 1)[-1] == "val"), None)


def _attr(el: ET.Element, name: str) -> str:
    return next((v for k, v in el.attrib.items() if k.rsplit("}", 1)[-1] == name), "")


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


# -- styles and numbers --------------------------------------------------------------------
@dataclass
class _Props:
    """What a paragraph or its style says. None: it doesn't."""

    outline: int | None = None  # 0 is the highest heading, 9 is body text
    num: str | None = None  # the list it is in; "0" takes it out of one
    depth: int | None = None


@dataclass
class _Style(_Props):
    name: str = ""
    based_on: str = ""


def _props(ppr: ET.Element | None) -> _Props:
    return _Props(
        _int(_val(_child(ppr, "outlineLvl"))),
        _val(_child(ppr, "numPr", "numId")),
        _int(_val(_child(ppr, "numPr", "ilvl"))),
    )


def _styles(root: ET.Element | None) -> dict[str, _Style]:
    raw: dict[str, _Style] = {}
    for el in root if root is not None else ():
        if _name(el) == "style" and _attr(el, "type") == "paragraph":
            p = _props(_child(el, "pPr"))
            name = _val(_child(el, "name")) or ""
            raw[_attr(el, "styleId")] = _Style(
                p.outline, p.num, p.depth, name, _val(_child(el, "basedOn")) or ""
            )
    return {key: _with_parents(raw, key) for key in raw}


def _with_parents(raw: dict[str, _Style], key: str) -> _Style:
    out = _Style(name=raw[key].name)
    seen: set[str] = set()
    while key in raw and key not in seen:
        seen.add(key)
        style = raw[key]
        if out.outline is None:
            m = HEADING.match(style.name)
            out.outline = (
                style.outline if style.outline is not None else int(m[1]) - 1 if m else None
            )
        out.num = style.num if out.num is None else out.num
        out.depth = style.depth if out.depth is None else out.depth
        key = style.based_on
    return out


@dataclass
class _Level:
    start: int = 1
    format: str = "decimal"
    text: str = ""


@dataclass
class _Numbers:
    """The lists of a document, and how far each has counted."""

    lists: dict[str, str] = field(default_factory=dict)  # list -> its definition
    levels: dict[str, dict[int, _Level]] = field(default_factory=dict)
    counts: dict[str, dict[int, int]] = field(default_factory=dict)

    def next(self, num: str, depth: int) -> str:
        """The number of the next heading there, as Word shows it, such as 5.4."""
        definition = self.lists.get(num)
        levels = self.levels.get(definition or "", {})
        level = levels.get(depth)
        if definition is None or level is None or level.format in ("none", "bullet"):
            return ""
        counts = self.counts.setdefault(definition, {})
        counts[depth] = counts.get(depth, level.start - 1) + 1
        for deeper in [d for d in counts if d > depth]:
            del counts[deeper]

        def shown(m: re.Match[str]) -> str:
            at = int(m[1]) - 1
            here = levels.get(at, _Level())
            return _formatted(counts.setdefault(at, here.start), here.format)

        return re.sub(r"%(\d)", shown, level.text).strip().rstrip(".")


def _formatted(n: int, how: str) -> str:
    if how in ("upperLetter", "lowerLetter"):
        text = chr(ord("A") + (n - 1) % 26) * ((n - 1) // 26 + 1)
        return text if how == "upperLetter" else text.lower()
    if how in ("upperRoman", "lowerRoman"):
        text = ""
        for value, letters in (
            (100, "C"), (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"),
            (4, "IV"), (1, "I"),
        ):  # fmt: skip
            while n >= value:
                text, n = text + letters, n - value
        return text if how == "upperRoman" else text.lower()
    return str(n)


def _numbers(root: ET.Element | None) -> _Numbers:
    out = _Numbers()
    for el in root if root is not None else ():
        if _name(el) == "abstractNum":
            out.levels[_attr(el, "abstractNumId")] = {
                _int(_attr(lvl, "ilvl")) or 0: _Level(
                    _int(_val(_child(lvl, "start"))) or 1,
                    _val(_child(lvl, "numFmt")) or "decimal",
                    _val(_child(lvl, "lvlText")) or "",
                )
                for lvl in el
                if _name(lvl) == "lvl"
            }
        elif _name(el) == "num":
            out.lists[_attr(el, "numId")] = _val(_child(el, "abstractNumId")) or ""
    return out


# -- the text ------------------------------------------------------------------------------
class _Reader:
    """``images``: what each relation of the text points to, and the folder pictures go to."""

    def __init__(
        self,
        styles: dict[str, _Style],
        numbers: _Numbers,
        archive: zipfile.ZipFile,
        images: dict[str, str],
        folder: Path,
    ) -> None:
        self.styles, self.numbers = styles, numbers
        self.archive, self.images, self.folder = archive, images, folder
        self.out = Builder()
        self.saved: dict[str, str] = {}  # file in the zip -> what stands in the text for it
        self.pictures = self.lost = 0

    def blocks(self, parent: ET.Element) -> Iterator[ET.Element]:
        """Paragraphs and tables, also those in content controls, without the contents list."""
        for el in parent:
            name = _name(el)
            if name in ("p", "tbl"):
                yield el
            elif name == "sdt":
                gallery = _val(_child(el, "sdtPr", "docPartObj", "docPartGallery")) or ""
                inner = _child(el, "sdtContent")
                if inner is not None and "Contents" not in gallery:
                    yield from self.blocks(inner)
            elif name in ("ins", "moveTo", "customXml", "smartTag"):
                yield from self.blocks(el)

    def text(self, el: ET.Element) -> str:
        parts: list[str] = []
        for c in el:
            name = _name(c)
            if name in PICTURES:
                parts.append(self.drawing(c))
            elif name in SKIP:
                continue
            elif name == "t":
                parts.append(c.text or "")
            elif name in ("tab", "ptab"):
                parts.append("\t")
            elif name in ("br", "cr"):
                parts.append("\n")
            elif name == "noBreakHyphen":
                parts.append("-")
            else:
                parts.append(self.text(c))
        return "".join(parts)

    def drawing(self, el: ET.Element) -> str:
        """A picture, or the words in the boxes of a diagram that was drawn in Word."""
        said = next((_attr(d, "descr") for d in el.iter() if _name(d) == "docPr"), "")
        refs = [
            _attr(d, "embed") if _name(d) == "blip" else _attr(d, "id")
            for d in el.iter()
            if _name(d) in ("blip", "imagedata")
        ]
        out = [self.image(self.images[r], said) for r in dict.fromkeys(refs) if r in self.images]
        boxes = [self.text(b).split() for b in el.iter() if _name(b) == "txbxContent"]
        words = [" ".join(b) for b in boxes if b]
        if words:
            out.append(f"[a drawing with the words: {'; '.join(dict.fromkeys(words))}]")
        return "".join(f" {x}" for x in out if x)

    def image(self, name: str, said: str) -> str:
        if name in self.saved:
            return self.saved[name]
        key = f"p{self.pictures + 1}"
        try:
            info = self.archive.getinfo(name)
            if info.file_size > MAX_PICTURE:
                raise pictures.CantOpen("it is too big")
            kept = pictures.save(self.archive.read(info), self.folder / f"{key}.png")
        except KeyError:
            return ""
        except pictures.CantOpen as exc:
            self.lost += 1
            text = lost_picture(str(exc))
        else:
            self.pictures += kept
            text = picture(key, said) if kept else ""
        self.saved[name] = text
        return text

    def paragraph(self, el: ET.Element) -> None:
        ppr = _child(el, "pPr")
        own = _props(ppr)
        style = self.styles.get(_val(_child(ppr, "pStyle")) or "", _Style())
        if style.name.lower().startswith(("toc ", "table of figures")):
            return
        outline = own.outline if own.outline is not None else style.outline
        num = own.num if own.num is not None else style.num
        depth = own.depth if own.depth is not None else style.depth
        text = self.text(el).strip()
        if outline is not None and outline < 9:
            if not text:
                return
            number = self.numbers.next(num, outline if depth is None else depth) if num else ""
            self.out.heading(" ".join(text.split()), outline + 1, number)
        elif not text:
            self.out.line("")
        elif num and num != "0":
            self.out.line("  " * (depth or 0) + f"- {text}")
        else:
            self.out.line(text)

    def table(self, el: ET.Element) -> None:
        self.out.line("")
        for row in (r for r in el if _name(r) == "tr"):
            cells = []
            for cell in (c for c in row if _name(c) == "tc"):
                merged = _child(cell, "tcPr", "vMerge")
                if merged is not None and _val(merged) != "restart":
                    cells.append("")
                    continue
                said = [self.text(b) for b in cell.iter() if _name(b) == "p"]
                cells.append(" / ".join(" ".join(s.split()) for s in said if s.strip()))
            if any(cells):
                self.out.line("| " + " | ".join(cells) + " |")
        self.out.line("")


def _part(archive: zipfile.ZipFile, name: str) -> ET.Element | None:
    try:
        info = archive.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_PART:
        raise CantRead("The text of this Word file is too big for LUMINA.")
    data = archive.read(info)
    if b"<!DOCTYPE" in data[:2000]:
        raise CantRead("This Word file has content that Word doesn't write, so LUMINA stops.")
    return ET.fromstring(data)


def _images(root: ET.Element | None) -> dict[str, str]:
    """Relation -> file in the zip."""
    return {
        _attr(el, "Id"): "word/" + _attr(el, "Target").removeprefix("/word/")
        for el in (root if root is not None else ())
        if _attr(el, "Type").endswith("/image") and _attr(el, "TargetMode") != "External"
    }


def read(path: Path, folder: Path) -> Document:
    """The text of a Word file. Its pictures go to ``folder`` as p1.png, p2.png and so on."""
    try:
        with zipfile.ZipFile(path) as archive:
            body = _child(_part(archive, "word/document.xml"), "body")
            if body is None:
                raise CantRead("This is a zip file, but not a Word document.")
            reader = _Reader(
                _styles(_part(archive, "word/styles.xml")),
                _numbers(_part(archive, "word/numbering.xml")),
                archive,
                _images(_part(archive, "word/_rels/document.xml.rels")),
                folder,
            )
            for el in reader.blocks(body):
                reader.table(el) if _name(el) == "tbl" else reader.paragraph(el)
    except (zipfile.BadZipFile, ET.ParseError) as exc:
        raise CantRead(
            "LUMINA can't open this Word file. If it has a password, save it without one."
        ) from exc
    return Document("word", reader.out.done(), pictures=reader.pictures, lost=reader.lost)
