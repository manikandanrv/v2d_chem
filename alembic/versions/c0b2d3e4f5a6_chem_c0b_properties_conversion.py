"""Phase CHEM-C0b: chemical physical-property master + SG conversion log.

AI-version gap doc — treat specialty-chemical items as chemical entities with
dynamic physical properties:

1. Add ``chemical_class``, ``specific_gravity``, ``viscosity_target_cps``,
   ``ph_target_min``, ``ph_target_max`` to ``master.product`` (all nullable —
   non-chemical items unaffected).
2. NEW ``inventory.chem_conversion_log`` — audit trail for the volumetric↔weight
   (specific-gravity) conversion engine, preserving entered volume + derived mass
   and flagging material variance.

Revision ID: c0b2d3e4f5a6
Revises: 91b29c661855
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c0b2d3e4f5a6"
down_revision: Union[str, Sequence[str], None] = "91b29c661855"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. master.product — chemical physical-property columns.
    op.add_column("product", sa.Column("chemical_class", sa.String(length=100), nullable=True), schema="master")
    op.add_column("product", sa.Column("specific_gravity", sa.Numeric(8, 4), nullable=True), schema="master")
    op.add_column("product", sa.Column("viscosity_target_cps", sa.Integer(), nullable=True), schema="master")
    op.add_column("product", sa.Column("ph_target_min", sa.Numeric(4, 2), nullable=True), schema="master")
    op.add_column("product", sa.Column("ph_target_max", sa.Numeric(4, 2), nullable=True), schema="master")

    # 2. inventory.chem_conversion_log
    op.create_table(
        "chem_conversion_log",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "tenant_id", sa.UUID(), nullable=False,
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
        ),
        sa.Column("product_variant_id", sa.UUID(), nullable=True),
        sa.Column("lot_id", sa.UUID(), nullable=True),
        sa.Column("entered_qty", sa.Numeric(20, 6), nullable=False),
        sa.Column("entered_unit", sa.String(length=8), nullable=False),
        sa.Column("specific_gravity", sa.Numeric(8, 4), nullable=False),
        sa.Column("converted_kg", sa.Numeric(20, 6), nullable=False),
        sa.Column("temperature_c", sa.Numeric(6, 2), nullable=True),
        sa.Column("has_variance", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("variance_pct", sa.Numeric(8, 4), nullable=True),
        sa.Column("context", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_variant_id"], ["master.product_variant.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["lot_id"], ["inventory.lot.id"], ondelete="SET NULL"),
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_chem_conv_variant", "chem_conversion_log",
        ["tenant_id", "product_variant_id"], schema="inventory",
    )
    op.execute(sa.text(
        """
        ALTER TABLE inventory.chem_conversion_log ENABLE ROW LEVEL SECURITY;
        CREATE POLICY chem_conversion_log_rls ON inventory.chem_conversion_log
            USING (tenant_id::text = current_setting('app.tenant_id', true))
            WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true));
        """
    ))


def downgrade() -> None:
    op.execute(sa.text("DROP POLICY IF EXISTS chem_conversion_log_rls ON inventory.chem_conversion_log"))
    op.drop_table("chem_conversion_log", schema="inventory")
    for col in ("ph_target_max", "ph_target_min", "viscosity_target_cps", "specific_gravity", "chemical_class"):
        op.drop_column("product", col, schema="master")
