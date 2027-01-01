"""Database tables.

Phase 1: settings, admin sessions, models, projects, audit log, releases.
Phase 2: tracker connections, tickets, attachments, stored files, uploads,
investigations and their input files, background jobs.
Phase 3: agent turns, the trace (events), chat messages, questions, model calls.
Phase 4: report versions and report views.
Phase 5: code graph versions.
Phase 6: agent setup bundles and their versions, script approvals, test runs.
Phase 8: MCP keys. Decision model (22 Dec 2026): checks of tool results, a mode per project.
Freeing the disk (22 Dec 2026): investigations whose log files were deleted.
Report templates (22 Dec 2026): uploaded HTML templates, and which one a report used.
People (24 Dec 2026): for company sign-in later, and who is behind a recorded name.
Ask the code (24 Dec 2026): questions about a project's code graph, and their answers. Taken out
on 26 Dec 2026; the table stays.
Logins (25 Dec 2026): an ID and a password for each LUMINA Admin, Project Admin and Graph Manager.
Runs (25 Dec 2026): the same problem investigated again, and which run stands for all of them.
Feedback (25 Dec 2026): what people say about a report's root cause once they know the real one.
Skill builder (27 Dec 2026): a chat that writes a skill for a project, what it reads for that, and
the versions of the skill that an admin approves or rejects.
Health (27 Dec 2026): how long each step takes, and a look at every part of LUMINA every 5 minutes.
Project access (31 Dec 2026): people ask for a project, and its Project Admins say yes or no.
"""

import uuid
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Double,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from lumina.db import Base

JsonType = JSON().with_variant(JSONB(), "postgresql")


class TrackerType(StrEnum):
    jira = "jira"
    rtc = "rtc"


class AgentType(StrEnum):
    """How an investigation works. ``flow`` is the one flow (AT-10): LUMINA picks its stages
    from what is attached (``services/flow.py``). The others are the agents of the releases
    before 0.37: earlier investigations go on with them, and new ones can have them only in a
    project with ``agent_choice``. Of those only FTA can start without log files."""

    flow = "flow"
    rca = "rca"
    rca_fta = "rca_fta"
    fta = "fta"


# The agents that build a fault tree.
WITH_FAULT_TREE = frozenset({AgentType.flow, AgentType.rca_fta, AgentType.fta})


class ModelProvider(StrEnum):
    proxy = "proxy"
    demo = "demo"


class ProjectStatus(StrEnum):
    active = "active"
    locked = "locked"  # no new investigations; reports stay readable
    deleted = "deleted"


class AdminRole(StrEnum):
    lumina_admin = "lumina_admin"
    graph_manager = "graph_manager"  # one project's graph page only (phase 5)
    project_admin = "project_admin"  # one project's agent setup and graph page (phase 6)
    # Opens one project like everyone else. It counts only while project access is on
    # (services/access.py), and it isn't a role that looks after something.
    user = "user"


