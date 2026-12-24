"""People: for company sign-in later (docs/15 F-37), and who is behind a recorded name.

Only adds a table and nullable columns, so a release that knows only 0011 can still run on it
with LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md). The table stays empty and the
columns stay NULL until company sign-in exists. Rows from before keep the typed name alone.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# table, new column (each beside the name it belongs to)
LINKS = (
    ("audit_events", "actor_id"),
    ("investigations", "started_by_id"),
    ("turns", "requested_by_id"),
    ("questions", "answered_by_id"),
    ("report_views", "viewer_id"),
)


def upgrade() -> None:
    op.create_table(
        "people",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("issuer", sa.String(length=500), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("email", sa.String(length=320), server_default="", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_sign_in_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("blocked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("blocked_by", sa.String(length=80), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("issuer", "subject", name="uq_people_issuer_subject"),
    )
    for table, column in LINKS:
        op.add_column(table, sa.Column(column, sa.Uuid(), nullable=True))
        op.create_foreign_key(f"fk_{table}_{column}", table, "people", [column], ["id"])


def downgrade() -> None:
    for table, column in reversed(LINKS):
        op.drop_constraint(f"fk_{table}_{column}", table, type_="foreignkey")
        op.drop_column(table, column)
    op.drop_table("people")
