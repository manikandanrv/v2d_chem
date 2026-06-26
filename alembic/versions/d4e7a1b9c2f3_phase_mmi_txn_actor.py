"""Phase MMI-ACTOR: stamp the acting user on stock movements

Every stock movement should record who performed it (issued / received /
counted / adjusted). ``inventory.inventory_txn`` gains a nullable
``actor_user_id`` FK to ``core.user`` — set automatically from the request
principal in ``post_movement``. Nullable: seed / system postings have no
interactive user.

Revision ID: d4e7a1b9c2f3
Revises: b8e1f2a3c4d5
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PG_UUID


revision: str = "d4e7a1b9c2f3"
down_revision: Union[str, Sequence[str], None] = "b8e1f2a3c4d5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "inventory_txn",
        sa.Column("actor_user_id", PG_UUID(as_uuid=True), nullable=True),
        schema="inventory",
    )
    op.create_foreign_key(
        "fk_inventory_txn_actor_user",
        "inventory_txn", "user",
        ["actor_user_id"], ["id"],
        source_schema="inventory", referent_schema="core",
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_inventory_txn_actor",
        "inventory_txn",
        ["tenant_id", "actor_user_id"],
        schema="inventory",
    )


def downgrade() -> None:
    op.drop_index("ix_inventory_txn_actor", table_name="inventory_txn", schema="inventory")
    op.drop_constraint(
        "fk_inventory_txn_actor_user", "inventory_txn",
        schema="inventory", type_="foreignkey",
    )
    op.drop_column("inventory_txn", "actor_user_id", schema="inventory")