def _now_col() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AppSetting(Base):
    """Small key/value store for instance-wide settings (for example the admin password hash)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[Any] = mapped_column(JsonType, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AdminSession(Base):
    """Someone signed in with an ID and a password (:class:`Login`). Only the SHA-256 of the token
    is stored. What they may do is not in here but in their roles, so a change counts at once.

    Until 0.20 a sign-in had no person, only the role (and project) of the shared password. Those
    rows open nothing any more."""

    __tablename__ = "admin_sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    person_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("people.id", ondelete="CASCADE"), index=True, nullable=True
    )
    # "login". An older release reads a role here, and this one opens nothing there.
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    project_id: Mapped[uuid.UUID | None] = mapped_column(  # until 0.20
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    actor_name: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = _now_col()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Person(Base):
    """Someone LUMINA knows: a LUMINA Admin gave them an ID and a password (:class:`Login`), or
    they signed in with their company account (SSO). Everyone else types a name, which nobody
    checks, and isn't here.

    A company account is ``issuer`` and ``subject`` together; name and e-mail can change and are
    only shown. Someone with a login of LUMINA has the issuer ``lumina`` and a subject that means
    nothing. People are never deleted: what they did keeps pointing to them.
    """

    __tablename__ = "people"
    __table_args__ = (UniqueConstraint("issuer", "subject", name="uq_people_issuer_subject"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    issuer: Mapped[str] = mapped_column(String(500), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False, default="", server_default="")
    created_at: Mapped[datetime] = _now_col()
    last_sign_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    blocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    blocked_by: Mapped[str] = mapped_column(
        String(80), nullable=False, default="", server_default=""
    )


class Login(Base):
    """The ID and password of a LUMINA Admin, Project Admin or Graph Manager (F-40). Their roles
    are in :class:`PersonRole`. A login that is removed is deleted here; its person stays."""

    __tablename__ = "logins"

    person_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("people.id", ondelete="CASCADE"), primary_key=True
    )
    login_id: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)  # lower case
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    # Several people know this password: it is from the time when a role had one, or was set on
    # the server. What is done with it is recorded under the name that was typed.
    shared: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    # The password is the one that somebody else made for them. It opens nothing but the form
    # for their own.
    must_change: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = _now_col()

    person: Mapped[Person] = relationship()


class SignIn(Base):
    """Someone signed in with their company account in one browser. Only the SHA-256 of the
    cookie is stored, and nothing that the sign-in service sent. (A sign-in with an ID and a
    password is an AdminSession.)"""

    __tablename__ = "sign_ins"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    person_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("people.id", ondelete="CASCADE"), index=True, nullable=False
    )
    created_at: Mapped[datetime] = _now_col()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    person: Mapped[Person] = relationship()


class PersonRole(Base):
    """What a person may do beyond everyone (F-37, F-40), given by a LUMINA Admin. At most one role
    for LUMINA as a whole (``project_id`` is empty, LUMINA Admin) and one for each project (Project
    Admin or Graph Manager). A project can have many people, and a person many projects. A role
    that is taken away is deleted: the audit log keeps who had it.

    While project access is on (F-56), whoever has a role in a project may open it, and nobody
    else. The role User is for that alone; Project Admins give it too."""

    __tablename__ = "person_roles"
    __table_args__ = (
        UniqueConstraint(
            "person_id",
            "project_id",
            name="uq_person_roles_person_project",
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    person_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("people.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=True
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)  # AdminRole
    given_by: Mapped[str] = mapped_column(String(80), nullable=False)
    given_at: Mapped[datetime] = _now_col()


class AccessStatus(StrEnum):
    waiting = "waiting"
    given = "given"
    declined = "declined"
    taken_back = "taken_back"  # by the one who asked


class AccessRequest(Base):
    """Someone asks to open a project (F-56, services/access.py). A yes gives them a role in it
    (:class:`PersonRole`), and only that role counts: this is who asked, why, and who answered."""

    __tablename__ = "access_requests"
    __table_args__ = (
        # One open request for each project, also when two tabs ask in the same moment.
        Index(
            "uq_access_requests_waiting",
            "person_id",
            "project_id",
            unique=True,
            postgresql_where=text("status = 'waiting'"),
        ),
        Index("ix_access_requests_project_status", "project_id", "status"),
        Index("ix_access_requests_status_decided", "status", "decided_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    person_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("people.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)  # what they need it for; can be empty
    asked_at: Mapped[datetime] = _now_col()
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # AccessStatus
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")  # of a no
    # When the person closed the note about the answer.
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    person: Mapped[Person] = relationship()
    project: Mapped["Project"] = relationship()


class TypedName(Base):
    """A name that a person typed before company sign-in was on. A LUMINA Admin says whose it is,
    because nobody checked it. What was done under that name stays as it is; this only says that
    it is theirs now: they may cancel and delete it, and MCP keys made for that name are theirs."""

    __tablename__ = "typed_names"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)  # people.name_key(name)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    person_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("people.id", ondelete="CASCADE"), index=True, nullable=False
    )
    linked_by: Mapped[str] = mapped_column(String(80), nullable=False)
    linked_at: Mapped[datetime] = _now_col()


def _person_col() -> Mapped[uuid.UUID | None]:
    """The person behind a name in the same row. Empty for a typed name."""
    return mapped_column(ForeignKey("people.id"), nullable=True)


class McpKey(Base):
    """A person's key for LUMINA's MCP server (mcp/keys.py says who makes them). Only the SHA-256 of
    the key is stored; ``prefix`` is the start of the key, shown so people can tell their keys
    apart."""

    __tablename__ = "mcp_keys"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_name: Mapped[str] = mapped_column(String(80), nullable=False)
    # Whose key it is. Empty for a key that was made for a typed name.
    person_id: Mapped[uuid.UUID | None] = _person_col()
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = _now_col()
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")


class LlmEndpoint(Base):
    """Where LUMINA reaches language models: an address with its key and its kind of API (M-1,
    F-64). Each model belongs to one. The key is encrypted with ``$LUMINA_HOME/config/secret.key``
    and never returned by the API."""

    __tablename__ = "llm_endpoints"
    __table_args__ = (Index("uq_llm_endpoints_name", func.lower(text("name")), unique=True),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    # azure, openai or anthropic (harness/config.py, API_STYLES).
    api_style: Mapped[str] = mapped_column(String(16), nullable=False)
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    api_version: Mapped[str] = mapped_column(String(40), nullable=False, default="")  # only azure
    key_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Where it reports the cost of a call: a field of the response, or a header. Empty: nowhere.
    cost_field: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    cost_header: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    verify_tls: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    ca_bundle: Mapped[str] = mapped_column(Text, nullable=False, default="")
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    extra_headers: Mapped[Any] = mapped_column(JsonType, nullable=False, default=dict)
    updated_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    @property
    def has_key(self) -> bool:
        return self.key_encrypted is not None


class LlmModel(Base):
    """A model behind an LLM endpoint, managed by the LUMINA Admin (AD-5, F-24)."""

    __tablename__ = "llm_models"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    deployment: Mapped[str] = mapped_column(String(200), nullable=False)
    # "proxy": a model behind an endpoint (until 0.47 there was one, the company's LLM proxy).
    # "demo": scripted steps without an LLM, to try LUMINA.
    provider: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ModelProvider.proxy, server_default="proxy"
    )
    # Empty for a demo model, and for one from before 0.48 when there was no proxy yet.
    endpoint_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("llm_endpoints.id"), nullable=True
    )
    context_window: Mapped[int] = mapped_column(Integer, nullable=False)
    # Context compaction limits (H-4): soft = ask the agent to compact, hard = compact anyway.
    soft_limit_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    hard_limit_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # How long it thinks before it answers ("low" to "max"). Empty: nothing is sent, so the
    # model's own default applies.
    effort: Mapped[str] = mapped_column(String(8), nullable=False, default="", server_default="")
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        # Keys and names are unique among projects that are not deleted.
        Index(
            "uq_projects_key_live", "key", unique=True, postgresql_where=text("deleted_at IS NULL")
        ),
        Index(
            "uq_projects_name_live",
            func.lower(text("name")),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    key: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tracker_type: Mapped[str] = mapped_column(String(16), nullable=False)
    # What new investigations started with before 0.37. Kept for a way back to those releases.
    default_agent: Mapped[str] = mapped_column(String(16), nullable=False, default=AgentType.rca)
    # People may pick one of the agents from before the one flow, to compare them with it.
    agent_choice: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    default_model_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("llm_models.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=ProjectStatus.active)
    locked_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Set when the project is deleted (P-4): keep its reports readable, or delete them.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    keep_reports: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # The Jira or RTC connection its tickets come from. None = not connected yet. While there is
    # one, ``tracker_type`` is the connection's.
    tracker_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("trackers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Ticket key prefixes this project accepts, e.g. ["SUZ"] (Jira). Empty or None = any.
    ticket_prefixes: Mapped[Any | None] = mapped_column(JsonType, nullable=True)
    # Which files in archives are ticked for the agent (F-16). None = LUMINA's defaults.
    file_rules: Mapped[Any | None] = mapped_column(JsonType, nullable=True)
    # The tag that a ticket gets once its analysis is done, empty for none, and whether LUMINA
    # adds it by itself when a report is ready (services/ticket_tags.py).
    ticket_tag: Mapped[str] = mapped_column(
        String(100), nullable=False, default="", server_default=""
    )
    auto_tag: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Until 0.20 a project had one password for its Graph Managers and one for its Project Admins.
    # Migration 0018 made logins of them; only an older release still reads these, after a rollback.
    graph_password_hash: Mapped[str | None] = mapped_column(String(200), nullable=True)
    admin_password_hash: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # The decision model for tool results: off, watch or on. None = LUMINA's default.
    decision_mode: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # What "on" was turned on for (decision.basis): with another model or other
    # instructions the project goes back to watching until it is turned on again.
    decision_basis: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # The model that new skills start with in the skill builder. None = the default model.
    skill_model_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("llm_models.id", ondelete="SET NULL"), nullable=True
    )

    default_model: Mapped[LlmModel | None] = relationship(
        foreign_keys=[default_model_id], lazy="joined"
    )
    skill_model: Mapped[LlmModel | None] = relationship(
        foreign_keys=[skill_model_id], lazy="joined"
    )
    tracker: Mapped["Tracker | None"] = relationship(lazy="joined")


class AuditEvent(Base):
    """Who changed what, and when (S-3). Before and after are JSON snapshots."""

    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_events_entity", "entity", "entity_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = _now_col()
    actor: Mapped[str] = mapped_column(String(80), nullable=False)
    actor_id: Mapped[uuid.UUID | None] = _person_col()
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    before: Mapped[Any | None] = mapped_column(JsonType, nullable=True)
    after: Mapped[Any | None] = mapped_column(JsonType, nullable=True)


class Release(Base):
    """Each LUMINA release that has run on this data, for the upgrade and rollback history."""

    __tablename__ = "releases"

    version: Mapped[str] = mapped_column(String(40), primary_key=True)
    schema_revision: Mapped[str] = mapped_column(String(40), nullable=False)
    first_started_at: Mapped[datetime] = _now_col()
    last_started_at: Mapped[datetime] = _now_col()
    last_host: Mapped[str] = mapped_column(String(200), nullable=False, default="")


class ReleaseHeartbeat(Base):
    """One row per running LUMINA process, refreshed every few seconds.

    A release refuses to start while a process of a *different* release is still
    alive on the same database, so two versions never write the same data at once.
    """

    __tablename__ = "release_heartbeats"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    host: Mapped[str] = mapped_column(String(200), nullable=False)
    pid: Mapped[int] = mapped_column(Integer, nullable=False)
    release_dir: Mapped[str] = mapped_column(Text, nullable=False, default="")
    started_at: Mapped[datetime] = _now_col()
    last_seen: Mapped[datetime] = _now_col()


# --- Phase 2: ticket intake -------------------------------------------------------------


class TrackerMode(StrEnum):
    live = "live"  # a real Jira or RTC server
    demo = "demo"  # LUMINA's own fake tickets, for trying LUMINA without a tracker


class DownloadStatus(StrEnum):
    none = "none"
    queued = "queued"
    downloading = "downloading"
    ready = "ready"
    failed = "failed"


class InventoryStatus(StrEnum):
    pending = "pending"  # not looked inside yet
    working = "working"
    ready = "ready"
    failed = "failed"


class InvestigationStatus(StrEnum):
    preparing = "preparing"  # copying and unpacking the selected files
    queued = "queued"  # waiting for a free agent slot
    running = "running"
    waiting = "waiting"  # waiting for the user's answer
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"


class JobStatus(StrEnum):
    queued = "queued"
    running = "running"
    done = "done"
    failed = "failed"


class Tracker(Base):
    """A Jira or RTC connection: the server and its service account, kept once for all projects
    (F-39). Projects point to one.

    The service account's secret (API token, password) is encrypted with the key in
    ``$LUMINA_HOME/config/secret.key`` and never returned by the API.
    """

    __tablename__ = "trackers"
    __table_args__ = (Index("uq_trackers_name", func.lower(text("name")), unique=True),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    tracker_type: Mapped[str] = mapped_column(String(16), nullable=False)  # never changes
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default=TrackerMode.live)
    base_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    auth_type: Mapped[str] = mapped_column(String(16), nullable=False, default="basic")
    username: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    secret_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    api_version: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    verify_tls: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    ca_bundle: Mapped[str] = mapped_column(Text, nullable=False, default="")
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    extra: Mapped[Any] = mapped_column(JsonType, nullable=False, default=dict)
    # People may have a report's summary written to its ticket, with this service account
    # (services/ticket_posts.py).
    post_summaries: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    updated_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class TrackerConnection(Base):
    """Until 0.19 each project had its own tracker settings and login, here. Migration 0017
    copied them to :class:`Tracker`. LUMINA doesn't read this table any more: it stays so that
    0.19 can still run after a rollback. When a connection's login changes, the old copies of it
    go (``services/trackers.py``).
    """

    __tablename__ = "tracker_connections"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default=TrackerMode.live)
    base_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    auth_type: Mapped[str] = mapped_column(String(16), nullable=False, default="basic")
    username: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    secret_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    api_version: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    ticket_prefixes: Mapped[Any] = mapped_column(JsonType, nullable=False, default=list)
    verify_tls: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    ca_bundle: Mapped[str] = mapped_column(Text, nullable=False, default="")
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    extra: Mapped[Any] = mapped_column(JsonType, nullable=False, default=dict)
    updated_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class StoredFile(Base):
    """A file in the central folder, stored once per SHA-256 (attachments and uploads).

    Several tickets, uploads and investigations can share it: it is deleted only when no
    investigation that still has its files uses it (services/deletion.py).

    ``inventory_*`` describe what LUMINA found inside: for an archive, its file list
    (nested archives too) in ``<path>.inventory.json``; for a plain file, one entry.
    """

    __tablename__ = "stored_files"

    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    rel_path: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="file")
    inventory_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=InventoryStatus.pending
    )
    inventory_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    entry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unpacked_size: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    created_at: Mapped[datetime] = _now_col()


class Ticket(Base):
    """The last snapshot LUMINA fetched of a Jira or RTC ticket."""

    __tablename__ = "tickets"
    __table_args__ = (Index("uq_tickets_project_key", "project_id", "key", unique=True),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    priority: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    component: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    reporter: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # [{id, author, created, body}], oldest first
    comments: Mapped[Any] = mapped_column(JsonType, nullable=False, default=list)
    # The software versions it names. Empty: not asked for (graphs/choice.py is switched off).
    versions: Mapped[Any | None] = mapped_column(JsonType, nullable=True)
    fetched_at: Mapped[datetime] = _now_col()
    fetched_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")

    attachments: Mapped[list["TicketAttachment"]] = relationship(
        back_populates="ticket",
        cascade="all, delete-orphan",
        order_by="TicketAttachment.position",
    )


class TicketAttachment(Base):
    """An attachment of a ticket and its download, cached per ticket (F-17)."""

    __tablename__ = "ticket_attachments"
    __table_args__ = (
        Index("uq_ticket_attachments_external", "ticket_id", "external_id", unique=True),
        Index("ix_ticket_attachments_sha256", "sha256"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    external_id: Mapped[str] = mapped_column(String(200), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mime_type: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    author: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    created: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    content_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Still on the ticket at the last fetch? Removed attachments keep their download.
    present: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    download_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DownloadStatus.none
    )
    bytes_done: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    download_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sha256: Mapped[str | None] = mapped_column(
        ForeignKey("stored_files.sha256", ondelete="SET NULL"), nullable=True
    )
    downloaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A split zip (files/split_zip.py), on the attachment that stands for all its parts: what its
    # download was put together from, [[external id, size], ...]. Empty list: LUMINA looked, and
    # it is complete without the numbered files next to it.
    parts: Mapped[Any | None] = mapped_column(JsonType, nullable=True)

    ticket: Mapped[Ticket] = relationship(back_populates="attachments")
    stored: Mapped[StoredFile | None] = relationship(lazy="joined")


class Upload(Base):
    """A file a user uploads from their PC. Resumable: sent in chunks at an offset."""

    __tablename__ = "uploads"
    __table_args__ = (Index("ix_uploads_sha256", "sha256"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    received: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="receiving")
    sha256: Mapped[str | None] = mapped_column(
        ForeignKey("stored_files.sha256", ondelete="SET NULL"), nullable=True
    )
    uploaded_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = _now_col()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A split zip comes as one upload, its parts one after the other: [{name, size}, ...].
    parts: Mapped[Any | None] = mapped_column(JsonType, nullable=True)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")

    stored: Mapped[StoredFile | None] = relationship(lazy="joined")


class Investigation(Base):
    """One investigation: a ticket (or only local files) in a project, its inputs and runs.

    Phase 2 creates it and prepares its input files. The agent runs come in phase 3.
    """

    __tablename__ = "investigations"
    __table_args__ = (
        Index("ix_investigations_project_ticket", "project_id", "ticket_key"),
        Index("ix_investigations_created", "created_at"),
        Index("ix_investigations_test_of", "test_of_id"),
        Index("uq_investigations_run", "run_group_id", "run_number", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tickets.id", ondelete="SET NULL"), nullable=True
    )
    # Kept even if the ticket row goes, so history stays readable.
    ticket_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    additional_request: Mapped[str] = mapped_column(Text, nullable=False, default="")
    agent: Mapped[str] = mapped_column(String(16), nullable=False)
    model_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("llm_models.id", ondelete="SET NULL"), nullable=True
    )
    model_name: Mapped[str] = mapped_column(String(80), nullable=False)
    comment_ids: Mapped[Any] = mapped_column(JsonType, nullable=False, default=list)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=InvestigationStatus.preparing
    )
    status_detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # How far its start is, for the start screen (services/starting.py). Empty for test runs and
    # for investigations from before release 0.18.0.
    start_progress: Mapped[Any | None] = mapped_column(JsonType, nullable=True)
    input_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    started_by: Mapped[str] = mapped_column(String(80), nullable=False)
    started_by_id: Mapped[uuid.UUID | None] = _person_col()
    # Running totals over every model call of every turn (M-1), and the tool-call counter.
    cost: Mapped[Any] = mapped_column(Numeric(14, 6), nullable=False, default=0, server_default="0")
    cost_missing: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    input_tokens: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    output_tokens: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    tool_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # The latest report version and its root cause, for lists, filters and banners (phase 4).
    report_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    root_cause_label: Mapped[str | None] = mapped_column(String(16), nullable=True)
    root_cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The code graph version its turns use: the live one when it started (phase 5), or the one that
    # was chosen (graphs/choice.py).
    graph_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("graph_versions.id", ondelete="SET NULL"), nullable=True
    )
    # The software versions that its logs are from, as far as LUMINA knows: those in the ticket,
    # else that of the chosen graph. Empty when people had nothing to choose from.
    logs_versions: Mapped[Any | None] = mapped_column(JsonType, nullable=True)
    # A test run of an agent setup (phase 6): a copy of another investigation's inputs, run
    # with a draft or an older version. Left out of lists, the dashboard and stats.
    test_run: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    test_of_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("investigations.id", ondelete="SET NULL"), nullable=True
    )
    test_config_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_config_versions.id", ondelete="SET NULL"), nullable=True
    )
    # Runs (services/runs.py): the same problem investigated again, often with another model. Each
    # run is an investigation of its own; the group is the id of the first one. Empty: only one run.
    run_group_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    run_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    # Of the runs of a group exactly one stands for all of them, in lists and on the dashboard.
    run_stands: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    # What a later run got from the run it was started from: its id and number, the ticket's text,
    # and what people had written in the chat. Not loaded with lists: it can be long.
    run_from: Mapped[Any | None] = mapped_column(JsonType, nullable=True, deferred=True)
    # Where it was started: the web app ("ui") or an MCP client ("mcp", phase 8). The first
    # turn of an MCP investigation runs without questions, like every MCP turn.
    started_via: Mapped[str] = mapped_column(
        String(8), nullable=False, default="ui", server_default="ui"
    )
    # Someone deleted its log files to free the disk (services/deletion.py): the report, chat,
    # steps and notes stay readable, but the agent can't continue it.
    files_deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    files_deleted_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    project: Mapped[Project] = relationship(lazy="joined")
    files: Mapped[list["InvestigationFile"]] = relationship(
        back_populates="investigation",
        cascade="all, delete-orphan",
        order_by="InvestigationFile.position",
    )


class InvestigationFile(Base):
    """One input file of an investigation: a whole attachment or upload, or a file inside it.

    ``member`` is the path inside the archive, with ``!/`` between nested archives,
    for example ``bugreport.zip`` + ``logcat/main.txt`` or ``a/b.tar.gz!/c.log``.
    """

    __tablename__ = "investigation_files"
    __table_args__ = (
        Index("ix_investigation_files_investigation", "investigation_id"),
        Index("ix_investigation_files_sha256", "sha256"),
        Index("ix_investigation_files_turn", "turn_id"),
        Index("ix_investigation_files_told_turn", "told_turn_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source: Mapped[str] = mapped_column(String(16), nullable=False)  # attachment | upload
    source_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    source_name: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    member: Mapped[str] = mapped_column(Text, nullable=False, default="")
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Where the agent finds it, relative to the investigation's inputs/ folder.
    input_path: Mapped[str] = mapped_column(Text, nullable=False)
    why: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    # A file that was added later (services/added_files.py): the turn it came with, who added it
    # and when. Empty for the files the investigation started with.
    turn_id: Mapped[int | None] = mapped_column(
        ForeignKey("turns.id", ondelete="CASCADE"), nullable=True
    )
    added_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    added_by_id: Mapped[uuid.UUID | None] = _person_col()
    added_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The item of the report's list of what is missing that it was added for.
    gap: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The turn in which the agent was told about it. Empty on an added file: not yet.
    told_turn_id: Mapped[int | None] = mapped_column(
        ForeignKey("turns.id", ondelete="SET NULL"), nullable=True
    )
    # A log of the same steps from a run that worked (services/good_runs.py), and what the agent
    # was told about it last.
    good_run: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    told_good_run: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    investigation: Mapped[Investigation] = relationship(back_populates="files")


class Job(Base):
    """Background work (downloads, looking inside archives, preparing inputs).

    Jobs live in PostgreSQL, not in a separate queue (no Redis), so they survive a
    restart and an upgrade: a job that was running when LUMINA stopped runs again.
    """

    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_status_id", "status", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    payload: Mapped[Any] = mapped_column(JsonType, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=JobStatus.queued)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    worker: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = _now_col()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TurnStatus(StrEnum):
    queued = "queued"
    running = "running"
    waiting = "waiting"  # paused on a question; its worker slot is free
    done = "done"
    failed = "failed"
    cancelled = "cancelled"


class TurnKind(StrEnum):
    start = "start"  # the investigation's first turn
    message = "message"  # someone sent a chat message
    retry = "retry"  # run again after a failure


class Turn(Base):
    """One run of the agent in an investigation, from a message to the agent's reply.

    Turns of one investigation run one at a time, in order; up to ``agent_workers``
    investigations run at once. A turn that asks a question waits without holding a slot.
    """

    __tablename__ = "turns"
    __table_args__ = (
        Index("ix_turns_status_id", "status", "id"),
        Index("uq_turns_investigation_number", "investigation_id", "number", unique=True),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=TurnStatus.queued)
    channel: Mapped[str] = mapped_column(String(8), nullable=False, default="ui")  # ui | mcp
    requested_by: Mapped[str] = mapped_column(String(80), nullable=False)
    requested_by_id: Mapped[uuid.UUID | None] = _person_col()
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    model_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("llm_models.id", ondelete="SET NULL"), nullable=True
    )
    model_name: Mapped[str] = mapped_column(String(80), nullable=False)
    # Set when the answer to a question arrives: the turn continues from where it paused.
    resume: Mapped[Any] = mapped_column(JsonType, nullable=True)
    cancel_requested_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    worker: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # The agent setup versions this turn ran with: {"global": 3, "project": 5} (phase 6).
    config_versions: Mapped[Any] = mapped_column(JsonType, nullable=True)
    created_at: Mapped[datetime] = _now_col()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RedirectKind(StrEnum):
    message = "message"  # read this before you go on
    stop = "stop"  # stop searching, write the report with what you have


class RedirectState(StrEnum):
    waiting = "waiting"  # the agent hasn't seen it yet
    read = "read"
    taken_back = "taken_back"
    next_turn = "next_turn"  # the agent was done first: it started a turn of its own
    not_needed = "not_needed"  # a stop, and the agent was done before it saw it


class Redirect(Base):
    """Something for the agent while it works: a message, or "stop and write the report".

    The agent gets it between two of its steps (harness/redirects.py). A message whose turn ended
    before that waits for the next turn.
    """

    __tablename__ = "redirects"
    __table_args__ = (
        Index("ix_redirects_investigation", "investigation_id"),
        Index("ix_redirects_turn", "turn_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False
    )
    turn_id: Mapped[int] = mapped_column(ForeignKey("turns.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    channel: Mapped[str] = mapped_column(String(8), nullable=False, default="ui")  # ui | mcp
    sent_by: Mapped[str] = mapped_column(String(80), nullable=False)
    sent_by_id: Mapped[uuid.UUID | None] = _person_col()
    state: Mapped[str] = mapped_column(String(16), nullable=False, default=RedirectState.waiting)
    # Sub-agents at work stop too, so that the agent sees it soon.
    dont_wait: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = _now_col()
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Event(Base):
    """One step of the trace: messages, model calls, tool calls and results, questions.

    Users and admins see the same full trace (AD-6). It never leaves LUMINA (M-4).
    """

    __tablename__ = "events"
    __table_args__ = (
        Index("ix_events_investigation_id", "investigation_id", "id"),
        Index("ix_events_turn", "turn_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False
    )
    turn_id: Mapped[int | None] = mapped_column(
        ForeignKey("turns.id", ondelete="CASCADE"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    data: Mapped[Any] = mapped_column(JsonType, nullable=False, default=dict)
    created_at: Mapped[datetime] = _now_col()


class QuestionStatus(StrEnum):
    open = "open"
    answered = "answered"
    skipped = "skipped"


class Question(Base):
    """Questions the agent asked in a UI turn (``ask_user``); the turn waits for the answer."""

    __tablename__ = "questions"
    __table_args__ = (
        Index("ix_questions_investigation", "investigation_id"),
        Index("ix_questions_turn", "turn_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False
    )
    turn_id: Mapped[int] = mapped_column(ForeignKey("turns.id", ondelete="CASCADE"), nullable=False)
    questions: Mapped[Any] = mapped_column(JsonType, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=QuestionStatus.open)
    answer: Mapped[Any] = mapped_column(JsonType, nullable=True)
    answered_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    answered_by_id: Mapped[uuid.UUID | None] = _person_col()
    created_at: Mapped[datetime] = _now_col()
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ModelCall(Base):
    """Tokens and cost of one model call, from the main agent or a sub-agent (M-1)."""

    __tablename__ = "model_calls"
    __table_args__ = (
        Index("ix_model_calls_investigation", "investigation_id", "id"),
        Index("ix_model_calls_turn", "turn_id"),
        Index("ix_model_calls_created", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False
    )
    turn_id: Mapped[int] = mapped_column(ForeignKey("turns.id", ondelete="CASCADE"), nullable=False)
    agent_name: Mapped[str] = mapped_column(String(80), nullable=False, default="main")
    model_name: Mapped[str] = mapped_column(String(80), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cached_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reasoning_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # None when the endpoint didn't report a cost for this call.
    cost: Mapped[Any] = mapped_column(Numeric(14, 6), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = _now_col()


class OutputCheck(Base):
    """The decision model's answer for one tool result (docs/09 "Decision model").

    ``wrong`` is set when the agent later cited something that this result showed and the
    model had called irrelevant: hiding it would have cost evidence.
    """

    __tablename__ = "output_checks"
    __table_args__ = (
        Index("ix_output_checks_investigation", "investigation_id", "call_number"),
        Index("ix_output_checks_basis", "basis", "answer"),
        Index("ix_output_checks_turn", "turn_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False
    )
    turn_id: Mapped[int] = mapped_column(ForeignKey("turns.id", ondelete="CASCADE"), nullable=False)
    call_number: Mapped[int] = mapped_column(Integer, nullable=False)  # the tool call, #41
    tool: Mapped[str] = mapped_column(String(80), nullable=False)
    args: Mapped[Any] = mapped_column(JsonType, nullable=False, default=dict)
    agent_name: Mapped[str] = mapped_column(String(80), nullable=False, default="main")
    model_name: Mapped[str] = mapped_column(String(80), nullable=False)
    # Stands for the model's deployment and the version of LUMINA's instructions for it
    # (decision.basis). The numbers that allow hiding only count the current basis.
    basis: Mapped[str] = mapped_column(String(16), nullable=False)
    mode: Mapped[str] = mapped_column(String(8), nullable=False)  # watch | on
    answer: Mapped[str] = mapped_column(String(16), nullable=False)  # see decision.ANSWERS
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    noticed: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # The agent got the note instead of the result (mode on, nothing relevant).
    hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Tokens the note keeps (or would keep) out of the agent's context.
    saved_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Set once the investigation has a report: only then can citations show a wrong answer.
    measured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    wrong: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    wrong_refs: Mapped[Any] = mapped_column(JsonType, nullable=False, default=list)
    created_at: Mapped[datetime] = _now_col()


class Report(Base):
    """One report version of an investigation: v1, v2... Never edited after it is made.

    ``content`` holds the checked sections; ``excerpts`` the cited lines, copied so the
    report stays readable without the investigation's files. The HTML is rendered once,
    when the version is made, into ``reports/v<n>.html`` in the investigation's folder.
    """

    __tablename__ = "reports"
    __table_args__ = (
        UniqueConstraint("investigation_id", "version", name="uq_reports_version"),
        Index("ix_reports_turn", "turn_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    turn_id: Mapped[int | None] = mapped_column(
        ForeignKey("turns.id", ondelete="SET NULL"), nullable=True
    )
    turn_number: Mapped[int] = mapped_column(Integer, nullable=False)
    requested_by: Mapped[str] = mapped_column(String(80), nullable=False)
    agent: Mapped[str] = mapped_column(String(16), nullable=False)
    model_name: Mapped[str] = mapped_column(String(80), nullable=False)
    template_id: Mapped[str] = mapped_column(String(80), nullable=False)
    template_version: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[Any] = mapped_column(JsonType, nullable=False)
    excerpts: Mapped[Any] = mapped_column(JsonType, nullable=False)
    root_cause_label: Mapped[str] = mapped_column(String(16), nullable=False)
    root_cause: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    html_path: Mapped[str] = mapped_column(Text, nullable=False)
    # The graph version the report's "Code involved" came from, and how it read then.
    graph_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("graph_versions.id", ondelete="SET NULL"), nullable=True
    )
    graph_label: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    # The uploaded template it was made with (none: LUMINA's own layout), and whether that
    # template has scripts: the page then shows the report in a frame that may run them.
    layout_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("report_layouts.id", ondelete="SET NULL", name="fk_reports_layout"),
        nullable=True,
    )
    layout_label: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    scripts: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    created_at: Mapped[datetime] = _now_col()


class TicketPost(Base):
    """A comment that LUMINA wrote to a Jira or RTC ticket because a person pressed Post: the
    summary of one report version (services/ticket_posts.py). Written before the comment goes out,
    so that two people can't post at the same moment and a restart doesn't hide it.
    """

    __tablename__ = "ticket_posts"
    __table_args__ = (Index("ix_ticket_posts_report", "report_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    report_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE"), nullable=False
    )
    tracker_type: Mapped[str] = mapped_column(String(16), nullable=False)
    ticket_key: Mapped[str] = mapped_column(String(64), nullable=False)
    # sending | posted | unsure (no clear answer came back: it may be in the ticket or not)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)  # what was sent, as plain text
    comment_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    posted_by: Mapped[str] = mapped_column(String(80), nullable=False)
    posted_by_id: Mapped[uuid.UUID | None] = _person_col()
    created_at: Mapped[datetime] = _now_col()


class TicketTag(Base):
    """What became of the project's tag on the ticket, for one report version: LUMINA adds it once
    the analysis is done (services/ticket_tags.py). One row per report, for the last try."""

    __tablename__ = "ticket_tags"

    report_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE"), primary_key=True
    )
    tracker_type: Mapped[str] = mapped_column(String(16), nullable=False)
    ticket_key: Mapped[str] = mapped_column(String(64), nullable=False)
    tag: Mapped[str] = mapped_column(String(100), nullable=False)
    # adding (LUMINA is about to do it by itself) | added | there (the ticket had it) | failed
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")  # why it failed
    url: Mapped[str] = mapped_column(Text, nullable=False, default="")  # of the ticket
    added_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")  # empty: LUMINA
    added_by_id: Mapped[uuid.UUID | None] = _person_col()
    at: Mapped[datetime] = _now_col()


class ReportLayout(Base):
    """An HTML template for reports, uploaded in LUMINA Admin (docs/19). Never edited: a
    changed file is a new number. Which one new reports use is the setting
    ``report_layouts`` in ``app_settings``, one per agent."""

    __tablename__ = "report_layouts"
    __table_args__ = (UniqueConstraint("number", name="uq_report_layouts_number"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    html: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    scripts: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # What the check on upload said: {"warnings": [], "shows": [], "leaves_out": []}
    checks: Mapped[Any] = mapped_column(JsonType, nullable=False)
    uploaded_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = _now_col()


class ReportView(Base):
    """Who opened or downloaded a report version, and when (audit of report views)."""

    __tablename__ = "report_views"
    __table_args__ = (Index("ix_report_views_report", "report_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    report_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE"), nullable=False
    )
    viewer: Mapped[str] = mapped_column(String(80), nullable=False)
    viewer_id: Mapped[uuid.UUID | None] = _person_col()
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # view | download
    created_at: Mapped[datetime] = _now_col()


class Verdict(StrEnum):
    """Was the root cause of the report right?"""

    right = "right"
    partly = "partly"
    wrong = "wrong"


class FeedbackQuestion(Base):
    """LUMINA asked whoever started this investigation if its root cause was right (F-46,
    services/feedback.py). No row: not asked. The answer itself is a :class:`FeedbackAnswer`."""

    __tablename__ = "feedback_questions"

    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), primary_key=True
    )
    times: Mapped[int] = mapped_column(Integer, nullable=False)
    asked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # later ("Don't know yet") or skip. Empty: answered, or the page was closed without a click.
    reply: Mapped[str | None] = mapped_column(String(8), nullable=True)
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FeedbackAnswer(Base):
    """What someone said about the root cause of a report version. One row per person and version:
    who changes their mind changes it. Of all answers for an investigation, the last one counts."""

    __tablename__ = "feedback_answers"
    __table_args__ = (
        Index("ix_feedback_answers_investigation", "investigation_id", "answered_at"),
        Index("ix_feedback_answers_report", "report_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False
    )
    report_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE"), nullable=False
    )
    verdict: Mapped[str] = mapped_column(String(8), nullable=False)
    # What the cause really was, or what was missing. Always empty for "right".
    comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Where they answered: the question before a new investigation, the report's own button, or
    # their AI assistant.
    place: Mapped[str] = mapped_column(String(8), nullable=False)  # question | report | mcp
    answered_by: Mapped[str] = mapped_column(String(80), nullable=False)
    answered_by_id: Mapped[uuid.UUID | None] = _person_col()
    answered_at: Mapped[datetime] = _now_col()

    report: Mapped[Report] = relationship()


class GraphStatus(StrEnum):
    receiving = "receiving"  # the upload is arriving
    checking = "checking"  # read, indexed and checked by a background job
    checked = "checked"  # results ready; waits for someone to make it live
    live = "live"  # the version new investigations use (one per project)
    retired = "retired"  # was live; can be made live again (roll back)
    failed = "failed"  # the check job itself failed (the error says why)
    deleted = "deleted"  # files removed by the LUMINA Admin; the row stays for reports


class GraphVersion(Base):
    """One uploaded code graph of a project: v1, v2... (docs/08, F-6).

    Its files live in the central folder, ``data/graphs/<project id>/<version id>/``:
    ``graph.json.gz`` (the uploaded graph.json, compressed), ``graph.sqlite`` (LUMINA's
    index), ``graph.md`` (the map for the agent).
    """

    __tablename__ = "graph_versions"
    __table_args__ = (
        UniqueConstraint("project_id", "number", name="uq_graph_versions_number"),
        Index(
            "uq_graph_versions_live",
            "project_id",
            unique=True,
            postgresql_where=text("status = 'live'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=GraphStatus.receiving)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    upload_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    received: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    json_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    code_date: Mapped[date] = mapped_column(Date, nullable=False)
    software_version: Mapped[str] = mapped_column(String(80), nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    make_live_if_pass: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    uploaded_by: Mapped[str] = mapped_column(String(80), nullable=False)
    uploaded_role: Mapped[str] = mapped_column(String(32), nullable=False)
    graphify_version: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    built_at_commit: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    result: Mapped[str | None] = mapped_column(String(8), nullable=True)  # pass | warn | fail
    checks: Mapped[Any] = mapped_column(JsonType, nullable=False, default=list)
    stats: Mapped[Any] = mapped_column(JsonType, nullable=False, default=dict)
    diff: Mapped[Any | None] = mapped_column(JsonType, nullable=True)
    progress: Mapped[Any] = mapped_column(JsonType, nullable=False, default=dict)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    override_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = _now_col()
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    live_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    live_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # People can choose it too, besides the live one, which is the default (graphs/choice.py).
    offered: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")


class GraphInbox(Base):
    """What a project says about the graphs that come in by themselves (docs/08, F-41). No row:
    nothing said yet, so the defaults below."""

    __tablename__ = "graph_inboxes"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    # Someone went back to an older graph and wants to stay there: new graphs are kept and
    # checked, but none goes live by itself.
    hold: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    hold_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    hold_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Someone read what was wrong with the graphs up to this number and keeps the live one.
    settled_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Say so when no graph came for this many days.
    quiet_days: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    looked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Why the last file couldn't be taken ("" once one could).
    problem: Mapped[str] = mapped_column(Text, nullable=False, default="")


class GraphArrival(Base):
    """A graph that came in by itself, and what LUMINA did with it."""

    __tablename__ = "graph_arrivals"
    __table_args__ = (Index("ix_graph_arrivals_project", "project_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    # None once the graph turned out to have the code of a version LUMINA has already.
    version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("graph_versions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # The version it became, or the one it is the same as.
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # What graph-info.json said: commit, code_date, software_version, notes.
    info: Mapped[Any] = mapped_column(JsonType, nullable=False, default=dict)
    # "" while it is checked, then live | same | waiting | stopped | kept
    outcome: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    arrived_at: Mapped[datetime] = _now_col()


# -- the source code (docs/21) -------------------------------------------------------------
class SourceSettings(Base):
    """What a LUMINA Admin decided about the source code of a project. No row: the agent gets only
    the code graph."""

    __tablename__ = "source_settings"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    # Named so because "on" is a word of SQL.
    is_on: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # The folder on this server. LUMINA takes a new copy from it with every new graph.
    folder: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Folders in it that the agent must not see, each with "/" at the end.
    left_out: Mapped[Any] = mapped_column(JsonType, nullable=False, default=list)
    changed_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SourceStatus(StrEnum):
    checking = "checking"  # a background job reads the folder
    ready = "ready"  # copied and compared; waits for someone who turns it on
    used = "used"  # the copy that agents read (one per graph version)
    failed = "failed"  # the folder couldn't be read, or the job failed


class SourceCopy(Base):
    """LUMINA's copy of the source code for one version of the code graph: the file
    ``source-<id>.sqlite`` in that version's folder."""

    __tablename__ = "source_copies"
    __table_args__ = (
        Index(
            "uq_source_copies_used",
            "version_id",
            unique=True,
            postgresql_where=text("status = 'used'"),
        ),
        Index("ix_source_copies_version", "version_id"),
        Index("ix_source_copies_project", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("graph_versions.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=SourceStatus.checking)
    folder: Mapped[str] = mapped_column(Text, nullable=False)
    # The folders that aren't in this copy.
    left_out: Mapped[Any] = mapped_column(JsonType, nullable=False, default=list)
    # The same code as the graph, and what the look at the folder showed (source/build.py, Found).
    fits: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    found: Mapped[Any] = mapped_column(JsonType, nullable=False, default=dict)
    progress: Mapped[Any] = mapped_column(JsonType, nullable=False, default=dict)
    # Why it failed: missing | no_folder | rights | job, and the sentence for people.
    error_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Why someone uses it although it doesn't fit.
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    asked_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    created_at: Mapped[datetime] = _now_col()
    copied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# -- phase 6: agent setup ------------------------------------------------------------------
class AgentConfig(Base):
    """An agent setup bundle: the global one (``scope`` "global") or a project's (its id).

    Files are text: ``AGENTS.md``, ``skills/<name>/...``, ``subagents/<name>.md``,
    ``docs/...``, ``scripts/<name>/...``. Edits go into ``draft`` (path -> text); publishing
    makes the next version live.
    """

    __tablename__ = "agent_configs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    scope: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    draft: Mapped[Any | None] = mapped_column(JsonType, nullable=True)
    draft_base: Mapped[int | None] = mapped_column(Integer, nullable=True)
    draft_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    draft_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    live_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Names of skills that an admin turned off: they stay in the bundle, and no turn gets them.
    off: Mapped[Any | None] = mapped_column(JsonType, nullable=True)
    created_at: Mapped[datetime] = _now_col()


class AgentConfigVersion(Base):
    """A published version (v1, v2...) of a bundle, or a frozen copy for one test run."""

    __tablename__ = "agent_config_versions"
    __table_args__ = (
        Index(
            "uq_agent_config_versions_number",
            "config_id",
            "number",
            unique=True,
            postgresql_where=text("number IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    config_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_configs.id", ondelete="CASCADE"), nullable=False
    )
    number: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None: a test copy
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # published | test
    files: Mapped[Any] = mapped_column(JsonType, nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_role: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = _now_col()


class ScriptApproval(Base):
    """The LUMINA Admin's decision on one exact script (by SHA-256) of a bundle (F-23)."""

    __tablename__ = "script_approvals"
    __table_args__ = (
        UniqueConstraint("config_id", "path", "sha256", name="uq_script_approvals_content"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    config_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_configs.id", ondelete="CASCADE"), nullable=False
    )
    path: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    requested_by: Mapped[str] = mapped_column(String(80), nullable=False)
    requested_at: Mapped[datetime] = _now_col()
    decided_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")


# -- ask the code --------------------------------------------------------------------------
class AskStatus(StrEnum):
    queued = "queued"
    running = "running"
    done = "done"
    failed = "failed"


class CodeQuestion(Base):
    """A question in plain English about a project's code graph, and its answer, from releases
    0.19 to 0.30. *Ask the code* was taken out for now (Siddhu, 26 Dec 2026): nothing writes or
    shows these rows, but what people asked is kept (docs/08).

    ``logs`` says which log lines the code of the answer can have printed: counts only. The
    lines themselves are in the investigation's own folder (``.lumina/code-lines``), so they go
    with it.
    """

    __tablename__ = "code_questions"
    __table_args__ = (
        Index("ix_code_questions_project", "project_id", "created_at"),
        Index("ix_code_questions_investigation", "investigation_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    # The investigation whose log files are filtered.
    investigation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("investigations.id", ondelete="SET NULL"), nullable=True
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    asked_by: Mapped[str] = mapped_column(String(80), nullable=False)
    asked_by_id: Mapped[uuid.UUID | None] = _person_col()
    asked_via: Mapped[str] = mapped_column(
        String(8), nullable=False, default="ui", server_default="ui"
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=AskStatus.queued)
    progress: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    error: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    graph_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("graph_versions.id", ondelete="SET NULL"), nullable=True
    )
    graph_label: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    model_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("llm_models.id", ondelete="SET NULL"), nullable=True
    )
    model_name: Mapped[str] = mapped_column(String(80), nullable=False)
    answer: Mapped[Any | None] = mapped_column(JsonType, nullable=True)
    logs: Mapped[Any | None] = mapped_column(JsonType, nullable=True)
    model_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    input_tokens: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    output_tokens: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    cost: Mapped[Any] = mapped_column(Numeric(14, 6), nullable=False, default=0, server_default="0")
    cost_missing: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    created_at: Mapped[datetime] = _now_col()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project: Mapped[Project] = relationship(lazy="joined")
    investigation: Mapped[Investigation | None] = relationship(lazy="joined")


# -- skill builder -------------------------------------------------------------------------
class DocumentStatus(StrEnum):
    reading = "reading"
    scanned = "scanned"  # only pictures of pages: the model reads them for the next answer
    ready = "ready"
    failed = "failed"


class ProjectDocument(Base):
    """A document about a project that the skill builder reads, such as its SWAD. The file, its
    text and its pictures are in ``data/documents/<id>/``."""

    __tablename__ = "project_documents"
    __table_args__ = (UniqueConstraint("project_id", "number", name="uq_project_documents_number"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)  # D1, D2 in a source
    label: Mapped[str] = mapped_column(String(80), nullable=False)  # what people call it: SWAD
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=DocumentStatus.reading)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    # What came out: pages, chapters, pictures, and what couldn't be read.
    facts: Mapped[Any | None] = mapped_column(JsonType, nullable=True)
    added_by: Mapped[str] = mapped_column(String(80), nullable=False)
    added_by_id: Mapped[uuid.UUID | None] = _person_col()
    created_at: Mapped[datetime] = _now_col()
    # Its files are gone. The skills that cite it keep what they cite.
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProjectComponent(Base):
    """A part of a project's software, as people there call it, and where its code is."""

    __tablename__ = "project_components"
    __table_args__ = (Index("ix_project_components_project", "project_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    also: Mapped[Any] = mapped_column(JsonType, nullable=False)  # other names for it
    folders: Mapped[Any] = mapped_column(JsonType, nullable=False)
    tags: Mapped[Any] = mapped_column(JsonType, nullable=False)  # of its log messages
    chapters: Mapped[Any] = mapped_column(JsonType, nullable=False)  # [{ref, label}]
    what: Mapped[str] = mapped_column(Text, nullable=False, default="")
    gets_from: Mapped[Any] = mapped_column(JsonType, nullable=False)
    gives_to: Mapped[Any] = mapped_column(JsonType, nullable=False)
    # Until 0.35 LUMINA asked people if a component belongs here. Nothing sets it any more.
    decided: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    changed_by: Mapped[str] = mapped_column(String(80), nullable=False)
    changed_at: Mapped[datetime] = _now_col()


class SkillChatStatus(StrEnum):
    idle = "idle"
    working = "working"


class SkillChat(Base):
    """A chat with LUMINA that builds one skill for a project."""

    __tablename__ = "skill_chats"
    __table_args__ = (Index("ix_skill_chats_project", "project_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    # The name of its skill, once there is one.
    skill_name: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    component: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    started_by: Mapped[str] = mapped_column(String(80), nullable=False)
    started_by_id: Mapped[uuid.UUID | None] = _person_col()
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=SkillChatStatus.idle)
    # Someone pressed Stop while LUMINA works.
    stopping: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    job_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # The version of the skill that an admin approved last, or went back to.
    in_use: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # An admin decided, and who started the chat hasn't seen it.
    news: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # The model that people chose for the next answer. None = the one the project starts with.
    model_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("llm_models.id", ondelete="SET NULL"), nullable=True
    )
    model_name: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    # Until 0.35 the numbers of a chat were only here. Migration 0030 copied them to SkillUsage;
    # only an older release still reads these, after a rollback.
    model_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    cost: Mapped[Any] = mapped_column(Numeric(14, 6), nullable=False, default=0)
    cost_missing: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = _now_col()

    project: Mapped[Project] = relationship(lazy="joined")
    model: Mapped[LlmModel | None] = relationship(lazy="joined")


class SkillChatItem(Base):
    """One thing in the chat: what someone wrote, what LUMINA said, asked or did, or what
    happened to the skill."""

    __tablename__ = "skill_chat_items"
    __table_args__ = (Index("ix_skill_chat_items_chat", "chat_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    chat_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("skill_chats.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # user|say|ask|steps|state|error
    data: Mapped[Any] = mapped_column(JsonType, nullable=False)
    by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    created_at: Mapped[datetime] = _now_col()


class SkillUsage(Base):
    """The model calls of one answer in a skill chat, counted while LUMINA works. The rows stay
    when someone throws the chat away: it has cost that money."""

    __tablename__ = "skill_usage"
    __table_args__ = (
        Index("ix_skill_usage_chat", "chat_id", "id"),
        Index("ix_skill_usage_created", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    chat_id: Mapped[uuid.UUID] = mapped_column(nullable=False)  # it may be gone
    # Filled in when the chat is thrown away: the name of its skill, and who started it.
    skill_name: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", server_default=""
    )
    started_by: Mapped[str] = mapped_column(
        String(80), nullable=False, default="", server_default=""
    )
    # What the answer was about: build | answers | files | message, or earlier for everything
    # before release 0.36. With "message", ``said`` is how the message begins.
    step: Mapped[str] = mapped_column(String(16), nullable=False)
    said: Mapped[str] = mapped_column(String(120), nullable=False, default="", server_default="")
    model_name: Mapped[str] = mapped_column(String(80), nullable=False)
    calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    cached_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    cost: Mapped[Any] = mapped_column(Numeric(14, 6), nullable=False, default=0)
    # The endpoint reported no cost for at least one call.
    cost_missing: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    created_at: Mapped[datetime] = _now_col()


class SkillStatus(StrEnum):
    draft = "draft"
    waiting = "waiting"
    rejected = "rejected"
    approved = "approved"


class SkillVersion(Base):
    """A version of the skill of a chat. Only an approved one gets into the project's bundle."""

    __tablename__ = "skill_versions"
    __table_args__ = (UniqueConstraint("chat_id", "number", name="uq_skill_versions_number"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    chat_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("skill_chats.id", ondelete="CASCADE"), nullable=False
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=SkillStatus.draft)
    use_when: Mapped[str] = mapped_column(Text, nullable=False)  # the agent decides by this line
    # [{title, numbered, lines: [{text, sources}]}], with a copy of what each source says.
    sections: Mapped[Any] = mapped_column(JsonType, nullable=False)
    # The same before the last change, to mark what is new in it.
    before: Mapped[Any | None] = mapped_column(JsonType, nullable=True)
    changed_by: Mapped[str] = mapped_column(String(80), nullable=False)
    changed_at: Mapped[datetime] = _now_col()
    note: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    sent_by: Mapped[str] = mapped_column(String(80), nullable=False, default="", server_default="")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[str] = mapped_column(
        String(80), nullable=False, default="", server_default=""
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    created_at: Mapped[datetime] = _now_col()


# --- Health: how long things take, and what works ------------------------------------------------


class WorkTime(Base):
    """Where the time of one piece of work went: a turn that ended with a reply or a failure, or
    files that couldn't be prepared (then there is no turn). Counted from the trace once it has
    ended (services/work_times.py). The parts never overlap, so together they are at most
    ``total_ms``; the time that people took for an answer is in none of them.
    """

    __tablename__ = "work_times"
    __table_args__ = (
        Index("ix_work_times_ended", "ended_at"),
        Index("ix_work_times_investigation", "investigation_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False
    )
    turn_id: Mapped[int | None] = mapped_column(
        ForeignKey("turns.id", ondelete="CASCADE"), unique=True, nullable=True
    )
    # The job that prepared the files, when that failed. Not a foreign key: only to count it once.
    job_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, nullable=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # TurnKind, or "files"
    model_name: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    # Why it failed (work_times.REASONS), empty when it didn't, and in whose words.
    reason: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    ended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    total_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    wait_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    files_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    index_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    model_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    tools_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    report_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


class StepTime(Base):
    """One tool call, one model call that got no answer (those with one are in
    :class:`ModelCall`), a test of a model that an admin started, or a model call of the skill
    builder. The trace has those of investigations too, but together with what they showed, so
    counting there would read all of it."""

    __tablename__ = "step_times"
    __table_args__ = (
        Index("ix_step_times_kind_created", "kind", "created_at"),
        Index("ix_step_times_investigation", "investigation_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # tool | model | model_test | skill_builder
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    investigation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)  # of the tool or the model
    ms: Mapped[int] = mapped_column(Integer, nullable=False)
    # Empty when it worked. Tools: "error" or "time" (stopped at the time limit). Models: the HTTP
    # status, or what kind of error it was.
    problem: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    created_at: Mapped[datetime] = _now_col()


class RequestTime(Base):
    """How long requests took in one quarter of an hour (lumina/meter.py): the pages and the API,
    MCP, the database, each Jira and RTC. There are too many to keep each one, and percentiles of
    percentiles are wrong, so this counts how many fell into each range of time."""

    __tablename__ = "request_times"

    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    kind: Mapped[str] = mapped_column(String(100), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False)
    failed: Mapped[int] = mapped_column(Integer, nullable=False)
    longest_ms: Mapped[float] = mapped_column(Double, nullable=False)
    ranges: Mapped[Any] = mapped_column(JsonType, nullable=False)  # {number of the range: count}


class HealthCheck(Base):
    """What LUMINA found when it looked at all its parts (services/health.py), every 5 minutes."""

    __tablename__ = "health_checks"
    __table_args__ = (Index("ix_health_checks_at", "at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = _now_col()
    # Empty where the server doesn't say it (it isn't Linux).
    cpu: Mapped[float | None] = mapped_column(Double, nullable=True)  # percent, since the last one
    memory: Mapped[float | None] = mapped_column(Double, nullable=True)  # percent
    busy: Mapped[int] = mapped_column(Integer, nullable=False)  # investigations at work
    connections: Mapped[int] = mapped_column(Integer, nullable=False)  # most since the last one
    disk_free: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # {id of the part: {"state", "since", "used"}}
    states: Mapped[Any] = mapped_column(JsonType, nullable=False)
    # What takes too long to find out each time someone opens the page.
    facts: Mapped[Any] = mapped_column(JsonType, nullable=False)
