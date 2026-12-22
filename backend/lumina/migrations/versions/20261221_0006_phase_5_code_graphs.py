"""Phase 5: code graph versions, the Graph Manager password, graphs on investigations and
reports.

Only adds a table and nullable (or defaulted) columns, so a release that knows only 0005
can still run on it with LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "graph_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("upload_size", sa.BigInteger(), nullable=False),
        sa.Column("received", sa.BigInteger(), nullable=False),
        sa.Column("json_size", sa.BigInteger(), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("code_date", sa.Date(), nullable=False),
        sa.Column("software_version", sa.String(length=80), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("make_live_if_pass", sa.Boolean(), nullable=False),
        sa.Column("uploaded_by", sa.String(length=80), nullable=False),
        sa.Column("uploaded_role", sa.String(length=32), nullable=False),
        sa.Column("graphify_version", sa.String(length=40), nullable=False),
        sa.Column("built_at_commit", sa.String(length=80), nullable=False),
        sa.Column("result", sa.String(length=8), nullable=True),
        sa.Column(
            "checks",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "stats",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "diff",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=True,
        ),
        sa.Column(
            "progress",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("override_reason", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("live_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("live_by", sa.String(length=80), nullable=False),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.String(length=80), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "number", name="uq_graph_versions_number"),
    )
    op.create_index(
        "uq_graph_versions_live",
        "graph_versions",
        ["project_id"],
        unique=True,
        postgresql_where=sa.text("status = 'live'"),
    )
    op.add_column("investigations", sa.Column("graph_version_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "investigations_graph_version_id_fkey",
        "investigations",
        "graph_versions",
        ["graph_version_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "projects", sa.Column("graph_password_hash", sa.String(length=200), nullable=True)
    )
    op.add_column("reports", sa.Column("graph_version_id", sa.Uuid(), nullable=True))
    op.add_column("reports", sa.Column("graph_label", sa.Text(), server_default="", nullable=False))
    op.create_foreign_key(
        "reports_graph_version_id_fkey",
        "reports",
        "graph_versions",
        ["graph_version_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("reports_graph_version_id_fkey", "reports", type_="foreignkey")
    op.drop_column("reports", "graph_label")
    op.drop_column("reports", "graph_version_id")
    op.drop_column("projects", "graph_password_hash")
    op.drop_constraint("investigations_graph_version_id_fkey", "investigations", type_="foreignkey")
    op.drop_column("investigations", "graph_version_id")
    op.drop_index(
        "uq_graph_versions_live",
        table_name="graph_versions",
        postgresql_where=sa.text("status = 'live'"),
    )
    op.drop_table("graph_versions")
