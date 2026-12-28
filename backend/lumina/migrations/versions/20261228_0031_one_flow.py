"""One flow in place of the choice between RCA, RCA + FTA and FTA (docs/16).

A project's switch "People may pick an older agent", off at first. New investigations have the
agent ``flow``; those of earlier releases keep theirs. Only adds, so an earlier release can still
run on it with LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md).

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column("agent_choice", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("projects", "agent_choice")
