"""Zips that were split into parts, on tickets and as uploads (docs/06, "Split zips").

What the download of a ticket's attachment was put together from, what an upload consists of, and
why an upload failed. Only adds, so an earlier release can still run on it with
LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md): it shows each part as a file of its own
again, and a zip that was put together before stays usable.

Revision ID: 0035
Revises: 0034
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ticket_attachments", sa.Column("parts", postgresql.JSONB(), nullable=True))
    op.add_column("uploads", sa.Column("parts", postgresql.JSONB(), nullable=True))
    op.add_column("uploads", sa.Column("error", sa.Text(), server_default="", nullable=False))


def downgrade() -> None:
    op.drop_column("uploads", "error")
    op.drop_column("uploads", "parts")
    op.drop_column("ticket_attachments", "parts")
