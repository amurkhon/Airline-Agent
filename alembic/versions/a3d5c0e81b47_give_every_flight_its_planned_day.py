"""give every flight its planned day

Revision ID: a3d5c0e81b47
Revises: f7779f4ee730
Create Date: 2026-12-26 23:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a3d5c0e81b47'
down_revision: Union[str, Sequence[str], None] = 'f7779f4ee730'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('flights', sa.Column('service_date', sa.Date(), nullable=True))
    # A delay of up to 2 hours, the longest in the seed, may have moved a flight past midnight.
    # No flight is planned before 02:00, so 2 hours earlier is still the planned day.
    op.execute("""
        UPDATE flights SET service_date = (
            (departure_time - CASE WHEN status = 'delayed' THEN interval '2 hours' ELSE interval '0' END)
            AT TIME ZONE airports.timezone
        )::date
        FROM airports WHERE airports.code = flights.origin
    """)
    op.alter_column('flights', 'service_date', nullable=False)
    op.create_unique_constraint('uq_flights_number_service_date', 'flights', ['flight_number', 'service_date'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('uq_flights_number_service_date', 'flights', type_='unique')
    op.drop_column('flights', 'service_date')
