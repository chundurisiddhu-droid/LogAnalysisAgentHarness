"""Large tool outputs: saved to a file, the agent sees a summary and a preview (H-6).

Any result over the admin's limit (5,000 tokens by default) is written to
``/history/tool-results/<call>.<ext>`` in the investigation's folder. The agent gets
a header (size, lines, where it is), the tool's own summary when it has one, about
3,000 tokens of the output split between the start and the end, and how to read the
rest (``read_file`` with offset and limit, ``grep``, a narrower call).
"""

from pathlib import Path

from lumina.harness.config import HarnessConfig

RESULTS_DIR = "history/tool-results"


def estimate_tokens(text: str) -> int:
    """About four characters per token, like Deep Agents' own estimate."""
    return (len(text) + 3) // 4


def result_path(root: Path, call_no: int, ext: str = "txt") -> Path:
    return root / RESULTS_DIR / f"{call_no}.{ext}"


def save(root: Path, call_no: int, text: str, ext: str = "txt") -> str:
    """Write the full result; returns the path the agent uses."""
    path = result_path(root, call_no, ext)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return f"/{RESULTS_DIR}/{call_no}.{ext}"


def _size(n: int) -> str:
    if n >= 1024**2:
        return f"{n / 1024**2:.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n} B"


def fit(
    root: Path,
    call_no: int,
    text: str,
    cfg: HarnessConfig,
    *,
    ext: str = "txt",
    summary: str = "",
    what: str = "lines",
) -> str:
    """Return ``text`` itself if it is small enough, else save it and return a preview."""
    tokens = estimate_tokens(text)
    if tokens <= cfg.large_output_tokens:
        return text
    virtual = save(root, call_no, text, ext)
    lines = text.splitlines()
    budget = cfg.preview_tokens * 4
    summary = summary.strip()
    if len(summary) > budget // 3:
        summary = summary[: budget // 3].rsplit("\n", 1)[0] + "\n  …"
    budget -= len(summary)
    head_budget, tail_budget = budget * 2 // 3, budget // 3
    head: list[str] = []
    used = 0
    for line in lines:
        if used + len(line) + 1 > head_budget and head:
            break
        head.append(line[:head_budget])
        used += len(line) + 1
    tail: list[str] = []
    used = 0
    for line in reversed(lines[len(head) :]):
        if used + len(line) + 1 > tail_budget:
            break
        tail.insert(0, line)
        used += len(line) + 1
    hidden_from, hidden_to = len(head) + 1, len(lines) - len(tail)
    parts = [
        f"Result too large ({len(lines):,} {what}, about {tokens:,} tokens, "
        f"{_size(len(text.encode('utf-8')))}). Saved to {virtual} ({len(lines):,} lines).",
        "",
    ]
    if summary:
        parts += ["Summary:", summary, ""]
    parts += ["First lines:", *head]
    if hidden_to >= hidden_from:
        parts += [f"… lines {hidden_from:,}–{hidden_to:,} not shown …"]
    if tail:
        parts += ["Last lines:", *tail]
    parts += [
        "",
        f'To see more: read_file("{virtual}", offset=..., limit=...), '
        f'grep("<pattern>", path="{virtual}"), or narrow the call '
        "(files, time window, pattern, min_level).",
    ]
    return "\n".join(parts)
