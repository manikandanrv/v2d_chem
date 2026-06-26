"""Phase MMI-BIZTYPE: business-type verticalization

1. NEW ``master.product.category_id`` FK → ``inventory.item_category``
   (nullable, SET NULL). Per the design decision, a product inherits
   its business *domain* from its linked item category — this is the
   only structural addition (the domain itself stays on
   ``item_category.industry_domain``, which already exists).

2. Extend the ``product_type`` enum with the non-textile verticals:
     · fishnet  — TWINE, NETTING, ROPE
     · kitchen  — INGREDIENT, DISH, BEVERAGE

3. Extend the ``recipe_kind`` enum with COOKING (kitchen prep).

Postgres 12+ allows ``ALTER TYPE … ADD VALUE`` inside a
transaction as long as the new label isn't *used* in the same
transaction; this migration only adds labels, so it's safe. The
additions are irreversible (Postgres can't drop an enum label
without recreating the type) — ``downgrade`` therefore only
removes the FK column and leaves the labels in place.

Revision ID: e2b4c9d18a07
Revises: a8f3d9b27c41
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e2b4c9d18a07"
down_revision: Union[str, Sequence[str], None] = "a8f3d9b27c41"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_NEW_PRODUCT_TYPES = ("TWINE", "NETTING", "ROPE", "INGREDIENT", "DISH", "BEVERAGE")
_NEW_RECIPE_KINDS = ("COOKING",)


def upgrade() -> None:
    for label in _NEW_PRODUCT_TYPES:
        op.execute(f"ALTER TYPE product_type ADD VALUE IF NOT EXISTS '{label}'")
    for label in _NEW_RECIPE_KINDS:
        op.execute(f"ALTER TYPE recipe_kind ADD VALUE IF NOT EXISTS '{label}'")

    op.add_column(
        "product",
        sa.Column("category_id", sa.UUID(), nullable=True),
        schema="master",
    )
    op.create_index(
        "ix_master_product_category", "product",
        ["tenant_id", "category_id"], schema="master",
    )
    op.create_foreign_key(
        "fk_master_product_category",
        "product", "item_category",
        ["category_id"], ["id"],
        ondelete="SET NULL",
        source_schema="master", referent_schema="inventory",
    )


def downgrade() -> None:
    op.drop_constraint("fk_master_product_category", "product", schema="master")
    op.drop_index("ix_master_product_category", "product", schema="master")
    op.drop_column("product", "category_id", schema="master")
    # Enum labels are intentionally left in place — Postgres cannot
    # drop a label without recreating the type, which would break any
    # row already using it.
