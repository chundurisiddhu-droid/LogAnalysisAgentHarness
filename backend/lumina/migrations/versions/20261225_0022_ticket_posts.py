"""Post a report's summary to its Jira or RTC ticket (docs/06, "Comments that LUMINA writes").

A switch per connection, off, and which comments were written. Only adds, so an earlier release can
still run on it with LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md).

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "trackers",
        sa.Column("post_summaries", sa.Boolean(), server_default="false", nullable=False),
    )
    op.create_table(
        "ticket_posts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("tracker_type", sa.String(length=16), nullable=False),
        sa.Column("ticket_key", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("comment_id", sa.String(length=64), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("posted_by", sa.String(length=80), nullable=False),
        sa.Column("posted_by_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["report_id"], ["reports.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["posted_by_id"], ["people.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ticket_posts_report", "ticket_posts", ["report_id"])


def downgrade() -> None:
    op.drop_table("ticket_posts")
    op.drop_column("trackers", "post_summaries")
