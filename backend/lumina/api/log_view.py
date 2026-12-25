"""Routes for reading a log of an investigation line by line, from a cited line on."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from lumina.harness.logindex import guess_level
from lumina.identity import AppSettings, Db
from lumina.schemas import LogFound, LogLine, LogPart, LogPlace
from lumina.services import log_view

router = APIRouter(prefix="/api/v1/investigations/{investigation_id}/log", tags=["log view"])

Line = Annotated[int, Query(ge=1)]


@router.get("", response_model=LogPart)
def read(
    investigation_id: uuid.UUID,
    path: str,
    db: Db,
    settings: AppSettings,
    first: Line = 1,
    count: Annotated[int, Query(ge=1, le=1000)] = 400,
) -> LogPart:
    part = log_view.read(db, settings, investigation_id, path, first, count)
    return LogPart(
        path=part.path,
        size=part.size,
        total=part.total,
        first=part.first,
        starts=part.starts,
        ends=part.ends,
        lines=[LogLine(text=x.text, level=guess_level(x.text), cut=x.cut) for x in part.lines],
    )


@router.get("/find", response_model=LogFound)
def find(
    investigation_id: uuid.UUID,
    path: str,
    text: Annotated[str, Query(min_length=1, max_length=500)],
    db: Db,
    settings: AppSettings,
    near: Line = 1,
) -> LogFound:
    """The lines with this text, those nearest to line ``near``."""
    return LogFound.model_validate(log_view.find(db, settings, investigation_id, path, text, near))


@router.get("/time", response_model=LogPlace)
def time(
    investigation_id: uuid.UUID,
    path: str,
    at: Annotated[str, Query(min_length=1, max_length=40)],
    db: Db,
    settings: AppSettings,
    near: Line = 1,
) -> LogPlace:
    """The first line at or after a time, on the day and in the boot of line ``near``."""
    return LogPlace(line=log_view.line_at(db, settings, investigation_id, path, at, near))
