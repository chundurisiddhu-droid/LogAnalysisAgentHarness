"""Reports in the team's own HTML template, uploaded in LUMINA Admin (docs/19).

A template is one HTML file with Jinja fields: ``{{ summary | rich }}``,
``{% for t in timeline %}``. It decides how a report looks; what a report says comes from
``template.py`` and is the same with every template. Two rules keep a report safe:

- Everything from the agent, the ticket or a log is escaped, also in scripts (``tojson``).
  A template can't switch that off.
- A report loads nothing from anywhere. A template may have its own scripts; they run in a
  closed-off frame that can't reach LUMINA (api/reports.py, ReportPage).

``check`` tries a template on made-up reports before it is saved.
"""

import re
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any

from jinja2 import StrictUndefined, TemplateError, TemplateSyntaxError, meta, nodes
from jinja2.sandbox import ImmutableSandboxedEnvironment
from markupsafe import Markup

from lumina.fta import export
from lumina.fta import svg as ft_svg
from lumina.fta import tree as ft
from lumina.models import WITH_FAULT_TREE
from lumina.reports import diagrams, good_run, render, sample, source, template
from lumina.reports.checks import CODE_PATH, walk_refs

MAX_BYTES = 5 * 1024 * 1024
# The kinds of reports a template can be for, by the agent whose reports have the same parts
# (``Template.like``): those of the one flow are like RCA + FTA with logs, and like FTA without.
KINDS = {
    "rca": "reports of the older agent RCA",
    "rca_fta": "reports with logs",
    "fta": "reports without logs",
}
AGENTS = tuple(KINDS)
# A template must show reports of these. One that can't show the others can still be used
# for these: templates from before 0.12 don't know a report without a failure point.
REQUIRED = ("rca", "rca_fta")
CUT_SET_TEXT = {"confirmed": "Confirmed", "suspect": "Hypothesis", "eliminated": "Ruled out"}
# Sections that hold an object; the others are lists.
OBJECTS = (
    "use_case",
    "expected_actual",
    "failure_point",
    "root_cause",
    "expected_path",
    "verification",
    "code_involved",
)


class _Environment(ImmutableSandboxedEnvironment):
    def getattr(self, obj: Any, attribute: str) -> Any:
        # ``code_involved.items`` is the field, not the dict's method.
        if isinstance(obj, dict) and attribute in obj:
            return obj[attribute]
        return super().getattr(obj, attribute)


def _environment() -> _Environment:
    env = _Environment(
        autoescape=True, undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True
    )
    # Escaping can't be switched off, so log text never becomes HTML.
    env.filters.pop("safe")
    env.filters.update(FILTERS)
    return env


# -- what a template can show ----------------------------------------------------------------
def _rich(value: Any) -> Markup:
    """Paragraphs, with **bold** and `code`."""
    return Markup(render.text(str(value))) if value else Markup("")


def _inline(value: Any) -> Markup:
    return Markup(render.inline(str(value))) if value else Markup("")


def _label(value: Any) -> str:
    return ft.LABEL_TEXT.get(str(value), str(value))


def _failure_class(value: Any) -> str:
    return render.CLASS_TEXT.get(str(value), "")


# Filters that need the report's evidence are set per report (see ``_page``).
FILTERS: dict[str, Callable[..., Any]] = {
    "rich": _rich,
    "inline": _inline,
    "label": _label,
    "failure_class": _failure_class,
    "links": lambda value: Markup(""),
    "evidence": lambda value: [],
}


