"""The decision model in LUMINA Admin: its numbers per project, and turning hiding on.

Hiding (``on``) is meant for a project where the model proved itself while only watching:
no wrong answer, and enough "nothing relevant" answers in finished investigations. The
LUMINA Admin can turn it on earlier, but has to say why.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lumina import audit
from lumina.errors import Conflict, Invalid
from lumina.harness import config as hconfig
from lumina.harness import decision
from lumina.identity import AdminContext
from lumina.models import Investigation, LlmModel, ModelCall, OutputCheck, Project
from lumina.services import projects

# Measured "nothing relevant" answers a project needs, all of them right.
NEEDED = 300


@dataclass
class ProjectStats:
    """A project's numbers with the current model and instructions."""

    project: Project
    mode: str  # what it does now: off | watch | on
    checked: int = 0
    nothing: int = 0
    unsure: int = 0
    failed: int = 0
    measured: int = 0  # "nothing" answers in investigations that have a report
    wrong: int = 0
    hidden: int = 0
    opened: int = 0
    saved_tokens: int = 0
    cost: float = 0.0
    cost_missing: bool = False

    @property
    def paused(self) -> bool:
        """Set to on, but for another model or older instructions."""
        return self.project.decision_mode == "on" and self.mode == "watch"

    @property
    def blocker(self) -> str:
        """Why hiding shouldn't be turned on yet; empty when it may."""
        if self.wrong:
            return (
                f"{self.wrong} result{'s' if self.wrong != 1 else ''} it would have hidden "
                "turned out to be evidence."
            )
        if self.measured < NEEDED:
            return f"{self.measured} of {NEEDED} “nothing relevant” answers measured so far."
        return ""


def stats(db: Session, project_id: uuid.UUID | None = None) -> list[ProjectStats]:
    """One entry per project that isn't deleted. Test runs of an agent setup don't count."""
    cfg = hconfig.get_decision(db)
    model = decision.model_of(db, cfg)
    query = select(Project).where(Project.deleted_at.is_(None)).order_by(Project.name)
    if project_id is not None:
        query = query.where(Project.id == project_id)
    out = {
        p.id: ProjectStats(project=p, mode=decision.project_mode(cfg, p, model))
        for p in db.scalars(query)
    }
    if model is None:
        return list(out.values())
    nothing = OutputCheck.answer == decision.NOTHING
    rows = db.execute(
        select(
            Investigation.project_id,
            func.count(),
            func.count().filter(nothing),
            func.count().filter(OutputCheck.answer == decision.UNSURE),
            func.count().filter(OutputCheck.answer == decision.FAILED),
            func.count().filter(nothing, OutputCheck.measured_at.is_not(None)),
            func.count().filter(OutputCheck.wrong),
            func.count().filter(OutputCheck.hidden),
            func.count().filter(OutputCheck.hidden, OutputCheck.opened_at.is_not(None)),
            func.coalesce(func.sum(OutputCheck.saved_tokens), 0),
        )
        .join(Investigation, Investigation.id == OutputCheck.investigation_id)
        .where(OutputCheck.basis == decision.basis(model), Investigation.test_run.is_(False))
        .group_by(Investigation.project_id)
    )
    for pid, checked, none, unsure, failed, measured, wrong, hidden, opened, saved in rows:
        if (s := out.get(pid)) is not None:
            s.checked, s.nothing, s.unsure, s.failed = checked, none, unsure, failed
            s.measured, s.wrong, s.hidden, s.opened = measured, wrong, hidden, opened
            s.saved_tokens = int(saved)
    costs = db.execute(
        select(
            Investigation.project_id,
            func.coalesce(func.sum(ModelCall.cost), 0),
            func.count().filter(ModelCall.cost.is_(None)),
        )
        .join(Investigation, Investigation.id == ModelCall.investigation_id)
        .where(
            ModelCall.agent_name == decision.AGENT,
            ModelCall.model_name == model.name,
            Investigation.test_run.is_(False),
        )
        .group_by(Investigation.project_id)
    )
    for pid, cost, missing in costs:
        if (s := out.get(pid)) is not None:
            s.cost, s.cost_missing = float(cost), missing > 0
    return list(out.values())


def set_mode(
    db: Session, project_id: uuid.UUID, mode: str | None, reason: str, admin: AdminContext
) -> ProjectStats:
    """Set a project's mode; None follows LUMINA's default again."""
    project = projects.get_project(db, project_id)
    if project.deleted_at is not None:
        raise Conflict(f"{project.name} was deleted and can't be changed.")
    if mode is not None and mode not in hconfig.DECISION_MODES:
        raise Invalid("The mode is off, watch or on.")
    before = {"mode": project.decision_mode}
    model: LlmModel | None = decision.model_of(db, hconfig.get_decision(db))
    blocker = ""
    if mode == "on":
        if model is None:
            raise Conflict("Pick the decision model first.")
        blocker = stats(db, project.id)[0].blocker
        if blocker and not reason.strip():
            raise Conflict(f"{blocker} Give a reason to turn hiding on anyway.")
    project.decision_mode = mode
    project.decision_basis = decision.basis(model) if mode == "on" and model else None
    db.flush()
    names = {None: "LUMINA's default", "off": "off", "watch": "watch", "on": "on (hides results)"}
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action="decision_model.project",
        entity="project",
        entity_id=str(project.id),
        summary=f"Decision model for {project.name}: {names[mode]}"
        + (f". Reason: {reason.strip()}" if reason.strip() else ""),
        before=before,
        after={"mode": mode, "open_points": blocker, "model": model.name if model else None},
    )
    return stats(db, project.id)[0]


def checks(
    db: Session,
    *,
    project_id: uuid.UUID | None = None,
    show: str = "nothing",
    before_id: int | None = None,
    limit: int = 50,
) -> tuple[list[tuple[OutputCheck, Investigation, str]], bool]:
    """Checked results, newest first, with their investigation and project key; and whether
    there are more. ``show``: wrong, nothing, unsure, failed or all."""
    query = (
        select(OutputCheck, Investigation, Project.key)
        .join(Investigation, Investigation.id == OutputCheck.investigation_id)
        .join(Project, Project.id == Investigation.project_id)
        .order_by(OutputCheck.id.desc())
        .limit(limit + 1)
    )
    if project_id is not None:
        query = query.where(Investigation.project_id == project_id)
    if show == "wrong":
        query = query.where(OutputCheck.wrong)
    elif show in decision.ANSWERS:
        query = query.where(OutputCheck.answer == show)
    elif show != "all":
        raise Invalid("Show wrong, nothing, unsure, failed or all.")
    if before_id is not None:
        query = query.where(OutputCheck.id < before_id)
    rows = [(c, i, k) for c, i, k in db.execute(query)]
    return rows[:limit], len(rows) > limit
