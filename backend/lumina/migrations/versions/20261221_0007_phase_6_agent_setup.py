"""Phase 6: agent setup bundles and versions, script approvals, the Project Admin password,
test runs, the setup versions each turn used.

Only adds tables and nullable (or defaulted) columns, so a release that knows only 0006 can
still run on it with LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_configs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("scope", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column(
            "draft",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=True,
        ),
        sa.Column("draft_base", sa.Integer(), nullable=True),
        sa.Column("draft_by", sa.String(length=80), nullable=False),
        sa.Column("draft_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("live_number", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scope", name="agent_configs_scope_key"),
    )
    op.create_table(
        "agent_config_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("config_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column(
            "files",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_role", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["config_id"], ["agent_configs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_agent_config_versions_number",
        "agent_config_versions",
        ["config_id", "number"],
        unique=True,
        postgresql_where=sa.text("number IS NOT NULL"),
    )
    op.create_table(
        "script_approvals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("config_id", sa.Uuid(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("requested_by", sa.String(length=80), nullable=False),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("decided_by", sa.String(length=80), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["config_id"], ["agent_configs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("config_id", "path", "sha256", name="uq_script_approvals_content"),
    )
    op.add_column(
        "investigations",
        sa.Column("test_run", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column("investigations", sa.Column("test_of_id", sa.Uuid(), nullable=True))
    op.add_column("investigations", sa.Column("test_config_version_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "investigations_test_of_id_fkey",
        "investigations",
        "investigations",
        ["test_of_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "investigations_test_config_version_id_fkey",
        "investigations",
        "agent_config_versions",
        ["test_config_version_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "projects", sa.Column("admin_password_hash", sa.String(length=200), nullable=True)
    )
    op.add_column(
        "turns",
        sa.Column(
            "config_versions",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("turns", "config_versions")
    op.drop_column("projects", "admin_password_hash")
    op.drop_constraint(
        "investigations_test_config_version_id_fkey", "investigations", type_="foreignkey"
    )
    op.drop_constraint("investigations_test_of_id_fkey", "investigations", type_="foreignkey")
    op.drop_column("investigations", "test_config_version_id")
    op.drop_column("investigations", "test_of_id")
    op.drop_column("investigations", "test_run")
    op.drop_table("script_approvals")
    op.drop_index(
        "uq_agent_config_versions_number",
        table_name="agent_config_versions",
        postgresql_where=sa.text("number IS NOT NULL"),
    )
    op.drop_table("agent_config_versions")
    op.drop_table("agent_configs")
