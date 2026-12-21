"""Request and response bodies of the REST API."""

import uuid
from datetime import date, datetime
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
    provider: str = "proxy"


class LlmModelOut(Orm):
    id: uuid.UUID
    name: str
    deployment: str
    provider: str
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
    provider: Literal["proxy", "demo"] = "proxy"
    context_window: int = Field(ge=8_000, le=10_000_000)
    soft_limit_tokens: int | None = Field(default=None, ge=4_000)
    hard_limit_tokens: int | None = Field(default=None, ge=4_000)
    enabled: bool = True
    notes: str = Field(default="", max_length=2_000)

    _strip_name = field_validator("name", "deployment", mode="before")(_strip)


class LlmModelUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    deployment: str | None = Field(default=None, min_length=1, max_length=200)
    provider: Literal["proxy", "demo"] | None = None
    context_window: int | None = Field(default=None, ge=8_000, le=10_000_000)
    soft_limit_tokens: int | None = Field(default=None, ge=4_000)
    hard_limit_tokens: int | None = Field(default=None, ge=4_000)
    enabled: bool | None = None
    notes: str | None = Field(default=None, max_length=2_000)

    _strip_name = field_validator("name", "deployment", mode="before")(_strip)


# --- Projects -------------------------------------------------------------------------


class GraphBrief(BaseModel):
    """A code graph version as users see it (G-8: the code date it was built from)."""

    id: uuid.UUID
    number: int
    status: str
    code_date: date
    software_version: str
    built_at_commit: str
    graphify_version: str
    live_at: datetime | None
    deleted_at: datetime | None
    label: str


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
    graph: GraphBrief | None = None  # the live code graph


class ProjectAdminOut(ProjectOut):
    graph_password_set: bool = False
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
    cost: float = 0.0
    cost_missing: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    report_version: int | None = None
    root_cause_label: str | None = None
    root_cause: str | None = None


class InvestigationList(BaseModel):
    items: list[InvestigationBrief]
    total: int


class ProjectStats(BaseModel):
    key: str
    name: str
    status: str
    total: int
    active: int
    completed: int
    failed: int
    confirmed: int
    hypothesis: int
    no_report: int
    cost: float
    last_at: datetime | None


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


class TurnOut(Orm):
    id: int
    number: int
    kind: str
    status: str
    channel: str
    requested_by: str
    message: str
    model_name: str
    error: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class QuestionItem(BaseModel):
    text: str
    why: str = ""
    options: list[str] = []
    multi_select: bool = False
    allow_text: bool = True
    assumption: str = ""


class QuestionOut(BaseModel):
    id: uuid.UUID
    turn_id: int
    status: str
    questions: list[QuestionItem]
    created_at: datetime


class InvestigationOut(InvestigationBrief):
    ticket_url: str | None
    description: str
    additional_request: str
    comment_ids: list[str]
    updated_at: datetime
    files: list[InvestigationFileOut]
    model_id: uuid.UUID | None = None
    turns: list[TurnOut] = []
    question: QuestionOut | None = None
    reports: list["ReportBrief"] = []
    graph: GraphBrief | None = None  # the code graph its turns use


class ReportBrief(BaseModel):
    version: int
    created_at: datetime
    turn_number: int
    requested_by: str
    agent: str
    model_name: str
    label: str
    root_cause: str
    summary: str
    views: int = 0
    graph_label: str = ""


class ReviewItem(BaseModel):
    item: str
    title: str
    label: str


class ReportOut(ReportBrief):
    template_id: str
    template_version: str
    content: dict[str, Any]
    items: list[ReviewItem]
    # Set when the graph this report cited was deleted later (F-3): its nodes stay copied.
    graph_replaced: str = ""


class ReportViewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    viewer: str
    kind: str
    created_at: datetime


class ReviewChange(BaseModel):
    item: str = Field(min_length=1, max_length=40)
    label: Literal["confirmed", "hypothesis", "ruled_out"]
    why: str = Field(default="", max_length=2_000)


