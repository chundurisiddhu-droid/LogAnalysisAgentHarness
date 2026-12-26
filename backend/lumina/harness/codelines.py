"""How many log lines each of a set of log statements can have printed.

``graph_explore`` finds functions; their log statements have fixed text. This module reads every
line of an investigation's log index once and counts the lines that contain all of the fixed
text of a statement, in its order, whatever the variables were (:func:`logcalls.match`).
Several functions can print the same text, so a line belongs to every statement it fits.

One pass serves any number of statements: each is looked up by one of its whole words, and only
the few it can be are compared.
"""

from collections.abc import Collection
from dataclasses import dataclass, field

from lumina.graphs import logcalls
from lumina.harness.logindex import LogIndex, Spans

MIN_LITERAL = 4  # characters of fixed text; with fewer, almost every line would match

# A log statement's source text and its literal pieces, as the graph index has them.
Logged = tuple[str, list[str]]


@dataclass
class Counted:
    """What one log statement has in the logs. ``count`` is None when its fixed text is too
    short to search for."""

    count: int | None = 0
    spans: list[tuple[str, str]] = field(default_factory=list)  # first and last, per clock
    good: int = 0  # lines of good runs, when those are counted apart


def literal(pieces: list[str]) -> int:
    return sum(len(p.strip()) for p in pieces)


class Matcher:
    """Which of these statements can have printed a line."""

    def __init__(self, statements: list[Logged]) -> None:
        self.pieces = [pieces for _, pieces in statements]
        self.usable = [literal(p) >= MIN_LITERAL for p in self.pieces]
        self._words: dict[str, list[int]] = {}
        self._parts: dict[str, list[int]] = {}
        for i, (text, pieces) in enumerate(statements):
            if not self.usable[i]:
                continue
            if known := logcalls.whole_words(text):
                word = max(known, key=lambda w: (len(w), w))
                self._words.setdefault(word, []).append(i)
            else:
                # The longest part without a space: the line may have a tab or two spaces there.
                part = max(" ".join(pieces).lower().split(), key=len)
                self._parts.setdefault(part, []).append(i)
        self._keys = self._words.keys()

    def __call__(self, text: str) -> list[int]:
        low = text.lower()
        maybe: list[int] = []
        for word in self._keys & set(logcalls.WORD.findall(low)):
            maybe += self._words[word]
        for part, those in self._parts.items():
            if part in low:
                maybe += those
        out = []
        for i in maybe:
            got, total = logcalls.match(self.pieces[i], text)
            if got >= total:
                out.append(i)
        return sorted(out)


def count(
    logs: LogIndex, statements: list[Logged], good_runs: Collection[str] = ()
) -> list[Counted]:
    """How many lines each statement has, and the first and the last of them. Lines of
    ``good_runs`` (logs of a run that worked) are counted apart."""
    matcher = Matcher(statements)
    counts, good = [0] * len(statements), [0] * len(statements)
    spans = [Spans() for _ in statements]
    for line, those in logs.picked(matcher) if any(matcher.usable) else ():
        for i in those:
            if line.path in good_runs:
                good[i] += 1
            else:
                counts[i] += 1
                spans[i].add(line)
    return [
        Counted(c, [(a.when(), b.when()) for a, b in s.all()], g) if ok else Counted(None)
        for ok, c, s, g in zip(matcher.usable, counts, spans, good, strict=True)
    ]
