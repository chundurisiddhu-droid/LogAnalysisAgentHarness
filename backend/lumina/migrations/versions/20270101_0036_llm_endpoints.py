"""Several LLM endpoints instead of one LLM proxy (docs/09, F-64).

Until now all models were called at one address, the setting ``llm_proxy``. It becomes the first
endpoint, with its key, and every model that isn't a demo one belongs to it. So nobody has to enter
anything again.

Only adds, so a release that knows only 0035 can still run on it with
LUMINA_ALLOW_NEWER_SCHEMA=true (see docs/14-roadmap.md). The setting ``llm_proxy`` stays for that:
there, all models are called at the address from before this migration, also those that were added
for another endpoint since. When the key of the first endpoint changes, its old copy goes
(``services/llm_endpoints.py``).

Revision ID: 0036
Revises: 0035
Create Date: 2027-01-01
"""

import uuid
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
NAME = "Company LLM proxy"
# What a setting had that was never saved with this field (harness/config.py in 0.47).
BEFORE: dict[str, Any] = {
    "api_style": "azure",
    "base_url": "",
    "api_version": "2024-10-21",
    "key_encrypted": None,
    "cost_field": "cost",
    "cost_header": "",
    "verify_tls": True,
    "ca_bundle": "",
    "timeout_seconds": 300,
    "extra_headers": {},
}


def upgrade() -> None:
    op.create_table(
        "llm_endpoints",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("api_style", sa.String(length=16), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=False),
        sa.Column("api_version", sa.String(length=40), nullable=False),
        sa.Column("key_encrypted", sa.Text(), nullable=True),
        sa.Column("cost_field", sa.String(length=100), nullable=False),
        sa.Column("cost_header", sa.String(length=100), nullable=False),
        sa.Column("verify_tls", sa.Boolean(), nullable=False),
        sa.Column("ca_bundle", sa.Text(), nullable=False),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False),
        sa.Column("extra_headers", JSON, nullable=False),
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
    op.create_index("uq_llm_endpoints_name", "llm_endpoints", [sa.text("lower(name)")], unique=True)
    op.add_column("llm_models", sa.Column("endpoint_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_llm_models_endpoint_id", "llm_models", "llm_endpoints", ["endpoint_id"], ["id"]
    )
    if not context.is_offline_mode():
        _take_over(op.get_bind())


def _take_over(db: sa.Connection) -> None:
    settings = sa.table(
        "app_settings", sa.column("key"), sa.column("value", JSON), sa.column("updated_at")
    )
    row = db.execute(
        sa.select(settings.c.value, settings.c.updated_at).where(settings.c.key == "llm_proxy")
    ).first()
    if row is None or not isinstance(row.value, dict):
        return
    values = {key: row.value.get(key, default) for key, default in BEFORE.items()}
    if not values["base_url"] and not values["key_encrypted"]:
        return  # nobody has set it up yet
    endpoints = sa.table(
        "llm_endpoints",
        sa.column("id", sa.Uuid()),
        sa.column("name"),
        *(sa.column(key) for key in BEFORE if key != "extra_headers"),
        sa.column("extra_headers", JSON),
        sa.column("updated_by"),
        sa.column("updated_at"),
    )
    endpoint_id = uuid.uuid4()
    db.execute(
        sa.insert(endpoints).values(
            id=endpoint_id, name=NAME, updated_by="", updated_at=row.updated_at, **values
        )
    )
    models = sa.table("llm_models", sa.column("provider"), sa.column("endpoint_id", sa.Uuid()))
    db.execute(
        sa.update(models).where(models.c.provider == "proxy").values(endpoint_id=endpoint_id)
    )


def downgrade() -> None:
    op.drop_constraint("fk_llm_models_endpoint_id", "llm_models", type_="foreignkey")
    op.drop_column("llm_models", "endpoint_id")
    op.drop_index("uq_llm_endpoints_name", table_name="llm_endpoints")
    op.drop_table("llm_endpoints")
