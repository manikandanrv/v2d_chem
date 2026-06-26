"""Phase MMI-E: reservation engine + BoM/recipe explosion runs

Two new capabilities on top of MMI-D:

  · ``inventory.reservation`` — a real reservation row keyed by
    (variant, location, lot?) with ``reserved_qty`` /
    ``issued_qty``. Reservation rows reduce ``available_qty``
    distinct from on-hand. MMI-B's ``reserve`` transition now
    creates these rows alongside the legacy ``reserved_qty``
    line stamp.

  · ``inventory.bom_explosion_run`` + ``bom_explosion_line`` —
    multi-level shortage analysis for a top-level item × qty.
    Walks ``master.bom`` recursively, computes
    ``gross / net / available / shortage`` per component.
    ``run_mode`` discriminates simulation (no side effect) from
    committed (would seed reservations / MRPs — committed is
    scaffolding only this phase).

Enums (new):
  · ``inv_reservation_status`` — ACTIVE / PARTIALLY_ISSUED /
    CLOSED / RELEASED.
  · ``inv_bom_explosion_run_mode`` — SIMULATION / COMMITTED.
  · ``inv_bom_explosion_run_status`` — DRAFT / COMPLETED / FAILED.

Revision ID: c5fec9a6dbee
Revises: 7818ce549f36
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg


revision: str = "c5fec9a6dbee"
down_revision: Union[str, Sequence[str], None] = "7818ce549f36"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text(
        """
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_reservation_status') THEN
                CREATE TYPE inv_reservation_status AS ENUM (
                    'ACTIVE','PARTIALLY_ISSUED','CLOSED','RELEASED'
                );
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_bom_explosion_run_mode') THEN
                CREATE TYPE inv_bom_explosion_run_mode AS ENUM (
                    'SIMULATION','COMMITTED'
                );
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_bom_explosion_run_status') THEN
                CREATE TYPE inv_bom_explosion_run_status AS ENUM (
                    'DRAFT','COMPLETED','FAILED'
                );
            END IF;
        END $$;
        """
    ))

    res_status = pg.ENUM(name="inv_reservation_status", create_type=False)
    run_mode = pg.ENUM(name="inv_bom_explosion_run_mode", create_type=False)
    run_status = pg.ENUM(name="inv_bom_explosion_run_status", create_type=False)

    # --- inventory.reservation ------------------------------------------
    op.create_table(
        "reservation",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("product_variant_id", sa.UUID(), nullable=False),
        sa.Column("location_id", sa.UUID(), nullable=False),
        sa.Column("lot_id", sa.UUID(), nullable=True),
        sa.Column("reserved_qty", sa.Numeric(20, 6), nullable=False),
        sa.Column("issued_qty", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("primary_uom_id", sa.UUID(), nullable=False),
        sa.Column("status", res_status, nullable=False, server_default="ACTIVE"),
        sa.Column("source_doc_type", sa.String(length=40), nullable=False),
        sa.Column("source_doc_id", sa.UUID(), nullable=False),
        sa.Column("source_line_id", sa.UUID(), nullable=True),
        sa.Column("notes", sa.String(length=400), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["product_variant_id"], ["master.product_variant.id"], ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["location_id"], ["inventory.location.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["lot_id"], ["inventory.lot.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["primary_uom_id"], ["core.uom.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "reserved_qty > 0 AND issued_qty >= 0 AND issued_qty <= reserved_qty",
            name="ck_inventory_reservation_qtys",
        ),
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_reservation_status",
        "reservation", ["tenant_id", "status"], schema="inventory",
    )
    op.create_index(
        "ix_inventory_reservation_variant_loc",
        "reservation", ["tenant_id", "product_variant_id", "location_id"], schema="inventory",
    )
    op.create_index(
        "ix_inventory_reservation_source",
        "reservation", ["tenant_id", "source_doc_type", "source_doc_id"], schema="inventory",
    )

    # --- inventory.bom_explosion_run ------------------------------------
    op.create_table(
        "bom_explosion_run",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("number", sa.String(length=64), nullable=False),
        sa.Column("source_doc_type", sa.String(length=40), nullable=True),
        sa.Column("source_doc_id", sa.UUID(), nullable=True),
        sa.Column("top_variant_id", sa.UUID(), nullable=False),
        sa.Column("top_qty", sa.Numeric(20, 6), nullable=False),
        sa.Column("top_uom_id", sa.UUID(), nullable=False),
        sa.Column("location_id", sa.UUID(), nullable=True),
        sa.Column("run_mode", run_mode, nullable=False, server_default="SIMULATION"),
        sa.Column("status", run_status, nullable=False, server_default="DRAFT"),
        sa.Column("max_depth", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("ran_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["top_variant_id"], ["master.product_variant.id"], ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["top_uom_id"], ["core.uom.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["location_id"], ["inventory.location.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("tenant_id", "number", name="uq_inventory_bom_explosion_run_number"),
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_bom_explosion_run_top",
        "bom_explosion_run", ["tenant_id", "top_variant_id"], schema="inventory",
    )

    # --- inventory.bom_explosion_line ---------------------------------
    op.create_table(
        "bom_explosion_line",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("bom_explosion_run_id", sa.UUID(), nullable=False),
        sa.Column("depth", sa.Integer(), nullable=False),
        sa.Column("parent_variant_id", sa.UUID(), nullable=True),
        sa.Column("component_variant_id", sa.UUID(), nullable=False),
        sa.Column("gross_required_qty", sa.Numeric(20, 6), nullable=False),
        sa.Column("net_required_qty", sa.Numeric(20, 6), nullable=False),
        sa.Column("available_qty", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("shortage_qty", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("primary_uom_id", sa.UUID(), nullable=False),
        sa.Column("explosion_path", sa.Text(), nullable=False, server_default=""),
        sa.Column("has_own_bom", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["bom_explosion_run_id"], ["inventory.bom_explosion_run.id"], ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["parent_variant_id"], ["master.product_variant.id"], ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["component_variant_id"], ["master.product_variant.id"], ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["primary_uom_id"], ["core.uom.id"], ondelete="RESTRICT"),
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_bom_explosion_line_run",
        "bom_explosion_line", ["tenant_id", "bom_explosion_run_id"], schema="inventory",
    )
    op.create_index(
        "ix_inventory_bom_explosion_line_component",
        "bom_explosion_line", ["tenant_id", "component_variant_id"], schema="inventory",
    )

    # --- RLS -----------------------------------------------------------
    for table in ("reservation", "bom_explosion_run", "bom_explosion_line"):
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
    for table in ("bom_explosion_line", "bom_explosion_run", "reservation"):
        op.execute(sa.text(f"DROP POLICY IF EXISTS {table}_rls ON inventory.{table}"))
        op.drop_table(table, schema="inventory")
    for enum_name in (
        "inv_bom_explosion_run_status",
        "inv_bom_explosion_run_mode",
        "inv_reservation_status",
    ):
        sa.Enum(name=enum_name).drop(bind, checkfirst=True)
