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


# How long a model thinks; "" sends nothing. Which levels a model has is up to the model.
Effort = Literal["", "none", "low", "medium", "high", "xhigh", "max"]


class LlmEndpointFields(BaseModel):
    api_style: Literal["azure", "openai", "anthropic"] = "azure"
    base_url: str = Field(min_length=1, max_length=500)
    api_version: str = Field(default="2024-10-21", max_length=40)  # only azure, may be empty
    cost_field: str = Field(default="cost", max_length=100)
    cost_header: str = Field(default="", max_length=100)
    verify_tls: bool = True
    ca_bundle: str = Field(default="", max_length=500)
    timeout_seconds: int = 300
    extra_headers: dict[str, str] = {}

    _strip_all = field_validator(
        "base_url", "api_version", "cost_field", "cost_header", "ca_bundle", mode="before"
    )(_strip)


class LlmEndpointCreate(LlmEndpointFields):
    name: str = Field(min_length=1, max_length=80)
    key: str | None = Field(default=None, max_length=2_000)  # write-only

    _strip_name = field_validator("name", "key", mode="before")(_strip)


class LlmEndpointUpdate(LlmEndpointFields):
    """Fields that are left out stay as they are."""

    name: str = Field(default="", min_length=1, max_length=80)
    base_url: str = Field(default="", min_length=1, max_length=500)
    key: str | None = Field(default=None, max_length=2_000)
    clear_key: bool = False

    _strip_name = field_validator("name", "key", mode="before")(_strip)


class LlmEndpointTry(LlmEndpointFields):
    """An endpoint to try before it is saved, with one of its deployments."""

    id: uuid.UUID | None = None  # of one that is there already, whose key is used if none is given
    name: str = Field(default="", max_length=80)
    key: str | None = Field(default=None, max_length=2_000)
    deployment: str = Field(min_length=1, max_length=200)

    _strip_name = field_validator("name", "key", "deployment", mode="before")(_strip)


class LlmEndpointTest(BaseModel):
    deployment: str = Field(default="", max_length=200)  # empty: each model that people can pick

    _strip_name = field_validator("deployment", mode="before")(_strip)


class LlmEndpointState(Orm):
    """Whether it answered the last time, in a test or in real work."""

    ok: bool
    at: datetime
    since: datetime  # when it began to be like this
    message: str  # what the test said
    model: str  # whose call in real work failed, and why
    problem: str


class LlmModelRef(Orm):
    id: uuid.UUID
    name: str
    enabled: bool


class LlmEndpointOut(Orm):
    id: uuid.UUID
    name: str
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
    updated_by: str
    updated_at: datetime
    models: list[LlmModelRef] = []  # those that belong to it
    state: LlmEndpointState | None = None  # None: nobody tested or used it since it changed


class LlmModelOut(Orm):
    id: uuid.UUID
    name: str
    deployment: str
    provider: str
    endpoint_id: uuid.UUID | None
    context_window: int
    soft_limit_tokens: int
    hard_limit_tokens: int
    enabled: bool
    notes: str
    effort: str
    created_at: datetime
    updated_at: datetime


class LlmModelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    deployment: str = Field(min_length=1, max_length=200)
    provider: Literal["proxy", "demo"] = "proxy"  # proxy: behind an endpoint
    endpoint_id: uuid.UUID | None = None  # may be left out while there is only one
    context_window: int = Field(ge=8_000, le=10_000_000)
    soft_limit_tokens: int | None = Field(default=None, ge=4_000)
    hard_limit_tokens: int | None = Field(default=None, ge=4_000)
    enabled: bool = True
    notes: str = Field(default="", max_length=2_000)
    effort: Effort = ""

    _strip_name = field_validator("name", "deployment", mode="before")(_strip)


class LlmModelUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    deployment: str | None = Field(default=None, min_length=1, max_length=200)
    provider: Literal["proxy", "demo"] | None = None
    endpoint_id: uuid.UUID | None = None
    context_window: int | None = Field(default=None, ge=8_000, le=10_000_000)
    soft_limit_tokens: int | None = Field(default=None, ge=4_000)
    hard_limit_tokens: int | None = Field(default=None, ge=4_000)
    enabled: bool | None = None
    notes: str | None = Field(default=None, max_length=2_000)
    effort: Effort | None = None

    _strip_name = field_validator("name", "deployment", mode="before")(_strip)


class LlmModelTry(BaseModel):
    """A deployment of an endpoint and an effort level to try before saving them."""

    deployment: str = Field(min_length=1, max_length=200)
    provider: Literal["proxy", "demo"] = "proxy"
    endpoint_id: uuid.UUID | None = None
    effort: Effort = ""

    _strip_name = field_validator("deployment", mode="before")(_strip)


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
    source: bool = False  # the agent gets the source code with it


class ProjectOut(Orm):
    """What every user sees of a project."""

    id: uuid.UUID
    key: str
    name: str
    description: str
    tracker_type: TrackerType
    agent_choice: bool = False  # people may pick an older agent, to compare it with the one flow
    default_model: ModelRef | None
    status: str
    locked_reason: str
    graph: GraphBrief | None = None  # the live code graph
    # The versions that people can choose, the newest code first; ``graph`` is the default. Empty
    # when there is only one, or when choosing is switched off.
    graphs: list[GraphBrief] = []


class TrackerRef(Orm):
    id: uuid.UUID
    name: str
    mode: str


def _prefixes(value: Any) -> Any:
    if isinstance(value, list):
        return [str(v).strip().upper() for v in value if str(v).strip()]
    return value


class ProjectAdminOut(ProjectOut):
    tracker: TrackerRef | None = None  # the Jira or RTC connection its tickets come from
    ticket_prefixes: list[str] = []
    ticket_tag: str = ""  # what tickets get once their analysis is done; empty for nothing
    auto_tag: bool = False
    deleted_at: datetime | None
    keep_reports: bool | None
    created_by: str
    created_at: datetime
    updated_at: datetime

    _no_prefixes = field_validator("ticket_prefixes", mode="before")(lambda v: v or [])


class ProjectCreate(BaseModel):
    key: str = Field(pattern=PROJECT_KEY_PATTERN)
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=4_000)
    # A connection, or only its type while there is none yet.
    tracker_id: uuid.UUID | None = None
    tracker_type: TrackerType | None = None
    ticket_prefixes: list[str] = Field(default_factory=list, max_length=50)
    agent_choice: bool = False
    default_model_id: uuid.UUID | None = None

    @field_validator("key", mode="before")
    @classmethod
    def _upper_key(cls, value: Any) -> Any:
        return value.strip().upper() if isinstance(value, str) else value

    _strip_name = field_validator("name", mode="before")(_strip)
    _clean_prefixes = field_validator("ticket_prefixes", mode="before")(_prefixes)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=4_000)
    tracker_id: uuid.UUID | None = None
    # Set to true to disconnect the project (tracker_id null means "no change").
    clear_tracker: bool = False
    tracker_type: TrackerType | None = None  # only while it has no connection
    ticket_prefixes: list[str] | None = Field(default=None, max_length=50)
    # The tag on tickets whose analysis is done ("" for none), and if LUMINA adds it by itself.
    ticket_tag: str | None = Field(default=None, max_length=100)
    auto_tag: bool | None = None
    agent_choice: bool | None = None
    default_model_id: uuid.UUID | None = None
    # Set to true to remove the default model (default_model_id null means "no change").
    clear_default_model: bool = False

    _strip_name = field_validator("name", mode="before")(_strip)
    _clean_prefixes = field_validator("ticket_prefixes", mode="before")(_prefixes)


class ProjectLock(BaseModel):
    reason: str = Field(default="", max_length=500)


# --- Admin ----------------------------------------------------------------------------


class AdminStatus(BaseModel):
    has_login: bool  # someone can log in to LUMINA Admin


class AdminSessionOut(BaseModel):
    role: str
    actor: str
    expires_at: datetime
    by_password: bool = True  # else with a company account
    login_id: str = ""
    shared: bool = False  # several people use this login


class LoginIn(BaseModel):
    login_id: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=200)
    # Only for someone who still has the first password that a LUMINA Admin made.
    new_password: str | None = Field(default=None, max_length=200)


class LoginRole(BaseModel):
    """A project that someone looks after."""

    project_key: str
    project_name: str
    role: Literal["project_admin", "graph_manager"]
    given_by: str
    given_at: datetime


class LoginOut(BaseModel):
    # True: the ID and password are right, but the person has to choose their own password.
    # Send the same again with new_password. There is no token yet.
    must_change: bool
    # True: several people use this login, so LUMINA needs a name (header X-Lumina-User). No token.
    name_needed: bool = False
    token: str | None = None
    expires_at: datetime | None = None
    name: str
    login_id: str
    shared: bool
    admin: bool
    roles: list[LoginRole]


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=1, max_length=200)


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