class _Evidence:
    """The cited evidence, numbered in the order of the sections."""

    def __init__(self, content: dict[str, Any], excerpts: dict[str, Any], tpl: Any) -> None:
        self.refs = render._Refs(excerpts)
        self.excerpts = excerpts
        cited: list[str] = []
        for s in tpl.sections:
            cited += walk_refs(content.get(s.id))
            if s.id == "root_cause" and (compared := content.get(good_run.KEY)):
                cited += good_run.refs_of(compared)
        tree = (content.get("fault_tree") or {}).get("tree") or {}
        for stage in tree.get("stages") or []:
            cited += walk_refs(stage)
            cited += stage.get("good_refs") or []
        cited += walk_refs(list((tree.get("events") or {}).values()))
        for ref in cited:
            if ref.strip() in excerpts:
                self.refs.anchor(ref)

    def item(self, ref: str) -> dict[str, Any] | None:
        ref = ref.strip()
        ex = self.excerpts.get(ref)
        if ex is None or ref not in self.refs.order:
            return None
        kind = ex.get("kind", "")
        first = int(ex.get("start") or ex.get("first") or 0)  # code comes with lines around it
        numbered = kind in ("lines", "source")
        node, stmt = ex.get("node") or {}, ex.get("statement") or {}
        return {
            "n": self.refs.order.index(ref) + 1,
            "id": self.refs.anchor(ref),
            "ref": ref,
            "name": self.refs.short(ref),
            "kind": kind,  # lines, source, tool, code or engineer
            "lines": [
                {
                    "no": first + i if numbered else None,
                    "text": line,
                    "cited": kind != "source" or ex["first"] <= first + i <= ex["last"],
                }
                for i, line in enumerate(ex.get("lines") or [])
            ],
            "cut": bool(ex.get("cut")),
            "tool": ex.get("tool") or "",
            "text": ex.get("text") or "",
            "code": {
                "name": node.get("name", ""),
                "kind": node.get("kind", ""),
                "file": stmt.get("file") or node.get("file") or "",
                "line": stmt.get("line") or node.get("line"),
                "statement": stmt.get("text") or "",
                "graph": ex.get("graph") or "",
            }
            if kind == "code"
            # So that a template from before 0.38 can show lines of code where it shows a node.
            else {
                "name": ex.get("function") or ex["path"].rsplit("/", 1)[-1],
                "kind": "lines",
                "file": ex["path"],
                "line": ex["first"],
                "statement": "",
                "graph": "",
            }
            if kind == "source"
            else None,
        }

    def items(self, refs: Any) -> list[dict[str, Any]]:
        if isinstance(refs, str):
            refs = [refs]
        found = (self.item(r) for r in dict.fromkeys(str(r).strip() for r in refs or []))
        return [i for i in found if i is not None]

    def links(self, refs: Any) -> Markup:
        out = Markup(" · ").join(
            Markup('<a class="ref" href="#{}" data-ref="{}" title="{}">{}</a>').format(
                i["id"], i["ref"], i["ref"], i["name"]
            )
            for i in self.items(refs)
        )
        return Markup(out)

    def link(self, ref: str) -> tuple[str, str] | None:
        item = self.item(ref)
        return (f"#{item['id']}", item["name"]) if item else None


def _primary_log(evidence: _Evidence, inputs: list[dict[str, Any]]) -> str:
    """The log most of the evidence comes from."""
    counts: dict[str, int] = {}
    for ref in evidence.refs.order:
        ex = evidence.excerpts.get(ref) or {}
        if ex.get("kind") == "lines" and ex["path"] != "/inputs/ticket.md":
            counts[ex["path"]] = counts.get(ex["path"], 0) + 1
    path = max(counts, key=lambda p: counts[p]) if counts else ""
    return path.removeprefix("/inputs/") or (
        str(inputs[0]["path"]).removeprefix("/inputs/") if inputs else ""
    )


def _tree_view(
    content: dict[str, Any], excerpts: dict[str, Any], m: render.Meta
) -> dict[str, Any] | None:
    value = content.get("fault_tree")
    if not value:
        return None
    tree, analysis = value.get("tree") or {}, value.get("analysis") or {}
    events: dict[str, dict[str, Any]] = tree.get("events") or {}
    suspect = analysis.get("suspect_path") or []
    root_cause = (content.get("root_cause") or {}).get("event")
    order: list[str] = []

    def walk(eid: str) -> None:
        if eid in events and eid not in order:
            order.append(eid)
            for c in events[eid].get("children", []):
                walk(c)

    walk(tree.get("top") or "")
    shown = [
        {
            **events[eid],
            "label_text": _label(events[eid].get("label", "open")),
            "gate_text": ft.GATE_TEXT.get(events[eid].get("gate") or "", ""),
            "source_text": ft.SOURCE_TEXT.get(events[eid].get("source") or "none", ""),
            "category_text": _failure_class(events[eid].get("category") or ""),
            "suspect": eid in suspect,
            "root_cause": eid == root_cause,
        }
        for eid in order
    ]
    by_id = {e["id"]: e for e in shown}
    cut_sets = [
        {
            "id": f"MCS-{i}",
            "order": len(c["events"]),
            "status": c["status"],
            "status_text": CUT_SET_TEXT.get(c["status"], c["status"]),
            "ordered": bool(c.get("ordered")),
            "events": [by_id[x] for x in c["events"] if x in by_id],
        }
        for i, c in enumerate(analysis.get("cut_sets") or [], start=1)
    ]
    problem = (content.get("use_case") or {}).get("problem") or content.get("summary") or ""
    return {
        "top": by_id.get(tree.get("top") or ""),
        "platform": tree.get("platform") or "",
        "events": shown,
        "cut_sets": cut_sets,
        "truncated": bool(analysis.get("truncated")),
        "undecided": [e for e in shown if e.get("label") in ("no_data", "hypothesis")],
        "review": value.get("review"),
        "conflicts": [c for c in tree.get("conflicts") or [] if c.get("open")],
        "svg": Markup(ft_svg.render(tree, analysis, root_cause, m.cause_title)),
        "data": export.to_team_format(
            value,
            excerpts,
            analysis_id=m.analysis_id,
            generated_at=m.created_at,
            problem=problem,
            repo_ref=m.graph_label,
            graph_id=m.graph_id,
            reviews=tree.get("reviews") or {},
            logs=bool(m.inputs),
        ),
    }


