"""The good run: a log of the same steps from a run that worked.

``investigation_files`` says which files people marked as a good run, and what the agent was told
about it last. Files of earlier releases are not marked.

Only adds two columns with a default, so a release that knows only the revision before can still run
on it with LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md). It reads a good run like any
other log.

Revision ID: 0024
Revises: 0021
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "investigation_files"
COLUMNS = ("good_run", "told_good_run")


def upgrade() -> None:
    for name in COLUMNS:
        op.add_column(
            TABLE, sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    for name in reversed(COLUMNS):
        op.drop_column(TABLE, name)
