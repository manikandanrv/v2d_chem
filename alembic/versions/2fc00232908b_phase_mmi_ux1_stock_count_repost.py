"""Phase MMI-UX1: stock-count reopen + variance posting

Two changes on top of MMI-C:

  · ``stock_count_line.posted_variance_qty`` — tracks the
    cumulative variance already emitted as ``inventory_txn(
    kind=ADJUST)`` rows. A reopen + re-post emits **only the
    delta** since the last post, so historical adjustments
    aren't double-counted.

  · No DDL beyond the column add — the new ``reopen`` transition
    lives entirely in the service layer (existing
    ``inv_stock_count_status`` enum already includes every state
    needed).

Revision ID: 2fc00232908b
Revises: dfadd87eeee5
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "2fc00232908b"
down_revision: Union[str, Sequence[str], None] = "dfadd87eeee5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "stock_count_line",
        sa.Column(
            "posted_variance_qty",
            sa.Numeric(20, 6),
            nullable=False,
            server_default="0",
        ),
        schema="inventory",
    )


def downgrade() -> None:
    op.drop_column("stock_count_line", "posted_variance_qty", schema="inventory")
