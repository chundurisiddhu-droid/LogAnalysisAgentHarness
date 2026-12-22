"""The report's sequence diagrams and failure fence as inline SVG: no scripts, no requests.

LUMINA draws them from checked data, so a diagram can't have a syntax error and every
message can link to its log line. Colours are CSS variables (``--dg-…``) with defaults for
a light page; a report template with another look sets its own.
"""

import html
from collections.abc import Callable
from typing import Any

INK = "var(--dg-ink,#1a1a1a)"
MUTED = "var(--dg-muted,#555b66)"
LINE = "var(--dg-line,#7a828e)"
BOX = "var(--dg-box,#ffffff)"
FAIL = "var(--dg-fail,#d1001f)"
FAIL_BG = "var(--dg-fail-bg,#fdecee)"
OK = "var(--dg-ok,#1f6e35)"
NOTE = "var(--dg-note,#f3f4f6)"
FONT = "var(--dg-font,system-ui,sans-serif)"

CHAR = 6.3  # the average width of a character at 12 px
STEP_W = 200  # between two lifelines
HEAD_W = 156

# (ref) -> (the anchor's address, what to show), or None for a reference without evidence
Link = Callable[[str], tuple[str, str] | None]


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def wrap(text: str, width: float, lines: int = 4) -> list[str]:
    """The text in lines of about ``width`` pixels; the last one ends in … when it is cut."""
    chars = max(8, int(width / CHAR))
    out: list[str] = []
    cur = ""
    for word in " ".join(str(text).split()).split(" "):
        while len(word) > chars:  # a long identifier: break it
            room = chars - len(cur) - (1 if cur else 0)
            if room < 4:
                out.append(cur)
                cur = ""
                continue
            cur = f"{cur} {word[:room]}" if cur else word[:room]
            word = word[room:]
            out.append(cur)
            cur = ""
        if cur and len(cur) + 1 + len(word) > chars:
            out.append(cur)
            cur = word
        elif word:
            cur = f"{cur} {word}" if cur else word
    if cur:
        out.append(cur)
    if len(out) > lines:
        out = out[:lines]
        out[-1] = out[-1][: chars - 1].rstrip() + "…"
    return out or [""]


def _text(
    x: float,
    y: float,
    lines: list[str],
    *,
    size: float = 12,
    fill: str = INK,
    anchor: str = "middle",
    weight: int = 400,
    gap: float = 15,
) -> str:
    spans = "".join(
        f'<tspan x="{x:.1f}" dy="{0 if i == 0 else gap}">{_esc(t)}</tspan>'
        for i, t in enumerate(lines)
    )
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-size="{size}" '
        f'font-weight="{weight}" style="fill:{fill}">{spans}</text>'
    )


def _svg(width: float, height: float, label: str, body: str) -> str:
    return (
        f'<svg class="dg" xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" '
        f'height="{height:.0f}" viewBox="0 0 {width:.0f} {height:.0f}" role="img" '
        f'aria-label="{_esc(label)}" style="font-family:{FONT};max-width:none;display:block">'
        f"{body}</svg>"
    )


def _arrow(x1: float, x2: float, y: float, colour: str, dashed: bool, failed: bool) -> str:
    way = 1 if x2 >= x1 else -1
    dash = ' stroke-dasharray="5 4"' if dashed else ""
    end = x2 - way * (12 if failed else 1)
    out = (
        f'<line x1="{x1:.1f}" y1="{y:.1f}" x2="{end:.1f}" y2="{y:.1f}" '
        f'style="stroke:{colour}" stroke-width="{2.4 if failed else 1.5}"{dash}/>'
    )
    if failed:
        c = x2 - way * 12
        return out + (
            f'<path d="M{c - 5:.1f},{y - 5:.1f} l10,10 m0,-10 l-10,10" '
            f'style="stroke:{colour}" stroke-width="2.4" fill="none"/>'
        )
    return out + (
        f'<path d="M{x2 - way:.1f},{y:.1f} l{-way * 9},-4.5 v9 Z" style="fill:{colour}"/>'
    )


