"""phase_r6_loom_state_qa

Revision ID: aaed32163fc4
Revises: 4e8a43817256
Create Date: 2026-05-10 09:00:00.000000

R6 / V2D-AID — loom-state fabric grading (4-point system).

LS1: fabric_defect_catalog + fabric_defect tables.
LS2: roll-grading columns on inspection_lot
     (roll_number, length_m, width_cm, gsm,
      total_points, points_per_100sqyd, final_grade).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'aaed32163fc4'
down_revision: Union[str, Sequence[str], None] = '4e8a43817256'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # LS2 — extend inspection_lot. Create the loom_state_grade enum
    # type explicitly first; sa.Enum on add_column doesn't auto-emit
    # the CREATE TYPE.
    grade_enum = sa.Enum('A', 'B', 'C', 'REJECT', name='loom_state_grade')
    grade_enum.create(op.get_bind(), checkfirst=True)

    op.add_column('inspection_lot', sa.Column('roll_number', sa.String(length=64), nullable=True), schema='quality')
    op.add_column('inspection_lot', sa.Column('length_m', sa.Numeric(precision=10, scale=2), nullable=True), schema='quality')
    op.add_column('inspection_lot', sa.Column('width_cm', sa.Numeric(precision=10, scale=2), nullable=True), schema='quality')
    op.add_column('inspection_lot', sa.Column('gsm', sa.Numeric(precision=10, scale=2), nullable=True), schema='quality')
    op.add_column('inspection_lot', sa.Column('total_points', sa.Integer(), nullable=True), schema='quality')
    op.add_column('inspection_lot', sa.Column('points_per_100sqyd', sa.Numeric(precision=10, scale=2), nullable=True), schema='quality')
    op.add_column(
        'inspection_lot',
        sa.Column(
            'final_grade',
            sa.Enum('A', 'B', 'C', 'REJECT', name='loom_state_grade', create_type=False),
            nullable=True,
        ),
        schema='quality',
    )

    # LS1 — fabric_defect_catalog
    op.create_table(
        'fabric_defect_catalog',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('code', sa.String(length=32), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('default_severity', sa.String(length=16), nullable=False),
        sa.Column('points_override', sa.Integer(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column(
            'tenant_id', sa.UUID(),
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
            nullable=False,
        ),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('tenant_id', 'code', name='uq_quality_fabric_defect_code'),
        schema='quality',
    )
    op.create_index(
        op.f('ix_quality_fabric_defect_catalog_tenant_id'),
        'fabric_defect_catalog', ['tenant_id'],
        unique=False, schema='quality',
    )

    # LS1 — fabric_defect (per-defect log)
    op.create_table(
        'fabric_defect',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('inspection_lot_id', sa.UUID(), nullable=False),
        sa.Column('position_m', sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column('width_position_cm', sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column('defect_type', sa.String(length=32), nullable=False),
        sa.Column('length_in', sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column('points', sa.Integer(), nullable=False),
        sa.Column('is_hole', sa.Boolean(), nullable=False),
        sa.Column('photo_url', sa.String(length=400), nullable=True),
        sa.Column('notes', sa.String(length=400), nullable=True),
        sa.Column(
            'tenant_id', sa.UUID(),
            server_default=sa.text("current_setting('app.tenant_id', true)::uuid"),
            nullable=False,
        ),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['inspection_lot_id'], ['quality.inspection_lot.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        schema='quality',
    )
    op.create_index(
        'ix_quality_fabric_defect_lot',
        'fabric_defect', ['tenant_id', 'inspection_lot_id'],
        unique=False, schema='quality',
    )
    op.create_index(
        op.f('ix_quality_fabric_defect_tenant_id'),
        'fabric_defect', ['tenant_id'],
        unique=False, schema='quality',
    )

    # RLS — mirror existing quality tables.
    for tbl in ('fabric_defect_catalog', 'fabric_defect'):
        op.execute(f'ALTER TABLE "quality"."{tbl}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "quality"."{tbl}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON "quality"."{tbl}"
            USING (tenant_id::text = current_setting('app.tenant_id', true))
            WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true))
            """
        )


def downgrade() -> None:
    op.execute('DROP POLICY IF EXISTS tenant_isolation ON quality.fabric_defect')
    op.execute('DROP POLICY IF EXISTS tenant_isolation ON quality.fabric_defect_catalog')
    op.drop_index(op.f('ix_quality_fabric_defect_tenant_id'), table_name='fabric_defect', schema='quality')
    op.drop_index('ix_quality_fabric_defect_lot', table_name='fabric_defect', schema='quality')
    op.drop_table('fabric_defect', schema='quality')
    op.drop_index(op.f('ix_quality_fabric_defect_catalog_tenant_id'), table_name='fabric_defect_catalog', schema='quality')
    op.drop_table('fabric_defect_catalog', schema='quality')

    op.drop_column('inspection_lot', 'final_grade', schema='quality')
    sa.Enum(name='loom_state_grade').drop(op.get_bind(), checkfirst=True)
    op.drop_column('inspection_lot', 'points_per_100sqyd', schema='quality')
    op.drop_column('inspection_lot', 'total_points', schema='quality')
    op.drop_column('inspection_lot', 'gsm', schema='quality')
    op.drop_column('inspection_lot', 'width_cm', schema='quality')
    op.drop_column('inspection_lot', 'length_m', schema='quality')
    op.drop_column('inspection_lot', 'roll_number', schema='quality')
