"""add policy chunks for search

Revision ID: d6ba3d77a5a5
Revises: 7b75a95bf51e
Create Date: 2026-12-25 22:38:17.150152

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'd6ba3d77a5a5'
down_revision: Union[str, Sequence[str], None] = '7b75a95bf51e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Needs pgvector installed on the server, and a superuser or a trusted extension.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table('policy_chunks',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('source', sa.String(length=100), nullable=False),
    sa.Column('document', sa.String(length=200), nullable=False),
    sa.Column('section', sa.String(length=200), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('content_hash', sa.String(length=64), nullable=False),
    sa.Column('embedding_model', sa.String(length=100), nullable=False),
    sa.Column('embedding', Vector(1536), nullable=False),
    sa.Column('search_vector', postgresql.TSVECTOR(), sa.Computed("to_tsvector('english', content)", persisted=True), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('source', 'section')
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('policy_chunks')  # the extension stays: something else may use it