def sequence(seq: dict[str, Any], link: Link, first_point: int = 1) -> tuple[str, int]:
    """One diagram, and the number of the next failure point (P1, P2…).

    What went as expected comes first; then a frame with what should have followed and,
    below it, what the logs show instead.
    """
    names = list(seq["participants"])
    pad = 16
    xs = {n: pad + HEAD_W / 2 + i * STEP_W for i, n in enumerate(names)}
    # A message from the last participant to itself is drawn to its right.
    selfish = any(
        st["from"] == st["to"] == names[-1]
        for part in ("steps", "expected", "observed")
        for st in seq.get(part) or []
    )
    width = 2 * pad + HEAD_W + (len(names) - 1) * STEP_W + (STEP_W - 40 if selfish else 0)
    width = max(width, 420)
    heads = [wrap(n, HEAD_W - 16, 3) for n in names]
    head_h = 16 + 15 * max(len(h) for h in heads)
    y = pad + head_h + 14
    body: list[str] = []
    number = 0
    point = first_point

    def message(st: dict[str, Any], y: float, *, unlogged_note: bool) -> float:
        nonlocal number, point
        number += 1
        a, b = xs[st["from"]], xs[st["to"]]
        failed = bool(st.get("failed"))
        refs = [hit for r in st.get("refs") or [] if (hit := link(r)) is not None]
        text = f"{number}. {st['text']}"
        if failed:
            text = f"[P{point}] {text}"
            point += 1
        colour = FAIL if failed else LINE
        ink = FAIL if failed else INK
        own = a == b
        room = STEP_W - 56 if own else abs(b - a) - 18
        lines = wrap(text, room)
        out = []
        if own:
            y += 6
            h = max(26, 15 * len(lines) + 4)
            dash = ' stroke-dasharray="5 4"' if not st.get("refs") else ""
            out.append(
                f'<path d="M{a:.1f},{y:.1f} h24 v{h} h-22" fill="none" '
                f'style="stroke:{colour}" stroke-width="{2.4 if failed else 1.5}"{dash}/>'
            )
            tip = a + 1
            out.append(
                f'<path d="M{a + 7:.1f},{y + h - 5:.1f} l10,10 m0,-10 l-10,10" fill="none" '
                f'style="stroke:{colour}" stroke-width="2.4"/>'
                if failed
                else f'<path d="M{tip:.1f},{y + h:.1f} l9,-4.5 v9 Z" style="fill:{colour}"/>'
            )
            x, anchor = a + 32, "start"
            out.append(
                _text(x, y + 13, lines, fill=ink, anchor=anchor, weight=600 if failed else 400)
            )
            y += max(h, 15 * len(lines))
        else:
            y += 14
            x, anchor = (a + b) / 2, "middle"
            out.append(_text(x, y, lines, fill=ink, weight=600 if failed else 400))
            y += 15 * (len(lines) - 1) + 8
            out.append(_arrow(a, b, y, colour, not st.get("refs"), failed))
        if refs:
            y += 14
            shown = [
                f'<a href="{_esc(href)}">'
                f'<tspan style="fill:{MUTED};text-decoration:underline">{_esc(name)}</tspan></a>'
                for href, name in refs[:2]
            ]
            more = f"<tspan> +{len(refs) - 2}</tspan>" if len(refs) > 2 else ""
            out.append(
                f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-size="10.5" '
                f'style="fill:{MUTED}">{" · ".join(shown)}{more}</text>'
            )
        elif unlogged_note:
            y += 14
            out.append(
                _text(x, y, ["not in the logs"], size=10.5, fill=MUTED, anchor=anchor),
            )
        body.append("".join(out))
        return y + 12

    for st in seq.get("steps") or []:
        y = message(st, y, unlogged_note=True)
    frame_top = y + 2
    left, right = 5.0, width - 5
    y = frame_top + 26
    label_y = frame_top + 16
    for st in seq["expected"]:
        y = message(st, y, unlogged_note=False)
    split = y + 2
    y = split + 26
    for st in seq["observed"]:
        y = message(st, y, unlogged_note=False)
    bottom = y + 2
    height = bottom + 12 + pad
    lifelines = "".join(
        f'<line x1="{x:.1f}" y1="{pad + head_h}" x2="{x:.1f}" y2="{bottom + 10:.1f}" '
        f'style="stroke:{LINE}" stroke-width="1" stroke-dasharray="3 4" opacity=".7"/>'
        for x in xs.values()
    )
    frame = (
        f'<rect x="{left}" y="{split:.1f}" width="{right - left:.1f}" '
        f'height="{bottom - split:.1f}" style="fill:{FAIL_BG}" opacity=".55"/>'
        f'<rect x="{left}" y="{frame_top:.1f}" width="{right - left:.1f}" '
        f'height="{bottom - frame_top:.1f}" rx="4" fill="none" style="stroke:{LINE}"/>'
        f'<line x1="{left}" y1="{split:.1f}" x2="{right:.1f}" y2="{split:.1f}" '
        f'style="stroke:{LINE}" stroke-dasharray="6 4"/>'
    )
    frame_text = _text(
        left + 9, label_y, ["Expected"], size=11.5, fill=OK, anchor="start", weight=700
    ) + _text(left + 9, split + 16, ["Observed"], size=11.5, fill=FAIL, anchor="start", weight=700)
    head = "".join(
        f'<rect x="{xs[n] - HEAD_W / 2:.1f}" y="{pad}" width="{HEAD_W}" height="{head_h}" '
        f'rx="5" style="fill:{BOX};stroke:{LINE}"/>'
        + _text(xs[n], pad + 20, lines, weight=600, size=12)
        for n, lines in zip(names, heads, strict=True)
    )
    return (
        _svg(
            width,
            height,
            f"Sequence diagram: {seq['title']}",
            frame + lifelines + head + "".join(body) + frame_text,
        ),
        point,
    )


