"""Company sign-in: roles by person, whose a typed name is, whose an MCP key is (docs/15 F-37).

Only adds tables and an empty column, so a release that knows only 0013 can still run on it with
LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md). Release 0.16 doesn't know the roles: there
the passwords of the projects count again.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "person_roles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("given_by", sa.String(length=80), nullable=False),
        sa.Column(
            "given_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["person_id"], ["people.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "person_id",
            "project_id",
            name="uq_person_roles_person_project",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index("ix_person_roles_project_id", "person_roles", ["project_id"])
    op.create_table(
        "typed_names",
        sa.Column("key", sa.String(length=200), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("linked_by", sa.String(length=80), nullable=False),
        sa.Column(
            "linked_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["person_id"], ["people.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_index("ix_typed_names_person_id", "typed_names", ["person_id"])
    op.add_column("mcp_keys", sa.Column("person_id", sa.Uuid(), nullable=True))
    op.create_foreign_key("fk_mcp_keys_person_id", "mcp_keys", "people", ["person_id"], ["id"])


def downgrade() -> None:
    op.drop_constraint("fk_mcp_keys_person_id", "mcp_keys", type_="foreignkey")
    op.drop_column("mcp_keys", "person_id")
    op.drop_index("ix_typed_names_person_id", table_name="typed_names")
    op.drop_table("typed_names")
    op.drop_index("ix_person_roles_project_id", table_name="person_roles")
    op.drop_table("person_roles")
