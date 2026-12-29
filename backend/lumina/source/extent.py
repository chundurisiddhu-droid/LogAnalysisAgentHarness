"""Where a function ends. The code graph knows only the line it starts at.

Good enough for reading, not a parser: brackets for the languages that have them, the indentation
for Python, else up to the next thing the graph knows in the file.
"""

import re

BRACES = frozenset(
    {
        "java", "kotlin", "c", "c++", "c/c++ header", "go", "rust", "javascript", "typescript",
        "c#", "swift", "objc", "scala", "php", "aidl", "proto", "groovy",
    }
)  # fmt: skip
FURTHEST = 2_000  # lines a function may have before LUMINA stops looking for its end
MAX_ABOVE = 40  # lines of comments and annotations above it
_ABOVE = re.compile(r"^\s*(?:@|//|/?\*|#(?!\s*(?:if|else|endif|define|include|pragma))|\[)")
_TOKENS = re.compile(
    r"""//[^\n]*|/\*.*?(?:\*/|\Z)|"(?:""(?s:.*?)(?:\"{3}|\Z)|(?:[^"\\\n]|\\.)*"?)"""
    r"""|'(?:[^'\\\n]|\\.){1,8}'|[{};]""",
    re.DOTALL,
)


def end_of(lines: list[str], start: int, lang: str, next_start: int | None) -> int:
    """The last line of what starts at line ``start`` (both from 1)."""
    last = len(lines)
    limit = min(last, start + FURTHEST - 1)
    until = min(limit, next_start - 1) if next_start and next_start > start else limit
    found = None
    if lang in BRACES:
        found = _braces(lines, start, limit)
    elif lang == "python":
        found = _indent(lines, start, limit)
    end = found if found is not None else until
    while end > start and not lines[end - 1].strip():
        end -= 1
    return end


def _braces(lines: list[str], start: int, limit: int) -> int | None:
    text = "\n".join(lines[start - 1 : limit])
    depth, line, at = 0, start, 0
    for m in _TOKENS.finditer(text):
        line += text.count("\n", at, m.start())
        at = m.start()
        c = m[0]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth <= 0:
                return line
        elif c == ";" and depth == 0:
            return line  # only declared here
    return None


def _indent(lines: list[str], start: int, limit: int) -> int | None:
    first = lines[start - 1]
    own = len(first) - len(first.lstrip())
    # The head may go over several lines, one argument on each.
    end, open_ = start, _open(first)
    while open_ > 0 and end < limit:
        end += 1
        open_ += _open(lines[end - 1])
    for n in range(end + 1, limit + 1):
        text = lines[n - 1]
        if not text.strip():
            continue
        if len(text) - len(text.lstrip()) <= own:
            break
        end = n
    return end


def _open(line: str) -> int:
    code = line.split("#", 1)[0]
    return sum(code.count(c) for c in "([{") - sum(code.count(c) for c in ")]}")


def start_of(lines: list[str], start: int) -> int:
    """With the comments and annotations right above it: they say what it should do."""
    first = start
    while first > 1 and start - first < MAX_ABOVE and _ABOVE.match(lines[first - 2]):
        first -= 1
    return first
