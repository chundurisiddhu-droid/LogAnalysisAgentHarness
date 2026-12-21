"""Phase 8: MCP keys (one per person, made by the LUMINA Admin) and where an investigation
was started (the web app or MCP).

Only adds a table and a defaulted column, so a release that knows only 0007 can still run
on it with LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "mcp_keys",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_name", sa.String(length=80), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("prefix", sa.String(length=16), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.String(length=80), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.add_column(
        "investigations",
        sa.Column("started_via", sa.String(length=8), server_default="ui", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("investigations", "started_via")
    op.drop_table("mcp_keys")