class AdminNeed(Orm):
    """Something a LUMINA Admin should do (:mod:`lumina.services.admin_home`)."""

    kind: str
    level: str  # fail | warn | info
    project_key: str | None
    project_name: str | None
    name: str
    count: int
    message: str
    by: str
    at: datetime | None


class AdminProjectUse(Orm):
    key: str
    name: str
    status: str
    investigations: int  # in the last 30 days, without test runs
    people: int  # who started them
    skills: int
    waiting_by: str
    waiting_at: datetime | None  # changes of its skills and instructions that are not live yet
    graph_number: int | None
    graph_code_date: date | None
    graph_live_at: datetime | None
    # The source code for the agent: on or off, and how many lines of it. 0 lines while it is on:
    # the live graph has none.
    source_on: bool = False
    source_lines: int = 0
    source_fits: bool = True


class HealthPart(Orm):
    """Something that LUMINA needs in order to work (:class:`lumina.services.health.Part`)."""

    id: str
    kind: str
    name: str
    state: str  # fail | warn | ok | off
    since: datetime
    used: bool
    facts: dict[str, Any]


class AdminHome(Orm):
    health: list[HealthPart]  # what doesn't work or needs a look
    needs: list[AdminNeed]
    projects: list[AdminProjectUse]
    this_week: int
    running: int
    asking: int  # requests for access that wait for an answer, in all projects


# --- Health (LUMINA Admin) ----------------------------------------------------------------
# The services have the same fields and say what they mean: services/health.py and
# services/health_numbers.py.


class HealthPartOut(HealthPart):
    hours: list[str]  # its state in each of the last 24 hours


class HealthRunning(Orm):
    id: uuid.UUID
    title: str
    ticket_key: str | None
    project_name: str
    test_run: bool
    seconds: float
    doing: str
    name: str
    step_seconds: float


class HealthDay(Orm):
    done: int
    failed: int
    p50: float | None
    longest_wait: float | None


class HealthAgain(Orm):
    part_id: str
    name: str
    kind: str
    investigations: list[uuid.UUID]


class HealthOut(BaseModel):
    checked_at: datetime | None
    parts: list[HealthPartOut]
    running: list[HealthRunning]
    waiting: int
    places: int
    days: list[HealthDay]  # the last 24 hours, and the 24 hours before
    again: list[HealthAgain]


class HealthLimits(Orm):
    """From when on LUMINA warns. Which values each can have: ``HealthLimitsOut.choices``."""

    disk_days: int
    model_slower: int
    still_minutes: int
    wait_minutes: int
    failed_in_an_hour: int
    page_seconds: int
    memory_percent: int
    backup_days: int


class HealthLimitsOut(BaseModel):
    limits: HealthLimits
    choices: dict[str, list[int]]


class HealthPoint(Orm):
    at: datetime
    value: float | None


class HealthSpread(Orm):
    count: int
    p50: float | None
    p95: float | None
    p99: float | None
    longest: float | None


class HealthNumber(Orm):
    key: str
    group: str
    name: str
    count: int
    errors: int
    now: HealthSpread
    before: HealthSpread
    trend: list[float | None]
    tokens_per_second: float | None
    read_p95: float | None
    cached_share: float | None
    limited: int


class HealthLevel(Orm):
    kind: str
    full: float
    now: float | None
    p95: float | None
    most: float | None
    trend: list[float | None]


class HealthNumbers(BaseModel):
    edges: list[datetime]
    numbers: list[HealthNumber]
    server: list[HealthLevel]


class HealthChart(BaseModel):
    edges: list[datetime]
    parts: list[HealthSpread]


class HealthCounts(Orm):
    done: int
    failed: int


class HealthFailure(Orm):
    id: int
    investigation_id: uuid.UUID
    title: str
    ticket_key: str | None
    project_name: str
    model_name: str
    reason: str
    error: str
    by: str
    at: datetime
    kind: str
    status: str
    can: bool


class HealthFailures(Orm):
    edges: list[datetime]
    parts: list[HealthCounts]
    now: HealthCounts
    before: HealthCounts
    failures: list[HealthFailure]
    tool_errors: int
    time_limits: int
    tags: int
    downloads: int


class HealthStepMean(Orm):
    step: str
    now: float | None
    before: float | None


class HealthLogs(Orm):
    name: str
    now: float | None
    before: float | None


class HealthLongest(Orm):
    id: int
    title: str
    ticket_key: str | None
    agent: str
    model_name: str
    total_ms: int


class HealthTimes(BaseModel):
    done: int
    steps: list[HealthStepMean]
    logs: list[HealthLogs]
    longest: list[HealthLongest]
    numbers: list[HealthNumber]


class HealthBar(Orm):
    lane: str
    start_ms: float
    ms: float
    name: str
    agent: str
    failed: bool


class HealthUsual(Orm):
    p50: float | None
    p95: float | None


class HealthTimeline(Orm):
    investigation_id: uuid.UUID
    title: str
    ticket_key: str | None
    project_name: str
    agent: str
    model_name: str
    by: str
    start: datetime
    kind: str
    reason: str
    error: str
    took: dict[str, int]
    usual: dict[str, HealthUsual]
    bars: list[HealthBar]


class HealthTryAgain(BaseModel):
    investigation_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


class HealthTriedAgain(BaseModel):
    count: int
    problems: list[str]


# --- Jira and RTC connections, and file rules (LUMINA Admin) ------------------------------


class TrackerFields(BaseModel):
    """What a connection holds besides its name and type."""

    mode: Literal["live", "demo"] = "live"
    base_url: str = Field(default="", max_length=500)
    auth_type: str = Field(default="", max_length=16)  # empty: the usual one of its type
    username: str = Field(default="", max_length=200)
    api_version: str = Field(default="", max_length=16)
    verify_tls: bool = True
    ca_bundle: str = Field(default="", max_length=1_000)
    timeout_seconds: int = Field(default=60, ge=5, le=600)
    extra: dict[str, Any] = Field(default_factory=dict)
    post_summaries: bool = False  # people can post a report's summary to the ticket

    _strip_text = field_validator(
        "base_url", "username", "api_version", "ca_bundle", mode="before"
    )(_strip)


class TrackerCreate(TrackerFields):
    name: str = Field(min_length=1, max_length=80)
    tracker_type: TrackerType
    secret: str | None = Field(default=None, max_length=4_000)  # write-only

    _strip_name = field_validator("name", mode="before")(_strip)


class TrackerUpdate(TrackerFields):
    """Fields that are left out stay as they are."""

    name: str = Field(default="", min_length=1, max_length=80)
    secret: str | None = Field(default=None, max_length=4_000)
    clear_secret: bool = False

    _strip_name = field_validator("name", mode="before")(_strip)


class ProjectRef(Orm):
    id: uuid.UUID
    key: str
    name: str


class TrackerState(BaseModel):
    """What the last sign-in to the server said, in a test or in real work."""

    ok: bool
    message: str
    at: datetime
    since: datetime  # when it began to be like this


class TrackerOut(Orm):
    id: uuid.UUID
    name: str
    tracker_type: TrackerType
    mode: str
    base_url: str
    auth_type: str
    username: str
    has_secret: bool
    api_version: str
    verify_tls: bool
    ca_bundle: str
    timeout_seconds: int
    extra: dict[str, Any]
    post_summaries: bool
    updated_by: str
    updated_at: datetime
    projects: list[ProjectRef] = []  # the projects that use it
    state: TrackerState | None = None  # None: not tested or used since the login changed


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
    by_lumina: bool = False  # the summary of an earlier report, which LUMINA posted


class AttachmentOut(BaseModel):
    """A file on the ticket. A split zip is one of them, with the size of all its parts."""

    id: uuid.UUID
    filename: str
    parts: list[str]  # of a split zip: the names of its parts in order. Empty for other files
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


class RunGroupOut(Orm):
    """An investigation that was run more than once, in a list (services/runs.py)."""

    count: int
    ids: list[uuid.UUID]
    started_by: str  # the first run
    started_at: datetime
    # The newest run that is at work now: a list shows its status.
    active_id: uuid.UUID | None
    active_status: str | None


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
    mine: bool = False  # the person who asks started it (services/people.py)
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
    test_run: bool = False  # a test run of an agent setup (phase 6)
    started_via: str = "ui"  # ui | mcp (phase 8)
    # Its log files were deleted to free the disk: readable, but it can't be continued.
    files_deleted_at: datetime | None = None
    files_deleted_by: str | None = None
    run_number: int = 1
    run_group: RunGroupOut | None = None  # empty: it has only this run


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
    # The software versions that it names, and the one of ``ProjectOut.graphs`` that fits. Empty
    # while choosing is switched off.
    versions: list[str] = []
    graph_version_id: uuid.UUID | None = None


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


