"""phase_sc1_sc2_subcontract_costing_qc

Revision ID: 4e8a43817256
Revises: 0085f2fc81ee
Create Date: 2026-05-07 12:00:00.000000

SC1: subcontract_rate_card + subcontract_deviation tables;
new columns on subcontract_job (expected_return_by, yield_pct_target,
invoice_id, closed_at, inspection_lot_id).
SC2: inspection_lot_id FK on subcontract_job — populated when
return_subcontract auto-spawns an INCOMING inspection.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '4e8a43817256'
down_revision: Union[str, Sequence[str], None] = '0085f2fc81ee'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # SC1 — extend subcontract_job
    op.add_column(
        'subcontract_job',
        sa.Column('expected_return_by', sa.Date(), nullable=True),
        schema='production',
    )
    op.add_column(
        'subcontract_job',
        sa.Column('yield_pct_target', sa.Numeric(precision=7, scale=4), nullable=True),
        schema='production',
    )
    op.add_column(
        'subcontract_job',
        sa.Column('invoice_id', sa.UUID(), nullable=True),
        schema='production',
    )
    op.add_column(
        'subcontract_job',
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
        schema='production',
    )
    op.add_column(
        'subcontract_job',
        sa.Column('inspection_lot_id', sa.UUID(), nullable=True),
        schema='production',
    )
    op.create_foreign_key(
        'fk_production_subcon_invoice',
        'subcontract_job', 'vendor_invoice',
        ['invoice_id'], ['id'],
        source_schema='production', referent_schema='finance',
        ondelete='SET NULL',
    )
    op.create_foreign_key(
        'fk_production_subcon_inspection',
        'subcontract_job', 'inspection_lot',
        ['inspection_lot_id'], ['id'],
        source_schema='production', referent_schema='quality',
        ondelete='SET NULL',
    )

    # SC1 — subcontract_rate_card
    op.create_table(
        'subcontract_rate_card',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('supplier_id', sa.UUID(), nullable=False),
        sa.Column('process_family', sa.String(length=32), nullable=True),
        sa.Column('product_variant_id', sa.UUID(), nullable=True),
        sa.Column('rate', sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column('rate_uom_id', sa.UUID(), nullable=False),
        sa.Column('currency', sa.String(length=8), nullable=False),
        sa.Column('valid_from', sa.Date(), nullable=False),
        sa.Column('valid_to', sa.Date(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('notes', sa.String(length=400), nullable=True),
        sa.Column(
            'tenant_id', sa.UUID(),
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
            nullable=False,
        ),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['supplier_id'], ['partner.supplier.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['product_variant_id'], ['master.product_variant.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['rate_uom_id'], ['core.uom.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        schema='production',
    )
    op.create_index(
        'ix_production_subcon_ratecard_supplier',
        'subcontract_rate_card',
        ['tenant_id', 'supplier_id', 'process_family'],
        unique=False,
        schema='production',
    )
    op.create_index(
        op.f('ix_production_subcontract_rate_card_tenant_id'),
        'subcontract_rate_card', ['tenant_id'],
        unique=False, schema='production',
    )

    # SC1 — subcontract_deviation
    op.create_table(
        'subcontract_deviation',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('subcontract_job_id', sa.UUID(), nullable=False),
        sa.Column(
            'kind',
            sa.Enum('SHORTAGE', 'DAMAGE', 'OFF_SPEC', name='subcon_deviation_kind'),
            nullable=False,
        ),
        sa.Column('qty', sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column('claim_amount', sa.Numeric(precision=20, scale=4), nullable=True),
        sa.Column('notes', sa.String(length=400), nullable=True),
        sa.Column(
            'tenant_id', sa.UUID(),
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
            nullable=False,
        ),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(
            ['subcontract_job_id'], ['production.subcontract_job.id'], ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id'),
        schema='production',
    )
    op.create_index(
        'ix_production_subcon_deviation_job',
        'subcontract_deviation',
        ['tenant_id', 'subcontract_job_id'],
        unique=False,
        schema='production',
    )
    op.create_index(
        op.f('ix_production_subcontract_deviation_tenant_id'),
        'subcontract_deviation', ['tenant_id'],
        unique=False, schema='production',
    )

    # RLS — mirror Phase 1f production tables.
    for tbl in ('subcontract_rate_card', 'subcontract_deviation'):
        op.execute(f'ALTER TABLE "production"."{tbl}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "production"."{tbl}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON "production"."{tbl}"
            USING (tenant_id::text = current_setting('app.tenant_id', true))
            WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true))
            """
        )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON production.subcontract_deviation")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON production.subcontract_rate_card")
    op.drop_index(
        op.f('ix_production_subcontract_deviation_tenant_id'),
        table_name='subcontract_deviation', schema='production',
    )
    op.drop_index(
        'ix_production_subcon_deviation_job',
        table_name='subcontract_deviation', schema='production',
    )
    op.drop_table('subcontract_deviation', schema='production')
    sa.Enum(name='subcon_deviation_kind').drop(op.get_bind(), checkfirst=True)

    op.drop_index(
        op.f('ix_production_subcontract_rate_card_tenant_id'),
        table_name='subcontract_rate_card', schema='production',
    )
    op.drop_index(
        'ix_production_subcon_ratecard_supplier',
        table_name='subcontract_rate_card', schema='production',
    )
    op.drop_table('subcontract_rate_card', schema='production')

    op.drop_constraint(
        'fk_production_subcon_inspection',
        'subcontract_job', schema='production', type_='foreignkey',
    )
    op.drop_constraint(
        'fk_production_subcon_invoice',
        'subcontract_job', schema='production', type_='foreignkey',
    )
    op.drop_column('subcontract_job', 'inspection_lot_id', schema='production')
    op.drop_column('subcontract_job', 'closed_at', schema='production')
    op.drop_column('subcontract_job', 'invoice_id', schema='production')
    op.drop_column('subcontract_job', 'yield_pct_target', schema='production')
    op.drop_column('subcontract_job', 'expected_return_by', schema='production')
