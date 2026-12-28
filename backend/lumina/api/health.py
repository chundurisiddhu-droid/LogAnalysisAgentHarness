"""LUMINA Admin: the Health page. What each number means is in services/health.py and
services/health_numbers.py. Not to be mixed up with ``/api/v1/health`` (api/public.py), which only
says that LUMINA is up."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from lumina.config import Settings
from lumina.db import get_sessionmaker
from lumina.identity import Admin, AppSettings, Db, User
from lumina.models import Project
from lumina.schemas import (
    HealthAgain,
    HealthChart,
    HealthDay,
    HealthFailures,
    HealthLevel,
    HealthLimits,
    HealthLimitsOut,
    HealthLogs,
    HealthLongest,
    HealthNumber,
    HealthNumbers,
    HealthOut,
    HealthPart,
    HealthPartOut,
    HealthPoint,
    HealthRunning,
    HealthSpread,
    HealthStepMean,
    HealthTimeline,
    HealthTimes,
    HealthTriedAgain,
    HealthTryAgain,
)
from lumina.services import health, projects
from lumina.services import health_numbers as numbers

router = APIRouter(prefix="/api/v1/admin/health", tags=["health"])


def _project(db: Db, project_id: uuid.UUID | None = None) -> Project | None:
    return projects.get_project(db, project_id) if project_id else None


OfProject = Annotated[Project | None, Depends(_project)]
Days = Annotated[Literal["1", "7", "30"], Query(description="24 hours, or 7 or 30 days")]
# Where the admin is, so that a day begins at their midnight.
Zone = Annotated[str, Query(max_length=64)]


# -- now -------------------------------------------------------------------------------------
@router.get("", response_model=HealthOut)
def now(_: Admin, db: Db, settings: AppSettings) -> HealthOut:
    return _now(db, settings)


@router.post("/check", response_model=HealthOut)
def check(_: Admin, db: Db, settings: AppSettings) -> HealthOut:
    """Look at everything now, instead of at the next time."""
    health.check(get_sessionmaker(), settings)
    return _now(db, settings)


def _now(db: Session, settings: Settings) -> HealthOut:
    seen = health.last_check(db)
    found = health.parts(db, settings, seen)
    strips = health.hours(db, found)
    return HealthOut(
        checked_at=seen.at if seen else None,
        parts=[
            HealthPartOut(**HealthPart.model_validate(p).model_dump(), hours=strips[p.id])
            for p in found
        ],
        running=[HealthRunning.model_validate(r) for r in health.running(db)],
        waiting=len(health.waiting(db)),
        places=settings.agent_workers,
        days=[HealthDay.model_validate(d) for d in numbers.last_days(db)],
        again=[HealthAgain.model_validate(a) for a in health.again(db, found)],
    )


@router.get("/parts/{part_id}/chart", response_model=list[HealthPoint])
def part_chart(part_id: str, _: Admin, db: Db) -> list[HealthPoint]:
    return [HealthPoint.model_validate(p) for p in numbers.part_chart(db, part_id)]


@router.post("/try-again", response_model=HealthTriedAgain)
def try_again(body: HealthTryAgain, _: Admin, user: User, db: Db) -> HealthTriedAgain:
    """Try these investigations again, as the button on each of their pages does."""
    count, problems = health.try_again(db, body.investigation_ids, user)
    return HealthTriedAgain(count=count, problems=problems)


# -- when to warn ----------------------------------------------------------------------------
@router.get("/limits", response_model=HealthLimitsOut)
def get_limits(_: Admin, db: Db) -> HealthLimitsOut:
    return HealthLimitsOut(
        limits=HealthLimits.model_validate(health.get_limits(db)),
        choices={name: list(values) for name, values in health.CHOICES.items()},
    )


@router.put("/limits", response_model=HealthLimitsOut)
def put_limits(body: HealthLimits, admin: Admin, db: Db) -> HealthLimitsOut:
    health.save_limits(db, health.Limits(**body.model_dump()), admin)
    db.commit()
    return get_limits(admin, db)


# -- the numbers -----------------------------------------------------------------------------
@router.get("/failures", response_model=HealthFailures)
def failures(
    _: Admin, db: Db, project: OfProject, days: Days = "7", zone: Zone = "UTC"
) -> HealthFailures:
    found = numbers.failures(db, numbers.period(int(days), zone), project)
    return HealthFailures.model_validate(found)


@router.get("/times", response_model=HealthTimes)
def times(
    _: Admin, db: Db, project: OfProject, days: Days = "7", zone: Zone = "UTC"
) -> HealthTimes:
    period = numbers.period(int(days), zone)
    found = numbers.times(db, period, project)
    return HealthTimes(
        done=found.done,
        steps=[HealthStepMean.model_validate(s) for s in found.steps],
        logs=[HealthLogs.model_validate(x) for x in found.logs],
        longest=[HealthLongest.model_validate(x) for x in found.longest],
        numbers=[HealthNumber.model_validate(n) for n in numbers.numbers(db, period, project)],
    )


@router.get("/numbers", response_model=HealthNumbers)
def all_numbers(
    _: Admin,
    db: Db,
    settings: AppSettings,
    project: OfProject,
    days: Days = "7",
    zone: Zone = "UTC",
) -> HealthNumbers:
    period = numbers.period(int(days), zone)
    return HealthNumbers(
        edges=period.edges,
        numbers=[HealthNumber.model_validate(n) for n in numbers.numbers(db, period, project)],
        server=[HealthLevel.model_validate(x) for x in numbers.server(db, settings, period)],
    )


@router.get("/numbers/chart", response_model=HealthChart)
def chart(
    key: str, _: Admin, db: Db, project: OfProject, days: Days = "7", zone: Zone = "UTC"
) -> HealthChart:
    """One line of "All numbers" over the time."""
    period = numbers.period(int(days), zone)
    parts = numbers.chart(db, key, period, project)
    return HealthChart(edges=period.edges, parts=[HealthSpread.model_validate(p) for p in parts])


@router.get("/work/{work_id}", response_model=HealthTimeline)
def timeline(work_id: int, _: Admin, db: Db) -> HealthTimeline:
    return HealthTimeline.model_validate(numbers.timeline(db, work_id))
