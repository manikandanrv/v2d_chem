"""Phase MMI-SRM: kitchen-stock sheet fields

The Sri Ramanasramam institutional-kitchen stock sheet carries three
attributes that the MMI catalogue had nowhere to store:

  · "Track Yes/No"      → ``master.product.is_tracked`` (bool). An
                          untracked item is cataloged + estimated but
                          its on-hand isn't actively reconciled.
  · "Primary used at"   → ``master.product.usage_area`` (str). The
                          consuming department: KITCHEN / CLEANING /
                          SHRINE / DISTRIBUTION / POOJA / GENERAL.
  · "Estimate"          → ``inventory.reorder_policy.estimate_qty``
                          (numeric). Expected demand over the review
                          period — distinct from ``reorder_qty``.

The sheet's "Type of Items" (Grocery / Consumables / LPG) lands on
the existing ``inventory.item_category`` table via three new kitchen
categories seeded by ``seed_item_categories`` (GROCERY / CONSUMABLE /
LPG) — categories are tenant data, not schema, so no DDL here.

Revision ID: f1a2c3d4e5b6
Revises: e2b4c9d18a07
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f1a2c3d4e5b6"
down_revision: Union[str, Sequence[str], None] = "e2b4c9d18a07"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "product",
        sa.Column(
            "is_tracked", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        schema="master",
    )
    op.add_column(
        "product",
        sa.Column("usage_area", sa.String(length=32), nullable=True),
        schema="master",
    )
    op.create_index(
        "ix_master_product_usage_area",
        "product",
        ["tenant_id", "usage_area"],
        schema="master",
    )
    op.add_column(
        "reorder_policy",
        sa.Column("estimate_qty", sa.Numeric(20, 6), nullable=True),
        schema="inventory",
    )


def downgrade() -> None:
    op.drop_column("reorder_policy", "estimate_qty", schema="inventory")
    op.drop_index(
        "ix_master_product_usage_area", table_name="product", schema="master"
    )
    op.drop_column("product", "usage_area", schema="master")
    op.drop_column("product", "is_tracked", schema="master")
