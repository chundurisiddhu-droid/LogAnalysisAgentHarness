"""Several versions of a project's code graph live at the same time (docs/08, F-57).

Which versions people can choose besides the live one, the software versions that a ticket names,
and those that the logs of an investigation are from. Switched off at first (``app_settings``, key
``graph_choice``), and then nothing reads or fills these columns. Only adds, so an earlier release
can still run on it with LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md): it uses the live
version, which is the default of the versions that people can choose.

Revision ID: 0034
Revises: 0032
Create Date: 2026-12-31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0034"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "graph_versions",
        sa.Column("offered", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column("tickets", sa.Column("versions", postgresql.JSONB(), nullable=True))
    op.add_column("investigations", sa.Column("logs_versions", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("investigations", "logs_versions")
    op.drop_column("tickets", "versions")
    op.drop_column("graph_versions", "offered")
