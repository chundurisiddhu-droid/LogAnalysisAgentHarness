"""The effort level of a model (docs/07, "Models", F-48).

How long a model thinks before it answers, set by the LUMINA Admin; empty means the model's own
default. Only adds, so an earlier release can still run on it with
LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md).

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "llm_models",
        sa.Column("effort", sa.String(length=8), server_default="", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("llm_models", "effort")
