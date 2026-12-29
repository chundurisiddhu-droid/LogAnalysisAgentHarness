"""The report as one self-contained HTML file in LUMINA's own layout.

A LUMINA Admin can replace the layout with an HTML template (``layout.py``); this one is
used until then, and when a template can't show a report.

No scripts, no external requests: styles are inline, the logo is an inline PNG, fonts fall
back to the system's. Every text from the agent, the ticket or a log is escaped, so log
content can't inject HTML. ``**bold**`` and ``code`` in the agent's text are kept.
Cited references link to their excerpts in the Evidence section at the end.
"""

import base64
import html
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from lumina.fta import svg as ft_svg
from lumina.fta import tree as ft
from lumina.reports import diagrams, good_run, source, template
from lumina.reports.checks import CODE_PATH, LINE_REF
from lumina.source.reading import CODE_REF

AGENT_TEXT = {"flow": "One flow", "rca": "RCA", "rca_fta": "RCA + FTA", "fta": "FTA"}
STAGES = "flow"  # the report's key for the stages of the one flow, which LUMINA adds
# The kinds of failure, as people read them (the fault tree's categories).
CLASS_TEXT = {
    "omission": "Omission: a step or message didn't happen",
    "commission": "Commission: a step did the wrong thing",
    "timing": "Timing: too late, or a timeout",
    "sequence": "Sequence: wrong order, or a race",
    "value_state": "Value or state: wrong value, configuration or state",
    "resource_ipc": "Resource or IPC: memory, handles, queue or connection",
    "error_handling": "Error handling: an error swallowed or handled wrongly",
    "external": "External: hardware, network, another system or the setup",
}

# The LUMINA logo, inline so the report stays one offline file (img-src data: only).
LOGO = (
    '<img src="data:image/png;base64,'
    + base64.b64encode((Path(__file__).parent / "logo-48.png").read_bytes()).decode()
    + '" width="30" height="30" alt="">'
)

