"""Phase MMI-D: stock adjustment + wastage doc workflow

Adds the formal Stock-Adjustment document on top of the MMI-A
inventory foundation. Wastage Declarations share the same
physical table — they are an ``adjustment_type=WASTAGE`` filter
on top of the same workflow + side effects (two API surfaces,
one schema).

Tables:
  · ``inventory.stock_adjustment_doc`` — header: number,
    adjustment_type (STOCK_VARIANCE / WASTAGE / EXPIRY / DAMAGE
    / EXCESS / SHORTAGE), location, reason_code, status, audit
    timestamps + actors.
  · ``inventory.stock_adjustment_doc_line`` — variant, lot,
    qty_delta (signed), primary_uom_id. Lines drive
    ``inventory_txn(kind=ADJUST)`` writes on post.

State machine (declared in the model, enforced by the service):

    DRAFT → SUBMITTED → APPROVED → POSTED
              │
              ├─reject─▶ REJECTED
              │
    (DRAFT|SUBMITTED|APPROVED) ─cancel─▶ CANCELLED

``post`` is the only side-effecting transition: writes one
``inventory_txn(kind=ADJUST, qty_primary=line.qty_delta)`` per
line and updates ``inventory_balance``. The existing
non-negative balance CHECK constraint catches over-deduction.

Enums (new):
  · ``inv_stock_adjustment_type`` — 6 types above.
  · ``inv_stock_adjustment_status`` — 6 states.

Revision ID: 7818ce549f36
Revises: f974ed594446
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg


revision: str = "7818ce549f36"
down_revision: Union[str, Sequence[str], None] = "f974ed594446"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text(
        """
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_stock_adjustment_type') THEN
                CREATE TYPE inv_stock_adjustment_type AS ENUM (
                    'STOCK_VARIANCE','WASTAGE','EXPIRY','DAMAGE','EXCESS','SHORTAGE'
                );
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_stock_adjustment_status') THEN
                CREATE TYPE inv_stock_adjustment_status AS ENUM (
                    'DRAFT','SUBMITTED','APPROVED','REJECTED','POSTED','CANCELLED'
                );
            END IF;
        END $$;
        """
    ))

    adj_type = pg.ENUM(name="inv_stock_adjustment_type", create_type=False)
    adj_status = pg.ENUM(name="inv_stock_adjustment_status", create_type=False)

    # --- inventory.stock_adjustment_doc ---------------------------------
    op.create_table(
        "stock_adjustment_doc",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("number", sa.String(length=64), nullable=False),
        sa.Column("adjustment_type", adj_type, nullable=False, server_default="STOCK_VARIANCE"),
        sa.Column("status", adj_status, nullable=False, server_default="DRAFT"),
        sa.Column("location_id", sa.UUID(), nullable=False),
        sa.Column("reason_code", sa.String(length=40), nullable=True),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("source_doc_type", sa.String(length=40), nullable=True),
        sa.Column("source_doc_id", sa.UUID(), nullable=True),
        sa.Column("requested_by_user_id", sa.UUID(), nullable=True),
        sa.Column("approved_by_user_id", sa.UUID(), nullable=True),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["location_id"], ["inventory.location.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["core.user.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["approved_by_user_id"], ["core.user.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("tenant_id", "number", name="uq_inventory_stock_adjustment_number"),
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_stock_adjustment_status",
        "stock_adjustment_doc", ["tenant_id", "status"], schema="inventory",
    )
    op.create_index(
        "ix_inventory_stock_adjustment_type",
        "stock_adjustment_doc", ["tenant_id", "adjustment_type"], schema="inventory",
    )
    op.create_index(
        "ix_inventory_stock_adjustment_location",
        "stock_adjustment_doc", ["tenant_id", "location_id"], schema="inventory",
    )

    # --- inventory.stock_adjustment_doc_line ----------------------------
    op.create_table(
        "stock_adjustment_doc_line",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("stock_adjustment_doc_id", sa.UUID(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("product_variant_id", sa.UUID(), nullable=False),
        sa.Column("lot_id", sa.UUID(), nullable=True),
        sa.Column("qty_delta", sa.Numeric(20, 6), nullable=False),
        sa.Column("primary_uom_id", sa.UUID(), nullable=False),
        sa.Column("inventory_txn_id", sa.UUID(), nullable=True),
        sa.Column("notes", sa.String(length=400), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["stock_adjustment_doc_id"], ["inventory.stock_adjustment_doc.id"], ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["product_variant_id"], ["master.product_variant.id"], ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["lot_id"], ["inventory.lot.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["primary_uom_id"], ["core.uom.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["inventory_txn_id"], ["inventory.inventory_txn.id"], ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "tenant_id", "stock_adjustment_doc_id", "line_no",
            name="uq_inventory_stock_adjustment_line_no",
        ),
        sa.CheckConstraint("qty_delta <> 0", name="ck_inventory_stock_adjustment_line_nonzero"),
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_stock_adjustment_line_parent",
        "stock_adjustment_doc_line", ["tenant_id", "stock_adjustment_doc_id"], schema="inventory",
    )

    # --- RLS -----------------------------------------------------------
    for table in ("stock_adjustment_doc", "stock_adjustment_doc_line"):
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
    for table in ("stock_adjustment_doc_line", "stock_adjustment_doc"):
        op.execute(sa.text(f"DROP POLICY IF EXISTS {table}_rls ON inventory.{table}"))
        op.drop_table(table, schema="inventory")
    for enum_name in ("inv_stock_adjustment_status", "inv_stock_adjustment_type"):
        sa.Enum(name=enum_name).drop(bind, checkfirst=True)
