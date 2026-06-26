"""Phase MI-1: master.material_supplier + core.machine

Foundation tables for the Materials & Inventory expansion described
in ``docs/design/materials_inventory_plan.md``:

- ``master.material_supplier`` — M:N supplier ↔ material binding
  (product_variant_id, supplier_id) with supplier_part_number,
  last_unit_price, lead_time_days, is_preferred. Same material can
  come from multiple suppliers and the same supplier can carry
  multiple materials.
- ``core.machine`` — first-class machine master (NOT a planning
  artifact like ``planning.psm_machine``). Lives under plant +
  work_center, optionally references maintenance.asset. Future
  Material Requests / Issues will attach to a Machine.
- ``core.machine_status`` enum (ACTIVE/MAINTENANCE/DECOMMISSIONED).

Both tables get RLS scoped to ``current_setting('app.tenant_id')``.

Revision ID: fba742a78d7e
Revises: 6b848dcbabbc
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg


revision: str = "fba742a78d7e"
down_revision: Union[str, Sequence[str], None] = "6b848dcbabbc"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


MACHINE_STATES = ("ACTIVE", "MAINTENANCE", "DECOMMISSIONED")


def upgrade() -> None:
    bind = op.get_bind()

    # PG enum: create via DO block so re-runs are idempotent (PG's
    # CREATE TYPE has no IF NOT EXISTS).
    op.execute(sa.text(
        """
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'machine_status') THEN
                CREATE TYPE machine_status AS ENUM ('ACTIVE','MAINTENANCE','DECOMMISSIONED');
            END IF;
        END $$;
        """
    ))

    machine_status_enum = pg.ENUM(
        *MACHINE_STATES, name="machine_status", create_type=False,
    )

    # --- core.machine ---------------------------------------------------
    op.create_table(
        "machine",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("plant_id", sa.UUID(), nullable=False),
        sa.Column("work_center_id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("machine_type", sa.String(length=64), nullable=True),
        sa.Column("status", machine_status_enum, nullable=False,
                  server_default="ACTIVE"),
        sa.Column("capacity_per_hour", sa.Numeric(14, 4), nullable=True),
        sa.Column("capacity_uom", sa.String(length=16), nullable=True),
        sa.Column("asset_id", sa.UUID(), nullable=True),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["plant_id"], ["core.plant.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["work_center_id"], ["core.work_center.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["asset_id"], ["maintenance.asset.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_core_machine_code"),
        schema="core",
    )
    op.create_index("ix_core_machine_plant", "machine",
                    ["tenant_id", "plant_id"], schema="core")
    op.create_index("ix_core_machine_work_center", "machine",
                    ["tenant_id", "work_center_id"], schema="core")
    op.create_index("ix_core_machine_status", "machine",
                    ["tenant_id", "status"], schema="core")

    # --- master.material_supplier ---------------------------------------
    op.create_table(
        "material_supplier",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("product_variant_id", sa.UUID(), nullable=False),
        sa.Column("supplier_id", sa.UUID(), nullable=False),
        sa.Column("supplier_part_number", sa.String(length=120), nullable=True),
        sa.Column("last_unit_price", sa.Numeric(20, 6), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="INR"),
        sa.Column("lead_time_days", sa.Integer(), nullable=True),
        sa.Column("is_preferred", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["product_variant_id"], ["master.product_variant.id"], ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["partner.supplier.id"], ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "tenant_id", "product_variant_id", "supplier_id",
            name="uq_master_material_supplier",
        ),
        schema="master",
    )
    op.create_index("ix_master_material_supplier_variant", "material_supplier",
                    ["tenant_id", "product_variant_id"], schema="master")
    op.create_index("ix_master_material_supplier_supplier", "material_supplier",
                    ["tenant_id", "supplier_id"], schema="master")
    op.create_index("ix_master_material_supplier_preferred", "material_supplier",
                    ["tenant_id", "is_preferred"], schema="master")

    # --- RLS -----------------------------------------------------------
    for schema, table in (("core", "machine"), ("master", "material_supplier")):
        op.execute(sa.text(
            f"""
            ALTER TABLE {schema}.{table} ENABLE ROW LEVEL SECURITY;
            CREATE POLICY {table}_rls ON {schema}.{table}
                USING (tenant_id::text = current_setting('app.tenant_id', true))
                WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true));
            """
        ))


def downgrade() -> None:
    bind = op.get_bind()

    for schema, table in (("master", "material_supplier"), ("core", "machine")):
        op.execute(sa.text(f"DROP POLICY IF EXISTS {table}_rls ON {schema}.{table}"))
        op.drop_table(table, schema=schema)

    sa.Enum(name="machine_status").drop(bind, checkfirst=True)
