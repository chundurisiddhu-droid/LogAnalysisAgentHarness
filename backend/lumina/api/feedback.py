"""Was the root cause right? The question before a new investigation, the answers, and the results
for LUMINA Admins and for the Project Admins of a project (services/feedback.py).

``{scope}`` is ``all`` or a project key.
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, status

from lumina.identity import AdminContext, Db, OptionalSignIn, User, not_allowed
from lumina.models import AdminRole, FeedbackAnswer, Project
from lumina.reports import service as reports
from lumina.reports import template
from lumina.schemas import (
    FeedbackAccess,
    FeedbackAnswerIn,
    FeedbackAnswerOut,
    FeedbackDetail,
    FeedbackItem,
    FeedbackPage,
    FeedbackQuestionOut,
    FeedbackReplyIn,
    FeedbackResults,
    FeedbackSaid,
    VerdictText,
)
from lumina.services import feedback, investigations, logins, projects

router = APIRouter(prefix="/api/v1", tags=["feedback"])

ALL = "all"
Days = Annotated[int | None, Query(ge=1, le=3650)]


# -- for everyone ----------------------------------------------------------------------------------


@router.get("/feedback/question", response_model=FeedbackQuestionOut | None)
def question(user: User, db: Db) -> FeedbackQuestionOut | None:
    """What to ask this person before they start a new investigation; null: nothing."""
    found = feedback.question(db, user)
    if found is None:
        return None
    inv, report = found
    return FeedbackQuestionOut(
        investigation_id=inv.id,
        ticket_key=inv.ticket_key,
        title=inv.title,
        started_at=inv.created_at,
        version=report.version,
        agent=report.agent,
        label=report.root_cause_label,
        cause=template.by_template_id(report.template_id).cause_title,
        root_cause=report.root_cause,
    )


@router.post(
    "/investigations/{investigation_id}/feedback/question",
    status_code=status.HTTP_204_NO_CONTENT,
)
def reply(investigation_id: uuid.UUID, body: FeedbackReplyIn, user: User, db: Db) -> None:
    """The question was shown, or put off."""
    inv = investigations.get_investigation(db, investigation_id)
    if body.reply == "shown":
        feedback.asked(db, inv, user)
    else:
        feedback.put_off(db, inv, user, body.reply)


def _own(answer: FeedbackAnswer) -> FeedbackAnswerOut:
    return FeedbackAnswerOut(
        version=answer.report.version,
        verdict=answer.verdict,
        comment=answer.comment,
        answered_at=answer.answered_at,
    )


@router.get("/investigations/{investigation_id}/feedback", response_model=list[FeedbackAnswerOut])
def own_answers(investigation_id: uuid.UUID, user: User, db: Db) -> list[FeedbackAnswerOut]:
    """What this person answered, for each report version. Nobody sees here what others did."""
    inv = investigations.get_investigation(db, investigation_id)
    return [_own(a) for a in feedback.own(db, inv, user)]


@router.put("/investigations/{investigation_id}/feedback", response_model=FeedbackAnswerOut)
def answer(
    investigation_id: uuid.UUID, body: FeedbackAnswerIn, user: User, db: Db
) -> FeedbackAnswerOut:
    inv = investigations.get_investigation(db, investigation_id)
    report = reports.get_report(db, inv, body.version)
    saved = feedback.answer(db, inv, report, user, body.verdict, body.comment, body.place)
    return _own(saved)


# -- for admins ------------------------------------------------------------------------------------


def _target(db: Db, scope: str) -> Project | None:
    return None if scope == ALL else projects.get_live_project_by_key(db, scope)


def _allowed(ctx: AdminContext | None, project: Project | None) -> bool:
    if ctx is None:
        return False
    if ctx.role == AdminRole.lumina_admin:
        return True
    return (
        project is not None
        and ctx.role == AdminRole.project_admin
        and ctx.project_id == str(project.id)
    )


def _require(db: Db, ctx: AdminContext | None, project: Project | None) -> None:
    if _allowed(ctx, project):
        return
    who = "the Project Admins of this project and " if project else ""
    if ctx is None:
        raise not_allowed(db, f"This is for {who}LUMINA Admins. Sign in first.")
    raise HTTPException(status.HTTP_403_FORBIDDEN, f"This is for {who}LUMINA Admins.")


@router.get("/feedback/results/{scope}", response_model=FeedbackPage)
def results(scope: str, db: Db, ctx: OptionalSignIn, days: Days = None) -> FeedbackPage:
    """The numbers; for a project without the role, how to sign in."""
    project = _target(db, scope)
    if project is None:
        _require(db, ctx, None)
    page = FeedbackPage(
        project_key=project.key if project else None,
        project_name=project.name if project else None,
    )
    if ctx is None or not _allowed(ctx, project):
        page.signed_in_as = ctx.actor if ctx else None
        page.shared_ids = logins.shared_ids(db, project.id, (AdminRole.project_admin,))
        return page
    page.access = FeedbackAccess(role=ctx.role, actor=ctx.actor, by_password=ctx.by_password)
    found = feedback.results(db, feedback.Filters(project.id if project else None, days))
    page.results = FeedbackResults.model_validate(found)
    return page


def _item(found: feedback.Item) -> FeedbackItem:
    inv, report, last = found.investigation, found.report, found.answer
    return FeedbackItem(
        investigation_id=inv.id,
        ticket_key=inv.ticket_key,
        title=inv.title,
        project_key=inv.project.key,
        project_name=inv.project.name,
        agent=report.agent,
        model_name=report.model_name,
        version=report.version,
        reported_at=report.created_at,
        label=report.root_cause_label,
        root_cause=report.root_cause,
        verdict=last.verdict,
        comment=last.comment,
        answered_by=last.answered_by,
        answered_at=last.answered_at,
    )


@router.get("/feedback/results/{scope}/answers", response_model=list[FeedbackItem])
def answers(
    scope: str,
    db: Db,
    ctx: OptionalSignIn,
    verdict: Annotated[list[VerdictText], Query(min_length=1)],
    days: Days = None,
    by: Literal["project", "model", "label", "agent"] | None = None,
    value: str = "",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[FeedbackItem]:
    """The investigations with these answers, the newest answer first."""
    project = _target(db, scope)
    _require(db, ctx, project)
    filters = feedback.Filters(project.id if project else None, days)
    found = feedback.answered(db, filters, verdict, by, value, limit, offset)
    return [_item(f) for f in found]


@router.get("/feedback/results/{scope}/answers/{investigation_id}", response_model=FeedbackDetail)
def one_answer(
    scope: str, investigation_id: uuid.UUID, db: Db, ctx: OptionalSignIn
) -> FeedbackDetail:
    """One of them, with everything people answered and what the report was made with."""
    project = _target(db, scope)
    _require(db, ctx, project)
    found = feedback.one(db, project.id if project else None, investigation_id)
    return FeedbackDetail(
        **_item(found).model_dump(),
        answers=[
            FeedbackSaid(
                verdict=a.verdict,
                comment=a.comment,
                answered_by=a.answered_by,
                answered_at=a.answered_at,
                version=a.report.version,
            )
            for a in feedback.answers_of(db, investigation_id)
        ],
        setup=feedback.setup_versions(db, found.report),
        graph_label=found.report.graph_label,
    )