CSS = """
:root{--red:#d1001f;--ink:#1a1a1a;--muted:#555b66;--line:#dcdcdc;--bg:#f3f3f3;
--ok:#1f6e35;--ok-bg:#e4f3e8;--warn:#8a4200;--warn-bg:#fff0dc;--grey:#4a4a4a;--grey-bg:#ececec;
--mono:"IBM Plex Mono",ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.55 "IBM Plex Sans",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding:20px 24px 56px}
.bar{display:flex;align-items:center;gap:10px;padding:0 0 12px}
.bar b{font-size:17px;letter-spacing:.04em}.bar span{font:12.5px var(--mono);color:var(--muted)}
.head{background:#fff;border:1px solid var(--line);border-left:4px solid var(--ink);
border-radius:3px;padding:18px 22px;display:grid;grid-template-columns:1fr auto;gap:12px}
.key{font:500 13px var(--mono);color:var(--red)}
h1{font-size:23px;margin:4px 0 8px;line-height:1.25}
.meta{color:var(--muted);font-size:13px;display:flex;flex-wrap:wrap;gap:4px 16px}
.meta a{color:var(--red)}
.badges{display:flex;flex-direction:column;align-items:flex-end;gap:8px}
.tag{font:500 12px var(--mono);border:1px solid #cfcfcf;border-radius:2px;padding:2px 7px;
background:#fff;white-space:nowrap}
.lbl{display:inline-block;padding:2px 10px;border-radius:999px;font-size:12px;font-weight:600;
white-space:nowrap}
.lbl.confirmed{background:var(--ok-bg);color:var(--ok)}
.lbl.hypothesis{background:var(--warn-bg);color:var(--warn)}
.lbl.ruled_out{background:var(--grey-bg);color:var(--grey);text-decoration:line-through}
.lbl.no_data{background:#eef3fb;color:#26395c}.lbl.open{background:#fff;color:var(--muted);
border:1px dashed #b5b5b5}
.rc-badge{font-size:13px;display:flex;align-items:center;gap:8px}
section.s{background:#fff;border:1px solid var(--line);border-radius:3px;margin-top:14px;
padding:16px 22px}
section.s>h2{margin:0 0 10px;font-size:16px;display:flex;gap:10px;align-items:baseline}
section.s>h2 .n{font:600 12.5px var(--mono);color:var(--red)}
p{margin:0 0 8px}p:last-child{margin-bottom:0}
.ea{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.ea>div{border:1px solid #e6e6e6;border-radius:3px;padding:10px 14px}
.ea h3,.rc h3{margin:0 0 6px;font-size:13px;color:var(--muted);text-transform:uppercase;
letter-spacing:.05em}
.kv{display:grid;grid-template-columns:120px 1fr;gap:4px 12px;font-size:14px;margin-bottom:8px}
.kv dt{color:var(--muted)}.kv dd{margin:0}
.rc{border-left:3px solid var(--ink);padding-left:14px}
.rc .st{font-size:16px;font-weight:600;margin:6px 0 10px}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:8px 0}
ul.ev{margin:0;padding-left:18px}ul.ev li{margin-bottom:6px}
.refs{font:12px var(--mono);color:var(--muted)}
.refs a{color:var(--red);text-decoration:none;border-bottom:1px dotted var(--red)}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{text-align:left;vertical-align:top;padding:7px 10px;border-bottom:1px solid #ececec;
overflow-wrap:anywhere}
table.inputs{table-layout:fixed}table.inputs th:nth-child(1){width:46%}
table.inputs th:nth-child(2){width:12%}table.inputs th:nth-child(4){width:14%}
details:target{outline:2px solid var(--red);outline-offset:1px}
.code-path{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:10px 0 6px}
.code-path .nd{border:1px solid var(--line);background:#fff;border-radius:6px;padding:6px 10px;
font-family:var(--mono);font-size:12px;max-width:360px;overflow-wrap:anywhere}
.code-path .nd small{display:block;color:var(--muted);font-size:11px}
.code-path .ar{color:var(--muted);font-size:12px;white-space:nowrap}
.code-path .ar.inf{color:var(--warn)}
.code-x{margin:6px 0 0;font-size:13px}.code-x .mono{overflow-wrap:anywhere}
table.alt td:first-child{white-space:nowrap}
table.code{table-layout:fixed}table.code th:nth-child(1){width:52%}
table.code th:nth-child(2){width:16%}
table.code pre.x{white-space:pre-wrap;overflow-wrap:anywhere;padding:6px 10px;margin:6px 0}
th{font-size:12px;color:var(--muted);font-weight:600;background:#fafafa}
td.mono,.mono{font-family:var(--mono);font-size:12.5px}
tr.ro td:not(:last-child){color:var(--grey)}
details{border:1px solid #e6e6e6;border-radius:3px;margin-bottom:10px;background:#fff}
details>summary{cursor:pointer;padding:8px 12px;font-size:14px;list-style-position:inside}
details>summary .mono{color:var(--red)}
pre.x{margin:0;padding:8px 0;background:#fbfbfb;border-top:1px solid #eee;overflow-x:auto;
font:12px/1.5 var(--mono)}
pre.x .ln{display:inline-block;min-width:64px;padding:0 10px;color:#8a8a8a;text-align:right;
user-select:none}
.note{font-size:12.5px;color:var(--muted);padding:4px 12px 8px}
code{font:12.5px var(--mono);background:#f1f1f1;padding:1px 4px;border-radius:2px}
.foot{margin-top:18px;font-size:12px;color:var(--muted);text-align:center}
.none{color:var(--muted);font-style:italic}
.ft-wrap{overflow-x:auto;border:1px solid #e6e6e6;border-radius:3px;background:#fcfcfc;
margin:8px 0 12px}.ft-svg{display:block;font-family:"IBM Plex Sans",system-ui,sans-serif}
.ft-svg a:hover rect{stroke-width:2.4}
.ft-key{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12.5px;color:var(--muted);
margin:2px 0 6px}
.ft-path{display:flex;flex-wrap:wrap;align-items:stretch;gap:6px;margin:6px 0 10px}
.ft-path .st{border:1px solid var(--line);border-radius:6px;padding:6px 10px;font-size:12.5px;
max-width:250px;background:#fff}.ft-path .st b{font-family:var(--mono);font-size:12px}
.ft-path .st.healthy{border-color:#9ccaa8}.ft-path .st.diverged{border-color:var(--red);
box-shadow:inset 0 0 0 1px var(--red)}.ft-path .st.no_data{border-style:dashed}
.ft-path .st small{display:block;color:var(--muted)}
.ft-lines td{vertical-align:top}.ft-lines code{overflow-wrap:anywhere}
.ft-path .fence{align-self:center;font:600 11px var(--mono);color:var(--red);padding:0 2px}
table.ft-ev{table-layout:fixed}table.ft-ev th:nth-child(1){width:62px}
table.ft-ev th:nth-child(3){width:150px}table.ft-ev th:nth-child(4){width:132px}
table.ft-ev tr:target td{background:#fff7f8}
tr.sp td:first-child{box-shadow:inset 3px 0 0 var(--red)}
tr.tl td:first-child{box-shadow:inset 3px 0 0 #c9ccd1}
tr.tl.expected td:first-child{box-shadow:inset 3px 0 0 #1f6e35}
tr.tl.deviation td:first-child{box-shadow:inset 3px 0 0 #b25a00}
tr.tl.failure td:first-child{box-shadow:inset 3px 0 0 var(--red)}
tr.tl.failure td:nth-child(3){background:#fff7f8}
.dg-wrap{overflow-x:auto;border:1px solid #e6e6e6;border-radius:3px;background:#fcfcfc;
margin:6px 0 14px;padding:4px}
table.gr{table-layout:fixed}table.gr th:nth-child(1){width:38%}
table.gr td:first-child{font-weight:600}
table.gr tr.first td{background:#fff7f8}table.gr tr.first td:first-child{
box-shadow:inset 3px 0 0 var(--red)}
.gr-i{margin:10px 0 4px}
.gr-1{font-size:11.5px;font-weight:600;color:#fff;background:var(--red);border-radius:2px;
padding:1px 6px;white-space:nowrap}
ol.steps{margin:0;padding-left:20px}ol.steps li{margin-bottom:5px}
.src{margin:8px 0 10px;border:1px solid #e0e0e0;border-radius:3px;overflow:hidden}
details>.src{margin:0;border-width:1px 0 0;border-radius:0}
.src-f{font:12px var(--mono);color:var(--muted);padding:6px 12px;background:#fafafa;
border-bottom:1px solid #eee;overflow-wrap:anywhere}.src-f b{color:var(--ink)}
.src-c{overflow-x:auto;background:#fdfdfd;padding:6px 0}
.src-l{display:grid;grid-template-columns:56px max-content;font:12px/1.6 var(--mono);
min-width:100%;width:max-content}.src-l i{font-style:normal;color:#8a8a8a;text-align:right;
padding-right:14px;user-select:none}.src-l span{white-space:pre;padding-right:14px}
.src-l.on{background:#fff3c9}.src-l.on i{color:var(--ink);font-weight:600}
.gap+.gap{border-top:1px solid #e6e6e6;margin-top:18px;padding-top:16px}
.gap .st{font-size:16px;font-weight:600;margin:8px 0 10px}
.gap-h{display:flex;flex-wrap:wrap;align-items:center;gap:8px;font-size:13.5px}
.ft-sub{font-size:13px;color:var(--muted);text-transform:uppercase;letter-spacing:.05em;
margin:14px 0 6px}
.ft-small{font-size:12.5px;color:var(--muted)}
@media print{body{background:#fff}.wrap{max-width:none;padding:0}
section.s,.head{break-inside:avoid-page;border-color:#bbb}details{border:0}}
"""


@dataclass
class Meta:
    project_key: str
    project_name: str
    ticket_key: str | None
    ticket_url: str | None
    title: str
    started_by: str
    started_at: datetime
    version: int
    created_at: datetime
    agent: str
    model_name: str
    turn_number: int
    requested_by: str
    lumina_version: str
    cost: float
    cost_missing: bool
    input_tokens: int
    output_tokens: int
    inputs: list[dict[str, Any]] = field(default_factory=list)
    graph_label: str = ""
    setup_label: str = ""  # the agent setup versions the turn ran with (phase 6)
    template_id: str = template.TEMPLATE_ID
    template_version: str = template.TEMPLATE_VERSION
    analysis_id: str = ""  # for the fault tree in the team's format
    graph_id: str = ""

    @property
    def subject(self) -> str:
        """The ticket's key, or what the investigation has instead of one."""
        return self.ticket_key or ("Local files" if self.inputs else "No ticket")

    @property
    def template(self) -> template.Template:
        return template.by_template_id(self.template_id)

    @property
    def cause_title(self) -> str:
        return self.template.cause_title


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


_INLINE = re.compile(r"\*\*(.+?)\*\*|`([^`]+)`")


