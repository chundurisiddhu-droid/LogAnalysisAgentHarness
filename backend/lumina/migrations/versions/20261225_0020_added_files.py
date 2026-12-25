"""Files that are added to an investigation that already exists.

``investigation_files`` says which turn a file came with, who added it, for which missing item of
the report, and when the agent was told. All of it is empty for the files an investigation
started with, and so for every file of earlier releases.

Only adds nullable columns, so a release that knows only 0019 can still run on it with
LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md). It treats added files like the others; one
that was added but not yet read by the agent would stay unread there.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "investigation_files"
TURN = "fk_investigation_files_turn"
TOLD = "fk_investigation_files_told_turn"
PERSON = "fk_investigation_files_added_by"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("turn_id", sa.BigInteger(), nullable=True))
    op.add_column(TABLE, sa.Column("added_by", sa.String(length=80), nullable=True))
    op.add_column(TABLE, sa.Column("added_by_id", sa.Uuid(), nullable=True))
    op.add_column(TABLE, sa.Column("added_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(TABLE, sa.Column("gap", sa.Text(), nullable=True))
    op.add_column(TABLE, sa.Column("told_turn_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(TURN, TABLE, "turns", ["turn_id"], ["id"], ondelete="CASCADE")
    op.create_foreign_key(TOLD, TABLE, "turns", ["told_turn_id"], ["id"], ondelete="SET NULL")
    op.create_foreign_key(PERSON, TABLE, "people", ["added_by_id"], ["id"])
    op.create_index("ix_investigation_files_turn", TABLE, ["turn_id"])
    op.create_index("ix_investigation_files_told_turn", TABLE, ["told_turn_id"])


def downgrade() -> None:
    op.drop_index("ix_investigation_files_told_turn", TABLE)
    op.drop_index("ix_investigation_files_turn", TABLE)
    for name in (PERSON, TOLD, TURN):
        op.drop_constraint(name, TABLE, type_="foreignkey")
    for column in ("told_turn_id", "gap", "added_at", "added_by_id", "added_by", "turn_id"):
        op.drop_column(TABLE, column)
