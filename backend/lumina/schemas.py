"""Request and response bodies of the REST API."""

import uuid
from datetime import datetime
from typing import Any, Literal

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


# --- Tracker connection and file rules (LUMINA Admin) ----------------------------------


class TrackerConnectionIn(BaseModel):
    mode: Literal["live", "demo"] = "live"
    base_url: str = Field(default="", max_length=500)
    auth_type: str = Field(default="basic", max_length=16)
    username: str = Field(default="", max_length=200)
    # Write-only. Leave out to keep the stored secret; clear_secret removes it.
    secret: str | None = Field(default=None, max_length=4_000)
    clear_secret: bool = False
    api_version: str = Field(default="", max_length=16)
    ticket_prefixes: list[str] = Field(default_factory=list, max_length=50)
    verify_tls: bool = True
    ca_bundle: str = Field(default="", max_length=1_000)
    timeout_seconds: int = Field(default=60, ge=5, le=600)
    extra: dict[str, Any] = Field(default_factory=dict)

    _strip_url = field_validator("base_url", "username", "api_version", "ca_bundle", mode="before")(
        _strip
    )

    @field_validator("ticket_prefixes", mode="before")
    @classmethod
    def _prefixes(cls, value: Any) -> Any:
        if isinstance(value, list):
            return [str(v).strip().upper() for v in value if str(v).strip()]
        return value


class TrackerConnectionOut(BaseModel):
    configured: bool
    tracker_type: TrackerType
    auth_types: list[str]
    mode: str = "live"
    base_url: str = ""
    auth_type: str = "basic"
    username: str = ""
    has_secret: bool = False
    api_version: str = ""
    ticket_prefixes: list[str] = []
    verify_tls: bool = True
    ca_bundle: str = ""
    timeout_seconds: int = 60
    extra: dict[str, Any] = {}
    updated_by: str = ""
    updated_at: datetime | None = None


class TrackerTestOut(BaseModel):
    ok: bool
    message: str


class FileRulesIn(BaseModel):
    include: list[str] = Field(default_factory=list, max_length=500)
    exclude: list[str] = Field(default_factory=list, max_length=500)
    log_patterns: list[str] = Field(default_factory=list, max_length=100)
    peek: bool = True


class FileRulesOut(FileRulesIn):
    is_default: bool
    defaults: FileRulesIn


# --- Tickets, uploads, investigations ------------------------------------------------------


class TicketFetch(BaseModel):
    ref: str = Field(min_length=1, max_length=500)
    refresh: bool = False


class CommentOut(BaseModel):
    id: str
    author: str
    created: datetime | None
    body: str


class AttachmentOut(BaseModel):
    id: uuid.UUID
    filename: str
    size: int | None
    mime_type: str
    author: str
    created: datetime | None
    present: bool
    # Before download, a guess from the name: Log, Archive, Text file, Not matched, ...
    tag: str
    tag_why: str
    suggested: bool
    locked: bool
    download_status: str
    bytes_done: int
    download_error: str
    inventory_status: str | None
    inventory_error: str
    kind: str | None
    entry_count: int
    unpacked_size: int


class InvestigationBrief(BaseModel):
    id: uuid.UUID
    project_key: str
    project_name: str
    ticket_key: str | None
    title: str
    status: str
    status_detail: str
    agent: str
    model_name: str
    started_by: str
    created_at: datetime
    input_bytes: int
    file_count: int


class TicketOut(BaseModel):
    id: uuid.UUID
    project_key: str
    key: str
    url: str
    summary: str
    description: str
    status: str
    priority: str
    component: str
    reporter: str
    created: datetime | None
    fetched_at: datetime
    comments: list[CommentOut]
    attachments: list[AttachmentOut]
    investigations: list[InvestigationBrief]


class DownloadRequest(BaseModel):
    attachment_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


class FileTreeOut(BaseModel):
    source: Literal["attachment", "upload"]
    id: uuid.UUID
    name: str
    # waiting (not downloaded / uploading) | looking (looking inside) | ready | failed
    state: str
    error: str
    tree: dict[str, Any] | None


class UploadCreate(BaseModel):
    project_key: str = Field(min_length=1, max_length=16)
    filename: str = Field(min_length=1, max_length=500)
    size: int = Field(ge=0)


class UploadOut(BaseModel):
    id: uuid.UUID
    filename: str
    size: int
    received: int
    status: str
    uploaded_by: str
    inventory_status: str | None
    inventory_error: str
    kind: str | None
    unpacked_size: int
    chunk_size: int


class FilePickIn(BaseModel):
    source: Literal["attachment", "upload"]
    id: uuid.UUID
    member: str = Field(default="", max_length=4_000)


class InvestigationCreate(BaseModel):
    project_key: str = Field(min_length=1, max_length=16)
    ticket_id: uuid.UUID | None = None
    description: str = Field(default="", max_length=50_000)
    additional_request: str = Field(default="", max_length=50_000)
    agent: AgentType
    model_id: uuid.UUID | None = None
    comment_ids: list[str] = Field(default_factory=list, max_length=5_000)
    files: list[FilePickIn] = Field(default_factory=list, max_length=50_000)


class InvestigationFileOut(Orm):
    input_path: str
    size: int
    source: str
    source_name: str
    member: str
    why: str


class InvestigationOut(InvestigationBrief):
    ticket_url: str | None
    description: str
    additional_request: str
    comment_ids: list[str]
    updated_at: datetime
    files: list[InvestigationFileOut]


class Limits(BaseModel):
    max_file_bytes: int
    max_investigation_bytes: int
    max_upload_bytes: int
    archive_max_depth: int
    upload_chunk_bytes: int


# --- Misc -----------------------------------------------------------------------------


class Health(BaseModel):
    status: str
    database: str
    version: str


class Me(BaseModel):
    name: str | None