def text(value: str) -> str:
    """Escaped text with **bold** and `code` kept, paragraphs on blank lines."""
    out = []
    for para in re.split(r"\n\s*\n", value.strip()):
        safe = esc(para)
        safe = _INLINE.sub(
            lambda m: f"<b>{m.group(1)}</b>" if m.group(1) else f"<code>{m.group(2)}</code>",
            safe,
        )
        out.append("<p>" + safe.replace("\n", "<br>") + "</p>")
    return "".join(out)


def inline(value: str) -> str:
    """The same for a single line of text, without paragraphs."""
    safe = _INLINE.sub(
        lambda m: f"<b>{m.group(1)}</b>" if m.group(1) else f"<code>{m.group(2)}</code>",
        esc(value.strip()),
    )
    return re.sub(r"\s*\n\s*", "<br>", safe)


def component_source(component: dict[str, Any], excerpts: dict[str, Any]) -> str:
    """Where a component's source is: what the agent says, or the file of a cited node."""
    if component.get("source"):
        return str(component["source"])
    for ref in component.get("refs") or []:
        ex = excerpts.get(ref.strip()) or {}
        if ex.get("kind") == "code" and (where := _code_where(ex)):
            return where
    return ""


def label(value: str) -> str:
    return f'<span class="lbl {esc(value)}">{esc(template.LABEL_TEXT.get(value, value))}</span>'


class _Refs:
    """Numbers each cited reference once, for links to the Evidence section."""

    def __init__(self, excerpts: dict[str, Any]) -> None:
        self.excerpts = excerpts
        self.order: list[str] = []

    def anchor(self, ref: str) -> str:
        ref = ref.strip()
        if ref not in self.order:
            self.order.append(ref)
        return f"ev-{self.order.index(ref) + 1}"

    def short(self, ref: str) -> str:
        ex = self.excerpts.get(ref.strip()) or {}
        if ex.get("kind") == "code":
            stmt = ex.get("statement")
            name = (
                ex["node"]["name"].rsplit(".", 1)[-1]
                if "." in ex["node"]["name"]
                else (ex["node"]["name"])
            )
            return f"{name}:L{stmt['line']}" if stmt else name
        m = LINE_REF.match(ref.strip()) or CODE_REF.match(ref.strip())
        if m:
            name = m["path"].rsplit("/", 1)[-1]
            return f"{name}:{m['a']}" + (f"-{m['b']}" if m["b"] else "")
        return ref.strip()

    def links(self, refs: list[str]) -> str:
        if not refs:
            return ""
        parts = [
            f'<a href="#{self.anchor(r)}" data-ref="{esc(r.strip())}" '
            f'title="{esc(r.strip())}">{esc(self.short(r))}</a>'
            for r in refs
        ]
        return f'<div class="refs">{" · ".join(parts)}</div>'


def _code_blocks(blocks: list[dict[str, Any]]) -> str:
    """Source code with its line numbers, the cited lines marked."""
    out = []
    for b in blocks:
        lines = "".join(
            f'<div class="src-l{" on" if ln["cited"] else ""}"><i>{ln["no"]}</i>'
            f"<span>{esc(ln['text'])}</span></div>"
            for ln in b["lines"]
        )
        name = f"<b>{esc(b['function'])}</b> · " if b["function"] else ""
        cut = '<div class="note">Only the first cited lines are shown.</div>' if b["cut"] else ""
        out.append(
            f'<div class="src"><div class="src-f">{name}{esc(b["path"])}</div>'
            f'<div class="src-c">{lines}</div>{cut}</div>'
        )
    return "".join(out)


def _gap(gap: dict[str, Any], refs: _Refs) -> str:
    """One implementation gap: what the code should do, what it does, and if it happened here."""
    should, does, happened = gap["should"], gap["does"], gap["happened"]
    cited = [
        r for r in does["refs"] if (refs.excerpts.get(r.strip()) or {}).get("kind") == "source"
    ]
    rest = [r for r in does["refs"] if r not in cited]
    for r in cited:
        refs.anchor(r)  # in the evidence too
    return (
        f'<div class="gap"><div class="gap-h">{label(source.label_of(gap))}'
        f"<span>{esc(source.why(gap))}</span></div>"
        f'<div class="st">{text(gap["statement"])}</div>'
        f'<div class="ea"><div><h3>What it should do</h3>{text(should["text"])}'
        f"{refs.links(should.get('refs') or [])}</div><div><h3>What the code does</h3>"
        f"{text(does['text'])}{refs.links(rest)}</div></div>"
        f"{_code_blocks(source.blocks(cited, refs.excerpts))}"
        f"<p><b>Did it happen here?</b> {source.happened(gap)}."
        + (f" {inline(happened['text'])}" if happened.get("text") else "")
        + f"</p>{refs.links(happened.get('refs') or [])}</div>"
    )


def _excerpt(ex: dict[str, Any]) -> str:
    if ex.get("kind") == "lines":
        rows = "\n".join(
            f'<span class="ln">{ex["first"] + i}</span>{esc(line)}'
            for i, line in enumerate(ex["lines"])
        )
        cut = (
            f'<div class="note">Lines {ex["first"]}–{ex["last"]}; the first '
            f"{len(ex['lines'])} are shown.</div>"
            if ex.get("cut")
            else ""
        )
        return f'<pre class="x">{rows}</pre>{cut}'
    if ex.get("kind") == "tool":
        rows = "\n".join(f'<span class="ln"></span>{esc(line)}' for line in ex["lines"])
        cut = '<div class="note">The start of the result is shown.</div>' if ex.get("cut") else ""
        tool = f'<div class="note">Result of {esc(ex["tool"])}</div>' if ex.get("tool") else ""
        return f'{tool}<pre class="x">{rows}</pre>{cut}'
    if ex.get("kind") == "engineer":
        return f'<div class="note">Engineer: {esc(ex.get("text", ""))}</div>'
    if ex.get("kind") == "source":
        return _code_blocks(source.blocks(["here"], {"here": ex}))
    if ex.get("kind") == "code":
        node, stmt = ex["node"], ex.get("statement")
        where = f"{node['file']}:{node['line']}" if node.get("line") else node.get("file", "")
        out = (
            f'<div class="code-x">Code ({esc(node["kind"])}) <b>{esc(node["name"])}</b> · '
            f'<span class="mono">{esc(where)}</span>'
            + (f" · graph {esc(ex['graph'])}" if ex.get("graph") else "")
            + "</div>"
        )
        if stmt:
            out += (
                f'<pre class="x"><span class="ln">{esc(stmt["line"] or "")}</span>'
                f"{esc(stmt['text'])}</pre>"
            )
        return out
    return ""