class UploadPart(BaseModel):
    name: str = Field(min_length=1, max_length=500)
    size: int = Field(ge=0)


class UploadCreate(BaseModel):
    project_key: str = Field(min_length=1, max_length=16)
    filename: str = Field(min_length=1, max_length=500)
    size: int = Field(ge=0)
    # A split zip is sent as one upload: its parts one after the other, in the order given here.
    parts: list[UploadPart] = Field(default_factory=list, max_length=2_000)


class UploadOut(BaseModel):
    id: uuid.UUID
    filename: str
    size: int
    received: int
    status: str
    uploaded_by: str
    error: str  # why it failed
    inventory_status: str | None
    inventory_error: str
    kind: str | None
    unpacked_size: int
    chunk_size: int


class FilePickIn(BaseModel):
    source: Literal["attachment", "upload"]
    id: uuid.UUID
    member: str = Field(default="", max_length=4_000)
    # A log of the same steps from a run that worked: LUMINA compares the other logs with it.
    good_run: bool = False


class AddedFileIn(FilePickIn):
    """A file for an investigation that exists already."""

    # The item of the report's list of what is missing that it is for, word for word.
    gap: str = Field(default="", max_length=20_000)


class InvestigationCreate(BaseModel):
    project_key: str = Field(min_length=1, max_length=16)
    ticket_id: uuid.UUID | None = None
    description: str = Field(default="", max_length=50_000)
    additional_request: str = Field(default="", max_length=50_000)
    # Only a project with agent_choice takes it; everything else is the one flow.
    agent: AgentType | None = None
    model_id: uuid.UUID | None = None
    comment_ids: list[str] = Field(default_factory=list, max_length=5_000)
    files: list[FilePickIn] = Field(default_factory=list, max_length=50_000)
    # One of ProjectOut.graphs. Left out: the one of the ticket's version, else the default.
    graph_version_id: uuid.UUID | None = None


class InvestigationFileOut(Orm):
    input_path: str
    size: int
    source: str
    source_id: uuid.UUID
    source_name: str
    member: str
    why: str
    # Files that were added later. waiting: the agent hasn't been told of it yet.
    turn_number: int | None = None
    added_by: str | None = None
    added_at: datetime | None = None
    gap: str | None = None
    waiting: bool = False
    good_run: bool = False


class MissingOut(BaseModel):
    """Something the latest report says is missing."""

    missing: str
    would_decide: str
    files: list[str]  # the paths of what was added for it since
    good_run: bool = False  # a log of a run that worked


class GoodRunIn(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=50_000)  # /inputs/<file>
    good_run: bool


class GoodRunOut(BaseModel):
    """What the agent said about the good run (``harness/good_run.py``)."""

    comparisons: list[dict[str, Any]]


class TwoLogsStep(BaseModel):
    """A line of a log; ``at``: seconds from the line where both logs are lined up."""

    line: int
    at: float | None
    level: str
    text: str


class TwoLogsSide(BaseModel):
    path: str
    line: int  # where it is lined up
    lines: int  # of the whole file
    first: int  # what was compared
    last: int
    starts: str  # the time of ``line``, as the log has it


class TwoLogsRow(BaseModel):
    """``same``, ``good``, ``problem`` or ``gap`` (lines that were left out)."""

    what: str
    good: TwoLogsStep | None = None
    problem: TwoLogsStep | None = None
    other: TwoLogsStep | None = None  # where the other log has this line
    good_gap: tuple[int, int] | None = None
    problem_gap: tuple[int, int] | None = None
    often: bool = False  # only lines that come all the time in both logs
    difference: str = ""


class TwoLogsDifference(BaseModel):
    id: str
    kind: str  # order, good, problem, time, often
    note: str
    good: list[int]
    problem: list[int]
    title: str


class TwoLogsOut(BaseModel):
    good: TwoLogsSide
    problem: TwoLogsSide
    until: float | None
    often: int
    notes: list[str]
    rows: list[TwoLogsRow]
    differences: list[TwoLogsDifference]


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


class QueueOut(Orm):
    places: int  # how many investigations run at once
    before: int  # how many wait before this one
    seconds: float


class StartOut(Orm):
    """How far the start is (services/starting.py)."""

    step: str  # space | ticket | logs | index | graph | agent | done
    attempt: int
    seconds: float
    done: int
    total: int
    file: str
    lines: int
    logs: bool
    file_count: int
    files: list[str]
    graph: str
    queue: QueueOut | None


class StartStatusOut(BaseModel):
    """What the start screen and the small card ask for once a second."""

    id: uuid.UUID
    ticket_key: str | None
    title: str
    status: str
    status_detail: str
    agent: str
    input_bytes: int
    start: StartOut | None


class RunOut(BaseModel):
    """One run of an investigation, for the menu with all of them."""

    id: uuid.UUID
    number: int
    agent: str
    model_name: str
    started_by: str
    created_at: datetime
    status: str
    report_version: int | None
    root_cause_label: str | None
    stands: bool  # the lists and the dashboard show this one
    software: str = ""  # of its code graph, when the runs have different ones


class SaidOut(Orm):
    """What someone wrote in the chat of a run."""

    run: int
    author: str
    at: datetime
    text: str
    question: str  # of the agent, that this answers


class FlowStageOut(Orm):
    """A stage of the one flow, and why it is left out or what it has to do without."""

    id: str
    number: int
    title: str
    runs: bool
    note: str


class RunFromOut(BaseModel):
    """What a later run was started from, and what it got from there."""

    id: uuid.UUID
    number: int
    said: int


class InvestigationOut(InvestigationBrief):
    ticket_url: str | None
    description: str
    additional_request: str
    comment_ids: list[str]
    updated_at: datetime
    files: list[InvestigationFileOut]
    missing: list[MissingOut] = []
    stages: list[FlowStageOut] = []  # empty for the older agents
    model_id: uuid.UUID | None = None
    turns: list[TurnOut] = []
    question: QuestionOut | None = None
    reports: list["ReportBrief"] = []
    graph: GraphBrief | None = None  # the code graph its turns use
    # The software versions of its logs, as far as LUMINA knows. Empty when nobody could choose.
    logs_versions: list[str] = []
    other_software: str = ""  # those versions, when the graph is of another one
    start: StartOut | None = None  # empty for test runs and for those from before 0.18.0
    test_of_id: uuid.UUID | None = None  # a test run: the investigation it copies
    test_of_title: str | None = None
    test_setup: str | None = None  # what it tests: 'project draft (test run)'
    runs: list[RunOut] = []  # all of them, this one too
    run_from: RunFromOut | None = None  # empty for the first run


class RunPlanOut(BaseModel):
    """What another run would get."""

    number: int
    said: list[SaidOut]
    graphs: list[GraphBrief] = []  # to choose from; empty when there is nothing to choose


class RunIn(BaseModel):
    model_id: uuid.UUID | None = None
    with_chat: bool = True  # what people wrote in the chat goes along
    agent: AgentType | None = None  # as for a new investigation
    graph_version_id: uuid.UUID | None = None  # one of RunPlanOut.graphs; left out: the same


class CiteOut(Orm):
    ref: str
    text: str
    kind: Literal["line", "code", "other"]
    both: bool


class ComparePointOut(Orm):
    text: str
    refs: list[CiteOut]
    note: str


class ComparePartOut(Orm):
    title: str
    points: list[ComparePointOut]


class CompareCellOut(Orm):
    label: str
    id: str
    title: str
    where: str
    text: str
    refs: list[CiteOut]
    parts: list[ComparePartOut]


class CompareRowOut(Orm):
    left: CompareCellOut | None
    right: CompareCellOut | None
    tag: str
    same: bool


class CompareSectionOut(Orm):
    id: str
    title: str
    rows: list[CompareRowOut]


class CompareCountOut(Orm):
    both: int
    left: int
    right: int


class CompareChoiceOut(BaseModel):
    """A report one can compare: run 2, version 1."""

    run: int
    version: int
    model_name: str
    label: str


class CompareSideOut(BaseModel):
    id: uuid.UUID
    run: int
    version: int
    model_name: str
    agent: str
    label: str
    created_at: datetime
    requested_by: str
    seconds: float
    cost: float
    cost_missing: bool
    stands: bool
    files_deleted: bool


