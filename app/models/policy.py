from typing import Optional

from pgvector.sqlalchemy import Vector
from sqlalchemy import Computed, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base

EMBEDDING_DIMENSIONS = 1536


class PolicyChunk(Base):
    """One section of a policy document. Written only by app/db/index_policies.py.

    No vector or full-text index: PostgreSQL reads a few dozen rows faster without one.
    """

    __tablename__ = "policy_chunks"
    __table_args__ = (UniqueConstraint("source", "section"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(100), nullable=False)  # file name
    document: Mapped[str] = mapped_column(String(200), nullable=False)  # title of the document
    section: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)  # starts with the document and section title
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(100), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS), nullable=False)
    search_vector: Mapped[Optional[str]] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', content)", persisted=True)
    )
