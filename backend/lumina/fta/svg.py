"""The fault tree as an inline SVG for the report: no scripts, no external requests.

Top-down layout: leaves left to right, each parent above the middle of its causes, the
gate symbol under its event. Events are coloured by label, ruled-out ones struck through,
the suspect path drawn in red; every event links to its row in the events table.
"""

import html
from typing import Any

W, H = 196, 66  # event box
GAP_X, GAP_Y = 18, 58  # between boxes; between levels (the gate sits in it)
PAD = 12
LINE_CHARS = 30
COLORS = {
    # label: (fill, stroke, text)
    "confirmed": ("#e4f3e8", "#1f6e35", "#14401f"),
    "hypothesis": ("#fff0dc", "#b25a00", "#5c2e00"),
    "ruled_out": ("#ececec", "#8a8a8a", "#4a4a4a"),
    "no_data": ("#eef3fb", "#5876a8", "#26395c"),
    "open": ("#ffffff", "#9aa0aa", "#1a1a1a"),
}
LABEL_TEXT = {
    "confirmed": "Confirmed",
    "hypothesis": "Hypothesis",
    "ruled_out": "Ruled out",
    "no_data": "No data",
    "open": "Not checked",
}
RED = "#d1001f"


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _wrap(text: str, width: int = LINE_CHARS, lines: int = 3) -> list[str]:
    words = text.split()
    out: list[str] = []
    cur = ""
    for w in words:
        if len(w) > width:
            w = w[: width - 1] + "…"
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= width:
            cur += " " + w
        else:
            out.append(cur)
            cur = w
        if len(out) == lines:
            break
    if cur and len(out) < lines:
        out.append(cur)
    if len(out) == lines and " ".join(out) != " ".join(words):
        last = out[-1]
        out[-1] = (last[: width - 1] if len(last) >= width else last) + "…"
    return out or [""]


def _gate(x: float, y: float, gate: str, red: bool) -> str:
    """A gate symbol centred at x, from y (top) down ~22 px."""
    stroke = RED if red else "#555b66"
    w, h = 26, 22
    left, right, bottom = x - w / 2, x + w / 2, y + h
    if gate == "or":
        d = (
            f"M{left},{bottom} Q{x},{bottom - 7} {right},{bottom} "
            f"Q{right - 2},{y + 6} {x},{y} Q{left + 2},{y + 6} {left},{bottom} Z"
        )
        extra = ""
    else:
        d = (
            f"M{left},{bottom} L{left},{y + 11} A{w / 2},{11} 0 0 1 {right},{y + 11} "
            f"L{right},{bottom} Z"
        )
        extra = (
            f'<line x1="{left + 5}" y1="{bottom - 5}" x2="{right - 5}" y2="{bottom - 5}" '
            f'stroke="{stroke}" stroke-width="1.4"/>'
            if gate == "pand"
            else ""
        )
    name = {"or": "OR", "and": "AND", "pand": "PAND"}.get(gate, gate.upper())
    return (
        f'<g class="gate"><path d="{d}" fill="#fff" stroke="{stroke}" stroke-width="1.6"/>'
        f"{extra}<title>{name} gate</title>"
        f'<text x="{x + w / 2 + 4}" y="{y + 15}" font-size="10" fill="{stroke}">{name}</text></g>'
    )


