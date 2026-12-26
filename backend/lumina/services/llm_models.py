"""Models and limits, managed by the LUMINA Admin."""

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lumina import audit
from lumina.errors import Conflict, Invalid, NotFound
from lumina.identity import AdminContext
from lumina.models import LlmModel, Project
from lumina.schemas import LlmModelCreate, LlmModelOut, LlmModelUpdate

DEFAULT_SOFT_LIMIT = 250_000
DEFAULT_HARD_LIMIT = 275_000


def _snapshot(model: LlmModel) -> dict:
    return LlmModelOut.model_validate(model).model_dump(
        mode="json", exclude={"created_at", "updated_at"}
    )


def _check_limits(context_window: int, soft: int, hard: int) -> None:
    if hard > context_window:
        raise Invalid(
            f"The hard limit ({hard:,} tokens) must fit the context window "
            f"({context_window:,} tokens)."
        )
    if soft >= hard:
        raise Invalid(f"The soft limit ({soft:,}) must be below the hard limit ({hard:,}).")


def list_models(db: Session, *, enabled_only: bool = False) -> list[LlmModel]:
    query = select(LlmModel).order_by(LlmModel.name)
    if enabled_only:
        query = query.where(LlmModel.enabled.is_(True))
    return list(db.scalars(query))


def get_model(db: Session, model_id: uuid.UUID) -> LlmModel:
    model = db.get(LlmModel, model_id)
    if model is None:
        raise NotFound("Model not found.")
    return model


def create_model(db: Session, body: LlmModelCreate, admin: AdminContext) -> LlmModel:
    hard = body.hard_limit_tokens or min(DEFAULT_HARD_LIMIT, body.context_window)
    soft = body.soft_limit_tokens or min(DEFAULT_SOFT_LIMIT, hard * 10 // 11)
    _check_limits(body.context_window, soft, hard)
    model = LlmModel(
        name=body.name,
        deployment=body.deployment,
        provider=body.provider,
        context_window=body.context_window,
        soft_limit_tokens=soft,
        hard_limit_tokens=hard,
        enabled=body.enabled,
        notes=body.notes,
        effort=body.effort,
    )
    db.add(model)
    try:
        db.flush()
    except IntegrityError as exc:
        raise Conflict(f"A model named “{body.name}” already exists.") from exc
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action="model.create",
        entity="model",
        entity_id=str(model.id),
        summary=f"Added model {model.name}",
        after=_snapshot(model),
    )
    return model


def update_model(
    db: Session, model_id: uuid.UUID, body: LlmModelUpdate, admin: AdminContext
) -> LlmModel:
    model = get_model(db, model_id)
    before = _snapshot(model)
    changes = body.model_dump(exclude_unset=True)
    for field, value in changes.items():
        if value is not None:
            setattr(model, field, value)
    _check_limits(model.context_window, model.soft_limit_tokens, model.hard_limit_tokens)
    if changes.get("enabled") is False:
        users = list(
            db.scalars(
                select(Project.name).where(
                    Project.default_model_id == model.id, Project.deleted_at.is_(None)
                )
            )
        )
        if users:
            raise Conflict(
                f"{model.name} is the default model of {', '.join(sorted(users))}. "
                "Pick another default for those projects first."
            )
    try:
        db.flush()
    except IntegrityError as exc:
        raise Conflict(f"A model named “{model.name}” already exists.") from exc
    after = _snapshot(model)
    if after != before:
        audit.record(
            db,
            actor=admin.actor,
            actor_role=admin.role,
            action="model.update",
            entity="model",
            entity_id=str(model.id),
            summary=f"Changed model {model.name}",
            before=before,
            after=after,
        )
    return model
