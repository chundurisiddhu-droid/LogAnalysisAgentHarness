"""A tag on tickets whose analysis is done (docs/06, "The tag on analysed tickets", F-47).

The tag of each project and whether LUMINA adds it by itself, both off, and what became of it for
each report. Only adds, so an earlier release can still run on it with
LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md).

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column("ticket_tag", sa.String(length=100), server_default="", nullable=False),
    )
    op.add_column(
        "projects",
        sa.Column("auto_tag", sa.Boolean(), server_default="false", nullable=False),
    )
    op.create_table(
        "ticket_tags",
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("tracker_type", sa.String(length=16), nullable=False),
        sa.Column("ticket_key", sa.String(length=64), nullable=False),
        sa.Column("tag", sa.String(length=100), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("added_by", sa.String(length=80), nullable=False),
        sa.Column("added_by_id", sa.Uuid(), nullable=True),
        sa.Column(
            "at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["report_id"], ["reports.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["added_by_id"], ["people.id"]),
        sa.PrimaryKeyConstraint("report_id"),
    )


def downgrade() -> None:
    op.drop_table("ticket_tags")
    op.drop_column("projects", "auto_tag")
    op.drop_column("projects", "ticket_tag")
