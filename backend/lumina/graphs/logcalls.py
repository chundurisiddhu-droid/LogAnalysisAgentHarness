"""Log statements from PR #1875's log nodes, and matching runtime lines to them.

A log node's label is the source text of the log calls in one function, joined by
`` | ``, for example ``Log.w(TAG, "token check skipped (wake source=" + src + ")")``.
LUMINA splits it into statements, finds each call's level and tag, and keeps the
**literal text pieces** (``"token check skipped (wake source="`` and ``")"``): a runtime
line printed by that statement contains them in that order, whatever the variables were.
"""

import re
from dataclasses import dataclass, field

# Kotlin's ${...}, which can hold strings of its own: "on: ${if (on) "yes" else "no"}".
_TEMPLATE = r'\$\{(?>[^{}"]|"(?>[^"\\]|\\.)*+"|\{[^{}]*+\})*+\}'
# Kotlin templates, printf, {}, Python and Qt style placeholders split literal text into pieces.
PLACEHOLDER = re.compile(
    _TEMPLATE + r"|\$[A-Za-z_]\w*"
    r"|%(?:\d+\$)?[-+ #0']*(?:\d+|\*)?(?:\.(?:\d+|\*))?(?:hh|h|ll|l|L|q|j|z|t|I64|I32)?"
    r"[diouxXeEfFgGaAcspn@%]"
    r"|\{[^{}]{0,20}\}"
    r"|%\d+"
)
_STRING = re.compile(r'"((?>' + _TEMPLATE + r'|[^"\\]|\\.)*+)"')
_CALL = re.compile(r'[^("{]*')
_ESCAPES = {"n": " ", "t": " ", "r": " ", "\\": "\\", '"': '"', "'": "'", "0": ""}
WORD = re.compile(r"[a-z0-9_]{3,}")

LEVELS = {
    "v": "V", "verbose": "V", "trace": "V", "finest": "V", "finer": "V",
    "d": "D", "debug": "D", "fine": "D", "dbg": "D",
    "i": "I", "info": "I", "information": "I", "notice": "I", "config": "I", "inf": "I",
    "w": "W", "warn": "W", "warning": "W", "wrn": "W",
    "e": "E", "error": "E", "err": "E", "errmem": "E", "severe": "E", "exception": "E",
    "f": "F", "fatal": "F", "wtf": "F", "critical": "F", "crit": "F", "emerg": "F",
    "alert": "F", "panic": "F", "assert": "F",
}  # fmt: skip
# "trace" is a level only as the last word: MY_TRACE_ERR is an error, MY_TRACE_USR4 doesn't say.
_LEVEL_WORD = re.compile(
    r"(?:^|[_.])(verbose|trace(?=$)|debug|dbg|info|notice|warn(?:ing)?|err(?:or|mem)?|fatal|"
    r"critical|crit|severe|wtf|emerg|alert|panic)(?:$|[_.])",
    re.IGNORECASE,
)
_ANDROID = re.compile(r"(?:^|\.)(?:Log|Slog|Rlog|Timber)\.([vdiwef]|wtf)$|^A?LOG([VDIWEF])$")
_TAGGED = re.compile(r"(?:^|\.)(?:Log|Slog|Rlog)\.(?:[vdiwef]|wtf)$")
_DLT = re.compile(r"DLT_LOG_(FATAL|ERROR|WARN|INFO|DEBUG|VERBOSE)")


@dataclass
class Statement:
    text: str  # the call's source text
    call: str  # what is called, e.g. Log.w, logger.error, log_error, ALOGE
    level: str  # V D I W E F, or "" when the call doesn't say
    tag: str  # first argument when it looks like a tag (TAG, "UPLINK"), else ""
    pieces: list[str] = field(default_factory=list)  # literal text, in order

    @property
    def literal(self) -> str:
        return " … ".join(self.pieces)


def split_calls(label: str) -> list[str]:
    """Split a merged log node label at `` | `` outside strings and parentheses."""
    out: list[str] = []
    depth, quote, start, i = 0, "", 0, 0
    while i < len(label):
        c = label[i]
        if quote:
            if c == "\\":
                i += 2
                continue
            if c == quote:
                quote = ""
        elif c in "\"'":
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth = max(0, depth - 1)
        elif depth == 0 and label.startswith(" | ", i):
            out.append(label[start:i].strip())
            start = i + 3
            i += 3
            continue
        i += 1
    out.append(label[start:].strip())
    return [s for s in out if s]


def _unescape(s: str) -> str:
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m[1], m[1]), s)


def _split(text: str) -> tuple[str, str]:
    """What is called, and what it gets. Not every log call has brackets: Graphify writes
    ``LOG_INFO << "text"`` as ``LOG_INFO"text"``, and Kotlin has ``logger.info { "text" }``."""
    m = _CALL.match(text)
    call = m[0] if m else ""
    args = text[len(call) :]
    return call.strip(), args[1 : args.rfind(")")] if args.startswith("(") else args


def _first_arg(args: str) -> str:
    depth, quote = 0, ""
    for i, c in enumerate(args):
        if quote:
            if c == quote and args[i - 1] != "\\":
                quote = ""
        elif c in "\"'":
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == "," and depth == 0:
            return args[:i].strip()
    return args.strip()


def level_of(call: str, args: str) -> str:
    m = _ANDROID.search(call)
    if m:
        return LEVELS.get((m[1] or m[2]).lower(), "")
    m = _DLT.search(args)
    if m:
        return LEVELS.get(m[1].lower(), "")
    m = _LEVEL_WORD.search(call)
    if m:
        return LEVELS.get(m[1].lower(), "")
    last = call.rsplit(".", 1)[-1].rsplit("->", 1)[-1].lower()
    return LEVELS.get(last, "")


def parse(text: str) -> Statement:
    call, args = _split(text)
    pieces: list[str] = []
    for m in _STRING.finditer(args):
        for part in PLACEHOLDER.split(_unescape(m[1])):
            part = " ".join(part.split())
            if part.strip(" :=,;.-()[]"):
                pieces.append(part)
    first = _first_arg(args)
    tag = ""
    if _TAGGED.search(call) and first and "," in args:
        tag = first.strip('"')
    return Statement(text=text, call=call, level=level_of(call, args), tag=tag, pieces=pieces)


def tokens(text: str) -> set[str]:
    """Words of three or more letters or digits, for finding candidate statements."""
    return set(WORD.findall(text.lower()))


def whole_words(text: str) -> set[str]:
    """The words of a statement's fixed text that stand whole in every line it prints: one at
    the very edge of a string can run into a variable (``"retry" + n`` prints ``retry5``)."""
    out: set[str] = set()
    for m in _STRING.finditer(_split(text)[1]):
        for part in PLACEHOLDER.split(_unescape(m[1]).lower()):
            for w in WORD.finditer(part):
                if w.start() > 0 and w.end() < len(part):
                    out.add(w[0])
    return out


def match(pieces: list[str], line: str) -> tuple[int, int]:
    """How many literal characters of the statement occur in the line, in order.

    Returns (matched characters, total characters). Pieces are matched one after the
    other; a piece that isn't found is skipped, so a partial match still counts.
    """
    low = " ".join(line.lower().split())
    pos, got, total = 0, 0, 0
    for piece in pieces:
        p = piece.lower()
        total += len(p.strip())
        i = low.find(p, pos)
        if i < 0:
            p2 = p.strip()
            i = low.find(p2, pos) if p2 else -1
            if i < 0:
                continue
            p = p2
        got += len(p.strip())
        pos = i + len(p)
    return got, total
