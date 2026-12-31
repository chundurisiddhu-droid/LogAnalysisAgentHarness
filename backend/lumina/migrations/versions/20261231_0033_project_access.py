"""Asking for access to a project (docs/15 F-56).

One table: who asked for which project, why, and who answered. The access itself is a role in
``person_roles``, which gets a new value (``user``) and no new column. Only adds, so an earlier
release can still run on it with LUMINA_ALLOW_NEWER_SCHEMA=true. It doesn't know the role User:
deploy/release/INSTALL.md says what to do first.

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "access_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column(
            "asked_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.String(length=80), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["person_id"], ["people.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_access_requests_waiting",
        "access_requests",
        ["person_id", "project_id"],
        unique=True,
        postgresql_where=sa.text("status = 'waiting'"),
    )
    op.create_index(
        "ix_access_requests_project_status", "access_requests", ["project_id", "status"]
    )
    op.create_index(
        "ix_access_requests_status_decided", "access_requests", ["status", "decided_at"]
    )


def downgrade() -> None:
    op.drop_table("access_requests")
    op.execute("DELETE FROM person_roles WHERE role = 'user'")
