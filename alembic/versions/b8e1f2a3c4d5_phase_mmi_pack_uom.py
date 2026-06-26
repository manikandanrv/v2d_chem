"""Phase MMI-PACKUOM: per-item composite (pack) UoM

Composite units (e.g. a BAG = 25 KG). An item is stored canonically in
its ``base_uom_id`` (KG); ``pack_uom_id`` (nullable) names the composite
unit the on-hand balance is decomposed into for display — "N bags + M kg
loose". The factor (base units per pack) lives in ``core.uom_conversion``.

Revision ID: b8e1f2a3c4d5
Revises: a7c9e2f4b1d8
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PG_UUID


revision: str = "b8e1f2a3c4d5"
down_revision: Union[str, Sequence[str], None] = "a7c9e2f4b1d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "product_variant",
        sa.Column("pack_uom_id", PG_UUID(as_uuid=True), nullable=True),
        schema="master",
    )
    op.create_foreign_key(
        "fk_product_variant_pack_uom",
        "product_variant", "uom",
        ["pack_uom_id"], ["id"],
        source_schema="master", referent_schema="core",
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_product_variant_pack_uom", "product_variant",
        schema="master", type_="foreignkey",
    )
    op.drop_column("product_variant", "pack_uom_id", schema="master")
