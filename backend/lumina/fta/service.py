"""Fault trees outside a turn: the fault tree for the page, Add FTA, the team-format download."""

import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from lumina.errors import Conflict, Invalid
from lumina.fta import export
from lumina.fta import tree as ft
from lumina.harness import trace, turns
from lumina.models import AgentType, Investigation, Report, Turn
from lumina.services import added_files
from lumina.services.people import Caller

ADD_FTA_MESSAGE = (
    "Add a fault tree (FTA) to this investigation. Build it from what you found so far with "
    "the RCA + FTA method, check it, and update the report to the RCA + FTA template."
)


def tree_for_page(root: Path, cause: str | None = None) -> dict[str, Any]:
    """The live fault tree and what LUMINA computes from it. The suspect path leads to `cause`,
    the event the last report names, if there is one."""
    with ft.lock_for(root):
        tree = ft.load(root)
    if tree.top is None and not tree.events:
        return {"tree": None, "analysis": None}
    analysis = ft.analyse(tree, cause)
    return {"tree": tree.dump(), "analysis": analysis.dump()}


def add_fta(
    db: Session,
    inv: Investigation,
    by: Caller,
    model_id: uuid.UUID | None = None,
    channel: str = "ui",
) -> Turn:
    """RCA becomes RCA + FTA (one way); the next turn builds the tree."""
    if inv.test_run:
        raise Invalid("A test run keeps the agent it was started with.")
    if inv.agent == AgentType.rca_fta:
        raise Conflict("This investigation is already RCA + FTA.")
    if inv.agent == AgentType.flow:
        raise Conflict("This investigation has a fault tree already.")
    if inv.agent == AgentType.fta:
        raise Conflict(
            "This investigation has a fault tree already. To look for the root cause in logs, "
            "start a new RCA + FTA investigation with them."
        )
    busy = db.scalar(
        select(Turn.id)
        .where(Turn.investigation_id == inv.id, Turn.status.in_(list(turns.ACTIVE)))
        .limit(1)
    )
    if busy is not None:
        raise Conflict(
            "The agent is working or waiting for an answer. Add FTA once it has replied."
        )
    inv.agent = AgentType.rca_fta
    trace.add(db, inv.id, None, "agent_changed", {"from": "rca", "to": "rca_fta", "by": by.name})
    return turns.post_message(db, inv, by, ADD_FTA_MESSAGE, model_id, channel)


def team_format(db: Session, inv: Investigation, report: Report) -> dict[str, Any]:
    ft_content = (report.content or {}).get("fault_tree")
    if not ft_content:
        raise Invalid(f"Report v{report.version} has no fault tree.")
    tree = ft_content.get("tree") or {}
    ea = report.content.get("expected_actual") or {}
    problem = (
        f"Expected: {ea.get('expected', '')} Actual: {ea.get('actual', '')}".strip()
        if ea
        else report.summary
    )
    return export.to_team_format(
        ft_content,
        report.excerpts or {},
        analysis_id=export.analysis_id(inv.ticket_key or inv.project.key, inv.id, report.version),
        generated_at=report.created_at,
        problem=problem,
        repo_ref=report.graph_label or "",
        graph_id=str(report.graph_version_id or ""),
        reviews=tree.get("reviews") or {},
        logs=added_files.has_logs(db, inv.id, report.turn_number),
    )