def view(
    content: dict[str, Any], excerpts: dict[str, Any], m: render.Meta
) -> tuple[dict[str, Any], _Evidence]:
    """Every name a template can use. Documented in docs/19; keep the two together."""
    evidence = _Evidence(content, excerpts, m.template)
    out: dict[str, Any] = {
        s.id: content.get(s.id) or (None if s.id in OBJECTS else "" if s.id == "summary" else [])
        for s in template.SECTIONS
    }
    tree = _tree_view(content, excerpts, m)
    if tree is not None:
        stages = content["fault_tree"]["tree"].get("stages") or []
        out["expected_path"] = (
            {"stages": stages, "fence": content["fault_tree"]["tree"].get("fence")}
            if stages
            else None
        )
    path = out["expected_path"]
    if path:
        out["expected_path"] = {
            **path,
            "svg": Markup(diagrams.fence(path["stages"], path.get("fence"))),
        }
    point = 1
    drawn = []
    for seq in out["sequences"]:
        svg, point = diagrams.sequence(seq, evidence.link, point)
        drawn.append({**seq, "svg": Markup(svg)})
    out["sequences"] = drawn
    out["component_map"] = [
        {**c, "source": render.component_source(c, excerpts)} for c in out["component_map"]
    ]
    if out["code_involved"]:
        out["code_involved"] = {
            **out["code_involved"],
            "steps": (excerpts.get(CODE_PATH) or {}).get("steps") or [],
        }
    out[source.GAP] = [
        {
            **g,
            "label": source.label_of(g),
            "why": source.why(g),
            "code": source.blocks(g["does"]["refs"], excerpts),
            "happened": {
                **g["happened"],
                "yes": g["happened"]["answer"] == "yes",
                "answer_text": source.happened(g),
            },
        }
        for g in out[source.GAP]
    ]
    # Every template shows ``missing``, so what a stop or a request left out is said there too.
    out["gaps"] = [
        {
            **g,
            "stopped_by": g.get("stopped_by", ""),
            "good_run": bool(g.get("good_run")),
            "left_out": bool(g.get("left_out")),
            "missing": f"{g['missing']} {why}".strip(),
        }
        for g in out["gaps"]
        for why in [render.not_checked_text(g)]
    ]
    url = m.ticket_url or ""
    out["good_run"] = good_run.view(content.get(good_run.KEY))
    out["fault_tree"] = tree
    out["fta"] = m.agent in WITH_FAULT_TREE
    out["stages"] = (content.get(render.STAGES) or {}).get("stages") or []
    out["evidence"] = evidence.items(evidence.refs.order)
    out["report"] = {
        "version": m.version,
        "id": m.subject,
        "title": m.title,
        "ticket_url": url if url.startswith(("https://", "http://")) else "",
        "project": m.project_name,
        "project_key": m.project_key,
        "date": m.created_at.strftime("%Y-%m-%d"),
        "time": render._when(m.created_at),
        "started_by": m.started_by,
        "requested_by": m.requested_by,
        "turn": m.turn_number,
        "agent": render.AGENT_TEXT.get(m.agent, m.agent),
        "cause_title": m.cause_title,
        "model": m.model_name,
        "platform": tree["platform"] if tree else "",
        "primary_log": _primary_log(evidence, m.inputs),
        "graph": m.graph_label,
        "source_code": source.which(content.get(source.KEY)),
        "setup": m.setup_label,
        "lumina": m.lumina_version,
        "cost": f"{m.cost:,.4f}" + (" (some calls reported no cost)" if m.cost_missing else ""),
        "tokens_in": m.input_tokens,
        "tokens_out": m.output_tokens,
        "inputs": m.inputs,
    }
    return out, evidence


# -- making the page ---------------------------------------------------------------------------
_HEAD = re.compile(r"<head(?:\s[^>]*)?>", re.IGNORECASE)