class ReviewIn(BaseModel):
    changes: list[ReviewChange] = Field(default_factory=list, max_length=100)
    comment: str = Field(default="", max_length=20_000)
    model_id: uuid.UUID | None = None


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    model_id: uuid.UUID | None = None


class RetryIn(BaseModel):
    model_id: uuid.UUID | None = None


class AnswerItem(BaseModel):
    choices: list[str] = []
    text: str = Field(default="", max_length=4000)


class AnswerIn(BaseModel):
    answers: list[AnswerItem] = []
    skipped: bool = False


class EventOut(Orm):
    id: int
    turn_id: int | None
    kind: str
    data: dict
    created_at: datetime


class EventsOut(BaseModel):
    events: list[EventOut]
    last_id: int


class UsageRow(BaseModel):
    key: str
    calls: int
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    reasoning_tokens: int
    cost: float
    cost_missing: bool


class UsageOut(BaseModel):
    total: UsageRow
    turns: list[UsageRow]
    models: list[UsageRow]
    agents: list[UsageRow]


class WorkspaceEntry(BaseModel):
    path: str
    name: str
    type: str  # dir | file
    size: int
    modified: datetime


class WorkspaceFile(BaseModel):
    path: str
    size: int
    content: str
    truncated: bool


class ProxyIn(BaseModel):
    api_style: Literal["azure", "openai"] = "azure"
    base_url: str = Field(default="", max_length=500)
    api_version: str = Field(default="2024-10-21", max_length=40)
    key: str | None = Field(default=None, max_length=2000)
    clear_key: bool = False
    cost_field: str = Field(default="cost", max_length=100)
    cost_header: str = Field(default="", max_length=100)
    verify_tls: bool = True
    ca_bundle: str = Field(default="", max_length=500)
    timeout_seconds: int = 300
    extra_headers: dict[str, str] = {}


class ProxyOut(BaseModel):
    api_style: str
    base_url: str
    api_version: str
    has_key: bool
    cost_field: str
    cost_header: str
    verify_tls: bool
    ca_bundle: str
    timeout_seconds: int
    extra_headers: dict[str, str]


class ProxyTestIn(BaseModel):
    model_id: uuid.UUID


class HarnessSettings(BaseModel):
    large_output_tokens: int = Field(ge=1000, le=50_000)
    preview_tokens: int = Field(ge=500, le=49_000)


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


# --- Code graphs (phase 5) ---------------------------------------------------------------


class GraphCheck(BaseModel):
    area: str
    name: str
    result: Literal["pass", "warn", "fail", "info"]
    detail: str


class GraphVersionOut(GraphBrief):
    filename: str
    upload_size: int
    received: int
    json_size: int | None
    sha256: str
    notes: str
    make_live_if_pass: bool
    uploaded_by: str
    uploaded_role: str
    created_at: datetime
    checked_at: datetime | None
    result: str | None
    checks: list[GraphCheck]
    stats: dict[str, Any]
    diff: dict[str, Any] | None
    progress: dict[str, Any]
    error: str
    override_reason: str
    live_by: str
    retired_at: datetime | None
    deleted_by: str
    investigations: int = 0


class GraphCreate(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    size: int = Field(ge=1)
    code_date: date
    software_version: str = Field(min_length=1, max_length=80)
    notes: str = Field(default="", max_length=20_000)
    make_live_if_pass: bool = False


class GraphLiveIn(BaseModel):
    confirm_warnings: bool = False
    override_reason: str = Field(default="", max_length=2_000)


class GraphNotesIn(BaseModel):
    notes: str = Field(default="", max_length=20_000)


class GraphSignIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)


class GraphPasswordIn(BaseModel):
    password: str | None = Field(default=None, max_length=200)


class GraphAccessOut(BaseModel):
    role: str
    actor: str
    project_key: str
    expires_at: datetime
    can_delete: bool
    can_override: bool
    token: str | None = None


class GraphPage(BaseModel):
    project_key: str
    project_name: str
    password_set: bool
    access: GraphAccessOut | None
    versions: list[GraphVersionOut]
