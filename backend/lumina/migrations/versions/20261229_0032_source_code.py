"""The source code for the agent (docs/21).

Two tables: what a LUMINA Admin decided for a project (``source_settings``, no row means that the
agent gets only the code graph, as before), and LUMINA's copies of the source code, one for each
version of the code graph (``source_copies``). Only adds, so an earlier release can still run on it
with LUMINA_ALLOW_NEWER_SCHEMA=true. It doesn't know the copies: they stay in the folders of the
graph versions.

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "source_settings",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("is_on", sa.Boolean(), nullable=False),
        sa.Column("folder", sa.Text(), nullable=False),
        sa.Column("left_out", JSON, nullable=False),
        sa.Column("changed_by", sa.String(length=80), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("project_id"),
    )
    op.create_table(
        "source_copies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("folder", sa.Text(), nullable=False),
        sa.Column("left_out", JSON, nullable=False),
        sa.Column("fits", sa.Boolean(), nullable=True),
        sa.Column("found", JSON, nullable=False),
        sa.Column("progress", JSON, nullable=False),
        sa.Column("error_kind", sa.String(length=16), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("asked_by", sa.String(length=80), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("copied_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["version_id"], ["graph_versions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_source_copies_project", "source_copies", ["project_id"])
    op.create_index("ix_source_copies_version", "source_copies", ["version_id"])
    op.create_index(
        "uq_source_copies_used",
        "source_copies",
        ["version_id"],
        unique=True,
        postgresql_where=sa.text("status = 'used'"),
    )


def downgrade() -> None:
    op.drop_table("source_copies")
    op.drop_table("source_settings")
