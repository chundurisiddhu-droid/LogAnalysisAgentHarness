"""Routes for the code that the agent of an investigation looked at, turn by turn."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from lumina.api.code_questions import Texts, chosen_texts
from lumina.identity import AppSettings, Db
from lumina.schemas import AroundIn, AroundOut, CodeLine, CodeLines, SeenCodeOut
from lumina.services import code_seen

router = APIRouter(
    prefix="/api/v1/investigations/{investigation_id}/code/{turn}", tags=["code of a turn"]
)


@router.get("", response_model=SeenCodeOut)
def seen_code(investigation_id: uuid.UUID, turn: int, db: Db, settings: AppSettings) -> Any:
    return code_seen.view(db, settings, investigation_id, turn)


@router.get("/log-lines", response_model=CodeLines)
def log_lines(
    investigation_id: uuid.UUID,
    turn: int,
    db: Db,
    settings: AppSettings,
    texts: Texts = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CodeLines:
    lines, total = code_seen.log_lines(
        db, settings, investigation_id, turn, chosen_texts(texts), offset, limit
    )
    return CodeLines(lines=[CodeLine.model_validate(x) for x in lines], total=total)


@router.get("/log-lines/download")
def download_lines(
    investigation_id: uuid.UUID, turn: int, db: Db, settings: AppSettings, texts: Texts = None
) -> StreamingResponse:
    name = f"code-lines-{str(investigation_id)[:8]}-turn-{turn}.log"
    return StreamingResponse(
        code_seen.download(db, settings, investigation_id, turn, chosen_texts(texts)),
        # Sent as it is (main.py): it comes line by line, and each would be compressed alone.
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/around", response_model=AroundOut)
def around(
    investigation_id: uuid.UUID, turn: int, body: AroundIn, db: Db, settings: AppSettings
) -> Any:
    """The callers or the calls of one function, to open a box of the drawing further."""
    return code_seen.around(
        db, settings, investigation_id, turn, body.ref, body.follow, body.steps, body.shown
    )