def _code_path(steps: list[dict[str, Any]]) -> str:
    if not steps:
        return ""

    def box(n: dict[str, Any]) -> str:
        where = f"{n['file'].rsplit('/', 1)[-1]}:{n['line']}" if n.get("line") else n["file"]
        return f'<span class="nd">{esc(n["name"])}<small>{esc(where)}</small></span>'

    parts = [box(steps[0]["from"])]
    for st in steps:
        inferred = st["confidence"] != "EXTRACTED"
        rel = st["relation"] + (f" ({st['confidence'].lower()})" if inferred else "")
        arrow = f"← {rel}" if st.get("reversed") else f"{rel} →"
        parts.append(f'<span class="ar{" inf" if inferred else ""}">{esc(arrow)}</span>')
        parts.append(box(st["to"]))
    return f'<div class="code-path">{"".join(parts)}</div>'


def _code_where(ex: dict[str, Any]) -> str:
    if ex.get("kind") != "code":
        return ""
    stmt = ex.get("statement")
    node = ex["node"]
    if stmt:
        return f"{stmt['file']}:{stmt['line']}"
    return f"{node['file']}:{node['line']}" if node.get("line") else node.get("file", "")


def _table(headers: tuple[str, ...], rows: str, cls: str = "") -> str:
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    attr = f' class="{cls}"' if cls else ""
    return f"<table{attr}><thead><tr>{head}</tr></thead>{rows}</table>"


def _when(dt: datetime) -> str:
    return dt.strftime("%d %b %Y, %H:%M UTC")


def _evidence_list(items: list[dict[str, Any]], refs: _Refs) -> str:
    if not items:
        return '<p class="none">None given.</p>'
    lis = "".join(f"<li>{text(e['text'])}{refs.links(e['refs'])}</li>" for e in items)
    return f'<ul class="ev">{lis}</ul>'


def _link_of(refs: _Refs) -> diagrams.Link:
    def link(ref: str) -> tuple[str, str] | None:
        if ref.strip() not in refs.excerpts:
            return None
        return f"#{refs.anchor(ref)}", refs.short(ref)

    return link


def _seen(stage: dict[str, Any]) -> str:
    """How many of a step's expected lines the logs have, for its box in the path."""
    said = []
    for side, where in (("found", "in the logs"), ("good", "in the good run")):
        counts = [n for ln in stage.get("lines") or [] if (n := ln.get(side)) is not None]
        if counts:
            said.append(f"{sum(1 for n in counts if n)} of {len(counts)} {where}")
    return f"<small>its lines: {', '.join(said)}</small>" if said else ""


SHOWN_LINES = 6  # expected log lines of one step


def _path_lines(stages: list[dict[str, Any]], refs: _Refs) -> str:
    """What each step should print, and how many lines of the logs it can have printed."""
    if not any(s.get("lines") or s.get("good_refs") for s in stages):
        return ""
    lines = [ln for s in stages for ln in s.get("lines") or []]
    failure = any(ln.get("found") is not None for ln in lines)
    good = any(ln.get("good") is not None for ln in lines) or any(
        s.get("good_refs") for s in stages
    )

    def count(ln: dict[str, Any], side: str) -> str:
        n = ln.get(side)
        if n is None:
            return '<span class="ft-small">too short to count</span>'
        many = "none" if n == 0 else "1 line" if n == 1 else f"{n:,} lines"
        when = f'<div class="ft-small">{esc(ln["when"])}</div>' if ln.get("when") else ""
        return many + (when if side == "found" else "")

    rows = []
    for st in stages:
        shown = (st.get("lines") or [])[:SHOWN_LINES]
        left = len(st.get("lines") or []) - len(shown)
        who = (
            f'<b class="mono">{esc(st["id"])}</b> {esc(st.get("component", ""))}'
            f'<div class="mono">{esc(st.get("function", ""))}</div>'
            + (f'<div class="ft-small">{inline(st["note"])}</div>' if st.get("note") else "")
        )
        seen = refs.links(st.get("good_refs") or [])
        printed = [
            (
                (f"<b>{esc(ln['level'])}</b> " if ln.get("level") else "")
                + f"<code>{esc(ln['text'])}</code>",
                count(ln, "found"),
                count(ln, "good"),
            )
            for ln in shown
        ] or [('<span class="ft-small">No log statement known</span>', "", "")]
        if left > 0:
            printed.append((f'<span class="ft-small">and {left} more</span>', "", ""))
        for i, (what, found, in_good) in enumerate(printed):
            first = f'<td rowspan="{len(printed)}">{who}</td>' if i == 0 else ""
            rows.append(
                f"<tr>{first}<td>{what}</td>"
                + (f"<td>{found}</td>" if failure else "")
                + (f"<td>{in_good}{seen if i == 0 else ''}</td>" if good else "")
                + "</tr>"
            )
    heads = ["Step", "What it should print"]
    heads += ["In the logs"] if failure else []
    heads += ["In the good run"] if good else []
    note = (
        "LUMINA counted the lines that each log statement can have printed. A line shows that the "
        "code ran, not that it worked, and a missing line proves nothing on its own."
        if failure or good
        else "The log lines to look for. There was no log to count them in."
    )
    return f'<h3 class="ft-sub">Log lines of each step</h3><p class="ft-small">{note}</p>' + _table(
        tuple(heads), "".join(rows), "ft-lines"
    )


def _expected_path(stages: list[dict[str, Any]], fence: dict[str, Any], refs: _Refs) -> str:
    chips = []
    for st in stages:
        st_refs = [*st.get("refs", []), *([st["graph_ref"]] if st.get("graph_ref") else [])]
        chips.append(
            f'<div class="st {esc(st.get("status", "no_data"))}"><b>{esc(st["id"])}</b> '
            f"{esc(st.get('component', ''))}<small>{esc(st.get('function', ''))}</small>"
            f"<small>{esc(diagrams.STATUS_TEXT.get(st.get('status', ''), ''))}"
            f"{(' · ' + esc(st['ipc'])) if st.get('ipc') else ''}</small>"
            f"{_seen(st)}{refs.links(st_refs)}"
            "</div>"
        )
        if fence.get("last_healthy") == st["id"]:
            chips.append('<span class="fence" title="failure fence">┃ fence</span>')
    out = '<div class="ft-path">' + "".join(chips) + "</div>"
    if fence.get("summary") or fence.get("window_start"):
        start, end = fence.get("window_start", ""), fence.get("window_end", "")
        window = (
            f"{esc(start)} – {esc(end)}. "
            if start and end
            else f"from {esc(start)}. "
            if start
            else ""
        )
        out += (
            f'<div class="ft-small">Failure fence: {window}{text(fence.get("summary", ""))}</div>'
        )
    return out + _path_lines(stages, refs)