class CompareOut(BaseModel):
    """Two reports of one investigation (reports/compare.py)."""

    choices: list[CompareChoiceOut]
    left: CompareSideOut
    right: CompareSideOut
    # ticket, model, agent, files, code_graph, agent_setup, messages
    same: list[str]
    differs: list[str]
    sections: list[CompareSectionOut]
    findings: CompareCountOut
    lines: CompareCountOut
    causes: CompareCountOut | None


class TicketPostOut(BaseModel):
    """The summary of a report version, as a comment in its ticket."""

    state: Literal["sending", "posted", "unsure"]
    tracker: str  # Jira | RTC
    ticket_key: str
    url: str  # of the comment, or of the ticket; empty for a demo ticket
    posted_by: str
    posted_at: datetime


class CommentSpanOut(Orm):
    text: str
    bold: bool = False
    code: bool = False
    href: str = ""


class CommentBlockOut(BaseModel):
    part: Literal["main", "next_steps", "ask_for_logs"]  # the last two can be left out
    kind: Literal["text", "list"]
    lines: list[list[CommentSpanOut]]


class TicketCommentOut(BaseModel):
    """What the comment will say. A note of the person goes on top, as ``Name: note``."""

    tracker: str
    ticket_key: str
    by: str  # whose name is in it
    label: str
    blocks: list[CommentBlockOut]
    replaces: int | None  # the earlier report version whose summary is in the ticket
    posted: TicketPostOut | None


class TicketCommentIn(BaseModel):
    note: str = Field(default="", max_length=2_000)
    next_steps: bool = True
    ask_for_logs: bool = True
    again: bool = False  # it was posted already, and the person wants it once more

    _strip_note = field_validator("note", mode="before")(_strip)


class TicketTagOut(BaseModel):
    """The project's tag on the ticket, as far as one report version is concerned."""

    # open: a person can add it now. adding: LUMINA is about to do it by itself. there: the ticket
    # had it already. failed: a person can try again. stopped: this analysis wasn't done to the
    # end, so nobody adds it.
    state: Literal["open", "adding", "added", "there", "failed", "stopped"]
    tracker: str  # Jira | RTC
    ticket_key: str
    tag: str
    url: str = ""  # of the ticket; empty for a demo ticket
    by: str = ""  # who added it (empty: LUMINA by itself), or who stopped the analysis
    at: datetime | None = None
    error: str = ""


class CodeGapOut(BaseModel):
    """Where the code doesn't do what it should, for the tab Code of an investigation."""

    id: str
    statement: str
    label: str
    refs: list[str] = []  # the lines of code that show it


class ReportBrief(BaseModel):
    version: int
    created_at: datetime
    turn_number: int
    requested_by: str
    agent: str
    model_name: str
    label: str
    cause: str = "Root cause"  # or "Leading cause", when no log could show what happened
    root_cause: str
    summary: str
    views: int = 0
    graph_label: str = ""
    # "Jira" or "RTC" when a person can post this version's summary to the ticket now.
    post_to: str = ""
    posted: TicketPostOut | None = None
    ticket_tag: TicketTagOut | None = None  # None: the project has no tag, or the ticket gets none
    gaps: list[CodeGapOut] = []  # what the source code shows (docs/21)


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
    # The uploaded template it was made with (empty: LUMINA's own layout). With scripts, the
    # page has to show it in a frame that runs them, closed off from LUMINA.
    layout_label: str = ""
    scripts: bool = False


class ReportLayoutOut(BaseModel):
    """An uploaded report template (docs/19), without its file."""

    number: int
    filename: str
    size: int
    scripts: bool
    warnings: list[str]
    shows: list[str]
    leaves_out: list[str]
    uploaded_by: str
    created_at: datetime
    live_for: list[str]  # agents whose new reports use it
    reports: int  # how many reports were made with it


class ReportLayoutPage(BaseModel):
    live: dict[str, int | None]  # agent -> template number; null is LUMINA's own layout
    layouts: list[ReportLayoutOut]


class ReportLayoutUploaded(BaseModel):
    layout: ReportLayoutOut | None  # null: it has errors and wasn't saved
    errors: list[str]


class ReportLayoutLiveIn(BaseModel):
    agent: Literal["rca", "rca_fta", "fta"]
    number: int | None = None


class ReportExample(BaseModel):
    html: str
    scripts: bool
    custom: bool  # in a template that a LUMINA Admin uploaded


class ReportLayoutPreview(BaseModel):
    html: str
    scripts: bool
    label: str


class ReportViewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    viewer: str
    kind: str
    created_at: datetime


class ReviewChange(BaseModel):
    item: str = Field(min_length=1, max_length=40)
    # no_data is for fault-tree events only (event:E<n>)
    label: Literal["confirmed", "hypothesis", "ruled_out", "no_data"]
    why: str = Field(default="", max_length=2_000)
    # Fault-tree events only (phase 7)
    disposition: Literal["no_defect", "fix_needed", "more_logs"] | None = None
    notes: str = Field(default="", max_length=2_000)


class ReviewIn(BaseModel):
    changes: list[ReviewChange] = Field(default_factory=list, max_length=100)
    comment: str = Field(default="", max_length=20_000)
    model_id: uuid.UUID | None = None


class MessageIn(BaseModel):
    """A message with files, without, or only files."""

    text: str = Field(default="", max_length=20_000)
    model_id: uuid.UUID | None = None
    files: list[AddedFileIn] = Field(default_factory=list, max_length=50_000)


class RedirectIn(BaseModel):
    """A message for the agent while it works."""

    text: str = Field(max_length=20_000)


class RedirectOut(Orm):
    id: uuid.UUID
    kind: str  # message | stop
    state: str  # waiting | read | taken_back | next_turn | not_needed
    text: str
    sent_by: str
    dont_wait: bool


class SentOut(BaseModel):
    """What became of a message for the working agent: it waits for the agent's next step, or, when
    the agent doesn't work any more, it started the next turn."""

    redirect: RedirectOut | None = None
    turn: TurnOut | None = None


class RetryIn(BaseModel):
    model_id: uuid.UUID | None = None


class AnswerItem(BaseModel):
    choices: list[str] = []
    text: str = Field(default="", max_length=4000)


class AnswerIn(BaseModel):
    answers: list[AnswerItem] = []
    skipped: bool = False
    files: list[AddedFileIn] = Field(default_factory=list, max_length=50_000)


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


class LogLine(BaseModel):
    text: str
    level: str | None
    cut: bool  # the line is longer than what is shown


class LogPart(BaseModel):
    path: str
    size: int
    total: int  # lines in the file
    first: int
    lines: list[LogLine]
    starts: str  # the time of the first and the last line; empty when unknown
    ends: str


class LogFound(Orm):
    lines: list[int]
    skipped: int  # found before the first of ``lines``
    total: int
    more: bool  # there are more than ``total``


class LogPlace(BaseModel):
    line: int


class HarnessSettings(BaseModel):
    large_output_tokens: int = Field(ge=1000, le=50_000)
    preview_tokens: int = Field(ge=500, le=49_000)
    # Context compaction (phase 6): model calls the agent gets to save its notes after the
    # soft limit, before LUMINA compacts anyway.
    grace_calls: int = Field(default=5, ge=1, le=20)


class DecisionSettings(BaseModel):
    """The decision model for tool results (docs/09). The limits are checked on save."""

    model_id: uuid.UUID | None = None
    default_mode: Literal["off", "watch"] = "watch"
    min_tokens: int = 1000
    max_tokens: int = 100_000
    timeout_seconds: int = 20
    tools: list[str]


