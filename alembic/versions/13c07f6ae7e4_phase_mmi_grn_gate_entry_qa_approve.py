"""Phase MMI-GRN: Gate Entry → GRN → per-line QA approve

Wires the receiving flow per docs/mmi/grn/01.gate_entry_goods_receipt_api_docs.md
on top of the existing ``purchase.grn`` + ``grn_line`` tables
(rather than re-introducing parallel ``tbl_*`` tables — the V2D
convention is one ``purchase`` schema, multi-tenant via RLS).

Changes:

1. NEW ``purchase.gate_entry`` — security-gate arrival log
   keyed by tenant + a per-tenant unique ``number``. Receipt
   type discriminates COURIER / PERSON / GOODS. Optional FKs
   to ``core.plant`` (the receiving unit), ``partner.supplier``
   (when known), and a ``status`` workflow
   NEW → ACKNOWLEDGED → GRN_CREATED → CLOSED / CANCELLED.

2. NEW ``inv_grn_line_status`` enum (PENDING / ACCEPTED /
   REJECTED) + columns on ``purchase.grn_line``:
     · ``description``        — free-form line label (the
                                supplier's printed text on
                                the DC / invoice).
     · ``excess_qty``         — over-supply qty (qty_primary
                                − po_line.qty_remaining).
     · ``item_status``        — workflow per line.
     · ``inventory_txn_id``   — set on QA approve so the
                                line knows which RECEIPT
                                inventory_txn materialised
                                it.

3. ALTER ``purchase.grn`` — make ``purchase_order_id``
   nullable so direct GRNs (no PO upstream — courier
   samples, free issues, etc.) are representable; add
   ``gate_entry_id`` FK, ``supplier_reference``,
   ``dc_invoice_no``, ``invoice_date``,
   ``order_reference_no`` per the API spec.

4. ALTER ``purchase.grn_line`` — make ``po_line_id``
   nullable for the same reason.

Revision ID: 13c07f6ae7e4
Revises: 2fc00232908b
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg


revision: str = "13c07f6ae7e4"
down_revision: Union[str, Sequence[str], None] = "321a051eebae"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text(
        """
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'gate_entry_receipt_type') THEN
                CREATE TYPE gate_entry_receipt_type AS ENUM ('COURIER','PERSON','GOODS');
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'gate_entry_status') THEN
                CREATE TYPE gate_entry_status AS ENUM (
                    'NEW','ACKNOWLEDGED','GRN_CREATED','CLOSED','CANCELLED'
                );
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'grn_line_item_status') THEN
                CREATE TYPE grn_line_item_status AS ENUM (
                    'PENDING','ACCEPTED','REJECTED'
                );
            END IF;
        END $$;
        """
    ))

    receipt_type = pg.ENUM(name="gate_entry_receipt_type", create_type=False)
    gate_status = pg.ENUM(name="gate_entry_status", create_type=False)
    line_status = pg.ENUM(name="grn_line_item_status", create_type=False)

    # ------------------------------------------------------------------
    # purchase.gate_entry
    # ------------------------------------------------------------------
    op.create_table(
        "gate_entry",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("number", sa.String(length=64), nullable=False),
        sa.Column("entry_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("receipt_type", receipt_type, nullable=False, server_default="GOODS"),
        sa.Column("status", gate_status, nullable=False, server_default="NEW"),
        sa.Column("plant_id", sa.UUID(), nullable=True),
        sa.Column("supplier_id", sa.UUID(), nullable=True),
        sa.Column("supplier_customer", sa.String(length=200), nullable=True),
        sa.Column("bill_dc_da_no", sa.String(length=100), nullable=True),
        sa.Column("bill_date", sa.Date(), nullable=True),
        sa.Column("vehicle_no", sa.String(length=50), nullable=True),
        sa.Column("no_of_items", sa.Integer(), nullable=True),
        sa.Column("notes", sa.String(length=400), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_by_user_id", sa.UUID(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["plant_id"], ["core.plant.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["supplier_id"], ["partner.supplier.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["acknowledged_by_user_id"], ["core.user.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("tenant_id", "number", name="uq_purchase_gate_entry_number"),
        schema="purchase",
    )
    op.create_index(
        "ix_purchase_gate_entry_status", "gate_entry",
        ["tenant_id", "status"], schema="purchase",
    )
    op.create_index(
        "ix_purchase_gate_entry_entry_at", "gate_entry",
        ["tenant_id", "entry_at"], schema="purchase",
    )

    op.execute(sa.text(
        """
        ALTER TABLE purchase.gate_entry ENABLE ROW LEVEL SECURITY;
        CREATE POLICY gate_entry_rls ON purchase.gate_entry
            USING (tenant_id::text = current_setting('app.tenant_id', true))
            WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true));
        """
    ))

    # ------------------------------------------------------------------
    # purchase.grn — relax PO requirement + new linkage columns.
    # ------------------------------------------------------------------
    op.alter_column(
        "grn", "purchase_order_id", nullable=True, schema="purchase",
    )
    op.add_column(
        "grn",
        sa.Column("gate_entry_id", sa.UUID(), nullable=True),
        schema="purchase",
    )
    op.create_foreign_key(
        "fk_purchase_grn_gate_entry",
        "grn", "gate_entry",
        ["gate_entry_id"], ["id"],
        ondelete="SET NULL",
        source_schema="purchase", referent_schema="purchase",
    )
    op.add_column(
        "grn",
        sa.Column("supplier_reference", sa.String(length=100), nullable=True),
        schema="purchase",
    )
    op.add_column(
        "grn",
        sa.Column("dc_invoice_no", sa.String(length=100), nullable=True),
        schema="purchase",
    )
    op.add_column(
        "grn",
        sa.Column("invoice_date", sa.Date(), nullable=True),
        schema="purchase",
    )
    op.add_column(
        "grn",
        sa.Column("order_reference_no", sa.String(length=100), nullable=True),
        schema="purchase",
    )

    # ------------------------------------------------------------------
    # purchase.grn_line — relax po_line + line workflow.
    # ------------------------------------------------------------------
    op.alter_column(
        "grn_line", "po_line_id", nullable=True, schema="purchase",
    )
    op.add_column(
        "grn_line",
        sa.Column("description", sa.String(length=200), nullable=True),
        schema="purchase",
    )
    op.add_column(
        "grn_line",
        sa.Column("excess_qty", sa.Numeric(20, 6), nullable=True),
        schema="purchase",
    )
    op.add_column(
        "grn_line",
        sa.Column("item_status", line_status, nullable=False, server_default="PENDING"),
        schema="purchase",
    )
    op.add_column(
        "grn_line",
        sa.Column("inventory_txn_id", sa.UUID(), nullable=True),
        schema="purchase",
    )
    op.create_foreign_key(
        "fk_purchase_grn_line_txn",
        "grn_line", "inventory_txn",
        ["inventory_txn_id"], ["id"],
        ondelete="SET NULL",
        source_schema="purchase", referent_schema="inventory",
    )


def downgrade() -> None:
    bind = op.get_bind()

    op.drop_constraint("fk_purchase_grn_line_txn", "grn_line", schema="purchase")
    op.drop_column("grn_line", "inventory_txn_id", schema="purchase")
    op.drop_column("grn_line", "item_status", schema="purchase")
    op.drop_column("grn_line", "excess_qty", schema="purchase")
    op.drop_column("grn_line", "description", schema="purchase")
    op.alter_column("grn_line", "po_line_id", nullable=False, schema="purchase")

    op.drop_column("grn", "order_reference_no", schema="purchase")
    op.drop_column("grn", "invoice_date", schema="purchase")
    op.drop_column("grn", "dc_invoice_no", schema="purchase")
    op.drop_column("grn", "supplier_reference", schema="purchase")
    op.drop_constraint("fk_purchase_grn_gate_entry", "grn", schema="purchase")
    op.drop_column("grn", "gate_entry_id", schema="purchase")
    op.alter_column("grn", "purchase_order_id", nullable=False, schema="purchase")

    op.execute(sa.text("DROP POLICY IF EXISTS gate_entry_rls ON purchase.gate_entry"))
    op.drop_table("gate_entry", schema="purchase")

    for enum_name in (
        "grn_line_item_status", "gate_entry_status", "gate_entry_receipt_type",
    ):
        sa.Enum(name=enum_name).drop(bind, checkfirst=True)
