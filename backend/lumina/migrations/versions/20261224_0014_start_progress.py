"""The start of an investigation: how far preparing, indexing and building the agent are.

Only adds a nullable column, so a release that knows only 0013 can still run on it with
LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md). Investigations from before stay empty: the
web app then shows no start screen for them.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.add_column("investigations", sa.Column("start_progress", JSON_TYPE, nullable=True))


def downgrade() -> None:
    op.drop_column("investigations", "start_progress")
