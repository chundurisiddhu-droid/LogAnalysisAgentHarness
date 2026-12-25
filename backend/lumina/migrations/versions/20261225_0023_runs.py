"""More runs of one investigation: again with another model, and compared (docs/09).

Only adds nullable columns and columns with a default, so an earlier release can still run on it
with LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md). It shows each run as an investigation
of its own.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JsonType = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column("investigations", sa.Column("run_group_id", sa.Uuid(), nullable=True))
    op.add_column(
        "investigations",
        sa.Column("run_number", sa.Integer(), server_default="1", nullable=False),
    )
    op.add_column(
        "investigations",
        sa.Column("run_stands", sa.Boolean(), server_default="true", nullable=False),
    )
    op.add_column("investigations", sa.Column("run_from", JsonType, nullable=True))
    op.create_index(
        "uq_investigations_run", "investigations", ["run_group_id", "run_number"], unique=True
    )


def downgrade() -> None:
    op.drop_index("uq_investigations_run", table_name="investigations")
    for column in ("run_from", "run_stands", "run_number", "run_group_id"):
        op.drop_column("investigations", column)
