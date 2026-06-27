"""Phase CHEM-C0: Specialty-Chemicals foundation.

V2D-CHM (Goulston) chemical-edition foundation:

1. Extend ``inventory.lot`` with chemical-lot controls — manufacturing /
   expiry / retest dates, hazard class, storage condition, and a
   ``lot_status`` release state (RELEASED / QUARANTINE / BLOCKED /
   EXPIRED / RETEST_DUE / CONSUMED). All nullable / defaulted so textile,
   kitchen and fishnet lots are untouched; chemical lots use them to
   drive FEFO allocation and the quarantine/release board.

2. NEW ``inventory.chem_packaging_configuration`` — packaging configs for
   a chemical product variant: container hierarchy (tank → bulk → fill →
   ship unit) plus net / tare quantities for bulk-to-pack conversion.

The six V2D-CHM schemas (formulation / batch / qa_release / regulatory /
cts / lab) are created by ``alembic/env.py`` before migrations run; their
tables arrive in the C1 / C2 migrations.

Revision ID: c0f1a2b3c4d5
Revises: d4e7a1b9c2f3
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg


revision: str = "c0f1a2b3c4d5"
down_revision: Union[str, Sequence[str], None] = "d4e7a1b9c2f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text(
        """
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_chem_lot_status') THEN
                CREATE TYPE inv_chem_lot_status AS ENUM (
                    'RELEASED','QUARANTINE','BLOCKED','EXPIRED','RETEST_DUE','CONSUMED'
                );
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_chem_package_type') THEN
                CREATE TYPE inv_chem_package_type AS ENUM (
                    'TANK','BULK','IBC','TOTE','DRUM','PAIL','BAG','BOTTLE','CAN','CARTON'
                );
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_chem_container_level') THEN
                CREATE TYPE inv_chem_container_level AS ENUM (
                    'TANK','BULK_BATCH','FILL_LOT','SHIP_UNIT'
                );
            END IF;
        END $$;
        """
    ))

    lot_status = pg.ENUM(name="inv_chem_lot_status", create_type=False)
    package_type = pg.ENUM(name="inv_chem_package_type", create_type=False)
    container_level = pg.ENUM(name="inv_chem_container_level", create_type=False)

    # ------------------------------------------------------------------
    # inventory.lot — chemical controls.
    # ------------------------------------------------------------------
    op.add_column("lot", sa.Column("manufactured_at", sa.Date(), nullable=True), schema="inventory")
    op.add_column("lot", sa.Column("expiry_date", sa.Date(), nullable=True), schema="inventory")
    op.add_column("lot", sa.Column("retest_date", sa.Date(), nullable=True), schema="inventory")
    op.add_column("lot", sa.Column("hazard_class", sa.String(length=32), nullable=True), schema="inventory")
    op.add_column("lot", sa.Column("storage_condition", sa.String(length=64), nullable=True), schema="inventory")
    op.add_column(
        "lot",
        sa.Column("lot_status", lot_status, nullable=False, server_default="QUARANTINE"),
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_lot_expiry", "lot",
        ["tenant_id", "expiry_date"], schema="inventory",
    )
    op.create_index(
        "ix_inventory_lot_status", "lot",
        ["tenant_id", "lot_status"], schema="inventory",
    )

    # ------------------------------------------------------------------
    # inventory.chem_packaging_configuration
    # ------------------------------------------------------------------
    op.create_table(
        "chem_packaging_configuration",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "tenant_id", sa.UUID(), nullable=False,
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
        ),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("product_variant_id", sa.UUID(), nullable=False),
        sa.Column("package_type", package_type, nullable=False),
        sa.Column("container_level", container_level, nullable=False, server_default="SHIP_UNIT"),
        sa.Column("net_qty", sa.Numeric(20, 6), nullable=False),
        sa.Column("net_uom_id", sa.UUID(), nullable=False),
        sa.Column("tare_kg", sa.Numeric(20, 6), nullable=True),
        sa.Column("units_per_parent", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_variant_id"], ["master.product_variant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["net_uom_id"], ["core.uom.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_inventory_chem_pkg_code"),
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_chem_pkg_variant", "chem_packaging_configuration",
        ["tenant_id", "product_variant_id"], schema="inventory",
    )
    op.execute(sa.text(
        """
        ALTER TABLE inventory.chem_packaging_configuration ENABLE ROW LEVEL SECURITY;
        CREATE POLICY chem_packaging_configuration_rls ON inventory.chem_packaging_configuration
            USING (tenant_id::text = current_setting('app.tenant_id', true))
            WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true));
        """
    ))


def downgrade() -> None:
    bind = op.get_bind()

    op.execute(sa.text(
        "DROP POLICY IF EXISTS chem_packaging_configuration_rls "
        "ON inventory.chem_packaging_configuration"
    ))
    op.drop_table("chem_packaging_configuration", schema="inventory")

    op.drop_index("ix_inventory_lot_status", table_name="lot", schema="inventory")
    op.drop_index("ix_inventory_lot_expiry", table_name="lot", schema="inventory")
    op.drop_column("lot", "lot_status", schema="inventory")
    op.drop_column("lot", "storage_condition", schema="inventory")
    op.drop_column("lot", "hazard_class", schema="inventory")
    op.drop_column("lot", "retest_date", schema="inventory")
    op.drop_column("lot", "expiry_date", schema="inventory")
    op.drop_column("lot", "manufactured_at", schema="inventory")

    for enum_name in (
        "inv_chem_container_level", "inv_chem_package_type", "inv_chem_lot_status",
    ):
        sa.Enum(name=enum_name).drop(bind, checkfirst=True)
