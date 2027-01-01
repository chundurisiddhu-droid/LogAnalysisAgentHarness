"""Models and limits, managed by the LUMINA Admin. Each model belongs to an endpoint, where it is
called (``services/llm_endpoints.py``)."""

import uuid

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lumina import audit
from lumina.errors import Conflict, Invalid, NotFound
from lumina.harness import decision
from lumina.identity import AdminContext
from lumina.models import LlmEndpoint, LlmModel, ModelProvider, Project
from lumina.schemas import LlmModelCreate, LlmModelOut, LlmModelUpdate
from lumina.services import llm_endpoints

DEFAULT_SOFT_LIMIT = 250_000
DEFAULT_HARD_LIMIT = 275_000


def _snapshot(db: Session, model: LlmModel) -> dict:
    """For the audit log, with the name of the endpoint instead of its id."""
    values = LlmModelOut.model_validate(model).model_dump(
        mode="json", exclude={"created_at", "updated_at", "endpoint_id"}
    )
    endpoint = db.get(LlmEndpoint, model.endpoint_id) if model.endpoint_id else None
    return {**values, "endpoint": endpoint.name if endpoint else None}


def _place(db: Session, model: LlmModel, endpoint_id: uuid.UUID | None) -> None:
    """Where the model is called. A demo model is called nowhere."""
    if model.provider == ModelProvider.demo:
        model.endpoint_id = None
        return
    endpoint = llm_endpoints.choose(db, endpoint_id)
    if model.effort == "none" and endpoint.api_style == "anthropic":
        raise Invalid("Claude models have no effort level “none”. Take “low” or the model's own.")
    model.endpoint_id = endpoint.id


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
    _place(db, model, body.endpoint_id)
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
        after=_snapshot(db, model),
    )
    return model


def update_model(
    db: Session, model_id: uuid.UUID, body: LlmModelUpdate, admin: AdminContext
) -> LlmModel:
    model = get_model(db, model_id)
    before, was_called_at, basis = _snapshot(db, model), model.endpoint_id, decision.basis(model)
    changes = body.model_dump(exclude_unset=True)
    endpoint_id = changes.pop("endpoint_id", None) or model.endpoint_id
    for field, value in changes.items():
        if value is not None:
            setattr(model, field, value)
    if body.model_fields_set & {"provider", "endpoint_id", "effort"}:
        _place(db, model, endpoint_id)
    if model.endpoint_id != was_called_at:
        # The same deployment of another endpoint may be another model: as the decision model it has
        # to be measured again before it may hide anything.
        db.execute(
            update(Project).where(Project.decision_basis == basis).values(decision_basis=None)
        )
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
    after = _snapshot(db, model)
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
