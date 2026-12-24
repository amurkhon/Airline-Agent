"""create bookings for groups

Revision ID: 7b75a95bf51e
Revises: 9a9267184245
Create Date: 2026-12-24 22:05:11.931327

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7b75a95bf51e'
down_revision: Union[str, Sequence[str], None] = '9a9267184245'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('booking_passengers',
    sa.Column('booking_id', sa.Integer(), nullable=False),
    sa.Column('passenger_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['booking_id'], ['bookings.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['passenger_id'], ['passengers.id'], ),
    sa.PrimaryKeyConstraint('booking_id', 'passenger_id')
    )
    op.create_index(op.f('ix_booking_passengers_passenger_id'), 'booking_passengers', ['passenger_id'], unique=False)
    op.add_column('bookings', sa.Column('idempotency_key', sa.Uuid(), nullable=True))
    op.create_unique_constraint('bookings_idempotency_key_key', 'bookings', ['idempotency_key'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('bookings_idempotency_key_key', 'bookings', type_='unique')
    op.drop_column('bookings', 'idempotency_key')
    op.drop_index(op.f('ix_booking_passengers_passenger_id'), table_name='booking_passengers')
    op.drop_table('booking_passengers')
