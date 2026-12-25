"""An ID and a password for each LUMINA Admin, Project Admin and Graph Manager (docs/15 F-40).

Until now each role had one password that everyone with that role shared. They become logins that
work with the password from before, so that an update locks nobody out:

    LUMINA Admin                     the ID  admin
    Project Admin of the project KEY the ID  key-admin
    Graph Manager of the project KEY the ID  key-graph

They are marked as shared. The LUMINA Admin gives people their own and then removes these.

Only adds a table, an empty column and rows in tables that 0017 knows. The old passwords stay where
they are, so a release that knows only 0017 can still run on it with
LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md). There, the passwords from before count.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-25
"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ISSUER = "lumina"
MADE_BY = "update to 0.21"


def upgrade() -> None:
    op.create_table(
        "logins",
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("login_id", sa.String(length=80), nullable=False),
        sa.Column("password_hash", sa.String(length=200), nullable=False),
        sa.Column("shared", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("must_change", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["person_id"], ["people.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("person_id"),
        sa.UniqueConstraint("login_id"),
    )
    op.add_column("admin_sessions", sa.Column("person_id", sa.Uuid(), nullable=True))
    op.create_index("ix_admin_sessions_person_id", "admin_sessions", ["person_id"])
    op.create_foreign_key(
        "fk_admin_sessions_person_id",
        "admin_sessions",
        "people",
        ["person_id"],
        ["id"],
        ondelete="CASCADE",
    )
    _carry_over()


def _carry_over() -> None:
    """Make logins of the shared passwords."""
    db = op.get_bind()
    settings, projects = _table("app_settings"), _table("projects")
    stored = db.scalar(sa.select(settings.c.value).where(settings.c.key == "lumina_admin_password"))
    if stored and stored.get("hash"):
        _make("admin", "LUMINA Admin", stored["hash"], "lumina_admin")
    rows = db.execute(
        sa.select(projects).where(projects.c.deleted_at.is_(None)).order_by(projects.c.key)
    ).mappings()
    for row in rows.all():
        key = row["key"].lower()
        for hashed, login_id, title, role in (
            (row["admin_password_hash"], f"{key}-admin", "Project Admin", "project_admin"),
            (row["graph_password_hash"], f"{key}-graph", "Graph Manager", "graph_manager"),
        ):
            if hashed:
                _make(login_id, f"{title} of {row['name']}"[:80], hashed, role, row["id"])


def _make(
    login_id: str, name: str, hashed: str, role: str, project_id: uuid.UUID | None = None
) -> None:
    db, person_id = op.get_bind(), uuid.uuid4()
    db.execute(
        sa.insert(_table("people")).values(
            id=person_id, issuer=ISSUER, subject=str(person_id), name=name
        )
    )
    db.execute(
        sa.insert(_table("logins")).values(
            person_id=person_id,
            login_id=login_id,
            password_hash=hashed,
            shared=True,
            created_by=MADE_BY,
        )
    )
    db.execute(
        sa.insert(_table("person_roles")).values(
            id=uuid.uuid4(),
            person_id=person_id,
            project_id=project_id,
            role=role,
            given_by=MADE_BY,
        )
    )


def _table(name: str) -> sa.Table:
    """The table as it is at this moment, whatever ``models.py`` says in later releases."""
    return sa.Table(name, sa.MetaData(), autoload_with=op.get_bind(), resolve_fks=False)


def downgrade() -> None:
    # The people stay: the audit log may point to them, and without a login they can do nothing.
    people, roles = _table("people"), _table("person_roles")
    local = sa.select(people.c.id).where(people.c.issuer == ISSUER)
    op.get_bind().execute(sa.delete(roles).where(roles.c.person_id.in_(local)))
    op.drop_constraint("fk_admin_sessions_person_id", "admin_sessions", type_="foreignkey")
    op.drop_index("ix_admin_sessions_person_id", table_name="admin_sessions")
    op.drop_column("admin_sessions", "person_id")
    op.drop_table("logins")