class DecisionProjectOut(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    setting: str | None  # off | watch | on; None = the default
    mode: str  # what it does now
    paused: bool  # set to on, but for another model or older instructions
    checked: int
    nothing: int
    unsure: int
    failed: int
    measured: int
    wrong: int
    hidden: int
    opened: int
    saved_tokens: int
    cost: float
    cost_missing: bool
    blocker: str  # why hiding shouldn't be on yet; empty when it may


class DecisionOut(DecisionSettings):
    model_name: str | None = None
    all_tools: list[str]
    needed: int  # measured answers a project needs before hiding
    projects: list[DecisionProjectOut]


class DecisionProjectIn(BaseModel):
    mode: Literal["off", "watch", "on"] | None
    reason: str = Field(default="", max_length=500)


class OutputCheckOut(BaseModel):
    id: int
    investigation_id: uuid.UUID
    project_key: str
    ticket_key: str | None
    title: str
    call_number: int
    tool: str
    args: dict
    agent: str
    model_name: str
    mode: str
    answer: str
    reason: str
    noticed: str
    hidden: bool
    opened: bool
    wrong: bool
    wrong_refs: list[str]
    saved_tokens: int
    ms: int
    created_at: datetime


class OutputCheckPage(BaseModel):
    checks: list[OutputCheckOut]
    more: bool


class Limits(BaseModel):
    max_file_bytes: int
    max_investigation_bytes: int
    max_upload_bytes: int
    archive_max_depth: int
    upload_chunk_bytes: int


# --- Root cause feedback --------------------------------------------------------------

VerdictText = Literal["right", "partly", "wrong"]


class FeedbackQuestionOut(BaseModel):
    """One question about the person's last investigation, before they start a new one."""

    investigation_id: uuid.UUID
    ticket_key: str | None
    title: str
    started_at: datetime
    version: int
    agent: str
    label: str
    cause: str  # "Root cause" or "Leading cause"
    root_cause: str


class FeedbackReplyIn(BaseModel):
    """shown: the question is on the screen. later: "Don't know yet"."""

    reply: Literal["shown", "later", "skip"]


class FeedbackAnswerIn(BaseModel):
    version: int = Field(ge=1)
    verdict: VerdictText
    comment: str = Field(default="", max_length=5000)
    place: Literal["question", "report"] = "report"


class FeedbackAnswerOut(BaseModel):
    """What the person who asks answered. Others' answers are for admins only."""

    version: int
    verdict: str
    comment: str
    answered_at: datetime


class FeedbackGroup(Orm):
    value: str
    name: str
    right: int
    partly: int
    wrong: int


class FeedbackResults(Orm):
    reports: int
    right: int
    partly: int
    wrong: int
    later: int
    skipped: int
    no_reply: int
    not_asked: int
    months: list[FeedbackGroup]
    months_before: bool
    by: dict[str, list[FeedbackGroup]]


class FeedbackAccess(BaseModel):
    role: str
    actor: str
    by_password: bool


class FeedbackPage(BaseModel):
    project_key: str | None = None  # empty: all projects
    project_name: str | None = None
    access: FeedbackAccess | None = None
    signed_in_as: str | None = None  # someone without this role in this project
    results: FeedbackResults | None = None


class FeedbackItem(BaseModel):
    """An investigation, what its report said, and the answer that counts."""

    investigation_id: uuid.UUID
    ticket_key: str | None
    title: str
    project_key: str
    project_name: str
    agent: str
    model_name: str
    version: int
    reported_at: datetime
    label: str
    root_cause: str
    verdict: str
    comment: str
    answered_by: str
    answered_at: datetime


class FeedbackSaid(BaseModel):
    verdict: str
    comment: str
    answered_by: str
    answered_at: datetime
    version: int


class FeedbackDetail(FeedbackItem):
    answers: list[FeedbackSaid]  # all of them, the last one first
    setup: dict[str, Any]  # the agent setup's versions: {"global": 3, "project": 5}
    graph_label: str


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
    # Its source code: yes | other (used, although it doesn't fit) | waits | checking | "" (none)
    source_state: str = ""
    # People can choose it too, besides the live one, which is the default.
    offered: bool = False


class GraphCreate(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    size: int = Field(ge=1)
    code_date: date
    software_version: str = Field(default="", max_length=80)
    notes: str = Field(default="", max_length=20_000)
    make_live_if_pass: bool = False


class GraphLiveIn(BaseModel):
    confirm_warnings: bool = False
    override_reason: str = Field(default="", max_length=2_000)
    # With graphs that come in by themselves: stay on this version (true), or let the next new
    # graph go live again (false). Left out: as it was.
    hold: bool | None = None
    # The source code doesn't fit this version: what the agent gets.
    source: Literal["with", "without"] | None = None
    # When several can be live: chosen at first (true), or only offered (false). Left out: a new
    # software version becomes the default, a newer graph takes the place of the one it replaces.
    default: bool | None = None


class GraphNotesIn(BaseModel):
    notes: str = Field(default="", max_length=20_000)


class GraphAccessOut(BaseModel):
    role: str
    actor: str
    project_key: str
    expires_at: datetime
    by_password: bool = True  # else with a company account
    can_delete: bool
    can_override: bool


class GraphArrivalOut(Orm):
    """A graph that came in by itself."""

    id: int
    arrived_at: datetime
    filename: str
    size: int
    number: int
    outcome: Literal["", "live", "same", "waiting", "stopped", "kept"]


class GraphComing(BaseModel):
    stage: Literal["wait", "take", "check"]
    filename: str = ""
    size: int = 0


GraphUpdateState = Literal[
    "locked", "problem", "coming", "hold", "stopped", "waiting", "first", "hand", "quiet", "ok"
]


class GraphUpdatesOut(BaseModel):
    """How a project stands with the graphs that come in by themselves (docs/08, F-41)."""

    state: GraphUpdateState
    folder: str
    every_minutes: int
    looked_at: datetime | None
    problem: str
    left: list[str]  # files in the folder that LUMINA doesn't take
    coming: GraphComing | None
    version_id: uuid.UUID | None  # the version that waits, was stopped or is being checked
    quiet_days: int
    quiet_choices: list[int]
    hold_by: str
    hold_at: datetime | None
    tested_builds: list[str]  # the Graphify builds whose graphs pass the check
    arrivals: list[GraphArrivalOut]


class GraphUpdatesIn(BaseModel):
    hold: bool | None = None
    quiet_days: int | None = None
    # Someone read what is wrong with the graphs up to this one, and the live one stays.
    settled_number: int | None = Field(default=None, ge=1)


class GraphUpdatesProject(BaseModel):
    key: str
    name: str
    folder: str
    state: GraphUpdateState
    problem: str
    live: GraphBrief | None
    number: int | None  # the version that waits, was stopped or is being checked
    last: GraphArrivalOut | None


class GraphUpdatesAdmin(BaseModel):
    on: bool
    folder: str
    every_minutes: int
    tested_builds: list[str]
    projects: list[GraphUpdatesProject]  # empty while it is off


class GraphUpdatesSwitch(BaseModel):
    on: bool


class GraphChoiceProject(BaseModel):
    """A project in which people have a choice now, or would have one."""

    key: str
    name: str
    versions: list[GraphBrief]  # the newest code first
    default: uuid.UUID


class GraphChoiceAdmin(BaseModel):
    """Several versions of a code graph at the same time (graphs/choice.py)."""

    on: bool
    projects: list[GraphChoiceProject]  # with more than one version; empty while it is off


class GraphPage(BaseModel):
    project_key: str
    project_name: str
    access: GraphAccessOut | None
    signed_in_as: str | None = None  # someone without a role in this project
    versions: list[GraphVersionOut]
    updates: GraphUpdatesOut | None = None  # None: switched off, or not signed in
    source_on: bool = False  # the agent gets the source code of this project
    several: bool = False  # several versions can be live, and people choose one


# --- The source code for the agent (docs/21) ------------------------------------------------


class SourceFound(BaseModel):
    """What a look at the folder showed (source/build.py)."""

    files: int
    lines: int
    size: int
    all_files: int
    statements: int
    on_line: int
    what: str
    graph_files: int
    graph_files_here: int
    commit: str
    commit_day: str
    graph_commit: str
    same_commit: bool | None
    fits: bool
    hint: str
    tree: dict[str, list[int]]  # folder -> files, lines, bytes in the copy
    left: dict[str, int]  # why files always stay out, and how many
    left_names: list[tuple[str, str, int]]  # some of them: path, why, size


class SourceCopyOut(Orm):
    id: uuid.UUID
    status: Literal["checking", "ready", "used", "failed"]
    folder: str
    left_out: list[str]
    fits: bool | None
    progress: dict[str, Any]
    error_kind: str
    error: str
    reason: str
    asked_by: str
    created_at: datetime
    copied_at: datetime | None
    found: SourceFound | None = None


class SourceOut(BaseModel):
    """What the agent gets of a project's code, for the tab Source code."""

    on: bool
    can_change: bool  # only LUMINA Admins
    folder: str
    left_out: list[str]
    changed_by: str
    changed_at: datetime | None
    graph: GraphBrief | None  # the live one
    used: SourceCopyOut | None  # the copy that belongs to it
    check: SourceCopyOut | None  # the last look at the folder that nobody took over yet
    copies: list[tuple[int, int]]  # graph version, bytes
    runs_as: str  # the user LUMINA runs as on the server


class SourceCheckIn(BaseModel):
    folder: str = Field(max_length=2_000)


class SourceOnIn(BaseModel):
    copy_id: uuid.UUID
    left_out: list[str] = Field(default=[], max_length=2_000)
    reason: str = Field(default="", max_length=2_000)


class SourceFoldersIn(BaseModel):
    left_out: list[str] = Field(max_length=2_000)


class SourceOffIn(BaseModel):
    delete_copies: bool = False


# --- Agent setup (phase 6) ----------------------------------------------------------------


class SetupProblem(BaseModel):
    path: str
    message: str
    level: str  # error | warning


class SetupFile(BaseModel):
    path: str
    bytes: int
    sha256: str
    change: str  # same | added | changed (against the live version)
    approval: str | None = None  # Python files: approved | pending | rejected


class SetupSkill(BaseModel):
    name: str
    description: str
    scope: str  # global | project
    pinned: bool
    overrides_global: bool = False


class SetupSubagent(BaseModel):
    name: str
    description: str
    model: str | None
    tools: list[str] | None
    skills: list[str]


class SetupScriptArg(BaseModel):
    name: str
    type: str = "string"
    required: bool = False
    description: str = ""


class SetupScript(BaseModel):
    name: str
    description: str
    script: str
    args: list[SetupScriptArg]
    approval: str


class SetupItem(BaseModel):
    """A skill, document, sub-agent or script of a bundle, or its instructions."""

    kind: str  # instructions | skill | doc | subagent | script
    name: str
    description: str
    state: str  # live | new | changed | removed (what is not live yet is not "live")
    files: list[str]
    pinned: bool = False
    problems: int = 0
    approval: str | None = None  # of its Python: approved | pending | rejected
    overrides_global: bool = False
    off: bool = False  # a skill that an admin turned off in All skills


class SetupItemIn(BaseModel):
    """Add or change one of them. What is left out stays as it is."""

    kind: Literal["instructions", "skill", "doc", "subagent", "script", "files"]
    name: str = Field(default="", max_length=300)
    description: str | None = Field(default=None, max_length=20_000)
    text: str | None = Field(default=None, max_length=1_100_000)
    files: dict[str, str] | None = Field(default=None, max_length=1000)
    args: list[SetupScriptArg] | None = Field(default=None, max_length=100)
    live: bool = False  # make this one live now, and only this one


class SetupFound(BaseModel):
    """What LUMINA found in an uploaded file. Nothing is saved yet."""

    kind: str  # or "files": several things
    sure: bool
    name: str
    description: str
    text: str
    files: dict[str, str]
    args: list[SetupScriptArg]
    note: str
    items: list[SetupItem] = []  # what is in "files"


class SetupContents(BaseModel):
    """What a set of files gives the agent."""

    files: list[SetupFile]
    problems: list[SetupProblem]
    bytes: int
    agents_md: bool
    skills: list[SetupSkill]
    subagents: list[SetupSubagent]
    scripts: list[SetupScript]
    docs: int


class SetupVersionOut(BaseModel):
    number: int
    note: str
    created_by: str
    created_role: str
    created_at: datetime
    live: bool
    files: int
    bytes: int
    added: list[str] = []
    removed: list[str] = []
    changed: list[str] = []


class SetupAccess(BaseModel):
    role: str
    actor: str
    project_key: str | None
    expires_at: datetime
    by_password: bool = True  # else with a company account
    can_approve: bool  # the LUMINA Admin approves scripts


class SetupTestRunOut(BaseModel):
    id: uuid.UUID
    title: str
    status: str
    created_at: datetime
    started_by: str
    source: str  # draft | v3
    of_id: uuid.UUID | None
    of_title: str | None
    of_ticket_key: str | None
    of_root_cause_label: str | None
    of_root_cause: str | None
    report_version: int | None
    root_cause_label: str | None
    root_cause: str | None
    cost: float


class SetupPage(BaseModel):
    scope: str  # global | project
    project_key: str | None = None
    project_name: str | None = None
    access: SetupAccess | None = None
    signed_in_as: str | None = None  # someone without this role in this project
    live_number: int | None = None
    has_draft: bool = False
    draft_base: int | None = None
    draft_by: str = ""
    draft_at: datetime | None = None
    draft_changed: bool = False
    contents: SetupContents | None = None  # the draft (or the live files)
    items: list[SetupItem] = []  # the same, as skills, documents and so on
    global_items: list[SetupItem] = []  # for a project: what every project has, live
    versions: list[SetupVersionOut] = []
    test_runs: list[SetupTestRunOut] = []
    tools: list[str] = []  # names a sub-agent header may list
    models: list[str] = []
    global_skills: list[str] = []
    sandbox_on: bool = False
    max_file_bytes: int = 0
    max_bundle_bytes: int = 0


class SetupFileText(BaseModel):
    path: str
    content: str
    sha256: str
    approval: str | None = None


class SetupFileIn(BaseModel):
    content: str = Field(max_length=1_100_000)


class SetupPublishIn(BaseModel):
    note: str = Field(default="", max_length=2000)


class SetupDiffFile(BaseModel):
    path: str
    status: str
    diff: str
    cut: bool


class SetupDiff(BaseModel):
    old: str
    new: str
    files: list[SetupDiffFile]


class SetupUploadOut(BaseModel):
    paths: list[str]


class SetupTestRunIn(BaseModel):
    investigation_id: uuid.UUID
    source: str = "draft"  # draft | live | <version number>


class ScriptApprovalOut(BaseModel):
    id: uuid.UUID
    path: str
    sha256: str
    status: str
    requested_by: str
    requested_at: datetime
    decided_by: str
    decided_at: datetime | None
    reason: str
    bytes: int
    scope: str
    project_key: str | None
    project_name: str | None
    in_live: bool
    in_draft: bool
    content: str | None = None


class ScriptDecisionIn(BaseModel):
    reason: str = Field(default="", max_length=2000)


class SandboxSettings(BaseModel):
    engine: str
    command: str = ""
    image: str = ""
    timeout_seconds: int = Field(ge=10, le=3600)
    memory_mb: int = Field(ge=256, le=65_536)
    cpus: float = Field(ge=0.5, le=32)
    pids_limit: int = Field(ge=16, le=4096)
    tmp_mb: int = Field(ge=16, le=8192)
    selinux_relabel: bool = True


class SandboxOut(SandboxSettings):
    engines: list[str] = []


class SandboxTestOut(BaseModel):
    ok: bool
    text: str


# --- MCP keys (phase 8) ---------------------------------------------------------------


class McpKeyCreate(BaseModel):
    """For a person, or (only while company sign-in is off) for a typed name."""

    user_name: str = Field(default="", max_length=80)
    person_id: uuid.UUID | None = None
    note: str = Field(default="", max_length=500)


class McpKeyOut(Orm):
    id: uuid.UUID
    user_name: str
    person_id: uuid.UUID | None = None  # whose it is, also through a name they typed before
    # blocked: its person is. asleep: its person hasn't signed in for too long.
    state: Literal["active", "revoked", "blocked", "asleep"] = "active"
    works_until: datetime | None = None  # with company sign-in on, unless they sign in again
    by_themselves: bool = False  # its person made it, on the page MCP guide
    opens_nothing: bool = False  # project access is on, and it belongs to nobody
    note: str
    prefix: str
    created_by: str
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None
    revoked_by: str


class McpKeyCreated(McpKeyOut):
    key: str  # shown once, never again


class ContactPerson(Orm):
    name: str = Field(default="", max_length=120)
    about: str = Field(default="", max_length=200)  # what to ask them about
    email: str = Field(default="", max_length=200)
    phone: str = Field(default="", max_length=80)


class Contact(Orm):
    """Whom people ask about LUMINA, as LUMINA Admins entered it."""

    people: list[ContactPerson] = []
    text: str = Field(default="", max_length=4_000)


class McpKeyMakers(BaseModel):
    """Who makes keys once company sign-in is on: everyone for themselves, or only LUMINA Admins.
    Until then a LUMINA Admin makes each one, whatever stands here."""

    makers: Literal["everyone", "admins"]


class OwnMcpKeyIn(BaseModel):
    note: str = Field(default="", max_length=80)  # its name, such as "my laptop"


class OwnMcpKey(Orm):
    """One of the caller's own keys, on the page MCP guide."""

    id: uuid.UUID
    note: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None


class OwnMcpKeyCreated(OwnMcpKey):
    key: str  # shown once, never again


class OwnMcpKeys(BaseModel):
    can_make: bool  # company sign-in is on, and everyone makes their own
    keys: list[OwnMcpKey]


# --- Company sign-in (SSO) ------------------------------------------------------------------


class SignInState(BaseModel):
    """What the web app asks before anything else: is company sign-in on, and who am I?"""

    company: bool  # on: everyone signs in with their company account
    name: str | None = None
    email: str = ""
    admin: bool = False  # has the role LUMINA Admin
    # Project access is on, and this person opens only the projects they were given access to.
    limited: bool = False
    roles: list[LoginRole] = []  # the projects that this person looks after
    # Who logged in with an ID and a password, as things are now: roles come and go. None for a
    # token that opens nothing any more.
    login: LoginOut | None = None
    # Who gives roles, by name. Only for someone who signed in, one way or the other.
    lumina_admins: list[str] = []
    ends_at: datetime | None = None
    address: str = ""  # where the sign-in starts and ends; people may use another name for LUMINA


class SignedOut(BaseModel):
    company_url: str  # ends the company's own sign-in too; "" if the service has no such page


class SignInTest(BaseModel):
    ok: bool
    message: str = ""
    at: datetime
    by: str
    current: bool  # made with the values as they are now
    name: str = ""
    name_from: str = ""
    email: str = ""
    fields: list[str] = []
    person_id: uuid.UUID | None = None  # so that they can be made LUMINA Admin right there
    is_admin: bool = False


SignInMode = Literal["off", "test", "on"]


class SignInSettingsOut(BaseModel):
    mode: SignInMode
    address: str
    issuer: str
    client_id: str
    credential_kind: str
    credential_expires_on: str
    name_field: str
    scopes: str
    hours: int
    ca_bundle: str
    # Worked out by LUMINA
    callback_path: str
    signed_out_path: str
    expires_in_days: int | None
    expires_soon: bool
    test: SignInTest | None
    missing: dict[str, list[str]]  # what is left to do before each position
    signed_in: int


class SignInSettingsIn(BaseModel):
    """Fields that are left out keep their value."""

    address: str | None = Field(default=None, max_length=300)
    issuer: str | None = Field(default=None, max_length=600)
    client_id: str | None = Field(default=None, max_length=300)
    # A client secret, or a private key with its certificate (PEM). Never returned.
    credential: str | None = Field(default=None, max_length=40_000)
    credential_expires_on: str | None = Field(default=None, max_length=10)
    name_field: str | None = Field(default=None, max_length=100)
    scopes: str | None = Field(default=None, max_length=300)
    hours: int | None = None
    ca_bundle: str | None = Field(default=None, max_length=500)


class SignInModeIn(BaseModel):
    mode: SignInMode


class SignInTry(BaseModel):
    url: str


# --- People and their roles (SSO) -----------------------------------------------------------


class ProjectRoleOut(BaseModel):
    project_id: uuid.UUID
    project_key: str
    project_name: str
    role: Literal["project_admin", "graph_manager", "user"]
    given_by: str
    given_at: datetime


class TypedNameOut(BaseModel):
    """A name that was typed while company sign-in was off."""

    name: str
    investigations: int
    mcp_keys: int
    last_at: datetime | None


class PersonLogin(BaseModel):
    login_id: str
    shared: bool  # several people use it: what they do is recorded under the typed name
    must_change: bool  # they still have to sign in once and choose their own password
    created_by: str
    created_at: datetime


class PersonOut(BaseModel):
    id: uuid.UUID
    name: str
    email: str
    company: bool  # has a company account
    login: PersonLogin | None  # an ID and a password
    created_at: datetime
    last_sign_in_at: datetime | None
    signed_in: bool  # right now, in some browser
    blocked_at: datetime | None
    blocked_by: str
    admin: bool
    roles: list[ProjectRoleOut]
    typed_names: list[str]
    mcp_keys: int


class AccountOut(BaseModel):
    """A company account that may belong to someone who had an ID."""

    id: uuid.UUID
    name: str
    email: str


class EarlierRolesOut(BaseModel):
    """What someone looked after with their ID, and their company account doesn't have yet."""

    id: uuid.UUID
    name: str
    login_id: str
    admin: bool
    roles: list[ProjectRoleOut]
    accounts: list[AccountOut]  # with the same name; empty until they signed in once


class EarlierRolesIn(BaseModel):
    from_id: uuid.UUID  # the person with the ID


class GivenRole(BaseModel):
    project_id: uuid.UUID | None  # None: LUMINA Admin
    role: Literal["lumina_admin", "project_admin", "graph_manager"]


class PeopleOut(BaseModel):
    people: list[PersonOut]
    total: int  # that fit the search; ``people`` holds the first of them
    typed_names: list[TypedNameOut]  # that belong to nobody yet
    earlier: list[EarlierRolesOut]  # only while company sign-in is on
    sign_in_on: bool
    access_on: bool  # people open only the projects they have a role in


class ProjectRoleIn(BaseModel):
    project_id: uuid.UUID
    role: Literal["project_admin", "graph_manager"]


class PersonIn(BaseModel):
    """Someone new, with an ID and a first password. They choose their own when they sign in."""

    name: str = Field(min_length=1, max_length=200)
    login_id: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=200)
    admin: bool = False
    roles: list[ProjectRoleIn] = Field(default_factory=list, max_length=200)


class PersonPasswordIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)


