"""The Health page of LUMINA Admin (docs/07, F-50).

How long each step takes, how long requests take, and what LUMINA finds when it looks at all its
parts every 5 minutes. The steps of the last 60 days are filled in from the trace, so the page has
numbers at once; LUMINA adds up the investigations of that time by itself after the start. Only
adds, so an earlier release can still run on it with LUMINA_ALLOW_NEWER_SCHEMA=true (see
docs/14-roadmap.md).

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "work_times",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("investigation_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.BigInteger(), nullable=True),
        sa.Column("job_id", sa.BigInteger(), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("model_name", sa.String(length=80), nullable=False),
        sa.Column("reason", sa.String(length=16), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("total_ms", sa.BigInteger(), nullable=False),
        sa.Column("wait_ms", sa.BigInteger(), nullable=False),
        sa.Column("files_ms", sa.BigInteger(), nullable=False),
        sa.Column("index_ms", sa.BigInteger(), nullable=False),
        sa.Column("model_ms", sa.BigInteger(), nullable=False),
        sa.Column("tools_ms", sa.BigInteger(), nullable=False),
        sa.Column("report_ms", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(["investigation_id"], ["investigations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["turn_id"], ["turns.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("turn_id"),
        sa.UniqueConstraint("job_id"),
    )
    op.create_index("ix_work_times_ended", "work_times", ["ended_at"])
    op.create_index("ix_work_times_investigation", "work_times", ["investigation_id"])

    op.create_table(
        "step_times",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("investigation_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("ms", sa.Integer(), nullable=False),
        sa.Column("problem", sa.String(length=40), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["investigation_id"], ["investigations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    # In the words of trace.py. Only the last 60 days: the page shows 30, beside the 30 before.
    op.execute(
        """
        INSERT INTO step_times (kind, investigation_id, name, ms, problem, created_at)
        SELECT CASE kind WHEN 'tool_result' THEN 'tool' ELSE 'model' END,
               investigation_id,
               left(coalesce(data->>'name', data->>'model', '?'), 80),
               least(coalesce((data->>'ms')::numeric, 0), 2147483647)::int,
               CASE
                   WHEN kind = 'model_call_failed' THEN left(coalesce(
                       nullif(data->>'status', ''),
                       nullif(split_part(coalesce(data->>'error', ''), ':', 1), ''),
                       'error'), 40)
                   WHEN data->>'error' = 'true' THEN 'error'
                   WHEN data->>'preview' LIKE 'Stopped after %' THEN 'time'
                   ELSE ''
               END,
               created_at
        FROM events
        WHERE kind IN ('tool_result', 'model_call_failed')
          AND created_at >= now() - interval '61 days'
        ORDER BY id
        """
    )
    op.create_index("ix_step_times_kind_created", "step_times", ["kind", "created_at"])
    op.create_index("ix_step_times_investigation", "step_times", ["investigation_id"])

    op.create_table(
        "request_times",
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(length=100), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column("longest_ms", sa.Double(), nullable=False),
        sa.Column("ranges", JSON, nullable=False),
        sa.PrimaryKeyConstraint("at", "kind"),
    )
    op.create_table(
        "health_checks",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column(
            "at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("cpu", sa.Double(), nullable=True),
        sa.Column("memory", sa.Double(), nullable=True),
        sa.Column("busy", sa.Integer(), nullable=False),
        sa.Column("connections", sa.Integer(), nullable=False),
        sa.Column("disk_free", sa.BigInteger(), nullable=False),
        sa.Column("states", JSON, nullable=False),
        sa.Column("facts", JSON, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_health_checks_at", "health_checks", ["at"])
    op.create_index("ix_model_calls_created", "model_calls", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_model_calls_created", table_name="model_calls")
    op.drop_table("health_checks")
    op.drop_table("request_times")
    op.drop_table("step_times")
    op.drop_table("work_times")
