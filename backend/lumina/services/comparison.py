"""Two reports of one investigation side by side: which ones, and in what their runs differ.
What the reports say is compared in reports/compare.py."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lumina.errors import Conflict, Invalid, NotFound
from lumina.models import Investigation, Report, Turn
from lumina.reports import compare, template
from lumina.reports import service as reports
from lumina.services import added_files, runs

PLACE = re.compile(r"^(?P<run>\d{1,6})(?:\.(?P<version>\d{1,6}))?$")


@dataclass
class Choice:
    """A report that can be compared."""

    run: Investigation
    version: int
    model_name: str
    label: str


@dataclass
class Side:
    run: Investigation
    report: Report
    seconds: float  # how long the agent worked until this report
    usage: reports.Usage


@dataclass
class Comparison:
    choices: list[Choice]
    left: Side
    right: Side
    same: list[str]  # of ``PARTS``
    differs: list[str]
    result: compare.Compared


def compare_runs(
    db: Session, inv: Investigation, left: str | None = None, right: str | None = None
) -> Comparison:
    """``left`` and ``right`` name a report by run and version ("2.1"), or a run's latest ("2").
    Without them: the first run with a report, and this one or the newest other one."""
    of_run = {r.id: r for r in runs.of(db, inv)}
    rows = db.execute(
        select(
            Report.investigation_id, Report.version, Report.model_name, Report.root_cause_label
        ).where(Report.investigation_id.in_(of_run))
    )
    choices = [Choice(of_run[run_id], *rest) for run_id, *rest in rows]
    choices.sort(key=lambda c: (c.run.run_number, c.version))
    if len(choices) < 2:
        raise Conflict("There is nothing to compare yet: it needs two reports.")
    a = _named(choices, left) if left else None
    b = _named(choices, right) if right else None
    if a is None or b is None:
        a, b = _fill_in(choices, inv, a, b)
    x, y = _side(db, a), _side(db, b)
    same, differs = _setting(db, x, y)
    return Comparison(
        choices=choices,
        left=x,
        right=y,
        same=same,
        differs=differs,
        result=compare.compare(*((r.content, r.excerpts, _cause(r)) for r in (x.report, y.report))),
    )


def _cause(report: Report) -> str:
    return template.by_template_id(report.template_id).cause_title


def _named(choices: list[Choice], place: str) -> Choice:
    m = PLACE.match(place)
    if m is None:
        raise Invalid("Name a report by its run and version, for example 2.1.")
    of_run = [c for c in choices if c.run.run_number == int(m["run"])]
    if not of_run:
        raise NotFound(f"Run {m['run']} has no report.")
    if m["version"] is None:
        return of_run[-1]
    for c in of_run:
        if c.version == int(m["version"]):
            return c
    raise NotFound(f"Run {m['run']} has no report v{m['version']}.")


def _fill_in(
    choices: list[Choice], inv: Investigation, a: Choice | None, b: Choice | None
) -> tuple[Choice, Choice]:
    """What someone most likely wants to see when they named only one or none."""
    latest = {c.run.id: c for c in choices}  # of each run; they are in order
    if a is None and b is None:
        if len(latest) == 1:
            return choices[0], choices[-1]
        first, *_, last = latest.values()
        mine = latest.get(inv.id, last)
        return first, (last if mine is first else mine)
    known = a or b
    others = [c for c in latest.values() if c.run.id != known.run.id]
    others = others or [c for c in choices if c is not known]
    return (a, others[-1]) if a else (others[0], b)


def _side(db: Session, c: Choice) -> Side:
    report = reports.get_report(db, c.run, c.version)
    worked = db.scalar(
        select(func.sum(func.extract("epoch", Turn.finished_at - Turn.started_at))).where(
            Turn.investigation_id == c.run.id, Turn.number <= report.turn_number
        )
    )
    return Side(
        run=c.run,
        report=report,
        seconds=float(worked or 0),
        usage=reports.usage_until(db, c.run, report.turn_number),
    )


def _setting(db: Session, x: Side, y: Side) -> tuple[list[str], list[str]]:
    """What the two agents had in common when they wrote the reports, and what not. Nothing about
    what neither of them had."""

    def turn(s: Side) -> Turn | None:
        return db.get(Turn, s.report.turn_id) if s.report.turn_id else None

    def files(s: Side) -> Any:
        rows = added_files.of_turn(db, s.run.id, s.report.turn_number)
        return {(f.sha256, f.member, f.good_run) for f in rows}

    def setup(s: Side) -> Any:
        t = turn(s)
        return t.config_versions if t else None

    def said(s: Side) -> Any:
        return {(m.author, m.text) for m in runs.said(db, s.run, s.report.turn_number)}

    parts: dict[str, Callable[[Side], Any]] = {
        "model": lambda s: s.report.model_name,
        "agent": lambda s: s.report.agent,
        "files": files,
        "code_graph": lambda s: s.report.graph_version_id,
        "agent_setup": setup,
        "messages": said,
    }
    same, differs = ["ticket"], []
    for name, of in parts.items():
        a, b = of(x), of(y)
        if a != b:
            differs.append(name)
        elif a:
            same.append(name)
    return same, differs