STATUS_TEXT = {"healthy": "healthy", "diverged": "diverged", "no_data": "no data"}


def fence(stages: list[dict[str, Any]], fence_: dict[str, Any] | None) -> str:
    """The stages of the expected path as a chain of boxes, with the failure fence."""
    if not stages:
        return ""
    fence_ = fence_ or {}
    per_row, w, h, gap, pad = 5, 168, 66, 34, 14
    row_h = h + 34
    rows = (len(stages) + per_row - 1) // per_row
    cols = min(per_row, len(stages))
    width = 2 * pad + cols * w + (cols - 1) * gap + (24 if rows > 1 else 0)
    height = 2 * pad + 14 + rows * row_h - 20
    out: list[str] = []
    after = fence_.get("last_healthy")
    before = fence_.get("first_divergent") if not after else None
    for i, st in enumerate(stages):
        row, col = divmod(i, per_row)
        x = pad + col * (w + gap)
        y = pad + 14 + row * row_h
        status = st.get("status") or "no_data"
        stroke = {"healthy": OK, "diverged": FAIL}.get(status, LINE)
        fill = FAIL_BG if status == "diverged" else BOX
        dash = ' stroke-dasharray="5 3"' if status == "no_data" else ""
        name = wrap(f"{st['id']} {st.get('component', '')}", w - 18, 1)
        fn = wrap(st.get("function", ""), w - 18, 2)
        out.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" '
            f'style="fill:{fill};stroke:{stroke}" stroke-width="1.8"{dash}/>'
            + _text(x + 9, y + 17, name, anchor="start", weight=700)
            + _text(x + 9, y + 32, fn, anchor="start", size=11, fill=MUTED, gap=13)
            + _text(
                x + w - 9,
                y + h - 6,
                [STATUS_TEXT.get(status, status)],
                anchor="end",
                size=10,
                fill=stroke if status != "no_data" else MUTED,
            )
        )
        if i + 1 < len(stages):
            here = st["id"] == after or stages[i + 1]["id"] == before
            if col == per_row - 1:  # the next box starts a new row
                x2, y2 = pad + w / 2, y + row_h
                mid = y + h + 17
                out.append(
                    f'<path d="M{x + w / 2:.1f},{y + h} V{mid} H{x2:.1f} V{y2 - 2}" fill="none" '
                    f'style="stroke:{LINE}" stroke-width="1.5"/>'
                    f'<path d="M{x2:.1f},{y2 - 1} l-4.5,-8 h9 Z" style="fill:{LINE}"/>'
                )
                fx, fy1, fy2 = x + w / 2 + 14, y + h + 4, y + h + 26
            else:
                out.append(_arrow(x + w, x + w + gap, y + h / 2, LINE, False, False))
                fx, fy1, fy2 = x + w + gap / 2, y - 6, y + h + 6
            if here:
                out.append(
                    f'<line x1="{fx:.1f}" y1="{fy1}" x2="{fx:.1f}" y2="{fy2}" '
                    f'style="stroke:{FAIL}" stroke-width="3"/>'
                )
                if col != per_row - 1:
                    out.append(_text(fx, fy1 - 4, ["fence"], size=10.5, fill=FAIL, weight=700))
    return _svg(width, height, "Expected path with the failure fence", "".join(out))
