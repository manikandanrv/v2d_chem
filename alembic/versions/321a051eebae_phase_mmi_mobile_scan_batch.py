"""Phase MMI-MOBILE: scan batch idempotency table

A retrying mobile client (the Flutter offline queue drains its
sqflite-backed pending table on every connectivity change) can
re-POST a scan action that the server already processed. To
dedup we record one ``inventory.scan_idempotency`` row per
``(tenant, idempotency_key)`` carrying the cached response;
replays return the same response without re-executing.

TTL is 24 hours — older rows are deleted by a periodic
sweep (out of scope this phase; a cron / pg_cron job will
land later). Until then the row count grows linearly with
unique scan actions; a partial index on the TTL column keeps
lookups cheap.

Revision ID: 321a051eebae
Revises: 6b98a445a27c
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "321a051eebae"
down_revision: Union[str, Sequence[str], None] = "6b98a445a27c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "scan_idempotency",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        # Response JSON snapshot so replays can short-circuit
        # without re-executing the underlying action.
        sa.Column(
            "response_json",
            sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql"),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("status_code", sa.Integer(), nullable=False, server_default="200"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        # expires_at lets the sweep job target stale rows cheaply.
        sa.Column(
            "expires_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now() + interval '24 hours'"),
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.UniqueConstraint(
            "tenant_id", "idempotency_key",
            name="uq_inventory_scan_idempotency_key",
        ),
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_scan_idempotency_expires",
        "scan_idempotency",
        ["expires_at"],
        schema="inventory",
    )

    op.execute(sa.text(
        """
        ALTER TABLE inventory.scan_idempotency ENABLE ROW LEVEL SECURITY;
        CREATE POLICY scan_idempotency_rls ON inventory.scan_idempotency
            USING (tenant_id::text = current_setting('app.tenant_id', true))
            WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true));
        """
    ))


def downgrade() -> None:
    op.execute(sa.text(
        "DROP POLICY IF EXISTS scan_idempotency_rls ON inventory.scan_idempotency"
    ))
    op.drop_table("scan_idempotency", schema="inventory")
