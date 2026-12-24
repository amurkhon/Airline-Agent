"""store the refund of a pending cancellation

Revision ID: 9a9267184245
Revises: f8d188acb8c6
Create Date: 2026-12-24 20:52:57.276668

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9a9267184245'
down_revision: Union[str, Sequence[str], None] = 'f8d188acb8c6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('pending_cancellations', sa.Column('refund_amount', sa.Numeric(precision=10, scale=2), nullable=True))
    # The refund was always the full price until now.
    op.execute(
        "UPDATE pending_cancellations p SET refund_amount = COALESCE(b.total_price, 0) "
        "FROM bookings b WHERE b.pnr_code = p.pnr_code"
    )
    op.alter_column('pending_cancellations', 'refund_amount', nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('pending_cancellations', 'refund_amount')
