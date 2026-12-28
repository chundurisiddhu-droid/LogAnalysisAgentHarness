"""The skill builder: the model of a chat, and what each answer used (docs/20, F-51).

``skill_usage`` has the calls, tokens and cost of each answer. What the chats had used before is
copied into one row per chat, so nothing is missing in the numbers. Only adds, so an earlier
release can still run on it with LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md).

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "skill_usage",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("chat_id", sa.Uuid(), nullable=False),
        sa.Column("skill_name", sa.String(length=64), server_default="", nullable=False),
        sa.Column("started_by", sa.String(length=80), server_default="", nullable=False),
        sa.Column("step", sa.String(length=16), nullable=False),
        sa.Column("said", sa.String(length=120), server_default="", nullable=False),
        sa.Column("model_name", sa.String(length=80), nullable=False),
        sa.Column("calls", sa.Integer(), nullable=False),
        sa.Column("input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cached_tokens", sa.BigInteger(), nullable=False),
        sa.Column("output_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cost", sa.Numeric(precision=14, scale=6), nullable=False),
        sa.Column("cost_missing", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_skill_usage_chat", "skill_usage", ["chat_id", "id"])
    op.create_index("ix_skill_usage_created", "skill_usage", ["created_at"])
    op.execute(
        "INSERT INTO skill_usage (project_id, chat_id, step, model_name, calls, input_tokens, "
        "cached_tokens, output_tokens, cost, cost_missing, created_at) "
        "SELECT project_id, id, 'earlier', model_name, model_calls, input_tokens, 0, "
        "output_tokens, cost, cost_missing, updated_at FROM skill_chats WHERE model_calls > 0"
    )
    for table, column in (("projects", "skill_model_id"), ("skill_chats", "model_id")):
        op.add_column(table, sa.Column(column, sa.Uuid(), nullable=True))
        op.create_foreign_key(
            f"fk_{table}_{column}", table, "llm_models", [column], ["id"], ondelete="SET NULL"
        )


def downgrade() -> None:
    for table, column in (("skill_chats", "model_id"), ("projects", "skill_model_id")):
        op.drop_constraint(f"fk_{table}_{column}", table, type_="foreignkey")
        op.drop_column(table, column)
    op.drop_table("skill_usage")
