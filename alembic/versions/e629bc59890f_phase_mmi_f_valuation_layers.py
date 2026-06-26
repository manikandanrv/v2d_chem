"""Phase MMI-F: FIFO valuation layers + consumption ledger

Per-receipt valuation buckets that drain FIFO on issue. ``post_movement``
now auto-creates / consumes layers as a side effect:

  · RECEIPT      → create one ``valuation_layer`` row with
                   ``remaining_qty=receipt_qty`` and the caller's
                   ``unit_cost`` (default 0).
  · ISSUE        → consume layers oldest-first, writing one
                   ``valuation_layer_consumption`` row per layer
                   touched. Cumulative COGS = sum of those rows.
  · ADJUST > 0   → same as RECEIPT (positive adjustment is a new layer).
  · ADJUST < 0   → same as ISSUE (negative adjustment drains FIFO).
  · TRANSFER     → drains source layers FIFO, creates one fresh
                   layer at the destination with weighted-average
                   unit_cost from the consumed layers.

WEIGHTED_AVG and STANDARD enum values are reserved for forward-compat;
only FIFO is wired in MMI-F.

Tables:
  · ``inventory.valuation_layer`` — receipt-time bucket. Carries
    ``source_txn_id`` (the RECEIPT inventory_txn that created it).
    ``remaining_qty`` decremented on consumption; layer is
    considered exhausted at ``remaining_qty=0`` but kept for audit.
  · ``inventory.valuation_layer_consumption`` — one row per
    (consuming_txn, layer) pair. ``qty`` is how much of that
    issue's quantity came from this layer, ``unit_cost`` is the
    layer's snapshot, ``cogs_amount = qty * unit_cost``.

Enums (new):
  · ``inv_valuation_method`` — FIFO / WEIGHTED_AVG / STANDARD.

Revision ID: e629bc59890f
Revises: c5fec9a6dbee
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg


revision: str = "e629bc59890f"
down_revision: Union[str, Sequence[str], None] = "c5fec9a6dbee"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text(
        """
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_valuation_method') THEN
                CREATE TYPE inv_valuation_method AS ENUM (
                    'FIFO','WEIGHTED_AVG','STANDARD'
                );
            END IF;
        END $$;
        """
    ))

    val_method = pg.ENUM(name="inv_valuation_method", create_type=False)

    # --- inventory.valuation_layer --------------------------------------
    op.create_table(
        "valuation_layer",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("product_variant_id", sa.UUID(), nullable=False),
        sa.Column("location_id", sa.UUID(), nullable=False),
        sa.Column("lot_id", sa.UUID(), nullable=True),
        sa.Column("source_txn_id", sa.UUID(), nullable=False),
        sa.Column("receipt_qty", sa.Numeric(20, 6), nullable=False),
        sa.Column("remaining_qty", sa.Numeric(20, 6), nullable=False),
        sa.Column("unit_cost", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("currency_code", sa.String(length=10), nullable=False, server_default="INR"),
        sa.Column("valuation_method", val_method, nullable=False, server_default="FIFO"),
        sa.Column("primary_uom_id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["product_variant_id"], ["master.product_variant.id"], ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["location_id"], ["inventory.location.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["lot_id"], ["inventory.lot.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["source_txn_id"], ["inventory.inventory_txn.id"], ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["primary_uom_id"], ["core.uom.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "receipt_qty > 0 AND remaining_qty >= 0 AND remaining_qty <= receipt_qty",
            name="ck_inventory_valuation_layer_qtys",
        ),
        sa.CheckConstraint("unit_cost >= 0", name="ck_inventory_valuation_layer_cost"),
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_valuation_layer_fifo",
        "valuation_layer",
        ["tenant_id", "product_variant_id", "location_id", "created_at"],
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_valuation_layer_open",
        "valuation_layer",
        ["tenant_id", "product_variant_id", "location_id"],
        postgresql_where=sa.text("remaining_qty > 0"),
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_valuation_layer_source",
        "valuation_layer", ["tenant_id", "source_txn_id"], schema="inventory",
    )

    # --- inventory.valuation_layer_consumption --------------------------
    op.create_table(
        "valuation_layer_consumption",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("valuation_layer_id", sa.UUID(), nullable=False),
        sa.Column("consuming_txn_id", sa.UUID(), nullable=False),
        sa.Column("qty", sa.Numeric(20, 6), nullable=False),
        sa.Column("unit_cost", sa.Numeric(20, 6), nullable=False),
        sa.Column("cogs_amount", sa.Numeric(20, 6), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["valuation_layer_id"], ["inventory.valuation_layer.id"], ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["consuming_txn_id"], ["inventory.inventory_txn.id"], ondelete="CASCADE",
        ),
        sa.CheckConstraint("qty > 0 AND unit_cost >= 0 AND cogs_amount >= 0",
                           name="ck_inventory_valuation_consumption_qtys"),
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_valuation_consumption_txn",
        "valuation_layer_consumption",
        ["tenant_id", "consuming_txn_id"],
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_valuation_consumption_layer",
        "valuation_layer_consumption",
        ["tenant_id", "valuation_layer_id"],
        schema="inventory",
    )

    # --- RLS -----------------------------------------------------------
    for table in ("valuation_layer", "valuation_layer_consumption"):
        op.execute(sa.text(
            f"""
            ALTER TABLE inventory.{table} ENABLE ROW LEVEL SECURITY;
            CREATE POLICY {table}_rls ON inventory.{table}
                USING (tenant_id::text = current_setting('app.tenant_id', true))
                WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true));
            """
        ))


def downgrade() -> None:
    bind = op.get_bind()
    for table in ("valuation_layer_consumption", "valuation_layer"):
        op.execute(sa.text(f"DROP POLICY IF EXISTS {table}_rls ON inventory.{table}"))
        op.drop_table(table, schema="inventory")
    sa.Enum(name="inv_valuation_method").drop(bind, checkfirst=True)