def _section_body(sid: str, value: Any, refs: _Refs, like: str = "rca") -> str:
    """``like``: see ``Template.like``."""
    if sid == "summary":
        return text(value)
    if sid == "use_case":
        rows = [
            ("Problem", text(value["problem"])),
            ("Observed", esc(value["result"])),
            ("Based on" if like == "fta" else "Logs", text(value["scope"])),
            ("Missing", text(value["missing"]) if value.get("missing") else ""),
            (
                "Steps",
                '<ol class="steps">'
                + "".join(f"<li>{inline(s)}</li>" for s in value.get("steps") or [])
                + "</ol>"
                if value.get("steps")
                else "",
            ),
        ]
        return (
            '<dl class="kv">' + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in rows if v) + "</dl>"
        )
    if sid == "component_map":
        rows_html = "".join(
            f"<tr><td><b>{esc(c['name'])}</b></td><td>{text(c['role'])}"
            f"{refs.links(c['refs'])}</td>"
            f'<td class="mono">{esc(", ".join(c.get("methods") or []))}</td>'
            f'<td class="mono">{esc(component_source(c, refs.excerpts))}</td></tr>'
            for c in value
        )
        return _table(("Component", "Role in this bug", "Methods", "Source"), rows_html)
    if sid == "sequences":
        point = 1
        out_seq = []
        for seq in value:
            svg, point = diagrams.sequence(seq, _link_of(refs), point)
            out_seq.append(f'<h3 class="ft-sub">{esc(seq["title"])}</h3>')
            out_seq.append(f'<div class="dg-wrap">{svg}</div>')
        return "".join(out_seq)
    if sid == "expected_path":
        return _expected_path(value["stages"], value.get("fence") or {}, refs)
    if sid == "alternatives":
        rows_html = "".join(
            f'<tr class="{"ro" if a["label"] == "ruled_out" else ""}"><td class="mono">'
            f"{esc(a['id'])}</td><td>{text(a['hypothesis'])}"
            + (
                f"<p><b>Would decide it:</b> {inline(a['would_decide'])}</p>"
                if a.get("would_decide")
                else ""
            )
            + f"</td><td>{_evidence_list(a.get('evidence_for') or [], refs)}</td>"
            f"<td>{_evidence_list(a.get('evidence_against') or [], refs)}</td>"
            f"<td>{label(a['label'])}</td></tr>"
            for a in value
        )
        return _table(
            ("ID", "Hypothesis", "Evidence for", "Evidence against", "Label"), rows_html, "alt"
        )
    if sid == "verification":
        rows_html = "".join(
            f'<tr><td class="mono">{i}</td><td>{text(st["step"])}</td>'
            f"<td>{text(st['expected'])}</td></tr>"
            for i, st in enumerate(value["steps"], start=1)
        )
        notes = f"<p><b>Limits:</b> {inline(value['notes'])}</p>" if value.get("notes") else ""
        return _table(("#", "Step", "What should be seen"), rows_html) + notes
    if sid == "expected_actual":
        return (
            f'<div class="ea"><div><h3>Expected</h3>{text(value["expected"])}</div>'
            f"<div><h3>Actual</h3>{text(value['actual'])}{refs.links(value['refs'])}</div></div>"
        )
    if sid == "failure_point":
        return (
            f'<dl class="kv"><dt>Component</dt><dd>{esc(value["component"])}</dd>'
            f'<dt>Time</dt><dd class="mono">{esc(value["time"])}</dd>'
            + (
                f"<dt>Kind of failure</dt><dd>{esc(CLASS_TEXT[value['failure_class']])}</dd>"
                if value.get("failure_class")
                else ""
            )
            + "</dl>"
            f"{text(value['description'])}{refs.links(value['refs'])}"
        )
    if sid == "root_cause":
        event = (
            f'<div class="refs">Fault-tree event <a href="#ft-{esc(value["event"])}">'
            f"{esc(value['event'])}</a></div>"
            if value.get("event")
            else ""
        )
        confirm = (
            f"<h3>How to confirm</h3>{text(value['how_to_confirm'])}"
            if value.get("how_to_confirm")
            else ""
        )
        return (
            f'<div class="rc">{label(value["label"])}<div class="st">{text(value["statement"])}'
            f'</div><div class="cols"><div><h3>Evidence for</h3>'
            f"{_evidence_list(value['evidence_for'], refs)}</div><div><h3>Evidence against</h3>"
            f"{_evidence_list(value.get('evidence_against') or [], refs)}</div></div>"
            f"{confirm}{event}</div>"
        )
    if sid == source.GAP:
        return "".join(_gap(g, refs) for g in value)
    if sid == "findings":
        rows = "".join(
            f'<tr class="{"ro" if f["label"] == "ruled_out" else ""}"><td class="mono">'
            f"{esc(f['id'])}</td><td><b>{esc(f['title'])}</b>{text(f['detail'])}"
            f"{refs.links(f['refs'])}</td><td>{label(f['label'])}</td></tr>"
            for f in value
        )
        return _table(("ID", "Finding", "Label"), rows)
    if sid == "timeline":
        rows = "".join(
            f'<tr class="tl {esc(t.get("kind") or "")}"><td class="mono">{esc(t["time"])}</td>'
            f"<td>{esc(t['component'])}</td>"
            f"<td>{text(t['event'])}{refs.links(t['refs'])}</td></tr>"
            for t in value
        )
        return (
            "<table><thead><tr><th>Time</th><th>Component</th><th>Event</th></tr></thead>"
            f"{rows}</table>"
        )
    if sid == "log_evidence":
        out = []
        for item in value:
            ref = item["ref"].strip()
            ex = refs.excerpts.get(ref, {})
            out.append(
                f'<details open data-ref="{esc(ref)}"><summary><span class="mono">{esc(ref)}</span>'
                "</summary>"
                f'<div class="note">{text(item["why"])}</div>{_excerpt(ex)}</details>'
            )
        return "".join(out)
    if sid == "code_involved":
        rows = []
        for item in value["items"]:
            ref = item["ref"].strip()
            ex = refs.excerpts.get(ref, {})
            if ex.get("kind") == "source":
                shown = _code_blocks(source.blocks([ref], refs.excerpts))
                rows.append(
                    f"<tr><td>{shown}{refs.links([ref])}</td><td>{esc(item['role'])}</td>"
                    f"<td>{text(item['why'])}</td></tr>"
                )
                continue
            node = ex.get("node", {})
            stmt = ex.get("statement")
            name = node.get("name", ref)
            what = f"log statement in {name}" if stmt else f"{node.get('kind', 'code')} {name}"
            rows.append(
                f'<tr><td><b class="mono">{esc(what)}</b>'
                f'<div class="mono">{esc(_code_where(ex))}</div>'
                + (f'<pre class="x">{esc(stmt["text"])}</pre>' if stmt else "")
                + f"{refs.links([ref])}</td><td>{esc(item['role'])}</td>"
                f"<td>{text(item['why'])}</td></tr>"
            )
        path = _code_path((refs.excerpts.get(CODE_PATH) or {}).get("steps") or [])
        note = text(value["path_note"]) if value.get("path_note") else ""
        return _table(("Code", "Role", "Why it matters"), "".join(rows), "code") + (
            f"<h3>Call path</h3>{path}{note}" if path else ""
        )
    if sid == "next_steps":
        rows = "".join(
            f'<tr><td class="mono">{esc(n.get("priority") or "-")}</td>'
            f"<td>{text(n['action'])}</td><td>{esc(n['owner'])}</td>"
            f"<td>{text(n['validation']) if n.get('validation') else ''}</td></tr>"
            for n in value
        )
        return _table(("Priority", "Action", "Owner", "How to tell it worked"), rows)
    if sid == "gaps":
        rows = "".join(
            f"<tr><td>{text(g['missing'])}{_stopped(g)}</td><td>{text(g['would_decide'])}</td></tr>"
            for g in value
        )
        heads = (
            ("What to collect", "What it decides") if like == "fta" else ("Missing", "Would decide")
        )
        return (
            f"<table><thead><tr><th>{heads[0]}</th><th>{heads[1]}</th></tr></thead>{rows}</table>"
        )
    if sid == "assumptions":
        return '<ul class="ev">' + "".join(f"<li>{text(a)}</li>" for a in value) + "</ul>"
    return f"<pre>{esc(value)}</pre>"


