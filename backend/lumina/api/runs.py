"""Routes for more runs of an investigation: start one, choose which one stands for it, and compare
their reports. What a run gets, and what it doesn't: services/runs.py."""

import uuid

from fastapi import APIRouter

from lumina.api.intake import investigation_out
from lumina.api.public import graph_briefs
from lumina.identity import AppSettings, Db, User
from lumina.schemas import (
    CompareChoiceOut,
    CompareCountOut,
    CompareOut,
    CompareSectionOut,
    CompareSideOut,
    InvestigationOut,
    RunIn,
    RunPlanOut,
    SaidOut,
)
from lumina.services import comparison, investigations, runs

router = APIRouter(prefix="/api/v1/investigations", tags=["runs"])


@router.get("/{investigation_id}/runs/plan", response_model=RunPlanOut)
def plan_run(investigation_id: uuid.UUID, db: Db) -> RunPlanOut:
    """The number of the next run, and what people wrote that it would get. Changes nothing."""
    plan = runs.plan(db, investigations.get_investigation(db, investigation_id))
    return RunPlanOut(
        number=plan.number,
        said=[SaidOut.model_validate(s) for s in plan.said],
        graphs=graph_briefs(db, plan.graphs),
    )


@router.post("/{investigation_id}/runs", response_model=InvestigationOut, status_code=201)
def start_run(
    investigation_id: uuid.UUID, body: RunIn, user: User, db: Db, settings: AppSettings
) -> InvestigationOut:
    """Investigate the same problem again, from the start."""
    source = investigations.get_investigation(db, investigation_id)
    inv = runs.start(
        db,
        settings,
        source,
        user,
        body.model_id,
        body.with_chat,
        body.agent,
        body.graph_version_id,
    )
    return investigation_out(db, settings, inv)


@router.post("/{investigation_id}/runs/use", response_model=InvestigationOut)
def use_run(
    investigation_id: uuid.UUID, user: User, db: Db, settings: AppSettings
) -> InvestigationOut:
    """The lists and the dashboard show this run from now on."""
    inv = investigations.get_investigation(db, investigation_id)
    runs.use(db, inv, user)
    return investigation_out(db, settings, inv)


def _side(s: comparison.Side) -> CompareSideOut:
    return CompareSideOut(
        id=s.run.id,
        run=s.run.run_number,
        version=s.report.version,
        model_name=s.report.model_name,
        agent=s.report.agent,
        label=s.report.root_cause_label,
        created_at=s.report.created_at,
        requested_by=s.report.requested_by,
        seconds=s.seconds,
        cost=s.usage.cost,
        cost_missing=s.usage.cost_missing,
        stands=s.run.run_stands,
        files_deleted=s.run.files_deleted_at is not None,
    )


@router.get("/{investigation_id}/compare", response_model=CompareOut)
def compare(
    investigation_id: uuid.UUID, db: Db, left: str | None = None, right: str | None = None
) -> CompareOut:
    """Two reports side by side. ``left`` and ``right`` name them by run and version: ``2.1``."""
    inv = investigations.get_investigation(db, investigation_id)
    c = comparison.compare_runs(db, inv, left, right)
    return CompareOut(
        choices=[
            CompareChoiceOut(
                run=x.run.run_number, version=x.version, model_name=x.model_name, label=x.label
            )
            for x in c.choices
        ],
        left=_side(c.left),
        right=_side(c.right),
        same=c.same,
        differs=c.differs,
        sections=[CompareSectionOut.model_validate(s) for s in c.result.sections],
        findings=CompareCountOut.model_validate(c.result.findings),
        lines=CompareCountOut.model_validate(c.result.lines),
        causes=CompareCountOut.model_validate(c.result.causes) if c.result.causes else None,
    )