def render(
    tree: dict[str, Any],
    analysis: dict[str, Any],
    root_cause: str | None = None,
    cause_title: str = "Root cause",
) -> str:
    """``root_cause``: the event the report names, marked with ``cause_title``."""
    events: dict[str, dict[str, Any]] = tree.get("events") or {}
    top = tree.get("top")
    if not top or top not in events:
        return ""
    suspect = set(analysis.get("suspect_path") or [])
    pos: dict[str, tuple[float, int]] = {}
    next_leaf = [0]

    def place(eid: str, level: int, seen: frozenset[str]) -> float:
        kids = [c for c in events[eid].get("children", []) if c in events and c not in seen]
        if not kids:
            x = next_leaf[0] * (W + GAP_X)
            next_leaf[0] += 1
        else:
            xs = [place(c, level + 1, seen | {eid}) for c in kids]
            x = (xs[0] + xs[-1]) / 2
        pos[eid] = (x, level)
        return x

    place(top, 0, frozenset())
    levels = max(lv for _, lv in pos.values()) + 1
    width = int(next_leaf[0] * (W + GAP_X) - GAP_X + 2 * PAD)
    height = int(levels * (H + GAP_Y) - GAP_Y + 2 * PAD)

    def xy(eid: str) -> tuple[float, float]:
        x, lv = pos[eid]
        return PAD + x, PAD + lv * (H + GAP_Y)

    edges: list[str] = []
    gates: list[str] = []
    boxes: list[str] = []
    for eid in pos:
        e = events[eid]
        x, y = xy(eid)
        kids = [c for c in e.get("children", []) if c in pos]
        if kids:
            cx = x + W / 2
            gy = y + H + 8
            red_gate = eid in suspect and any(c in suspect for c in kids)
            edges.append(
                f'<line x1="{cx}" y1="{y + H}" x2="{cx}" y2="{gy}" '
                f'stroke="{RED if red_gate else "#9aa0aa"}" '
                f'stroke-width="{2 if red_gate else 1.2}"/>'
            )
            bus_y = gy + 22 + 10
            for c in kids:
                kx, ky = xy(c)
                kcx = kx + W / 2
                red = eid in suspect and c in suspect
                colour = RED if red else "#9aa0aa"
                sw = 2.2 if red else 1.2
                edges.append(
                    f'<path d="M{cx},{gy + 22} L{cx},{bus_y} L{kcx},{bus_y} L{kcx},{ky}" '
                    f'fill="none" stroke="{colour}" stroke-width="{sw}"/>'
                )
            gates.append(_gate(cx, gy, e.get("gate") or "or", red_gate))
        label = e.get("label") or "open"
        fill, stroke, ink = COLORS.get(label, COLORS["open"])
        on_path = eid in suspect
        is_rc = eid == root_cause
        border = RED if on_path else stroke
        bw = 2.6 if is_rc else (2 if on_path else 1.2)
        dash = ' stroke-dasharray="5 3"' if label in ("no_data", "open") else ""
        kind = e.get("kind") or "basic"
        glyph = ""
        gx, gy2 = x + 11, y + 12
        if kind == "basic":
            glyph = (
                f'<circle cx="{gx}" cy="{gy2}" r="5" fill="none" stroke="{ink}" '
                'stroke-width="1.2"/>'
            )
        elif kind == "undeveloped":
            glyph = (
                f'<path d="M{gx},{gy2 - 6} L{gx + 6},{gy2} L{gx},{gy2 + 6} L{gx - 6},{gy2} Z" '
                f'fill="none" stroke="{ink}" stroke-width="1.2"/>'
            )
        lines = _wrap(str(e.get("title") or ""))
        strike = ' text-decoration="line-through"' if label == "ruled_out" else ""
        tspans = "".join(
            f'<tspan x="{x + 10}" dy="{0 if i == 0 else 14}">{_esc(t)}</tspan>'
            for i, t in enumerate(lines)
        )
        head = f"{eid} · {LABEL_TEXT.get(label, label)}"
        if is_rc:
            head += f" · {cause_title.lower()}"
        boxes.append(
            f'<a href="#ft-{_esc(eid)}"><g class="ev">'
            f"<title>{_esc(eid)} {_esc(e.get('title') or '')} "
            f"({LABEL_TEXT.get(label, label)})</title>"
            f'<rect x="{x}" y="{y}" width="{W}" height="{H}" rx="6" fill="{fill}" '
            f'stroke="{border}" stroke-width="{bw}"{dash}/>{glyph}'
            f'<text x="{x + (22 if glyph else 10)}" y="{y + 16}" font-size="10.5" '
            f'font-weight="600" fill="{RED if is_rc else ink}">{_esc(head)}</text>'
            f'<text y="{y + 33}" font-size="11.5" fill="{ink}"{strike}>{tspans}</text></g></a>'
        )
    return (
        f'<svg class="ft-svg" xmlns="http://www.w3.org/2000/svg" width="{width}" '
        f'height="{height}" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="Fault tree, {len(pos)} events">'
        f"{''.join(edges)}{''.join(gates)}{''.join(boxes)}</svg>"
    )