class PersonRoleIn(BaseModel):
    """One role for LUMINA as a whole (no project), and one per project. None takes it away."""

    project_id: uuid.UUID | None = None
    role: Literal["lumina_admin", "project_admin", "graph_manager", "user"] | None = None


class TypedNameIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)


# --- Project access: asking for a project, and answering (services/access.py) ----------------


class AccessAdmin(BaseModel):
    name: str
    email: str  # only for a project that the person asked for, else ""


class AccessMyRequest(BaseModel):
    id: uuid.UUID
    status: Literal["waiting", "declined"]
    asked_at: datetime
    decided_at: datetime | None
    decided_by: str
    reason: str


class AccessProject(BaseModel):
    key: str
    name: str
    open: bool  # this person may open it
    admins: list[AccessAdmin]  # who answers; empty: a LUMINA Admin
    request: AccessMyRequest | None


class AccessNews(BaseModel):
    id: uuid.UUID
    project_key: str
    project_name: str
    by: str


class AccessDecides(BaseModel):
    key: str
    name: str
    waiting: int


class AccessState(BaseModel):
    """What someone who signed in may open, and what became of their requests."""

    on: bool
    everything: bool  # they open every project; the lists are empty then
    projects: list[AccessProject] = []
    lumina_admins: list[AccessAdmin] = []  # who answers for a project without a Project Admin
    news: list[AccessNews] = []  # a yes that they haven't closed yet
    decides: list[AccessDecides] = []  # the projects they answer for


