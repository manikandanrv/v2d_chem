"""phase_cr1_cutting_room

Revision ID: ecbd34f2edb2
Revises: aaed32163fc4
Create Date: 2026-05-11 09:00:00.000000

CR1 — V2D-PPQ Cutting room persistence:
    cutting.marker, cutting.marker_size, cutting.cut_order,
    cutting.bundle, cutting.recut_request.

Schema ``cutting`` is created if it doesn't exist. All five tables
carry tenant-isolated RLS, mirroring the Phase 1f pattern.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'ecbd34f2edb2'
down_revision: Union[str, Sequence[str], None] = 'aaed32163fc4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute('CREATE SCHEMA IF NOT EXISTS "cutting"')

    # ---- marker -----------------------------------------------------
    op.create_table(
        'marker',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('style_id', sa.UUID(), nullable=True),
        sa.Column('width_cm', sa.Numeric(precision=7, scale=2), nullable=False),
        sa.Column('length_cm', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column('pattern_area_sqcm', sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column('efficiency_pct', sa.Numeric(precision=7, scale=4), nullable=True),
        sa.Column('file_url', sa.String(length=400), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column(
            'tenant_id', sa.UUID(),
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
            nullable=False,
        ),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['style_id'], ['master.style.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('tenant_id', 'code', name='uq_cutting_marker_code'),
        schema='cutting',
    )
    op.create_index('ix_cutting_marker_style', 'marker', ['tenant_id', 'style_id'], unique=False, schema='cutting')
    op.create_index(op.f('ix_cutting_marker_tenant_id'), 'marker', ['tenant_id'], unique=False, schema='cutting')

    # ---- marker_size ------------------------------------------------
    op.create_table(
        'marker_size',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('marker_id', sa.UUID(), nullable=False),
        sa.Column('size_code', sa.String(length=32), nullable=False),
        sa.Column('qty_per_lay', sa.Integer(), nullable=False),
        sa.Column('panel_code', sa.String(length=32), nullable=True),
        sa.Column(
            'tenant_id', sa.UUID(),
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
            nullable=False,
        ),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['marker_id'], ['cutting.marker.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('tenant_id', 'marker_id', 'size_code', name='uq_cutting_marker_size'),
        schema='cutting',
    )
    op.create_index('ix_cutting_marker_size_marker', 'marker_size', ['tenant_id', 'marker_id'], unique=False, schema='cutting')
    op.create_index(op.f('ix_cutting_marker_size_tenant_id'), 'marker_size', ['tenant_id'], unique=False, schema='cutting')

    # ---- cut_order --------------------------------------------------
    op.create_table(
        'cut_order',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('number', sa.String(length=64), nullable=False),
        sa.Column('production_order_id', sa.UUID(), nullable=True),
        sa.Column('sales_order_id', sa.UUID(), nullable=True),
        sa.Column('marker_id', sa.UUID(), nullable=False),
        sa.Column('plan_layers', sa.Integer(), nullable=False),
        sa.Column('actual_layers', sa.Integer(), nullable=True),
        sa.Column('fabric_lot_id', sa.UUID(), nullable=False),
        sa.Column('fabric_location_id', sa.UUID(), nullable=False),
        sa.Column('primary_uom_id', sa.UUID(), nullable=False),
        sa.Column('issued_length_m', sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column('actual_length_m', sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column('utilisation_pct', sa.Numeric(precision=7, scale=4), nullable=True),
        sa.Column(
            'status',
            sa.Enum(
                'PLANNED', 'LAID', 'CUT', 'BUNDLED', 'CLOSED', 'CANCELLED',
                name='cut_order_status',
            ),
            nullable=False,
        ),
        sa.Column('cut_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('operator_user_id', sa.UUID(), nullable=True),
        sa.Column('notes', sa.String(length=400), nullable=True),
        sa.Column('consume_txn_id', sa.UUID(), nullable=True),
        sa.Column(
            'tenant_id', sa.UUID(),
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
            nullable=False,
        ),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['production_order_id'], ['production.production_order.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['sales_order_id'], ['sales.sales_order.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['marker_id'], ['cutting.marker.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['fabric_lot_id'], ['inventory.lot.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['fabric_location_id'], ['inventory.location.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['primary_uom_id'], ['core.uom.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['operator_user_id'], ['core.user.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['consume_txn_id'], ['inventory.inventory_txn.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('tenant_id', 'number', name='uq_cutting_cut_order_number'),
        schema='cutting',
    )
    op.create_index('ix_cutting_cut_order_status', 'cut_order', ['tenant_id', 'status'], unique=False, schema='cutting')
    op.create_index('ix_cutting_cut_order_marker', 'cut_order', ['tenant_id', 'marker_id'], unique=False, schema='cutting')
    op.create_index('ix_cutting_cut_order_fabric_lot', 'cut_order', ['tenant_id', 'fabric_lot_id'], unique=False, schema='cutting')
    op.create_index(op.f('ix_cutting_cut_order_tenant_id'), 'cut_order', ['tenant_id'], unique=False, schema='cutting')

    # ---- bundle -----------------------------------------------------
    op.create_table(
        'bundle',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('cut_order_id', sa.UUID(), nullable=False),
        sa.Column('bundle_no', sa.String(length=64), nullable=False),
        sa.Column('size_code', sa.String(length=32), nullable=False),
        sa.Column('panel_code', sa.String(length=32), nullable=True),
        sa.Column('color_code', sa.String(length=32), nullable=True),
        sa.Column('qty_pieces', sa.Integer(), nullable=False),
        sa.Column('ticket_url', sa.String(length=400), nullable=True),
        sa.Column(
            'status',
            sa.Enum(
                'NEW', 'ISSUED_TO_SEWING', 'COMPLETED', 'LOST',
                name='bundle_status',
            ),
            nullable=False,
        ),
        sa.Column(
            'tenant_id', sa.UUID(),
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
            nullable=False,
        ),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['cut_order_id'], ['cutting.cut_order.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('tenant_id', 'cut_order_id', 'bundle_no', name='uq_cutting_bundle_no'),
        schema='cutting',
    )
    op.create_index('ix_cutting_bundle_cut_order', 'bundle', ['tenant_id', 'cut_order_id'], unique=False, schema='cutting')
    op.create_index('ix_cutting_bundle_status', 'bundle', ['tenant_id', 'status'], unique=False, schema='cutting')
    op.create_index(op.f('ix_cutting_bundle_tenant_id'), 'bundle', ['tenant_id'], unique=False, schema='cutting')

    # ---- recut_request ---------------------------------------------
    op.create_table(
        'recut_request',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('cut_order_id', sa.UUID(), nullable=False),
        sa.Column('bundle_id', sa.UUID(), nullable=True),
        sa.Column('size_code', sa.String(length=32), nullable=False),
        sa.Column('panel_code', sa.String(length=32), nullable=True),
        sa.Column('qty_pieces', sa.Integer(), nullable=False),
        sa.Column('reason', sa.String(length=400), nullable=True),
        sa.Column(
            'status',
            sa.Enum(
                'OPEN', 'FULFILLED', 'CANCELLED',
                name='recut_request_status',
            ),
            nullable=False,
        ),
        sa.Column('fulfilled_bundle_id', sa.UUID(), nullable=True),
        sa.Column(
            'tenant_id', sa.UUID(),
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
            nullable=False,
        ),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['cut_order_id'], ['cutting.cut_order.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['bundle_id'], ['cutting.bundle.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['fulfilled_bundle_id'], ['cutting.bundle.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        schema='cutting',
    )
    op.create_index('ix_cutting_recut_cut_order', 'recut_request', ['tenant_id', 'cut_order_id'], unique=False, schema='cutting')
    op.create_index(op.f('ix_cutting_recut_request_tenant_id'), 'recut_request', ['tenant_id'], unique=False, schema='cutting')

    # RLS — mirror Phase 1f pattern.
    for tbl in ('marker', 'marker_size', 'cut_order', 'bundle', 'recut_request'):
        op.execute(f'ALTER TABLE "cutting"."{tbl}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "cutting"."{tbl}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON "cutting"."{tbl}"
            USING (tenant_id::text = current_setting('app.tenant_id', true))
            WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true))
            """
        )


