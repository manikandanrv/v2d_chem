"""phase2c1_planning_strategies

Revision ID: 3b3235006689
Revises: 85ed18023b2e
Create Date: 2026-05-01 16:54:08.690826

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3b3235006689'
down_revision: Union[str, Sequence[str], None] = '85ed18023b2e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    planning_strategy = sa.Enum('MTO', 'MTS', 'ETO', 'ATO', name='planning_strategy')
    planning_strategy.create(op.get_bind(), checkfirst=True)

    op.add_column(
        'product',
        sa.Column(
            'planning_strategy',
            sa.Enum('MTO', 'MTS', 'ETO', 'ATO', name='planning_strategy', create_type=False),
            nullable=False,
            server_default='MTO',
        ),
        schema='master',
    )
    op.add_column(
        'product_variant',
        sa.Column(
            'planning_strategy_override',
            sa.Enum('MTO', 'MTS', 'ETO', 'ATO', name='planning_strategy', create_type=False),
            nullable=True,
        ),
        schema='master',
    )
    op.add_column(
        'style',
        sa.Column(
            'planning_strategy_override',
            sa.Enum('MTO', 'MTS', 'ETO', 'ATO', name='planning_strategy', create_type=False),
            nullable=True,
        ),
        schema='master',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('style', 'planning_strategy_override', schema='master')
    op.drop_column('product_variant', 'planning_strategy_override', schema='master')
    op.drop_column('product', 'planning_strategy', schema='master')
    sa.Enum(name='planning_strategy').drop(op.get_bind(), checkfirst=True)
