"""Project file rules: which files inside tickets and archives are ticked for the agent.

Order of the checks for each file:

1. Images, PDFs and videos are shown but can't be ticked yet ("planned for later").
2. An *exclude* rule unticks it ("Excluded: FS/").
3. An *include* rule ticks it ("Name rule: *.log").
4. Otherwise LUMINA peeks at the first lines and ticks it if most of them look like
   log lines ("Looks like a log"); projects can add their own line patterns.
5. Anything else stays unticked ("Not matched", or "Binary, no decoder").

Rule syntax: ``*.log`` matches the file name; ``FS/`` matches a folder anywhere in the
path; a rule with a slash inside (``logs/**/*.txt``) matches the whole path. Matching
ignores upper and lower case.

The defaults below are a first guess for Android logcat and bugreport zips. They will
be tuned once F-16 (a typical file listing) is answered; every project can change them
in LUMINA Admin.
"""

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from lumina.files.detect import (
    MEDIA_LABELS,
    archive_kind_from_name,
    compile_patterns,
    lines_look_like_log,
    media_kind,
)

DEFAULT_INCLUDE = [
    "*.log",
    "*.log.[0-9]*",
    "logcat*",
    "dmesg*",
    "kmsg*",
    "last_kmsg*",
    "syslog*",
    "messages*",
    "*.dlt",
    "*.asc",
    "bugreport*.txt",
]
DEFAULT_EXCLUDE = [
    "FS/",
    "*.so",
    "*.so.[0-9]*",
    "*.apk",
    "*.odex",
    "*.vdex",
    "*.oat",
    "*.art",
    "*.jar",
    "*.dex",
    "*.class",
    "*.o",
    "*.a",
    "core",
    "core.[0-9]*",
    "*.core",
    "*.hprof",
    "*.db",
    "*.db-wal",
    "*.db-shm",
]


@dataclass(frozen=True)
class FileRules:
    include: tuple[str, ...] = tuple(DEFAULT_INCLUDE)
    exclude: tuple[str, ...] = tuple(DEFAULT_EXCLUDE)
    log_patterns: tuple[str, ...] = ()
    peek: bool = True

    @classmethod
    def from_json(cls, data: dict[str, Any] | None) -> "FileRules":
        if not data:
            return cls()
        return cls(
            include=tuple(data.get("include", DEFAULT_INCLUDE)),
            exclude=tuple(data.get("exclude", DEFAULT_EXCLUDE)),
            log_patterns=tuple(data.get("log_patterns", ())),
            peek=bool(data.get("peek", True)),
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "include": list(self.include),
            "exclude": list(self.exclude),
            "log_patterns": list(self.log_patterns),
            "peek": self.peek,
        }


class RuleError(ValueError):
    pass


def validate(data: dict[str, Any]) -> FileRules:
    rules = FileRules.from_json(data)
    for pattern in (*rules.include, *rules.exclude):
        if not pattern.strip() or len(pattern) > 200:
            raise RuleError(f"File rule {pattern!r} must be 1 to 200 characters.")
        _glob(pattern)
    for pattern in rules.log_patterns:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise RuleError(f"Log line pattern {pattern!r} is not a valid regex: {exc}") from exc
    return rules


@lru_cache(maxsize=2048)
def _glob(pattern: str) -> tuple[str, re.Pattern[str]]:
    """Returns (scope, regex): scope is 'name', 'dir' or 'path'."""
    pattern = pattern.strip().replace("\\", "/")
    if pattern.endswith("/"):
        scope, body = "dir", pattern.rstrip("/")
    elif "/" in pattern:
        scope, body = "path", pattern.lstrip("/")
    else:
        scope, body = "name", pattern
    out, i = [], 0
    while i < len(body):
        c = body[i]
        if body.startswith("**", i):
            out.append(".*")
            i += 2
            if body.startswith("/", i):
                out[-1] = "(?:.*/)?"
                i += 1
            continue
        if c == "*":
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            end = body.find("]", i + 1)
            if end == -1:
                out.append(re.escape(c))
            else:
                inner = body[i + 1 : end].replace("\\", "\\\\")
                if inner.startswith("!"):
                    inner = "^" + inner[1:]
                out.append(f"[{inner}]")
                i = end
        else:
            out.append(re.escape(c))
        i += 1
    return scope, re.compile("".join(out) + r"\Z", re.IGNORECASE)


def matches(pattern: str, path: str) -> bool:
    """Does a rule match this path (folders separated by "/", nested archives by "!/")?"""
    scope, regex = _glob(pattern)
    flat = path.replace("!/", "/")
    parts = [p for p in flat.split("/") if p]
    if not parts:
        return False
    if scope == "name":
        return bool(regex.match(parts[-1]))
    if scope == "dir":
        return any(regex.match(p) for p in parts[:-1])
    return bool(regex.match(flat))


@dataclass
class Verdict:
    why: str  # name | log | excl | none | later
    text: str
    ticked: bool
    locked: bool = False


@dataclass
class Classifier:
    rules: FileRules = field(default_factory=FileRules)

    def __post_init__(self) -> None:
        self._patterns = compile_patterns(list(self.rules.log_patterns))

    def classify(self, path: str, size: int, sniff: dict[str, Any]) -> Verdict:
        media = sniff.get("media")
        if media:
            return Verdict("later", MEDIA_LABELS.get(media, "Planned for later"), False, True)
        for pattern in self.rules.exclude:
            if matches(pattern, path):
                return Verdict("excl", f"Excluded: {pattern}", False)
        for pattern in self.rules.include:
            if matches(pattern, path):
                return Verdict("name", f"Name rule: {pattern}", True)
        if size == 0:
            return Verdict("none", "Empty file", False)
        if self.rules.peek:
            if sniff.get("dlt"):
                return Verdict("log", "Looks like a log (DLT)", True)
            if sniff.get("log"):
                return Verdict("log", "Looks like a log", True)
            head = sniff.get("head") or []
            if self._patterns and lines_look_like_log(head, self._patterns):
                return Verdict("log", "Looks like a log (project pattern)", True)
        if sniff.get("binary"):
            return Verdict("none", "Binary, no decoder", False)
        return Verdict("none", "Not matched", False)


@dataclass
class Hint:
    """A guess from the name alone, before an attachment is downloaded."""

    tag: str
    why: str  # name | log | none | later | archive
    suggested: bool
    locked: bool = False


def attachment_hint(name: str, rules: FileRules) -> Hint:
    media = media_kind(name)
    if media:
        return Hint(MEDIA_LABELS[media], "later", False, True)
    if archive_kind_from_name(name):
        return Hint("Archive", "archive", True)
    for pattern in rules.exclude:
        if matches(pattern, name):
            return Hint("Excluded", "excl", False)
    for pattern in rules.include:
        if matches(pattern, name):
            return Hint("Log", "name", True)
    text_like = (".txt", ".csv", ".json", ".xml", ".out", ".trace")
    if name.lower().endswith(text_like) or "." not in name:
        return Hint("Text file", "log", True)
    return Hint("Not matched", "none", False)