class AccessAskIn(BaseModel):
    projects: list[str] = Field(min_length=1, max_length=500)
    text: str = Field(default="", max_length=500)


class AccessGiveIn(BaseModel):
    requests: list[uuid.UUID] = Field(min_length=1, max_length=1000)


class AccessDeclineIn(BaseModel):
    reason: str = Field(default="", max_length=500)


class AccessPerson(BaseModel):
    id: uuid.UUID
    name: str
    email: str


class AccessRequestOut(BaseModel):
    """A request, for whoever answers."""

    id: uuid.UUID
    person: AccessPerson
    project_key: str
    project_name: str
    text: str
    asked_at: datetime
    status: Literal["waiting", "given", "declined"]
    decided_at: datetime | None
    decided_by: str
    reason: str
    has: list[str] = []  # the names of the projects they may open already
    admins: list[str] = []  # the Project Admins, who can answer it
    late: bool = False  # it waits for more than 3 days


class AccessMember(BaseModel):
    person: AccessPerson
    role: Literal["project_admin", "graph_manager", "user"]
    given_by: str
    given_at: datetime
    last_sign_in_at: datetime | None


class AccessBy(BaseModel):
    """Whoever opened the page."""

    role: str
    actor: str
    by_password: bool  # else with a company account


class ProjectPeople(BaseModel):
    """The page People of one project, for whoever answers."""

    on: bool
    project_key: str
    project_name: str
    access: AccessBy
    waiting: list[AccessRequestOut]
    members: list[AccessMember]


class AccessAdminProject(BaseModel):
    key: str
    name: str
    admins: list[str]


class AccessAdminPage(BaseModel):
    """Project access for a LUMINA Admin: the switch, and who answers for which project."""

    on: bool  # the position of the switch
    sign_in_on: bool  # else the switch doesn't count
    projects: list[AccessAdminProject]
    waiting: list[AccessRequestOut]
    decided: list[AccessRequestOut]
    without: int  # people with a company account who can't open any project


class AccessSwitchIn(BaseModel):
    on: bool


# --- Deleting investigations, and the Storage page ------------------------------------------

DeleteMode = Literal["files", "all"]


class DeleteSkipped(Orm):
    id: uuid.UUID
    title: str
    reason: str


class DeletePlan(Orm):
    """What deleting would do: how much each kind of delete frees, and what is in the way."""

    investigations: int
    runs: int  # other runs of these investigations, which go too
    test_runs: int
    reports: int
    files_bytes: int
    all_bytes: int
    skipped: list[DeleteSkipped]


