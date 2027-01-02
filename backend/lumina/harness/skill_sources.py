"""Where a line of a skill comes from: a chapter or picture of a document, code in the graph, or
what someone said in the chat.

The model names its sources; LUMINA looks each one up, and keeps a copy of what it says with the
line. So a source can be read when the document is gone or the graph is a newer one, and a line
that points at nothing is not taken.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from lumina.documents.library import Library
from lumina.graphs.overview import Overview
from lumina.graphs.query import GraphIndex, Node, Statement
from lumina.harness.graph_tools import short_name

CODE, DOC, PICTURE, PERSON = "code", "doc", "picture", "person"
MAX_QUOTE = 600
FILE_LINE = re.compile(r"^(?P<file>[^\s:]+\.\w+):L?(?P<line>\d+)$")

Source = dict[str, Any]  # {ref, kind, label, text, place}


def _letters(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).lower()


def _message_pieces(word: str) -> list[str]:
    """The fixed parts of a log message that has its tag in front and <placeholders> in it."""
    text = re.sub(r"^\w+:\s*", "", word)
    pieces = (p.strip() for p in re.split(r"<[^>]*>|%[\w.]+|\{[^}]*\}", text))
    return [p for p in pieces if len(p) >= 4]


def person(name: str, text: str, ref: str = "") -> Source:
    return {"ref": ref, "kind": PERSON, "label": name, "text": text[:MAX_QUOTE], "place": ""}


@dataclass
class Sources:
    graph: GraphIndex | None = None
    library: Library = field(default_factory=Library)
    said: dict[int, tuple[str, str]] = field(default_factory=dict)  # item -> who, what
    known: list[Source] = field(default_factory=list)  # of the skill as it is
    looked: set[str] = field(default_factory=set)  # pictures the model has seen

    def resolve(self, ref: str, quote: str = "") -> tuple[Source | None, str]:
        """The source with its copy, or what is wrong with it."""
        ref = ref.strip()
        if ref.startswith("said:"):
            found, problem = self._said(ref, quote)
        elif ref.startswith("doc:") or re.match(r"^D\d+/", ref):
            found, problem = self._document(ref, quote)
        else:
            found, problem = self._code(ref)
        if found is None:
            # The skill has it from before: the graph or the document can be another one now.
            old = next((k for k in self.known if k["ref"] == ref), None)
            if old is not None and (not quote or quote in old["text"] or old["text"] in quote):
                return old, ""
        return found, problem

    def unknown(self, words: list[str], overview: Overview | None) -> list[str]:
        """What is written as code in a skill and is nowhere in what LUMINA has. A document can
        have megabytes of text and a graph a million log messages, so both are gone through once
        for all the words: an admin waits for this page."""
        texts = [t for _, t in self.said.values()] + [s["text"] for s in self.known]
        texts += [c.text for t in self.library.texts for c in t.document.chapters]
        written = "\n".join(_letters(t) for t in texts)
        left = [w for w in words if not self._is_known(w, written, overview)]
        if self.graph is None or overview is None:
            return left
        pieces = {w: _message_pieces(w) for w in left}
        found = overview.in_messages(p for of_word in pieces.values() for p in of_word)
        return [w for w in left if not pieces[w] or not found.issuperset(pieces[w])]

    def _is_known(self, word: str, written: str, overview: Overview | None) -> bool:
        """In a text, or a name in the code. ``written``: the letters of all texts."""
        plain = _letters(word)
        if len(plain) < 2 or plain in written:
            return True
        if self.graph is None or overview is None:
            return False
        if word in overview.tags or overview.clean(word):
            return True
        full = re.sub(r"\(.*\)$", "", word)
        name = full.replace("::", ".").rsplit(".", 1)[-1]
        # In C++ the class is part of the name: DetectTask::onFrame.
        if re.fullmatch(r"\w+", name) and any(self.graph.by_name(n, 1) for n in (name, full)):
            return True
        return bool(self.graph.files_named(word, 1))

    # -- what someone said -------------------------------------------------------------------
    def _said(self, ref: str, quote: str) -> tuple[Source | None, str]:
        number = ref.removeprefix("said:")
        who = self.said.get(int(number)) if number.isdigit() else None
        if who is None:
            return None, f"{ref}: nobody in the chat has that number"
        name, text = who
        if quote and " ".join(quote.split()).lower() in " ".join(text.split()).lower():
            text = quote
        return person(name, text, ref), ""

    # -- a document --------------------------------------------------------------------------
    def _document(self, ref: str, quote: str) -> tuple[Source | None, str]:
        ref = "doc:" + ref.removeprefix("doc:")
        text, key = self.library.find(ref)
        if text is None:
            return None, f"{ref}: there is no such document"
        if re.fullmatch(r"p\d+", key) and text.chapter(key) is None:
            if f"{text.name}/{key}".lower() not in {x.lower() for x in self.looked}:
                return None, f"{ref}: you haven't looked at this picture. Use look_at first"
            place = f"page {key[1:]}" if text.document.pages else f"picture {key[1:]}"
            return self._made(ref, PICTURE, f"{text.label}, {place}", quote, text.filename), ""
        chapter = text.chapter(key)
        if chapter is None:
            return None, f"{ref}: there is no such chapter"
        if not quote.strip():
            return None, f"{ref}: give the words of the document that say it, in quote"
        there, page = self.library.quoted(chapter, quote)
        if not there:
            return None, (
                f"{ref}: the chapter doesn't have the words {quote[:80]!r}. Copy them exactly"
            )
        name = chapter.number or f"“{chapter.title}”"
        place = " · ".join(
            x for x in (chapter.title, f"page {page}" if page else "", text.filename) if x
        )
        return self._made(ref, DOC, f"{text.label} {name}", quote, place), ""

    @staticmethod
    def _made(ref: str, kind: str, label: str, text: str, place: str) -> Source:
        text = " ".join(text.split())[:MAX_QUOTE]
        return {"ref": ref, "kind": kind, "label": label[:120], "text": text, "place": place}

    # -- the code ----------------------------------------------------------------------------
    def _code(self, ref: str) -> tuple[Source | None, str]:
        if self.graph is None:
            return None, f"{ref}: this project has no code graph"
        if not ref.startswith("graph:"):
            m = FILE_LINE.match(ref)
            node, statement = self._at(m["file"], int(m["line"])) if m else (None, None)
            if node is None:
                return None, (
                    f"{ref}: a source is graph:<node id>, graph:<node id>:L<line>, "
                    "doc:D1/<chapter> or said:<number>"
                )
        else:
            node, statement, problem = self.graph.resolve(ref)
            if node is None or problem:
                return None, f"{ref}: {problem}"
        return code_source(node, statement), ""

    def _at(self, file: str, line: int) -> tuple[Node | None, Statement | None]:
        assert self.graph is not None
        files = self.graph.files_named(file, 2)
        if len(files) != 1:
            return None, None
        node = self.graph.function_at(files[0], line)
        if node is None:
            return None, None
        found = (s for s in self.graph.statements_of(node) if s.line == line)
        return node, next(found, None)


def code_source(node: Node, statement: Statement | None = None) -> Source:
    where = statement.where if statement else node.where
    return {
        "ref": statement.ref if statement else node.ref,
        "kind": CODE,
        "label": where.rsplit("/", 1)[-1],
        "text": (statement.text if statement else node.title)[:MAX_QUOTE],
        "place": f"{short_name(node)} · {where}" if statement else where,
    }
