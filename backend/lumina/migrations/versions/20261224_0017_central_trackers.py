"""Jira and RTC connections, kept once for all projects (docs/06, F-39).

Until now each project had its own tracker settings and login. They become connections that
projects point to. Projects with the same settings and the same login share one, so nobody has to
type a login again.

Only adds a table and empty columns. ``tracker_connections`` stays as it is, so a release that knows
only 0016 can still run on it with LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md). There,
projects have the settings from before this migration.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-24
"""

import json
import uuid
from collections.abc import Sequence
from contextlib import suppress
from itertools import chain, count
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

from lumina import secret_box
from lumina.config import get_settings

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
LABELS = {"jira": "Jira", "rtc": "RTC"}
SETTINGS = (
    "mode",
    "base_url",
    "auth_type",
    "username",
    "api_version",
    "verify_tls",
    "ca_bundle",
    "timeout_seconds",
    "extra",
)


def upgrade() -> None:
    op.create_table(
        "trackers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("tracker_type", sa.String(length=16), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=False),
        sa.Column("auth_type", sa.String(length=16), nullable=False),
        sa.Column("username", sa.String(length=200), nullable=False),
        sa.Column("secret_encrypted", sa.Text(), nullable=True),
        sa.Column("api_version", sa.String(length=16), nullable=False),
        sa.Column("verify_tls", sa.Boolean(), nullable=False),
        sa.Column("ca_bundle", sa.Text(), nullable=False),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False),
        sa.Column("extra", JSON, nullable=False),
        sa.Column("updated_by", sa.String(length=80), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("uq_trackers_name", "trackers", [sa.text("lower(name)")], unique=True)
    op.add_column("projects", sa.Column("tracker_id", sa.Uuid(), nullable=True))
    op.add_column("projects", sa.Column("ticket_prefixes", JSON, nullable=True))
    op.create_index("ix_projects_tracker_id", "projects", ["tracker_id"])
    op.create_foreign_key(
        "fk_projects_tracker_id",
        "projects",
        "trackers",
        ["tracker_id"],
        ["id"],
        ondelete="SET NULL",
    )
    _carry_over()


def _carry_over() -> None:
    """Make connections of the projects' own settings, and point the projects to them."""
    db = op.get_bind()
    home = context.config.attributes.get("home") or get_settings().home
    old, projects, trackers = _table("tracker_connections"), _table("projects"), _table("trackers")
    rows = db.execute(
        sa.select(old, projects.c.tracker_type, projects.c.name)
        .join(projects, projects.c.id == old.c.project_id)
        .where(projects.c.deleted_at.is_(None))
        .order_by(projects.c.created_at, projects.c.key)
    ).mappings()

    made: dict[Any, uuid.UUID] = {}
    names: set[str] = set()
    for row in rows.all():
        same = _same(row, home)
        if same not in made:
            made[same] = uuid.uuid4()
            name = _name(row, names)
            names.add(name.lower())
            db.execute(
                sa.insert(trackers).values(
                    id=made[same],
                    name=name,
                    tracker_type=row["tracker_type"],
                    secret_encrypted=row["secret_encrypted"],
                    updated_by=row["updated_by"],
                    updated_at=row["updated_at"],
                    **{key: row[key] for key in SETTINGS},
                )
            )
        db.execute(
            sa.update(projects)
            .where(projects.c.id == row["project_id"])
            .values(tracker_id=made[same], ticket_prefixes=row["ticket_prefixes"] or sa.null())
        )


def _table(name: str) -> sa.Table:
    """The table as it is at this moment, whatever ``models.py`` says in later releases."""
    return sa.Table(name, sa.MetaData(), autoload_with=op.get_bind(), resolve_fks=False)


def _same(row: Any, home: Path) -> Any:
    """Equal for the settings that can share one connection."""
    secret = row["secret_encrypted"]
    if row["mode"] == "demo" and not row["base_url"] and not secret:
        return (row["tracker_type"], "demo")
    if secret:
        # The same password is stored as another text each time it is encrypted. One that can't be
        # read can't be compared: it keeps a connection of its own.
        with suppress(secret_box.SecretUnreadable):
            secret = ("plain", secret_box.decrypt(home, secret))
    settings = {**{key: row[key] for key in SETTINGS}, "base_url": row["base_url"].rstrip("/")}
    return (row["tracker_type"], json.dumps(settings, sort_keys=True), secret)


def _name(row: Any, taken: set[str]) -> str:
    """Such as "RTC rtc.example.com". Another login on the same server gets the name of its first
    project behind it. The LUMINA Admin can change the names."""
    host = urlsplit(row["base_url"]).hostname or ""
    label = LABELS.get(row["tracker_type"], row["tracker_type"])
    base = f"{label} demo" if row["mode"] == "demo" else f"{label} {host}".strip()
    options = chain(
        [base[:80], f"{base[:47]} ({row['name'][:30]})"], (f"{base[:70]} {n}" for n in count(2))
    )
    return next(name for name in options if name.lower() not in taken)


def downgrade() -> None:
    op.drop_constraint("fk_projects_tracker_id", "projects", type_="foreignkey")
    op.drop_index("ix_projects_tracker_id", table_name="projects")
    op.drop_column("projects", "ticket_prefixes")
    op.drop_column("projects", "tracker_id")
    op.drop_index("uq_trackers_name", table_name="trackers")
    op.drop_table("trackers")
