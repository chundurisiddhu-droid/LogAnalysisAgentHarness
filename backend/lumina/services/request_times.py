"""Reading what :mod:`lumina.meter` counted: how long requests took in some time."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Integer, cast, func, select, true
from sqlalchemy.dialects.postgresql import ARRAY, TIMESTAMP, array
from sqlalchemy.orm import Session

from lumina.meter import Counted
from lumina.models import RequestTime


def between(db: Session, start: datetime, end: datetime) -> dict[str, Counted]:
    """Each kind of request, in the quarters of an hour that began in this time."""
    return {kind: counted for (kind, _), counted in by_time(db, [start, end]).items()}


def by_time(
    db: Session, edges: Sequence[datetime], kind: str | None = None
) -> dict[tuple[str, int], Counted]:
    """Each kind of request (or only one) in each time between two edges, counted from 0."""
    row = RequestTime
    number = (number_of(row.at, edges) - 1).label("number")
    where = [row.at >= edges[0], row.at < edges[-1]]
    if kind is not None:
        where.append(row.kind == kind)
    out = {
        (k, n): Counted(count, failed, longest)
        for k, n, count, failed, longest in db.execute(
            select(
                row.kind,
                number,
                func.sum(row.count),
                func.sum(row.failed),
                func.max(row.longest_ms),
            )
            .where(*where)
            .group_by(row.kind, number)
        )
    }
    each = func.jsonb_each_text(row.ranges).table_valued("key", "value").lateral("each")
    for k, n, slot, count in db.execute(
        select(row.kind, number, each.c.key, func.sum(cast(each.c.value, Integer)))
        .select_from(row)
        .join(each, true())
        .where(*where)
        .group_by(row.kind, number, each.c.key)
    ):
        out[k, n].ranges[int(slot)] = count
    return out


def number_of(at: Any, edges: Sequence[datetime]) -> Any:
    """In SQL: between which two edges a time is, from 1. The last edge doesn't begin a new one."""
    return func.width_bucket(at, cast(array(edges[:-1]), ARRAY(TIMESTAMP(timezone=True))))