def csp(scripts: bool) -> str:
    """What a report's page may do: show itself, and nothing from anywhere else."""
    return (
        "default-src 'none'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:"
        + ("; script-src 'unsafe-inline'; frame-src blob: data:" if scripts else "")
        + "; form-action 'none'"
    )


def _page(source: str, content: dict[str, Any], excerpts: dict[str, Any], m: render.Meta) -> str:
    values, evidence = view(content, excerpts, m)
    env = _environment()
    env.filters["links"] = evidence.links
    env.filters["evidence"] = evidence.items
    return env.from_string(source).render(values)


def make(
    source: str, scripts: bool, content: dict[str, Any], excerpts: dict[str, Any], m: render.Meta
) -> str:
    """The report as one HTML file in this template."""
    page = _page(source, content, excerpts, m)
    guard = f'<meta http-equiv="Content-Security-Policy" content="{csp(scripts)}">'
    return _HEAD.sub(lambda hit: hit.group(0) + guard, page, count=1)


# -- checking a template -------------------------------------------------------------------------
@dataclass
class Check:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # Agents whose reports it can't show, and why (never one of REQUIRED: that is an error).
    fails: dict[str, list[str]] = field(default_factory=dict)
    scripts: bool = False
    shows: list[str] = field(default_factory=list)  # titles of the sections it shows
    leaves_out: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


NAMES = {s.id: s.title for s in template.SECTIONS} | {
    "good_run": good_run.TITLE,
    "fault_tree": "Fault tree",
    "evidence": "Cited evidence",
    "stages": "Stages of the flow",
}
_OUTSIDE = re.compile(r"^\s*(?:https?:)?//", re.IGNORECASE)
_INSIDE = re.compile(r"^\s*(?:data:|blob:|#|about:|$)", re.IGNORECASE)
_CSS_URL = re.compile(r"url\(\s*[\"']?([^\"')]+)|@import\s+[\"']([^\"']+)", re.IGNORECASE)
_JS_LOAD = re.compile(
    r"(?:\bfrom\s*|\bimport\s*\(?\s*|\bimportScripts\s*\(\s*|\bfetch\s*\(\s*)"
    r"[\"'`]((?:https?:)?//[^\"'`]+)"
    r"|<script[^>]+src\s*=\s*\\?[\"']((?:https?:)?//[^\"'\\]+)"
    r"|<link[^>]+href\s*=\s*\\?[\"']((?:https?:)?//[^\"'\\]+)",
    re.IGNORECASE,
)
_SCRIPT = re.compile(r"<script\b[^>]*>(.*?)</script\s*>", re.IGNORECASE | re.DOTALL)
_FIELD = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)
_PLACEHOLDER = re.compile(r"\[(?=[^\]]*[A-Za-z]{3})[A-Za-z][^\[\]<>{}]{2,120}\]")
JS_TYPES = ("", "module", "text/javascript", "application/javascript")
LOADS = {
    "script": ("src",),
    "link": ("href",),
    "img": ("src", "srcset"),
    "iframe": ("src",),
    "source": ("src", "srcset"),
    "video": ("src", "poster"),
    "audio": ("src",),
    "embed": ("src",),
    "object": ("data",),
    "use": ("href", "xlink:href"),
    "image": ("href", "xlink:href"),
}


