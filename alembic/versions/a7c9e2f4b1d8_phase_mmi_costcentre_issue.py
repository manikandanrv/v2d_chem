"""Phase MMI-COSTCENTRE: cost centre on store-issue movements

Store issues need a cost centre dimension: an issue to the kitchen is
charged to the Kitchen cost centre. ``inventory.inventory_txn`` gains a
nullable ``cost_centre_id`` FK to ``finance.cost_centre`` — set on
ISSUE / kitchen-issue (TRANSFER) movements, left NULL on receipts /
counts / adjustments.

Revision ID: a7c9e2f4b1d8
Revises: f1a2c3d4e5b6
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PG_UUID


revision: str = "a7c9e2f4b1d8"
down_revision: Union[str, Sequence[str], None] = "f1a2c3d4e5b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "inventory_txn",
        sa.Column("cost_centre_id", PG_UUID(as_uuid=True), nullable=True),
        schema="inventory",
    )
    op.create_foreign_key(
        "fk_inventory_txn_cost_centre",
        "inventory_txn", "cost_centre",
        ["cost_centre_id"], ["id"],
        source_schema="inventory", referent_schema="finance",
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_inventory_txn_cost_centre",
        "inventory_txn",
        ["tenant_id", "cost_centre_id"],
        schema="inventory",
    )


def downgrade() -> None:
    op.drop_index("ix_inventory_txn_cost_centre", table_name="inventory_txn", schema="inventory")
    op.drop_constraint(
        "fk_inventory_txn_cost_centre", "inventory_txn",
        schema="inventory", type_="foreignkey",
    )
    op.drop_column("inventory_txn", "cost_centre_id", schema="inventory")
