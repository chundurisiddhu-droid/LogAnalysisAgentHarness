"""Request and response bodies of the REST API."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from lumina.models import AgentType, TrackerType

PROJECT_KEY_PATTERN = r"^[A-Z][A-Z0-9]{1,15}$"


def _strip(value: Any) -> Any:
    return " ".join(value.split()) if isinstance(value, str) else value


class Orm(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Models and limits ---------------------------------------------------------------


class ModelRef(Orm):
    id: uuid.UUID
    name: str


class LlmModelOut(Orm):
    id: uuid.UUID
    name: str
    deployment: str
    context_window: int
    soft_limit_tokens: int
    hard_limit_tokens: int
    enabled: bool
    notes: str
    created_at: datetime
    updated_at: datetime


class LlmModelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    deployment: str = Field(min_length=1, max_length=200)
    context_window: int = Field(ge=8_000, le=10_000_000)
    soft_limit_tokens: int | None = Field(default=None, ge=4_000)
    hard_limit_tokens: int | None = Field(default=None, ge=4_000)
    enabled: bool = True
    notes: str = Field(default="", max_length=2_000)

    _strip_name = field_validator("name", "deployment", mode="before")(_strip)


class LlmModelUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    deployment: str | None = Field(default=None, min_length=1, max_length=200)
    context_window: int | None = Field(default=None, ge=8_000, le=10_000_000)
    soft_limit_tokens: int | None = Field(default=None, ge=4_000)
    hard_limit_tokens: int | None = Field(default=None, ge=4_000)
    enabled: bool | None = None
    notes: str | None = Field(default=None, max_length=2_000)

    _strip_name = field_validator("name", "deployment", mode="before")(_strip)


# --- Projects -------------------------------------------------------------------------


class ProjectOut(Orm):
    """What every user sees of a project."""

    id: uuid.UUID
    key: str
    name: str
    description: str
    tracker_type: TrackerType
    default_agent: AgentType
    default_model: ModelRef | None
    status: str
    locked_reason: str


class ProjectAdminOut(ProjectOut):
    deleted_at: datetime | None
    keep_reports: bool | None
    created_by: str
    created_at: datetime
    updated_at: datetime


class ProjectCreate(BaseModel):
    key: str = Field(pattern=PROJECT_KEY_PATTERN)
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=4_000)
    tracker_type: TrackerType
    default_agent: AgentType = AgentType.rca
    default_model_id: uuid.UUID | None = None

    @field_validator("key", mode="before")
    @classmethod
    def _upper_key(cls, value: Any) -> Any:
        return value.strip().upper() if isinstance(value, str) else value

    _strip_name = field_validator("name", mode="before")(_strip)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=4_000)
    tracker_type: TrackerType | None = None
    default_agent: AgentType | None = None
    default_model_id: uuid.UUID | None = None
    # Set to true to remove the default model (default_model_id null means "no change").
    clear_default_model: bool = False

    _strip_name = field_validator("name", mode="before")(_strip)


class ProjectLock(BaseModel):
    reason: str = Field(default="", max_length=500)


# --- Admin ----------------------------------------------------------------------------


class AdminStatus(BaseModel):
    password_set: bool


class AdminSignIn(BaseModel):
    password: str = Field(min_length=1, max_length=500)


class AdminSessionOut(BaseModel):
    token: str | None = None
    role: str
    actor: str
    expires_at: datetime


class AdminPasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=500)
    new_password: str = Field(min_length=1, max_length=500)


class AuditEventOut(Orm):
    id: int
    at: datetime
    actor: str
    actor_role: str
    action: str
    entity: str
    entity_id: str
    summary: str
    before: dict[str, Any] | None
    after: dict[str, Any] | None


class AuditPage(BaseModel):
    events: list[AuditEventOut]
    next_before_id: int | None


# --- Misc -----------------------------------------------------------------------------


class Health(BaseModel):
    status: str
    database: str
    version: str


class Me(BaseModel):
    name: str | None
