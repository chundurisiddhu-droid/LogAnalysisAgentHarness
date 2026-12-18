"""Database tables for Phase 1: settings, admin sessions, models, projects, audit log."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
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
    """The agents users can pick (H-8, AT-8): RCA, or RCA + FTA. No FTA on its own."""

    rca = "rca"
    rca_fta = "rca_fta"


class ProjectStatus(StrEnum):
    active = "active"
    locked = "locked"  # no new investigations; reports stay readable
    deleted = "deleted"


class AdminRole(StrEnum):
    lumina_admin = "lumina_admin"
    # project_admin and graph_manager come with phases 6 and 5.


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
    """A signed-in admin. Only the SHA-256 of the token is stored."""

    __tablename__ = "admin_sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    actor_name: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = _now_col()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LlmModel(Base):
    """A model behind the company's LLM proxy, managed by the LUMINA Admin (AD-5, F-24)."""

    __tablename__ = "llm_models"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    deployment: Mapped[str] = mapped_column(String(200), nullable=False)
    context_window: Mapped[int] = mapped_column(Integer, nullable=False)
    # Context compaction limits (H-4): soft = ask the agent to compact, hard = compact anyway.
    soft_limit_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    hard_limit_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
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
    default_agent: Mapped[str] = mapped_column(String(16), nullable=False, default=AgentType.rca)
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

    default_model: Mapped[LlmModel | None] = relationship(lazy="joined")


class AuditEvent(Base):
    """Who changed what, and when (S-3). Before and after are JSON snapshots."""

    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_events_entity", "entity", "entity_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = _now_col()
    actor: Mapped[str] = mapped_column(String(80), nullable=False)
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