def downgrade() -> None:
    for tbl in ('recut_request', 'bundle', 'cut_order', 'marker_size', 'marker'):
        op.execute(f'DROP POLICY IF EXISTS tenant_isolation ON cutting.{tbl}')

    op.drop_index(op.f('ix_cutting_recut_request_tenant_id'), table_name='recut_request', schema='cutting')
    op.drop_index('ix_cutting_recut_cut_order', table_name='recut_request', schema='cutting')
    op.drop_table('recut_request', schema='cutting')

    op.drop_index(op.f('ix_cutting_bundle_tenant_id'), table_name='bundle', schema='cutting')
    op.drop_index('ix_cutting_bundle_status', table_name='bundle', schema='cutting')
    op.drop_index('ix_cutting_bundle_cut_order', table_name='bundle', schema='cutting')
    op.drop_table('bundle', schema='cutting')

    op.drop_index(op.f('ix_cutting_cut_order_tenant_id'), table_name='cut_order', schema='cutting')
    op.drop_index('ix_cutting_cut_order_fabric_lot', table_name='cut_order', schema='cutting')
    op.drop_index('ix_cutting_cut_order_marker', table_name='cut_order', schema='cutting')
    op.drop_index('ix_cutting_cut_order_status', table_name='cut_order', schema='cutting')
    op.drop_table('cut_order', schema='cutting')

    op.drop_index(op.f('ix_cutting_marker_size_tenant_id'), table_name='marker_size', schema='cutting')
    op.drop_index('ix_cutting_marker_size_marker', table_name='marker_size', schema='cutting')
    op.drop_table('marker_size', schema='cutting')

    op.drop_index(op.f('ix_cutting_marker_tenant_id'), table_name='marker', schema='cutting')
    op.drop_index('ix_cutting_marker_style', table_name='marker', schema='cutting')
    op.drop_table('marker', schema='cutting')

    sa.Enum(name='recut_request_status').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='bundle_status').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='cut_order_status').drop(op.get_bind(), checkfirst=True)
