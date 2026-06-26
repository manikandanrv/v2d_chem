"""Phase MMI-A: item_category + reorder_policy + stock_count

Foundation tables for the comprehensive Stores & Inventory bounded
context described in ``docs/mmi/02.v2d-erp-mmi-stores-inventory-architecture.md``
(spec asks for ~18 sidebar entries under V2D-MMI; this phase ships
3 new masters + 1 new doc — others land in MMI-B → MMI-I).

Tables:
  · ``inventory.item_category`` — hierarchical category with per-cat
    default_issue_mode (MANUAL/RESERVATION/BACKFLUSH) and
    default_rotation_policy (FIFO/FEFO/MANUAL).
  · ``inventory.reorder_policy`` — per-(variant, location) min/max
    /reorder/safety + lead-time + replenishment_type (PURCHASE /
    TRANSFER / PRODUCTION). Drives MMI-G replenishment suggestions.
  · ``inventory.stock_count`` + ``stock_count_line`` — formal
    count document with PLANNED → IN_COUNT → FROZEN → VARIANCE_REVIEW
    → APPROVED → POSTED → CLOSED workflow (state transitions land
    in MMI-C; this phase ships CRUD only).

Enums:
  · ``inv_issue_mode``, ``inv_rotation_policy``, ``inv_replenishment_type``,
    ``inv_stock_count_scope``, ``inv_stock_count_status``.

Revision ID: 941f4027c56d
Revises: fba742a78d7e
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg


revision: str = "941f4027c56d"
down_revision: Union[str, Sequence[str], None] = "fba742a78d7e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text(
        """
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_issue_mode') THEN
                CREATE TYPE inv_issue_mode AS ENUM ('MANUAL','RESERVATION','BACKFLUSH');
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_rotation_policy') THEN
                CREATE TYPE inv_rotation_policy AS ENUM ('FIFO','FEFO','MANUAL');
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_replenishment_type') THEN
                CREATE TYPE inv_replenishment_type AS ENUM ('PURCHASE','TRANSFER','PRODUCTION');
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_stock_count_scope') THEN
                CREATE TYPE inv_stock_count_scope AS ENUM ('FULL','CYCLE','BLIND');
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_stock_count_status') THEN
                CREATE TYPE inv_stock_count_status AS ENUM (
                    'PLANNED','IN_COUNT','FROZEN','VARIANCE_REVIEW',
                    'APPROVED','POSTED','CLOSED','CANCELLED'
                );
            END IF;
        END $$;
        """
    ))

    issue_mode = pg.ENUM(name="inv_issue_mode", create_type=False)
    rotation_policy = pg.ENUM(name="inv_rotation_policy", create_type=False)
    repl_type = pg.ENUM(name="inv_replenishment_type", create_type=False)
    count_scope = pg.ENUM(name="inv_stock_count_scope", create_type=False)
    count_status = pg.ENUM(name="inv_stock_count_status", create_type=False)

    # --- inventory.item_category ----------------------------------------
    op.create_table(
        "item_category",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("industry_domain", sa.String(length=20), nullable=False, server_default="common"),
        sa.Column("parent_id", sa.UUID(), nullable=True),
        sa.Column("default_issue_mode", issue_mode, nullable=False, server_default="MANUAL"),
        sa.Column("default_rotation_policy", rotation_policy, nullable=False, server_default="FIFO"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["parent_id"], ["inventory.item_category.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_inventory_item_category_code"),
        schema="inventory",
    )
    op.create_index("ix_inventory_item_category_parent", "item_category",
                    ["tenant_id", "parent_id"], schema="inventory")

    # --- inventory.reorder_policy ---------------------------------------
    op.create_table(
        "reorder_policy",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("product_variant_id", sa.UUID(), nullable=False),
        sa.Column("location_id", sa.UUID(), nullable=True),
        sa.Column("min_qty", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("max_qty", sa.Numeric(20, 6), nullable=True),
        sa.Column("reorder_qty", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("reorder_uom_id", sa.UUID(), nullable=True),
        sa.Column("lead_time_days", sa.Integer(), nullable=True),
        sa.Column("safety_stock_qty", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("replenishment_type", repl_type, nullable=False, server_default="PURCHASE"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_variant_id"], ["master.product_variant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["location_id"], ["inventory.location.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reorder_uom_id"], ["core.uom.id"], ondelete="SET NULL"),
        sa.UniqueConstraint(
            "tenant_id", "product_variant_id", "location_id",
            name="uq_inventory_reorder_policy",
        ),
        schema="inventory",
    )
    op.create_index("ix_inventory_reorder_variant", "reorder_policy",
                    ["tenant_id", "product_variant_id"], schema="inventory")
    op.create_index("ix_inventory_reorder_location", "reorder_policy",
                    ["tenant_id", "location_id"], schema="inventory")

    # --- inventory.stock_count + line -----------------------------------
    op.create_table(
        "stock_count",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("number", sa.String(length=64), nullable=False),
        sa.Column("location_id", sa.UUID(), nullable=False),
        sa.Column("scope", count_scope, nullable=False, server_default="CYCLE"),
        sa.Column("status", count_status, nullable=False, server_default="PLANNED"),
        sa.Column("freeze_stock", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("planned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("counted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["location_id"], ["inventory.location.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("tenant_id", "number", name="uq_inventory_stock_count_number"),
        schema="inventory",
    )
    op.create_index("ix_inventory_stock_count_status", "stock_count",
                    ["tenant_id", "status"], schema="inventory")
    op.create_index("ix_inventory_stock_count_location", "stock_count",
                    ["tenant_id", "location_id"], schema="inventory")

    op.create_table(
        "stock_count_line",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("stock_count_id", sa.UUID(), nullable=False),
        sa.Column("product_variant_id", sa.UUID(), nullable=False),
        sa.Column("lot_id", sa.UUID(), nullable=True),
        sa.Column("system_qty", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("counted_qty", sa.Numeric(20, 6), nullable=True),
        sa.Column("variance_qty", sa.Numeric(20, 6), nullable=True),
        sa.Column("primary_uom_id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["stock_count_id"], ["inventory.stock_count.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_variant_id"], ["master.product_variant.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["lot_id"], ["inventory.lot.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["primary_uom_id"], ["core.uom.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint(
            "tenant_id", "stock_count_id", "product_variant_id", "lot_id",
            name="uq_inventory_stock_count_line",
        ),
        schema="inventory",
    )
    op.create_index("ix_inventory_stock_count_line_parent", "stock_count_line",
                    ["tenant_id", "stock_count_id"], schema="inventory")

    # --- RLS -----------------------------------------------------------
    for table in ("item_category", "reorder_policy", "stock_count", "stock_count_line"):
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
    for table in ("stock_count_line", "stock_count", "reorder_policy", "item_category"):
        op.execute(sa.text(f"DROP POLICY IF EXISTS {table}_rls ON inventory.{table}"))
        op.drop_table(table, schema="inventory")
    for enum_name in ("inv_stock_count_status", "inv_stock_count_scope",
                       "inv_replenishment_type", "inv_rotation_policy",
                       "inv_issue_mode"):
        sa.Enum(name=enum_name).drop(bind, checkfirst=True)