def not_checked_text(gap: dict[str, Any]) -> str:
    """Why this gap is there, when someone stopped the search before the agent looked at it, or
    asked it to leave this alone."""
    if by := gap.get("stopped_by"):
        return f"Not checked, because {by} stopped the search."
    return "Not checked: left out on request." if gap.get("left_out") else ""


def _stopped(gap: dict[str, Any]) -> str:
    why = not_checked_text(gap)
    return f'<div class="ft-small">{esc(why)}</div>' if why else ""


def _ev_label(value: str) -> str:
    return f'<span class="lbl {esc(value)}">{esc(ft.LABEL_TEXT.get(value, value))}</span>'


def _ev_link(eid: str) -> str:
    return f'<a class="mono" href="#ft-{esc(eid)}">{esc(eid)}</a>'


def _fault_tree(
    value: dict[str, Any], refs: _Refs, root_cause: str | None, cause_title: str
) -> str:
    tree = value.get("tree") or {}
    analysis = value.get("analysis") or {}
    events: dict[str, dict[str, Any]] = tree.get("events") or {}
    suspect = analysis.get("suspect_path") or []
    out: list[str] = []
    stages = tree.get("stages") or []
    fence = tree.get("fence") or {}
    if stages:
        out.append('<h3 class="ft-sub">Expected path</h3>' + _expected_path(stages, fence, refs))
    picture = ft_svg.render(tree, analysis, root_cause, cause_title)
    if picture:
        out.append(
            '<h3 class="ft-sub">Tree</h3><div class="ft-key"><span>○ basic</span>'
            "<span>◇ undeveloped</span><span>dashed: no data or not checked</span>"
            '<span>struck through: ruled out</span><span style="color:var(--red)">red: the '
            "suspect path</span><span>click an event for its evidence</span></div>"
            f'<div class="ft-wrap">{picture}</div>'
        )
    # Events, top-down in tree order.
    order: list[str] = []

    def walk(eid: str, seen: frozenset[str]) -> None:
        if eid not in events or eid in seen:
            return
        order.append(eid)
        for c in events[eid].get("children", []):
            walk(c, seen | {eid})

    if tree.get("top"):
        walk(tree["top"], frozenset())
    rows = []
    for eid in order:
        e = events[eid]
        what = e.get("kind", "")
        if e.get("gate"):
            what += f", {ft.GATE_TEXT.get(e['gate'], e['gate'])} gate"
        extra = [x for x in (e.get("category"), e.get("stage")) if x]
        detail = text(e["description"]) if e.get("description") else ""
        reasoning = text(e["reasoning"]) if e.get("reasoning") else ""
        decide = (
            f"<p><b>Would decide it:</b> {inline(e['would_decide'])}</p>"
            if e.get("would_decide")
            else ""
        )
        ask = (
            f"<p><b>For the reviewer:</b> {inline(e['review_prompt'])}</p>"
            if e.get("review_prompt")
            else ""
        )
        src = ft.SOURCE_TEXT.get(e.get("source", "none"), "")
        src_html = (
            f'<div class="ft-small">{esc(src)}</div>'
            if e.get("label") not in ("open", "no_data")
            else ""
        )
        rows.append(
            f'<tr id="ft-{esc(eid)}" class="{"sp" if eid in suspect else ""}'
            f'{" ro" if e.get("label") == "ruled_out" else ""}"><td class="mono">{esc(eid)}</td>'
            f"<td><b>{esc(e.get('title', ''))}</b>{detail}{reasoning}{decide}{ask}"
            f"{refs.links(e.get('refs') or [])}</td>"
            f'<td>{esc(what)}<div class="ft-small">{esc(" · ".join(extra))}</div></td>'
            f"<td>{_ev_label(e.get('label', 'open'))}"
            f"{src_html}</td></tr>"
        )
    if rows:
        out.append(
            '<h3 class="ft-sub">Events</h3>'
            + _table(("ID", "Event and evidence", "Kind", "Label"), "".join(rows), "ft-ev")
        )
    sets = analysis.get("cut_sets") or []
    if sets:
        status_text = {"confirmed": "Confirmed", "suspect": "Suspect", "eliminated": "Eliminated"}
        ordered = '<div class="ft-small">in this order (priority-AND)</div>'
        cs_rows = "".join(
            f'<tr class="{"ro" if c["status"] == "eliminated" else ""}"><td class="mono">'
            f"MCS{i}</td><td>"
            + " + ".join(
                _ev_link(x) + " " + esc(events.get(x, {}).get("title", "")[:80])
                for x in c["events"]
            )
            + f"{ordered if c.get('ordered') else ''}</td>"
            f"<td>{esc(status_text.get(c['status'], c['status']))}</td></tr>"
            for i, c in enumerate(sets, start=1)
        )
        more = (
            '<p class="ft-small">Only the first cut sets are listed: the tree has more.</p>'
            if analysis.get("truncated")
            else ""
        )
        out.append(
            '<h3 class="ft-sub">Minimal cut sets</h3><p class="ft-small">The smallest sets of '
            "events that together cause the top event, computed by LUMINA. Eliminated: one of "
            "its events is ruled out. Confirmed: all of them are confirmed.</p>"
            + _table(("Set", "Events", "Status"), cs_rows)
            + more
        )
    undecided = [eid for eid in order if events[eid].get("label") in ("no_data", "hypothesis")]
    if undecided:
        items = "".join(
            f"<li>{_ev_link(eid)} {esc(events[eid].get('title', ''))} "
            f"({esc(ft.LABEL_TEXT[events[eid]['label']])})"
            + (f": {inline(what)}" if (what := events[eid].get("would_decide")) else "")
            + "</li>"
            for eid in undecided
        )
        out.append(f'<h3 class="ft-sub">Still undecided</h3><ul class="ev">{items}</ul>')
    review = value.get("review")
    conflicts = [c for c in tree.get("conflicts") or [] if c.get("open")]
    if review or conflicts:
        parts = []
        if review:
            verdict = (
                "approved the tree and the draft" if review.get("approved") else "has open points"
            )
            parts.append(f"<p><b>Reviewer</b> {verdict}. {text(review.get('summary', ''))}</p>")
            if review.get("issues"):
                parts.append(
                    '<ul class="ev">'
                    + "".join(
                        f"<li><b>{esc(i['about'])}</b>: {esc(i['problem'])}"
                        + (
                            f" <span class=ft-small>({esc(i['owner'])})</span>"
                            if i.get("owner")
                            else ""
                        )
                        + "</li>"
                        for i in review["issues"]
                    )
                    + "</ul>"
                )
        if conflicts:
            parts.append(
                '<p><b>Open conflicts</b></p><ul class="ev">'
                + "".join(
                    f"<li>{_ev_link(c['event'])}: kept {esc(c['kept'])}; {esc(c['other'])}</li>"
                    for c in conflicts
                )
                + "</ul>"
            )
        out.append('<h3 class="ft-sub">Open points</h3>' + "".join(parts))
    return "".join(out)