class DeleteResult(BaseModel):
    investigations: int
    runs: int = 0
    test_runs: int
    freed_bytes: int
    skipped: list[DeleteSkipped] = Field(default_factory=list)


class StorageOut(BaseModel):
    disk_total: int
    disk_free: int
    stored_files: int  # attachments and uploads, stored once each
    stored_bytes: int
    unused_files: int  # of those: used by no investigation
    unused_bytes: int
    investigations: int  # with their files


class StorageInvestigation(BaseModel):
    id: uuid.UUID
    project_key: str
    project_name: str
    project_deleted: bool
    ticket_key: str | None
    title: str
    started_by: str
    created_at: datetime
    last_activity: datetime
    status: str
    report_version: int | None
    root_cause_label: str | None
    runs: int  # 1: it was never run again
    test_runs: int
    bytes: int
    files_deleted_at: datetime | None
    files_deleted_by: str | None


class StoragePage(BaseModel):
    items: list[StorageInvestigation]
    # Every match, in the same order, for "select all".
    ids: list[uuid.UUID]


class DeletePlanIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=5000)


class DeleteIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    mode: DeleteMode


# --- The skill builder, and the skills of projects -----------------------------------------


class SkillGraph(BaseModel):
    number: int
    code_date: date


class SkillProject(BaseModel):
    """A project in the skill builder."""

    key: str
    name: str
    why_not: str  # why no skill can be built there now, or empty


class SkillRow(BaseModel):
    """A skill of a project."""

    project_key: str
    project_name: str
    name: str
    use_when: str
    status: str  # draft | waiting | rejected | approved | off | gone
    change: str  # draft | waiting | rejected, of a newer version while this one is in use
    in_use: bool
    on: bool
    chat_id: uuid.UUID | None  # none: an admin added it without a chat
    started_by: str
    sent_by: str
    sent_at: datetime | None
    decided_by: str
    decided_at: datetime | None
    reason: str
    note: str
    news: bool = False  # an admin decided, and whoever asks hasn't seen it


class SkillChatBrief(BaseModel):
    """A chat that has no skill yet."""

    id: uuid.UUID
    project_key: str
    project_name: str
    asked: str  # how the first message begins
    working: bool
    updated_at: datetime


class SkillBuilderHome(BaseModel):
    on: bool
    projects: list[SkillProject]
    skills: list[SkillRow]
    unfinished: list[SkillChatBrief]  # of whoever asks


class SkillNews(BaseModel):
    on: bool
    news: int  # skills on which an admin decided, not seen yet


class SkillChatIn(BaseModel):
    text: str = Field(max_length=20_000)
    documents: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    model_id: uuid.UUID | None = None  # none: the one the project starts with
    component: str = Field(default="", max_length=80)


class SkillChatStarted(BaseModel):
    id: uuid.UUID


class SkillAnswersIn(BaseModel):
    item: int
    picks: list[str | None] = Field(max_length=10)


class SkillMessageIn(BaseModel):
    text: str = Field(default="", max_length=20_000)
    answers: SkillAnswersIn | None = None
    documents: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    about: str = Field(default="", max_length=1_000)  # a line of the skill


class SkillModelIn(BaseModel):
    model_id: uuid.UUID


class SkillStartModelIn(BaseModel):
    model_id: uuid.UUID | None  # none: the project's default model


class SkillChatItemOut(Orm):
    id: int
    kind: str  # user | say | ask | steps | state | error
    data: dict[str, Any]
    by: str
    created_at: datetime


class ComponentOut(BaseModel):
    """A part of the software. Nobody has to keep the list: LUMINA makes it from the code, and
    from the documents once it has read them."""

    name: str
    also: list[str]
    folders: list[str]
    tags: list[str]
    chapters: list[dict[str, str]]
    skill: str  # the name of its skill, or empty


class SkillDocument(BaseModel):
    id: uuid.UUID
    name: str  # D1, as in a source
    label: str
    filename: str
    kind: str
    size: int
    status: str  # reading | scanned (a model has to read it) | ready | failed
    error: str
    facts: dict[str, Any] | None
    added_by: str
    created_at: datetime
    mine: bool


class SkillProjectPage(SkillProject):
    """What a skill of this project can start from."""

    graph: SkillGraph | None
    components: list[ComponentOut]
    documents: list[SkillDocument]
    model: ModelRef | None  # the one that new skills start with


class SkillSum(Orm):
    """What the model used."""

    calls: int
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    cost: float
    cost_missing: bool  # the endpoint didn't report a cost for some calls


class SkillStep(SkillSum):
    """One answer in a chat."""

    step: str  # build | answers | files | message | earlier
    said: str  # how the message begins, for message
    model_name: str


class SkillModelSum(SkillSum):
    model_name: str


class SkillUsageOut(BaseModel):
    total: SkillSum
    steps: list[SkillStep]
    models: list[SkillModelSum]


class SkillSource(BaseModel):
    ref: str
    kind: str  # code | doc | picture | person
    label: str
    text: str = ""
    place: str = ""


class SkillLine(BaseModel):
    text: str
    sources: list[SkillSource]
    fresh: bool = False  # new or changed


class SkillSection(BaseModel):
    title: str
    numbered: bool
    lines: list[SkillLine]


class SkillVersionOut(BaseModel):
    """A skill, line by line and as the agent gets it."""

    number: int
    status: str  # draft | waiting | rejected | approved
    use_when: str
    use_when_changed: bool
    sections: list[SkillSection]
    text: str  # the whole file
    body: str  # what people edit
    changed_by: str
    changed_at: datetime
    note: str
    sent_by: str
    sent_at: datetime | None
    decided_by: str
    decided_at: datetime | None
    reason: str


class SkillChatPage(BaseModel):
    id: uuid.UUID
    project_key: str
    project_name: str
    why_not: str  # why nobody can write there now, or empty
    skill_name: str
    component: str
    status: str  # idle | working
    stopping: bool
    started_by: str
    mine: bool
    news: bool
    in_use: int | None  # the version of the skill that the agent gets
    skill_status: str  # as in SkillRow, or empty without a skill
    change: str
    items: list[SkillChatItemOut]
    graph: SkillGraph | None
    documents: list[SkillDocument]
    skill: SkillVersionOut | None
    model: ModelRef | None  # of the next answer
    usage: SkillUsageOut
    created_at: datetime


class SkillTextIn(BaseModel):
    use_when: str = Field(max_length=2_000)
    text: str = Field(max_length=200_000)


class SkillSendIn(BaseModel):
    note: str = Field(default="", max_length=2_000)


class SkillsPage(BaseModel):
    """The skills of all projects, or of one, for admins."""

    on: bool  # the skill builder
    can_switch: bool
    projects: list[ProjectRef]
    skills: list[SkillRow]


class SkillNumbersProject(SkillSum):
    key: str
    name: str
    skills: int
    skill_model: ModelRef | None  # what an admin chose for new skills
    default_model: ModelRef | None


class SkillNumbersModel(SkillModelSum):
    skills: int


class SkillNumbersSkill(SkillSum):
    project_key: str
    project_name: str
    name: str  # empty: it never got one
    started_by: str
    status: str  # as in SkillRow, "none" without a skill, "thrown_away" without a chat
    models: list[str]


class SkillNumbers(BaseModel):
    """Calls, tokens and cost of the skill builder, for LUMINA Admins."""

    total: SkillSum
    projects: list[SkillNumbersProject]
    models: list[SkillNumbersModel]
    skills: list[SkillNumbersSkill]


class SkillLook(BaseModel):
    # person | more_person | answer | gone | by_hand | unknown | not_compared | no_graph |
    # no_document
    kind: str
    text: str
    detail: str
    count: int
    names: list[str]


class SkillVersionBrief(BaseModel):
    number: int
    status: str
    sent_by: str
    decided_by: str
    decided_at: datetime | None


class SkillCheckPage(BaseModel):
    """One skill for an admin, to approve or to look at."""

    row: SkillRow
    component: str
    skill: SkillVersionOut
    in_use: int | None
    versions: list[SkillVersionBrief]
    look: list[SkillLook]
    sources: list[str]  # what its lines come from: code, person, or the name of a document
    documents: list[SkillDocument]  # of the project, to show a picture or a page of one


class SkillOnIn(BaseModel):
    on: bool


class SkillReadIn(BaseModel):
    """Which text the admin read: the version, and its ``changed_at``."""

    number: int
    read: datetime | None = None


class SkillApproveIn(SkillReadIn):
    on: bool = True


class SkillRejectIn(SkillReadIn):
    reason: str = Field(max_length=4_000)


class SkillAdminTextIn(SkillTextIn, SkillReadIn):
    pass


class SkillTryIn(BaseModel):
    investigation_id: uuid.UUID
