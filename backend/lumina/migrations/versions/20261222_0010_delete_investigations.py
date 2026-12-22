"""Freeing the disk: who deleted an investigation's log files, and when.

Also indexes the columns that PostgreSQL looks through when an investigation is deleted (it
follows every foreign key, and without an index it reads the whole table for each turn) and
when LUMINA asks whether a stored file is still used.

Only adds nullable columns and indexes. A release that knows only 0009 can still run on it
with LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md), but it doesn't know that an
investigation's files are gone and would let people continue it without its logs.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEXES = (
    ("ix_investigations_test_of", "investigations", "test_of_id"),
    ("ix_investigation_files_investigation", "investigation_files", "investigation_id"),
    ("ix_investigation_files_sha256", "investigation_files", "sha256"),
    ("ix_ticket_attachments_sha256", "ticket_attachments", "sha256"),
    ("ix_uploads_sha256", "uploads", "sha256"),
    ("ix_events_turn", "events", "turn_id"),
    ("ix_questions_investigation", "questions", "investigation_id"),
    ("ix_questions_turn", "questions", "turn_id"),
    ("ix_model_calls_turn", "model_calls", "turn_id"),
    ("ix_output_checks_turn", "output_checks", "turn_id"),
    ("ix_reports_turn", "reports", "turn_id"),
)


def upgrade() -> None:
    op.add_column(
        "investigations", sa.Column("files_deleted_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "investigations", sa.Column("files_deleted_by", sa.String(length=80), nullable=True)
    )
    for name, table, column in INDEXES:
        op.create_index(name, table, [column])


def downgrade() -> None:
    for name, table, _ in reversed(INDEXES):
        op.drop_index(name, table_name=table)
    op.drop_column("investigations", "files_deleted_by")
    op.drop_column("investigations", "files_deleted_at")