class _Look(HTMLParser):
    """What a finished page has in it: scripts, addresses it loads, anchors and links."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: set[str] = set()
        self.scripts = False
        self.loads: list[str] = []
        self.ids: set[str] = set()
        self.links: set[str] = set()
        self.words: list[str] = []
        self._in = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {k: v or "" for k, v in attrs}
        self.tags.add(tag)
        if tag in ("script", "style"):
            self._in = tag
        if tag == "script" and values.get("type", "").strip().lower() in JS_TYPES:
            self.scripts = True
        if any(k.startswith("on") for k in values) or any(
            v.strip().lower().startswith("javascript:") for v in values.values()
        ):
            self.scripts = True
        self.loads += [values[a] for a in LOADS.get(tag, ()) if values.get(a)]
        self._css(values.get("style", ""))
        if values.get("id"):
            self.ids.add(values["id"])
        if tag == "a" and values.get("href", "").startswith("#") and len(values["href"]) > 1:
            self.links.add(values["href"][1:])

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self._in = ""

    def handle_endtag(self, tag: str) -> None:
        if tag == self._in:
            self._in = ""

    def handle_data(self, data: str) -> None:
        if self._in == "style":
            self._css(data)
        elif self._in == "script":
            self.loads += [next(g for g in m.groups() if g) for m in _JS_LOAD.finditer(data)]
        else:
            self.words.append(data)

    def _css(self, text: str) -> None:
        self.loads += [a or b for a, b in _CSS_URL.findall(text)]


def _line_of(exc: BaseException) -> str:
    lines = [
        f.lineno for f in traceback.extract_tb(exc.__traceback__) if f.filename == "<template>"
    ]
    return f"line {lines[-1]}: " if lines else ""


def check(source: str) -> Check:
    """Try the template on made-up reports, and say what is wrong with it."""
    out = Check()
    size = len(source.encode("utf-8"))
    if size > MAX_BYTES:
        out.errors.append(f"The file is {size / 1e6:.1f} MB; a template can have 5 MB.")
        return out
    env = _environment()
    try:
        ast = env.parse(source)
        env.compile(ast)
        used = meta.find_undeclared_variables(env.parse(source))
    except TemplateSyntaxError as exc:
        out.errors.append(f"line {exc.lineno}: {exc.message}")
        return out
    except TemplateError as exc:
        out.errors.append(str(exc))
        return out
    if next(env.parse(source).find_all(nodes.ScopedEvalContextModifier), None) is not None:
        out.errors.append("autoescape can't be changed: text from logs is always escaped.")
    content, excerpts, m = sample.report("rca_fta")
    known = set(view(content, excerpts, m)[0])
    # Names the template sets itself; Jinja reports some of them as unknown.
    own = {n.name for n in env.parse(source).find_all(nodes.Name) if n.ctx == "store"}
    unknown = sorted(used - known - own - set(env.globals))
    if unknown:
        out.errors.append(
            f"Unknown names: {', '.join(unknown)}. Known are: {', '.join(sorted(known))}."
        )
    if not used & known:
        out.errors.append(
            "The file has no LUMINA fields, so every report would look the same. Put fields "
            "like {{ summary }} where the content goes: docs/19-report-template.md says how."
        )
    for block in _SCRIPT.finditer(source):
        for hit in _FIELD.finditer(block.group(1)):
            if "tojson" not in hit.group(1):
                line = source.count("\n", 0, block.start(1) + hit.start()) + 1
                out.errors.append(
                    f"line {line}: {{{{{hit.group(1)}}}}} is inside a script: write it as "
                    f"{{{{ {hit.group(1).strip()} | tojson }}}}, without quotes around it."
                )
    if out.errors:
        return out
    out.shows = [title for name, title in NAMES.items() if name in used]
    out.leaves_out = [title for name, title in NAMES.items() if name not in used]
    if "root_cause" not in used:
        out.warnings.append("The template doesn't show the root cause.")
    for agent in AGENTS:
        for small in (False, True):
            what = KINDS[agent] + (", with few sections" if small else "")
            try:
                page = _page(source, *sample.report(agent, small))
            except Exception as exc:  # whatever the template does wrong, say where
                problem = f"{_line_of(exc)}{exc} (in made-up {what})"
                if agent in REQUIRED:
                    out.errors.append(problem)
                else:
                    out.fails.setdefault(agent, []).append(problem)
                continue
            _look_at(page, what, out)
    for agent, problems in out.fails.items():
        out.fails[agent] = list(dict.fromkeys(problems))
        out.warnings.append(
            f"It can't show {KINDS[agent]}, so it can't be used for them: " + out.fails[agent][0]
        )
    out.errors = list(dict.fromkeys(out.errors))
    out.warnings = list(dict.fromkeys(out.warnings))
    return out


def _look_at(page: str, what: str, out: Check) -> None:
    look = _Look()
    look.feed(page)
    look.close()
    out.scripts = out.scripts or look.scripts
    if not _HEAD.search(page) or "body" not in look.tags:
        out.errors.append("The file must be a whole HTML page, with <head> and <body>.")
    for address in dict.fromkeys(look.loads):
        if _INSIDE.match(address):
            continue
        shown = address.strip()[:120]
        out.errors.append(
            f"It loads {shown} from the internet. Reports open without it: put the content "
            "into the file, or use LUMINA's own drawings for diagrams."
            if _OUTSIDE.match(address)
            else f"It loads {shown}, which isn't part of the file: put its content into the file."
        )
    dead = sorted(look.links - look.ids)
    if dead:
        out.warnings.append(
            f"Links that lead nowhere in made-up {what}: "
            + ", ".join(f"#{d}" for d in dead[:6])
            + (f" and {len(dead) - 6} more" if len(dead) > 6 else "")
        )
    left = list(dict.fromkeys(_PLACEHOLDER.findall(" ".join(look.words))))
    if left:
        out.warnings.append(
            "Text in brackets that looks like a placeholder: " + ", ".join(left[:5])
        )
