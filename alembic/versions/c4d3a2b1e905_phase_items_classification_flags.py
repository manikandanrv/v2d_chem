"""Phase Items: classification flags on master.product

Rebrands ``Product`` to ``Item`` in the UI and adds three boolean
classification flags so the same item can serve multiple ERP
flows:

  · ``usable_as_sales``         — item appears in Sales Orders.
  · ``usable_as_raw_material``  — item appears in BoM / Material
                                  Request / Issue / Return flows.
  · ``usable_as_wastage``       — item is a wastage SKU; scrap-sale
                                  workflow (MMI-J) will surface
                                  these.

A row can have multiple flags TRUE (e.g. Twine = sales + raw).
The legacy ``type`` enum is preserved untouched; it is now treated
as a hint and the operator drives the flags directly.

Backfill from the existing ``type`` column:
  · FG, GARMENT             → usable_as_sales
  · RAW, YARN, CHEMICAL,    → usable_as_raw_material
    ACCESSORY
  · FABRIC                  → usable_as_sales + usable_as_raw_material

DB table name stays ``master.product`` for FK stability; only the
UI label changes.

Revision ID: c4d3a2b1e905
Revises: 941f4027c56d
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4d3a2b1e905"
down_revision: Union[str, Sequence[str], None] = "941f4027c56d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "product",
        sa.Column("usable_as_sales", sa.Boolean(), nullable=False, server_default=sa.false()),
        schema="master",
    )
    op.add_column(
        "product",
        sa.Column("usable_as_raw_material", sa.Boolean(), nullable=False, server_default=sa.false()),
        schema="master",
    )
    op.add_column(
        "product",
        sa.Column("usable_as_wastage", sa.Boolean(), nullable=False, server_default=sa.false()),
        schema="master",
    )

    op.execute(sa.text(
        """
        UPDATE master.product
        SET usable_as_sales = TRUE
        WHERE type IN ('FG', 'GARMENT', 'FABRIC');
        """
    ))
    op.execute(sa.text(
        """
        UPDATE master.product
        SET usable_as_raw_material = TRUE
        WHERE type IN ('RAW', 'YARN', 'CHEMICAL', 'ACCESSORY', 'FABRIC');
        """
    ))

    op.create_index(
        "ix_master_product_usable_as_sales",
        "product",
        ["tenant_id", "usable_as_sales"],
        schema="master",
    )
    op.create_index(
        "ix_master_product_usable_as_raw_material",
        "product",
        ["tenant_id", "usable_as_raw_material"],
        schema="master",
    )
    op.create_index(
        "ix_master_product_usable_as_wastage",
        "product",
        ["tenant_id", "usable_as_wastage"],
        schema="master",
    )


def downgrade() -> None:
    op.drop_index("ix_master_product_usable_as_wastage", table_name="product", schema="master")
    op.drop_index("ix_master_product_usable_as_raw_material", table_name="product", schema="master")
    op.drop_index("ix_master_product_usable_as_sales", table_name="product", schema="master")
    op.drop_column("product", "usable_as_wastage", schema="master")
    op.drop_column("product", "usable_as_raw_material", schema="master")
    op.drop_column("product", "usable_as_sales", schema="master")
