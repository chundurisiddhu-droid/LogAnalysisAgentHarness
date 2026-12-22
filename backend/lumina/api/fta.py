"""Routes for RCA + FTA (phase 7): the live fault tree, Add FTA, and a report's fault tree
in the team's format."""

import json
import uuid

from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel

from lumina.fta import service as fta
from lumina.identity import AppSettings, Db, UserName
from lumina.reports import service as reports
from lumina.schemas import RetryIn, TurnOut
from lumina.services import investigations

router = APIRouter(prefix="/api/v1/investigations", tags=["fault tree"])


class FaultTreeOut(BaseModel):
    agent: str
    tree: dict | None
    analysis: dict | None


@router.get("/{investigation_id}/fault-tree", response_model=FaultTreeOut)
def fault_tree(investigation_id: uuid.UUID, db: Db, settings: AppSettings) -> FaultTreeOut:
    """The fault tree as it is now (it changes while the agent works)."""
    inv = investigations.get_investigation(db, investigation_id)
    made = reports.list_reports(db, inv)
    cause = (made[-1].content.get("root_cause") or {}).get("event") if made else None
    data = fta.tree_for_page(investigations.workspace(settings, inv.id), cause)
    return FaultTreeOut(agent=inv.agent, **data)


@router.post("/{investigation_id}/add-fta", response_model=TurnOut, status_code=201)
def add_fta(investigation_id: uuid.UUID, body: RetryIn, user: UserName, db: Db) -> TurnOut:
    """Make an RCA investigation RCA + FTA (one way) and start the turn that builds the tree."""
    inv = investigations.get_investigation(db, investigation_id)
    return TurnOut.model_validate(fta.add_fta(db, inv, user, body.model_id))


@router.get("/{investigation_id}/reports/{version}/fault-tree.json")
def fault_tree_json(investigation_id: uuid.UUID, version: int, user: UserName, db: Db) -> Response:
    """Download the report's fault tree in the team's fault-tree format (1.0.0)."""
    inv = investigations.get_investigation(db, investigation_id)
    report = reports.get_report(db, inv, version)
    data = fta.team_format(inv, report)
    reports.record_view(db, report, user, "download")
    name = f"lumina-{inv.ticket_key or inv.project.key}-v{report.version}-fault-tree.json"
    return Response(
        json.dumps(data, indent=2, ensure_ascii=False),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
        },
    )