def _good_run(found: dict[str, Any], refs: _Refs) -> str:
    """Both logs next to each other, step by step."""
    out = []
    comparisons = (good_run.view(found) or {"comparisons": []})["comparisons"]
    for c in comparisons:
        if len(comparisons) > 1:
            out.append(f'<h3 class="ft-sub">{esc(c["good"].removeprefix("/inputs/"))}</h3>')
        out.append(text(c["summary"]))
        times = ", in seconds after that" if c["timed"] else ""
        out.append(
            f'<p class="ft-small">Both logs lined up where {inline(c["lined_up_at"])}{times}. '
            f'Good run: <span class="mono">{esc(c["good"])}</span>, with the problem: '
            f'<span class="mono">{esc(c["problem"])}</span>.</p>'
        )

        def cell(side: dict[str, Any]) -> str:
            said = ", ".join(x for x in (esc(side["time"]), inline(side["note"])) if x)
            return f"<td>{said}{refs.links(side['refs'])}</td>"

        rows = "".join(
            f"<tr{' class=first' if s['first'] else ''}><td>{inline(s['step'])}"
            + (' <span class="gr-1">First difference</span>' if s["first"] else "")
            + f"</td>{cell(s['good'])}{cell(s['problem'])}</tr>"
            for s in c["steps"]
        )
        out.append(_table(("Step", "Good run", "With the problem"), rows, "gr"))
        for title, items in (
            ("First difference", [c["first"]] if c["first"] else []),
            ("Follows from it", c["follows"]),
            ("Set aside", c["set_aside"]),
        ):
            said = [
                f"{inline(i['title'])} {inline(i['why'])}"
                + (refs.links(i["refs"]) if title != "Set aside" else "")
                for i in items
            ]
            if len(said) == 1:
                out.append(f'<div class="gr-i"><b>{title}:</b> {said[0]}</div>')
            elif said:
                rows = "".join(f"<li>{x}</li>" for x in said)
                out.append(f'<div class="gr-i"><b>{title}:</b></div><ul class="ev">{rows}</ul>')
        if c["not_looked"]:
            n = c["not_looked"]
            what = "1 more difference was" if n == 1 else f"{n:,} more differences were"
            out.append(f'<p class="ft-small">{what} not looked at.</p>')
        # The web app puts a link to both logs side by side here (frontend/src/reportLinks.ts).
        out.append(
            f'<p data-good="{esc(c["good"])}:{c["good_line"]}" '
            f'data-problem="{esc(c["problem"])}:{c["problem_line"]}"></p>'
        )
    return "".join(out)


def _stages(ran: dict[str, Any]) -> str:
    """The stages of the one flow, with why one was left out."""
    items = "".join(
        f"<li{'' if s['runs'] else ' class=ft-small'}>{esc(s['title'])}"
        + ("" if s["runs"] else " (left out)")
        + (f". {esc(s['note'])}" if s.get("note") else "")
        + "</li>"
        for s in ran.get("stages") or []
    )
    return f'<dt>Stages</dt><dd><ol class="steps">{items}</ol></dd>' if items else ""


def _source_code(record: dict[str, Any] | None) -> str:
    """Which source code the agent could read."""
    if not record:
        return ""
    return (
        f"<dt>Source code</dt><dd>{esc(source.which(record))}. "
        + ("" if record.get("fits") else f"{esc(source.MAY_DIFFER)} ")
        + "The report keeps the cited lines, also when the code changes later.</dd>"
    )


