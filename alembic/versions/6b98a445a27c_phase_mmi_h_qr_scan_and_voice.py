"""Phase MMI-H: QR scan resolver + voice intent shim

Adds the mobile-scan entry point on top of MMI-G:

  · ``inventory.qr_label`` — opaque short-code keyed to one of
    {LOT, LOCATION, HANDLING_UNIT, VARIANT}. Mobile scans
    resolve through ``POST /scan/resolve`` to fetch the target
    entity + context (on-hand qty, lot grade, etc.).

  · Scan-driven actions ``/scan/receive``, ``/scan/issue``,
    ``/scan/count`` live in the router layer — no new tables.

  · Voice capture parses a transcribed phrase into a proposed
    scan action via regex (no LLM dependency this phase). The
    existing ``ai.intent`` table records the proposal for
    audit + confirmation flow, but MMI-H ships a one-shot
    parse-and-execute endpoint as the minimum viable wiring.

Revision ID: 6b98a445a27c
Revises: 2fc00232908b
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg


revision: str = "6b98a445a27c"
down_revision: Union[str, Sequence[str], None] = "2fc00232908b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text(
        """
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_qr_label_kind') THEN
                CREATE TYPE inv_qr_label_kind AS ENUM (
                    'LOT','LOCATION','HANDLING_UNIT','VARIANT'
                );
            END IF;
        END $$;
        """
    ))

    qr_kind = pg.ENUM(name="inv_qr_label_kind", create_type=False)

    op.create_table(
        "qr_label",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("kind", qr_kind, nullable=False),
        # Exactly one of these is non-null per row (CHECK below).
        sa.Column("lot_id", sa.UUID(), nullable=True),
        sa.Column("location_id", sa.UUID(), nullable=True),
        sa.Column("handling_unit_id", sa.UUID(), nullable=True),
        sa.Column("product_variant_id", sa.UUID(), nullable=True),
        sa.Column("label", sa.String(length=200), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["lot_id"], ["inventory.lot.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["location_id"], ["inventory.location.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["handling_unit_id"], ["inventory.handling_unit.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_variant_id"], ["master.product_variant.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_inventory_qr_label_code"),
        sa.CheckConstraint(
            "(CASE WHEN lot_id IS NOT NULL THEN 1 ELSE 0 END) + "
            "(CASE WHEN location_id IS NOT NULL THEN 1 ELSE 0 END) + "
            "(CASE WHEN handling_unit_id IS NOT NULL THEN 1 ELSE 0 END) + "
            "(CASE WHEN product_variant_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
            name="ck_inventory_qr_label_one_target",
        ),
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_qr_label_kind",
        "qr_label", ["tenant_id", "kind"], schema="inventory",
    )
    op.create_index(
        "ix_inventory_qr_label_lot",
        "qr_label", ["tenant_id", "lot_id"], schema="inventory",
        postgresql_where=sa.text("lot_id IS NOT NULL"),
    )
    op.create_index(
        "ix_inventory_qr_label_location",
        "qr_label", ["tenant_id", "location_id"], schema="inventory",
        postgresql_where=sa.text("location_id IS NOT NULL"),
    )

    op.execute(sa.text(
        """
        ALTER TABLE inventory.qr_label ENABLE ROW LEVEL SECURITY;
        CREATE POLICY qr_label_rls ON inventory.qr_label
            USING (tenant_id::text = current_setting('app.tenant_id', true))
            WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true));
        """
    ))


def downgrade() -> None:
    bind = op.get_bind()
    op.execute(sa.text("DROP POLICY IF EXISTS qr_label_rls ON inventory.qr_label"))
    op.drop_table("qr_label", schema="inventory")
    sa.Enum(name="inv_qr_label_kind").drop(bind, checkfirst=True)
