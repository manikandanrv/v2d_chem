"""Phase MMI-G: replenishment suggestion engine

Consumes the ``inventory.reorder_policy`` table from MMI-A and
emits one ``inventory.replenishment_suggestion`` row per active
policy whose available-for-planning has dropped below the
trigger (min_qty + safety_stock_qty).

Formula:
  · available_for_planning = on_hand − active_reservations
  · trigger_qty            = policy.min_qty + policy.safety_stock_qty
  · target_qty             = policy.max_qty (if set) else
                             policy.min_qty + policy.reorder_qty
  · suggested_qty          = max(policy.reorder_qty, target − available)

Urgency:
  · CRITICAL — available <= 0
  · HIGH     — available < min_qty
  · MEDIUM   — available < trigger_qty (under safety stock)

Status machine (operator-driven after engine emits):
  NEW → ACKNOWLEDGED → CONVERTED
  NEW → SUPPRESSED
  (refresh upserts NEW rows; ACKNOWLEDGED / CONVERTED /
   SUPPRESSED are left alone for the same (policy, run) key.)

Open-PO / on-order accounting is deferred to a follow-up
phase — for MMI-G we only look at on-hand minus active
reservations.

Revision ID: dfadd87eeee5
Revises: e629bc59890f
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg


revision: str = "dfadd87eeee5"
down_revision: Union[str, Sequence[str], None] = "e629bc59890f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text(
        """
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_replenishment_status') THEN
                CREATE TYPE inv_replenishment_status AS ENUM (
                    'NEW','ACKNOWLEDGED','CONVERTED','SUPPRESSED'
                );
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_replenishment_urgency') THEN
                CREATE TYPE inv_replenishment_urgency AS ENUM (
                    'MEDIUM','HIGH','CRITICAL'
                );
            END IF;
        END $$;
        """
    ))

    rep_status = pg.ENUM(name="inv_replenishment_status", create_type=False)
    rep_urgency = pg.ENUM(name="inv_replenishment_urgency", create_type=False)
    rep_type = pg.ENUM(name="inv_replenishment_type", create_type=False)  # from MMI-A

    op.create_table(
        "replenishment_suggestion",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("reorder_policy_id", sa.UUID(), nullable=False),
        sa.Column("product_variant_id", sa.UUID(), nullable=False),
        sa.Column("location_id", sa.UUID(), nullable=True),
        sa.Column("on_hand_qty", sa.Numeric(20, 6), nullable=False),
        sa.Column("reserved_qty", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("available_qty", sa.Numeric(20, 6), nullable=False),
        sa.Column("min_qty", sa.Numeric(20, 6), nullable=False),
        sa.Column("safety_stock_qty", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("trigger_qty", sa.Numeric(20, 6), nullable=False),
        sa.Column("target_qty", sa.Numeric(20, 6), nullable=False),
        sa.Column("suggested_qty", sa.Numeric(20, 6), nullable=False),
        sa.Column("primary_uom_id", sa.UUID(), nullable=False),
        sa.Column("replenishment_type", rep_type, nullable=False, server_default="PURCHASE"),
        sa.Column("status", rep_status, nullable=False, server_default="NEW"),
        sa.Column("urgency", rep_urgency, nullable=False, server_default="MEDIUM"),
        sa.Column("computed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_by_user_id", sa.UUID(), nullable=True),
        sa.Column("converted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("converted_to_doc_type", sa.String(length=40), nullable=True),
        sa.Column("converted_to_doc_id", sa.UUID(), nullable=True),
        sa.Column("notes", sa.String(length=400), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["reorder_policy_id"], ["inventory.reorder_policy.id"], ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["product_variant_id"], ["master.product_variant.id"], ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["location_id"], ["inventory.location.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["primary_uom_id"], ["core.uom.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["acknowledged_by_user_id"], ["core.user.id"], ondelete="SET NULL",
        ),
        sa.CheckConstraint("suggested_qty > 0", name="ck_inventory_replenishment_suggested_pos"),
        schema="inventory",
    )
    # One NEW suggestion per policy at a time — refresh is idempotent
    # (upserts the existing NEW row instead of piling up duplicates).
    op.create_index(
        "uq_inventory_replenishment_one_new_per_policy",
        "replenishment_suggestion",
        ["tenant_id", "reorder_policy_id"],
        unique=True,
        postgresql_where=sa.text("status = 'NEW'"),
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_replenishment_status",
        "replenishment_suggestion", ["tenant_id", "status"], schema="inventory",
    )
    op.create_index(
        "ix_inventory_replenishment_urgency",
        "replenishment_suggestion", ["tenant_id", "urgency"], schema="inventory",
    )

    op.execute(sa.text(
        """
        ALTER TABLE inventory.replenishment_suggestion ENABLE ROW LEVEL SECURITY;
        CREATE POLICY replenishment_suggestion_rls ON inventory.replenishment_suggestion
            USING (tenant_id::text = current_setting('app.tenant_id', true))
            WITH CHECK (tenant_id::text = current_setting('app.tenant_id', true));
        """
    ))


def downgrade() -> None:
    bind = op.get_bind()
    op.execute(sa.text(
        "DROP POLICY IF EXISTS replenishment_suggestion_rls "
        "ON inventory.replenishment_suggestion"
    ))
    op.drop_table("replenishment_suggestion", schema="inventory")
    for enum_name in ("inv_replenishment_urgency", "inv_replenishment_status"):
        sa.Enum(name=enum_name).drop(bind, checkfirst=True)
