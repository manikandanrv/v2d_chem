"""Phase MMI-B: material request workflow (request → approve → reserve → issue → close)

The first transactional doc on top of the MMI-A foundation. Adds
``inventory.material_request`` + ``inventory.material_request_line``
plus a full state machine surface; the ``issue`` action posts
real ``inventory_txn(kind=ISSUE)`` rows + decrements
``inventory_balance`` for the supplying location.

State machine (header-level):

    DRAFT ─submit─▶ SUBMITTED ─approve─▶ APPROVED ─reserve─▶ RESERVED
                                  │                              │
                                  ├─reject─▶ REJECTED            │
                                  │                              │
                                  └──────────────issue───────────┴─▶ PARTIALLY_ISSUED
                                                                      │
                                                                      │ (further issues
                                                                      │  finish the rest)
                                                                      ▼
                                                                    ISSUED ─close─▶ CLOSED
    (any non-terminal) ─cancel─▶ CANCELLED

Per-line state is implicit: a line is fully issued when
``issued_qty >= required_qty``. Reservation in MMI-B is a stamp on
the line (``reserved_qty := required_qty``); the proper reservation
engine that reduces ``available_qty`` ships in MMI-E.

Tables:
  · ``inventory.material_request`` — header. Carries machine_id +
    production_order_id FKs so a textile production order can issue
    against a specific machine (per MI-1 plan).
  · ``inventory.material_request_line`` — required / reserved /
    issued quantities, line_no, optional need_by_at.

Enums (new):
  · ``inv_material_request_status`` — 9 states above.
  · ``inv_material_request_type``  — PRODUCTION, KITCHEN,
    MAINTENANCE, TRANSFER, MANUAL.

Revision ID: f974ed594446
Revises: c4d3a2b1e905
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg


revision: str = "f974ed594446"
down_revision: Union[str, Sequence[str], None] = "c4d3a2b1e905"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text(
        """
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_material_request_status') THEN
                CREATE TYPE inv_material_request_status AS ENUM (
                    'DRAFT','SUBMITTED','APPROVED','REJECTED','RESERVED',
                    'PARTIALLY_ISSUED','ISSUED','CLOSED','CANCELLED'
                );
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'inv_material_request_type') THEN
                CREATE TYPE inv_material_request_type AS ENUM (
                    'PRODUCTION','KITCHEN','MAINTENANCE','TRANSFER','MANUAL'
                );
            END IF;
        END $$;
        """
    ))

    mr_status = pg.ENUM(name="inv_material_request_status", create_type=False)
    mr_type = pg.ENUM(name="inv_material_request_type", create_type=False)

    # --- inventory.material_request -------------------------------------
    op.create_table(
        "material_request",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("number", sa.String(length=64), nullable=False),
        sa.Column("request_type", mr_type, nullable=False, server_default="PRODUCTION"),
        sa.Column("status", mr_status, nullable=False, server_default="DRAFT"),
        sa.Column("source_doc_type", sa.String(length=40), nullable=True),
        sa.Column("source_doc_id", sa.UUID(), nullable=True),
        sa.Column("request_from_location_id", sa.UUID(), nullable=False),
        sa.Column("supply_from_location_id", sa.UUID(), nullable=True),
        sa.Column("machine_id", sa.UUID(), nullable=True),
        sa.Column("production_order_id", sa.UUID(), nullable=True),
        sa.Column("requested_by_user_id", sa.UUID(), nullable=True),
        sa.Column("approved_by_user_id", sa.UUID(), nullable=True),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["request_from_location_id"], ["inventory.location.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["supply_from_location_id"], ["inventory.location.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["machine_id"], ["core.machine.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["production_order_id"], ["production.production_order.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_user_id"], ["core.user.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["approved_by_user_id"], ["core.user.id"], ondelete="SET NULL"
        ),
        sa.UniqueConstraint("tenant_id", "number", name="uq_inventory_material_request_number"),
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_material_request_status",
        "material_request",
        ["tenant_id", "status"],
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_material_request_machine",
        "material_request",
        ["tenant_id", "machine_id"],
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_material_request_po",
        "material_request",
        ["tenant_id", "production_order_id"],
        schema="inventory",
    )

    # --- inventory.material_request_line --------------------------------
    op.create_table(
        "material_request_line",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("material_request_id", sa.UUID(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("product_variant_id", sa.UUID(), nullable=False),
        sa.Column("required_qty", sa.Numeric(20, 6), nullable=False),
        sa.Column("reserved_qty", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("issued_qty", sa.Numeric(20, 6), nullable=False, server_default="0"),
        sa.Column("primary_uom_id", sa.UUID(), nullable=False),
        sa.Column("need_by_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.String(length=400), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["core.tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["material_request_id"], ["inventory.material_request.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["product_variant_id"], ["master.product_variant.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["primary_uom_id"], ["core.uom.id"], ondelete="RESTRICT"
        ),
        sa.UniqueConstraint(
            "tenant_id", "material_request_id", "line_no",
            name="uq_inventory_material_request_line_no",
        ),
        sa.CheckConstraint(
            "required_qty > 0 AND reserved_qty >= 0 AND issued_qty >= 0 "
            "AND issued_qty <= required_qty AND reserved_qty <= required_qty",
            name="ck_inventory_material_request_line_qtys",
        ),
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_material_request_line_parent",
        "material_request_line",
        ["tenant_id", "material_request_id"],
        schema="inventory",
    )
    op.create_index(
        "ix_inventory_material_request_line_variant",
        "material_request_line",
        ["tenant_id", "product_variant_id"],
        schema="inventory",
    )

    # --- RLS -----------------------------------------------------------
    for table in ("material_request", "material_request_line"):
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
    for table in ("material_request_line", "material_request"):
        op.execute(sa.text(f"DROP POLICY IF EXISTS {table}_rls ON inventory.{table}"))
        op.drop_table(table, schema="inventory")
    for enum_name in ("inv_material_request_type", "inv_material_request_status"):
        sa.Enum(name=enum_name).drop(bind, checkfirst=True)
