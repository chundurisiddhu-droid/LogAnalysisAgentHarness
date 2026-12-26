"""Ask the code: questions in plain English about a project's code graph."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query, status
from fastapi.responses import StreamingResponse

from lumina.identity import AppSettings, Db, OptionalAdmin, User
from lumina.models import CodeQuestion
from lumina.schemas import (
    AroundIn,
    AroundOut,
    CodeLine,
    CodeLines,
    CodeQuestionIn,
    CodeQuestionItem,
    CodeQuestionList,
    CodeQuestionOut,
    CodeQuestionProject,
    LogSearchIn,
)
from lumina.services import code_questions, people, projects

router = APIRouter(prefix="/api/v1", tags=["ask the code"])


def _out(db: Db, q: CodeQuestion) -> CodeQuestionOut:
    inv = q.investigation
    answer: dict[str, Any] | None = q.answer
    return CodeQuestionOut(
        id=q.id,
        project=CodeQuestionProject(key=q.project.key, name=q.project.name),
        question=q.question,
        status=q.status,
        progress=q.progress,
        error=q.error,
        asked_by=q.asked_by,
        asked_via=q.asked_via,
        mine=code_questions.asked(q, people.caller_of(db)),
        graph=q.graph_label,
        model=q.model_name,
        answer=answer,
        logs={k: v for k, v in q.logs.items() if k != "run"} if q.logs else None,
        investigation_id=inv.id if inv else None,
        investigation_title=inv.title if inv else None,
        investigation_ticket=inv.ticket_key if inv else None,
        files_deleted=inv is not None and inv.files_deleted_at is not None,
        model_calls=q.model_calls,
        input_tokens=q.input_tokens,
        output_tokens=q.output_tokens,
        cost=float(q.cost or 0),
        cost_missing=q.cost_missing,
        created_at=q.created_at,
        finished_at=q.finished_at,
    )


@router.post(
    "/projects/{key}/questions", response_model=CodeQuestionOut, status_code=status.HTTP_201_CREATED
)
def ask(key: str, body: CodeQuestionIn, user: User, db: Db, settings: AppSettings) -> Any:
    project = projects.get_live_project_by_key(db, key)
    q = code_questions.ask(db, settings, project, user, body.question, body.investigation_id)
    return _out(db, q)


@router.get("/projects/{key}/questions", response_model=CodeQuestionList)
def questions(
    key: str,
    db: Db,
    q: str = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CodeQuestionList:
    project = projects.get_live_project_by_key(db, key)
    rows, total = code_questions.listed(db, project, q, limit, offset)
    return CodeQuestionList(items=[CodeQuestionItem(**r) for r in rows], total=total)


@router.get("/code-questions/{question_id}", response_model=CodeQuestionOut)
def question(question_id: uuid.UUID, db: Db) -> CodeQuestionOut:
    return _out(db, code_questions.get(db, question_id))


@router.delete("/code-questions/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete(
    question_id: uuid.UUID, user: User, admin: OptionalAdmin, db: Db, settings: AppSettings
) -> None:
    q = code_questions.get(db, question_id)
    code_questions.delete(db, settings, q, user, is_admin=admin is not None)


@router.post("/code-questions/{question_id}/logs", response_model=CodeQuestionOut)
def search_logs(
    question_id: uuid.UUID, body: LogSearchIn, _: User, db: Db, settings: AppSettings
) -> CodeQuestionOut:
    q = code_questions.get(db, question_id)
    return _out(db, code_questions.search_logs(db, settings, q, body.investigation_id))


def chosen_texts(texts: str | None) -> list[int] | None:
    """The chosen log statements, as "0,3,7"; without the parameter all of them."""
    if texts is None:
        return None
    return [int(t) for t in texts.split(",") if t.strip().isdigit()][:5000]


Texts = Annotated[str | None, Query(max_length=30_000)]


@router.get("/code-questions/{question_id}/log-lines", response_model=CodeLines)
def log_lines(
    question_id: uuid.UUID,
    db: Db,
    settings: AppSettings,
    texts: Texts = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CodeLines:
    q = code_questions.get(db, question_id)
    lines, total = code_questions.log_lines(settings, q, chosen_texts(texts), offset, limit)
    return CodeLines(lines=[CodeLine.model_validate(x) for x in lines], total=total)


@router.get("/code-questions/{question_id}/log-lines/download")
def download_lines(
    question_id: uuid.UUID, db: Db, settings: AppSettings, texts: Texts = None
) -> StreamingResponse:
    q = code_questions.get(db, question_id)
    name = f"code-lines-{q.project.key.lower()}-{str(q.id)[:8]}.log"
    return StreamingResponse(
        code_questions.download(settings, q, chosen_texts(texts)),
        # Sent as it is (main.py): it comes line by line, and each would be compressed alone.
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/code-questions/{question_id}/around", response_model=AroundOut)
def around(question_id: uuid.UUID, body: AroundIn, db: Db, settings: AppSettings) -> Any:
    """The callers or the calls of one function, to open a box of the drawing further."""
    q = code_questions.get(db, question_id)
    return code_questions.around(db, settings, q, body.ref, body.follow, body.steps, body.shown)