def _appendix(
    meta: Meta, ran: dict[str, Any] | None = None, code: dict[str, Any] | None = None
) -> str:
    def size(n: int) -> str:
        value = float(n)
        for unit in ("B", "KB", "MB", "GB"):
            if value < 1024 or unit == "GB":
                return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
            value /= 1024
        return str(n)

    rows = "".join(
        f'<tr><td class="mono">{esc(f["path"])}</td><td class="mono">{size(int(f["size"]))}</td>'
        f"<td>{esc(f.get('from', ''))}{' (good run)' if f.get('good_run') else ''}</td>"
        f'<td class="mono">{esc(f.get("sha256", "")[:12])}</td></tr>'
        for f in meta.inputs
    )
    inputs = (
        '<table class="inputs"><thead><tr><th>Input file</th><th>Size</th><th>From</th>'
        f"<th>SHA-256</th></tr></thead>{rows}</table>"
        if rows
        else '<p class="none">No log files were given: the tree comes from the ticket'
        + (" and the code graph.</p>" if meta.graph_label else ".</p>")
    )
    cost = f"{meta.cost:,.4f}" + (" (some calls reported no cost)" if meta.cost_missing else "")
    agent = f"<dt>Agent</dt><dd>{esc(AGENT_TEXT.get(meta.agent, meta.agent))}</dd>"
    return (
        f'<dl class="kv">{_stages(ran) if ran else agent}'
        f'<dt>Template</dt><dd class="mono">{esc(meta.template_id)} v{esc(meta.template_version)}'
        f"</dd><dt>Model</dt><dd>{esc(meta.model_name)}</dd>"
        f"<dt>Turn</dt><dd>{meta.turn_number}, asked by {esc(meta.requested_by)}</dd>"
        f'<dt>Tokens so far</dt><dd class="mono">{meta.input_tokens:,} in · '
        f'{meta.output_tokens:,} out</dd><dt>Cost so far</dt><dd class="mono">{cost}</dd>'
        f"<dt>Code graph</dt><dd>{esc(meta.graph_label) if meta.graph_label else 'None'}</dd>"
        + _source_code(code)
        + (f"<dt>Agent setup</dt><dd>{esc(meta.setup_label)}</dd>" if meta.setup_label else "")
        + f'<dt>LUMINA</dt><dd class="mono">{esc(meta.lumina_version)}</dd></dl>'
        + inputs
    )


def render(content: dict[str, Any], excerpts: dict[str, Any], meta: Meta) -> str:
    refs = _Refs(excerpts)
    rc = content["root_cause"]
    ticket = esc(meta.subject)
    ticket_link = (
        f' · <a href="{esc(meta.ticket_url)}" target="_blank" rel="noopener">open the ticket</a>'
        if meta.ticket_url and meta.ticket_url.startswith(("http://", "https://"))
        else ""
    )
    code = content.get(source.KEY)
    sections = []
    n = 0
    # The good run and the fault tree come after the cause, and after the gap in the code if the
    # report has one.
    before = source.GAP if content.get(source.GAP) else "root_cause"
    for s in meta.template.sections:
        if s.id not in content or content[s.id] in (None, "", []):
            continue
        n += 1
        body = _section_body(s.id, content[s.id], refs, meta.template.like)
        sections.append(
            f'<section class="s" id="s-{s.id}"><h2><span class="n">{n:02d}</span>'
            f"{esc(s.title)}</h2>{body}</section>"
        )
        if s.id == before and content.get(good_run.KEY):
            n += 1
            sections.append(
                f'<section class="s" id="s-good_run"><h2><span class="n">{n:02d}</span>'
                f"{good_run.TITLE}</h2>{_good_run(content[good_run.KEY], refs)}</section>"
            )
        if s.id == before and content.get("fault_tree"):
            n += 1
            sections.append(
                f'<section class="s" id="s-fault_tree"><h2><span class="n">{n:02d}</span>'
                "Fault tree</h2>"
                + _fault_tree(content["fault_tree"], refs, rc.get("event"), meta.cause_title)
                + "</section>"
            )
    # The evidence appendix: every cited reference, in the order of first citation.
    ev = []
    for i, ref in enumerate(refs.order, start=1):
        ex = excerpts.get(ref)
        if ex is None:
            continue
        ev.append(
            f'<details open id="ev-{i}" data-ref="{esc(ref)}">'
            f'<summary><span class="mono">[{i}] {esc(ref)}</span>'
            f"</summary>{_excerpt(ex)}</details>"
        )
    n += 1
    sections.append(
        f'<section class="s" id="s-evidence"><h2><span class="n">{n:02d}</span>Evidence'
        f'<span class="refs">every cited line and code node, as it was when the report '
        "was made</span></h2>"
        f"{''.join(ev) or '<p class=none>None.</p>'}</section>"
    )
    n += 1
    sections.append(
        f'<section class="s" id="s-appendix"><h2><span class="n">{n:02d}</span>Appendix</h2>'
        f"{_appendix(meta, content.get(STAGES), code)}</section>"
    )
    title = f"LUMINA report · {meta.ticket_key or meta.title[:60]} · v{meta.version}"
    # The one flow is how every investigation works, so only the older agents are named.
    agent = esc(AGENT_TEXT.get(meta.agent, meta.agent))
    badge = "" if meta.agent == "flow" else f'<span class="tag">{agent}</span>'
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        "style-src 'unsafe-inline'; img-src data:\">"
        f'<title>{esc(title)}</title><style>{CSS}</style></head><body><div class="wrap">'
        f'<div class="bar">{LOGO}<b>LUMINA</b><span>Investigation report</span></div>'
        f'<header class="head"><div><div class="key">{ticket} · {esc(meta.project_name)}</div>'
        f'<h1>{esc(meta.title)}</h1><div class="meta"><span>Report <b>v{meta.version}</b> · '
        f"{_when(meta.created_at)}</span><span>Investigation started by "
        f"{esc(meta.started_by)} · {_when(meta.started_at)}</span>"
        f"<span>Model {esc(meta.model_name)}</span>"
        + (f"<span>Code graph v{esc(code['graph'])} with source code</span>" if code else "")
        + f"{ticket_link}</div></div>"
        f'<div class="badges">{badge}<span class="rc-badge">{meta.cause_title} '
        f"{label(rc['label'])}</span></div></header>"
        f"{''.join(sections)}"
        '<div class="foot">Made by LUMINA. Labels say what the evidence shows: Confirmed '
        "(direct proof cited), Hypothesis (fits, not proven), Ruled out (cited evidence it "
        "didn't happen). No confidence ratings.</div></div></body></html>"
    )
