"""drop the full-text column of policies

The search uses only the embeddings. Nothing is lost: the column was computed from `content`.

Revision ID: c41f0a7d92be
Revises: d6ba3d77a5a5
Create Date: 2026-12-26 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'c41f0a7d92be'
down_revision: Union[str, Sequence[str], None] = 'd6ba3d77a5a5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_column('policy_chunks', 'search_vector')


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column('policy_chunks', sa.Column(
        'search_vector', postgresql.TSVECTOR(), sa.Computed("to_tsvector('english', content)", persisted=True), nullable=True,
    ))
