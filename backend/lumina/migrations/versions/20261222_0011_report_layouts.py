"""Report layouts: the team's own HTML templates for reports, and which one a report used.

Only adds a table and columns with a default, so a release that knows only 0010 can still run
on it with LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md). It then makes reports in
LUMINA's own layout.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "report_layouts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("filename", sa.String(length=200), nullable=False),
        sa.Column("html", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("scripts", sa.Boolean(), nullable=False),
        sa.Column("checks", JSON, nullable=False),
        sa.Column("uploaded_by", sa.String(length=80), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("number", name="uq_report_layouts_number"),
    )
    op.add_column("reports", sa.Column("layout_id", sa.Uuid(), nullable=True))
    op.add_column(
        "reports", sa.Column("layout_label", sa.Text(), server_default="", nullable=False)
    )
    op.add_column(
        "reports", sa.Column("scripts", sa.Boolean(), server_default="false", nullable=False)
    )
    op.create_foreign_key(
        "fk_reports_layout", "reports", "report_layouts", ["layout_id"], ["id"], ondelete="SET NULL"
    )


def downgrade() -> None:
    op.drop_constraint("fk_reports_layout", "reports", type_="foreignkey")
    op.drop_column("reports", "scripts")
    op.drop_column("reports", "layout_label")
    op.drop_column("reports", "layout_id")
    op.drop_table("report_layouts")
