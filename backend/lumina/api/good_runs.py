"""Routes for good runs: marking files, and both logs side by side."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from lumina.harness.compare import AFTER, BEFORE, MAX_SECONDS, Comparison, Side, Step
from lumina.identity import AppSettings, Db, User
from lumina.schemas import (
    CompareDifference,
    CompareOut,
    CompareRow,
    CompareSide,
    CompareStep,
    GoodRunIn,
    GoodRunOut,
)
from lumina.services import good_runs, investigations, run_compare

router = APIRouter(prefix="/api/v1/investigations/{investigation_id}", tags=["good runs"])

Place = Annotated[str, Query(min_length=3, max_length=4_100)]


@router.put("/good-run", status_code=status.HTTP_204_NO_CONTENT)
def mark(investigation_id: uuid.UUID, body: GoodRunIn, user: User, db: Db) -> Response:
    """Mark files as a good run, or take the mark away. It counts from the next turn on."""
    inv = investigations.get_investigation(db, investigation_id)
    good_runs.mark(db, inv, user, body.paths, body.good_run)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/good-run", response_model=GoodRunOut)
def found(investigation_id: uuid.UUID, db: Db, settings: AppSettings) -> GoodRunOut:
    """What the agent said about the good run, one item for each pair of logs."""
    return GoodRunOut(comparisons=run_compare.findings(db, settings, investigation_id))


@router.get("/compare", response_model=CompareOut)
def side_by_side(
    investigation_id: uuid.UUID,
    good: Place,
    problem: Place,
    db: Db,
    settings: AppSettings,
    before: Annotated[float, Query(ge=0, le=MAX_SECONDS)] = BEFORE,
    after: Annotated[float, Query(gt=0, le=MAX_SECONDS)] = AFTER,
    only: Annotated[str, Query(max_length=1_000)] = "",
) -> CompareOut:
    """Two logs side by side, lined up at these two lines (``/inputs/<file>:<line>``)."""
    around = run_compare.Around(before, after, only)
    return _out(run_compare.side_by_side(db, settings, investigation_id, good, problem, around))


@router.get("/compare/lines", response_model=list[CompareStep])
def lines(
    investigation_id: uuid.UUID,
    zero: Place,
    first: Annotated[int, Query(ge=1)],
    db: Db,
    settings: AppSettings,
    count: Annotated[int, Query(ge=1, le=run_compare.MAX_LINES)] = 400,
) -> list[CompareStep]:
    """Lines that a comparison left out, with their times from line ``zero``."""
    rows = run_compare.lines(db, settings, investigation_id, zero, first, count)
    return [_step(s) for s in rows]


def _step(s: Step) -> CompareStep:
    at = None if s.at is None else round(s.at, 3)
    return CompareStep(line=s.line, at=at, level=s.level, text=s.text)


def _maybe(s: Step | None) -> CompareStep | None:
    return _step(s) if s else None


def _side(s: Side) -> CompareSide:
    first, last = s.steps[0].line, s.steps[-1].line
    return CompareSide(
        path=s.path, line=s.line, lines=s.file.lines, first=first, last=last, starts=s.starts
    )


def _out(c: Comparison) -> CompareOut:
    return CompareOut(
        good=_side(c.good),
        problem=_side(c.problem),
        until=c.until,
        often=c.often,
        notes=c.notes,
        rows=[
            CompareRow(
                what=r.what,
                good=_maybe(r.good),
                problem=_maybe(r.problem),
                other=_maybe(r.other),
                good_gap=r.good_gap,
                problem_gap=r.problem_gap,
                often=r.often,
                difference=r.difference,
            )
            for r in c.rows
        ],
        differences=[
            CompareDifference(
                id=d.id,
                kind=d.kind,
                note=d.note,
                good=[s.line for s in d.good],
                problem=[s.line for s in d.problem],
                title=(d.problem or d.good)[0].text[:300],
            )
            for d in c.differences
        ],
    )
